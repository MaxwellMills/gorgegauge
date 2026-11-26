// Daily visitor email for gorgegauge.com.
//
// Runs once a day (EventBridge Scheduler, see scripts/deploy_daily_visitors.sh),
// asks Cloudflare's GraphQL Analytics API for yesterday's traffic (plus a
// 7-day trend) and emails the answer through SES.
//
// Two numbers, from two Cloudflare datasets:
//   visits      Web Analytics (the beacon Cloudflare auto-injects into the
//               pages, "Automatic setup" on the zone). Counted in real
//               browsers, so crawlers and uptime bots are mostly excluded.
//               This is the headline. Account-level dataset, filtered by the
//               Web Analytics site tag (not the beacon token in the HTML).
//   unique IPs  Zone analytics: distinct client IPs that hit the zone at
//               all. Includes every bot. Shown for context.
//
// The Web Analytics dataset is "adaptive": depending on load on Cloudflare's
// side, a query sometimes comes back sampled (avg.sampleInterval > 1) with
// values rounded to tens or hundreds, which turned small days into zeros in
// the first scheduled runs. Nothing in the query shape controls it, so the
// code queries one day per request, checks sampleInterval on every row,
// retries sampled days after a pause, and marks anything still sampled as
// an estimate rather than reporting it as exact.
//
// Config (environment): EMAIL_TO, EMAIL_FROM, ZONE_NAME, ACCOUNT_TAG,
// SITE_TAG, TOKEN_PARAM (SSM SecureString holding a Cloudflare API token
// with Zone:Read + Zone Analytics:Read on the zone and Account
// Analytics:Read on the account).

import { SSMClient, GetParameterCommand } from "@aws-sdk/client-ssm";
import { SESv2Client, SendEmailCommand } from "@aws-sdk/client-sesv2";

const REGION      = process.env.AWS_REGION || "us-east-2";
const EMAIL_TO    = process.env.EMAIL_TO;
const EMAIL_FROM  = process.env.EMAIL_FROM || EMAIL_TO;
const ZONE_NAME   = process.env.ZONE_NAME || "gorgegauge.com";
const ACCOUNT_TAG = process.env.ACCOUNT_TAG;
const SITE_TAG    = process.env.SITE_TAG;
const TOKEN_PARAM = process.env.TOKEN_PARAM || "/gorgegauge/cloudflare-api-token";
const DAYS        = 7;
const RETRY_ROUNDS   = 3;       // extra attempts for days that come back sampled
const RETRY_PAUSE_MS = 20_000;  // pause between rounds (worst case about a minute)

const ssm = new SSMClient({ region: REGION });
const ses = new SESv2Client({ region: REGION });

async function cloudflareToken() {
  const out = await ssm.send(new GetParameterCommand({ Name: TOKEN_PARAM, WithDecryption: true }));
  const v = out.Parameter?.Value?.trim();
  if (!v) throw new Error(`SSM parameter ${TOKEN_PARAM} is empty`);
  return v;
}

async function cf(token, path, init = {}) {
  const resp = await fetch(`https://api.cloudflare.com/client/v4${path}`, {
    ...init,
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json", ...(init.headers || {}) }
  });
  const body = await resp.json();
  if (!resp.ok || body.success === false || (body.errors && body.errors.length)) {
    throw new Error(`Cloudflare ${path} failed: ${resp.status} ${JSON.stringify(body.errors || body)}`);
  }
  return body;
}

const graphql = (token, query, variables) =>
  cf(token, "/graphql", { method: "POST", body: JSON.stringify({ query, variables }) });

async function zoneId(token) {
  const body = await cf(token, `/zones?name=${encodeURIComponent(ZONE_NAME)}`);
  const z = body.result?.[0];
  if (!z) throw new Error(`Zone ${ZONE_NAME} not visible to this token (needs Zone:Read)`);
  return z.id;
}

const isoDay = (d) => d.toISOString().slice(0, 10);
const utcMidnight = (d) => new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()));

// Window: DAYS full UTC days ending at the start of today (today is partial).
function window() {
  const until = utcMidnight(new Date());
  const since = new Date(until.getTime() - DAYS * 86400e3);
  return { since, until };
}

// Web Analytics: visits and page views for one UTC day.
async function visitsForDay(token, dayStart) {
  const dayEnd = new Date(dayStart.getTime() + 86400e3);
  const query = `
    query($acct: String!, $site: String!, $since: Time!, $until: Time!) {
      viewer { accounts(filter: { accountTag: $acct }) {
        rumPageloadEventsAdaptiveGroups(limit: 10,
          filter: { siteTag: $site, datetime_geq: $since, datetime_lt: $until }) {
          dimensions { date }
          count
          sum { visits }
          avg { sampleInterval }
        }
      } }
    }`;
  const body = await graphql(token, query, {
    acct: ACCOUNT_TAG, site: SITE_TAG, since: dayStart.toISOString(), until: dayEnd.toISOString()
  });
  const rows = body.data?.viewer?.accounts?.[0]?.rumPageloadEventsAdaptiveGroups || [];
  const visits    = rows.reduce((n, r) => n + r.sum.visits, 0);
  const pageViews = rows.reduce((n, r) => n + r.count, 0);
  const sampleInterval = rows.reduce((m, r) => Math.max(m, r.avg?.sampleInterval ?? 1), 1);
  return { visits, pageViews, sampled: sampleInterval !== 1, sampleInterval };
}

const sleep = (ms) => new Promise(r => setTimeout(r, ms));

// Visits per day over the window. Days that come back sampled are retried
// (RETRY_ROUNDS times, RETRY_PAUSE_MS apart); whatever is still sampled after
// that is kept but flagged.
async function visitsByDay(token, since, until) {
  if (!ACCOUNT_TAG || !SITE_TAG) throw new Error("ACCOUNT_TAG and SITE_TAG must be set");
  const result = new Map();
  let pending = [];
  for (let t = since.getTime(); t < until.getTime(); t += 86400e3) pending.push(new Date(t));

  for (let round = 0; pending.length && round <= RETRY_ROUNDS; round++) {
    if (round) {
      console.warn(`${pending.length} day(s) sampled, retry ${round}/${RETRY_ROUNDS} in ${RETRY_PAUSE_MS / 1000}s`);
      await sleep(RETRY_PAUSE_MS);
    }
    const still = [];
    for (const day of pending) {
      const r = await visitsForDay(token, day);
      result.set(isoDay(day), r);
      if (r.sampled) still.push(day);
    }
    pending = still;
  }
  if (pending.length) console.warn(`giving up: ${pending.map(isoDay).join(", ")} still sampled`);
  return result;
}

// Zone analytics: distinct IPs and total requests per day.
async function uniquesByDay(token, zone, since, until) {
  const query = `
    query($zone: String!, $since: Date!, $until: Date!) {
      viewer { zones(filter: { zoneTag: $zone }) {
        httpRequests1dGroups(limit: 31, orderBy: [date_ASC],
          filter: { date_geq: $since, date_lt: $until }) {
          dimensions { date }
          uniq { uniques }
          sum { requests }
        }
      } }
    }`;
  const body = await graphql(token, query, { zone, since: isoDay(since), until: isoDay(until) });
  const rows = body.data?.viewer?.zones?.[0]?.httpRequests1dGroups || [];
  return new Map(rows.map(r => [r.dimensions.date, { uniques: r.uniq.uniques, requests: r.sum.requests }]));
}

function render(days) {
  const y = days[days.length - 1];
  const est = (d, n) => (d.sampled ? `~${n}` : `${n}`);
  const anySampled = days.some(d => d.sampled);
  const subject = `GorgeGauge: ${est(y, y.visits)} visit${y.visits === 1 ? "" : "s"} yesterday${y.sampled ? " (estimate)" : ""}`;

  const pad = (n, w) => String(n).padStart(w);
  const table = days.map(d =>
    `${d.date}  ${pad(est(d, d.visits), 5)} visits  ${pad(est(d, d.pageViews), 5)} page views  ${pad(d.uniques, 5)} IPs`);

  const text = [
    `${est(y, y.visits)} visits to gorgegauge.com yesterday (${y.date}, Cloudflare's UTC day), ${est(y, y.pageViews)} page views.`,
    `${y.uniques} distinct IP addresses hit the site in total, bots included.`,
    ``,
    `Last ${days.length} days:`,
    ...table,
    ``,
    `Visits and page views come from Cloudflare Web Analytics (real browsers only).`,
    `IPs is every distinct address that made a request, crawlers and all.`,
    ...(anySampled ? [`~ marks a day Cloudflare only returned a sampled estimate for (rounded to ${Math.max(...days.map(d => d.sampleInterval || 1))}s); the dashboard has the exact figure.`] : []),
    `Dashboard: https://dash.cloudflare.com -> Analytics -> Web analytics -> gorgegauge.com`
  ].join("\n");

  return { subject, text };
}

async function sendEmail({ subject, text }) {
  if (!EMAIL_TO) throw new Error("EMAIL_TO is not set");
  await ses.send(new SendEmailCommand({
    FromEmailAddress: EMAIL_FROM,
    Destination: { ToAddresses: [EMAIL_TO] },
    Content: { Simple: {
      Subject: { Data: subject, Charset: "UTF-8" },
      Body: { Text: { Data: text, Charset: "UTF-8" } }
    } }
  }));
}

export const handler = async (event = {}) => {
  const token = await cloudflareToken();
  const zone  = await zoneId(token);
  const { since, until } = window();
  const [visits, uniques] = await Promise.all([
    visitsByDay(token, since, until),
    uniquesByDay(token, zone, since, until)
  ]);

  const days = [];
  for (let t = since.getTime(); t < until.getTime(); t += 86400e3) {
    const date = isoDay(new Date(t));
    const v = visits.get(date) || { visits: 0, pageViews: 0, sampled: false, sampleInterval: 1 };
    const u = uniques.get(date) || { uniques: 0, requests: 0 };
    days.push({ date, ...v, ...u });
  }

  const mail = render(days);
  console.log(mail.subject);
  console.log(mail.text);
  if (event.dryRun) return { dryRun: true, ...mail, days };
  await sendEmail(mail);
  return { sent: true, to: EMAIL_TO, subject: mail.subject };
};
