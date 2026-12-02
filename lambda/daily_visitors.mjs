// Daily visitor email for gorgegauge.com.
//
// Runs in the morning (EventBridge Scheduler, see scripts/deploy_daily_visitors.sh),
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
// side, the same query can come back three ways, and which one changes from
// minute to minute and day to day:
//   exact    one row, avg.sampleInterval 1. The real count; it never changes
//            once Cloudflare has given it.
//   sampled  sampleInterval 10, 100 or 1000: one page load in that many was
//            counted and multiplied back up. At this site's size (50 to 400
//            visits a day) 1-in-10 can be off by half and anything coarser
//            is noise.
//   nothing  no rows at all, when the sample happened to catch no page load.
//            This is NOT a zero day. Reading it as one is what put "0 visits
//            yesterday" in the email on mornings the site had hundreds.
// Nothing in the query shape controls it (slicing the day or nudging the
// window returns the same state), and 7 AM is often a bad moment that clears
// later in the morning. So:
//   - only an exact answer is a count; 1-in-10 is shown as an estimate (~),
//     anything coarser or empty as no count (?)
//   - exact counts are remembered (SSM parameter STATE_PARAM), so a day that
//     was once known is never asked for again and never slides back to "?"
//   - the schedule calls every 15 minutes through the morning. A run sends
//     the email as soon as yesterday's count is exact and otherwise leaves
//     it to the next run. The final call of the morning ({"lastChance":
//     true}) sends whatever there is, labelled as an estimate or as no count.
//   - the same parameter records which day's email went out, so the later
//     calls of a morning do nothing once it has.
//
// Event flags (all optional):
//   dryRun      work everything out and return it, send nothing
//   lastChance  send even if yesterday's count is not exact
//   resend      send now even if today's email already went out
//
// Config (environment): EMAIL_TO, EMAIL_FROM, ZONE_NAME, ACCOUNT_TAG,
// SITE_TAG, STATE_PARAM, TOKEN_PARAM (SSM SecureString holding a Cloudflare
// API token with Zone:Read + Zone Analytics:Read on the zone and Account
// Analytics:Read on the account).

import { SSMClient, GetParameterCommand, PutParameterCommand } from "@aws-sdk/client-ssm";
import { SESv2Client, SendEmailCommand } from "@aws-sdk/client-sesv2";

const REGION      = process.env.AWS_REGION || "us-east-2";
const EMAIL_TO    = process.env.EMAIL_TO;
const EMAIL_FROM  = process.env.EMAIL_FROM || EMAIL_TO;
const ZONE_NAME   = process.env.ZONE_NAME || "gorgegauge.com";
const ACCOUNT_TAG = process.env.ACCOUNT_TAG;
const SITE_TAG    = process.env.SITE_TAG;
const TOKEN_PARAM = process.env.TOKEN_PARAM || "/gorgegauge/cloudflare-api-token";
const STATE_PARAM = process.env.STATE_PARAM || "/gorgegauge/daily-visitors-state";
const DAYS        = 7;
const KEEP_DAYS   = 60;         // exact counts remembered this long
const MAX_SAMPLE_INTERVAL = 10; // a coarser sample than 1-in-10 is not a usable count here
const RETRY_ROUNDS   = 3;       // extra attempts within one run for days that are not exact
const RETRY_PAUSE_MS = Number(process.env.RETRY_PAUSE_MS ?? 20_000);

const ssm = new SSMClient({ region: REGION });
const ses = new SESv2Client({ region: REGION });

async function cloudflareToken() {
  const out = await ssm.send(new GetParameterCommand({ Name: TOKEN_PARAM, WithDecryption: true }));
  const v = out.Parameter?.Value?.trim();
  if (!v) throw new Error(`SSM parameter ${TOKEN_PARAM} is empty`);
  return v;
}

const isoDay = (d) => d.toISOString().slice(0, 10);
const utcMidnight = (d) => new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate()));

// What earlier runs learned: exact counts per day ({date: [visits, pageViews]})
// and the day whose email has already gone out.
async function loadState() {
  try {
    const out = await ssm.send(new GetParameterCommand({ Name: STATE_PARAM }));
    const s = JSON.parse(out.Parameter?.Value || "{}");
    return { days: s.days || {}, sent: s.sent || null };
  } catch (e) {
    if (e.name === "ParameterNotFound") return { days: {}, sent: null };
    throw e;
  }
}

async function saveState(state) {
  const cutoff = isoDay(new Date(Date.now() - KEEP_DAYS * 86400e3));
  const days = Object.fromEntries(Object.entries(state.days).filter(([d]) => d >= cutoff).sort());
  await ssm.send(new PutParameterCommand({
    Name: STATE_PARAM, Type: "String", Overwrite: true,
    Value: JSON.stringify({ sent: state.sent, days })
  }));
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

// Window: DAYS full UTC days ending at the start of today (today is partial).
function window() {
  const until = utcMidnight(new Date());
  const since = new Date(until.getTime() - DAYS * 86400e3);
  return { since, until };
}

// Web Analytics: visits and page views for one UTC day, and how far to trust
// them: state is "exact", "sampled" (a 1-in-10 estimate) or "none".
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
  const sampleInterval = rows.reduce((m, r) => Math.max(m, r.avg?.sampleInterval ?? 1), 1);
  if (!rows.length || sampleInterval > MAX_SAMPLE_INTERVAL) {
    return { state: "none", visits: 0, pageViews: 0, sampleInterval: rows.length ? sampleInterval : null };
  }
  return {
    state: sampleInterval === 1 ? "exact" : "sampled",
    visits:    rows.reduce((n, r) => n + r.sum.visits, 0),
    pageViews: rows.reduce((n, r) => n + r.count, 0),
    sampleInterval
  };
}

const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const TRUST = { none: 0, sampled: 1, exact: 2 };

// Visits per day over the window. Days with a remembered exact count are not
// asked for. The rest are asked for, and those that do not come back exact
// are asked again (RETRY_ROUNDS times, RETRY_PAUSE_MS apart); the best answer
// seen for each day is kept.
async function visitsByDay(token, since, until, known) {
  if (!ACCOUNT_TAG || !SITE_TAG) throw new Error("ACCOUNT_TAG and SITE_TAG must be set");
  const result = new Map();
  let pending = [];
  for (let t = since.getTime(); t < until.getTime(); t += 86400e3) {
    const day = new Date(t);
    const k = known[isoDay(day)];
    if (k) result.set(isoDay(day), { state: "exact", visits: k[0], pageViews: k[1], sampleInterval: 1 });
    else pending.push(day);
  }

  for (let round = 0; pending.length && round <= RETRY_ROUNDS; round++) {
    if (round) {
      console.warn(`${pending.map(isoDay).join(", ")} not exact, retry ${round}/${RETRY_ROUNDS} in ${RETRY_PAUSE_MS / 1000}s`);
      await sleep(RETRY_PAUSE_MS);
    }
    const still = [];
    for (const day of pending) {
      const r = await visitsForDay(token, day);
      const best = result.get(isoDay(day));
      if (!best || TRUST[r.state] >= TRUST[best.state]) result.set(isoDay(day), r);
      if (r.state !== "exact") still.push(day);
    }
    pending = still;
  }
  if (pending.length) {
    console.warn(`giving up for this run: ${pending.map(d => `${isoDay(d)} ${result.get(isoDay(d)).state}`).join(", ")}`);
  }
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
  const show = (d, n) => (d.state === "none" ? "?" : d.state === "sampled" ? `~${n}` : `${n}`);

  let subject, lead;
  if (y.state === "none") {
    subject = `GorgeGauge: no visit count for yesterday (${y.uniques} IPs)`;
    lead = `Cloudflare gave no usable visit count for yesterday (${y.date}, its UTC day) all morning. That is a gap in its answer, not a day without visitors.`;
  } else {
    subject = `GorgeGauge: ${show(y, y.visits)} visit${y.visits === 1 ? "" : "s"} yesterday${y.state === "sampled" ? " (estimate)" : ""}`;
    lead = `${show(y, y.visits)} visits to gorgegauge.com yesterday (${y.date}, Cloudflare's UTC day), ${show(y, y.pageViews)} page views.`;
  }

  const pad = (n, w) => String(n).padStart(w);
  const table = days.map(d =>
    `${d.date}  ${pad(show(d, d.visits), 5)} visits  ${pad(show(d, d.pageViews), 5)} page views  ${pad(d.uniques, 5)} IPs`);

  const text = [
    lead,
    `${y.uniques} distinct IP addresses hit the site in total, bots included.`,
    ``,
    `Last ${days.length} days:`,
    ...table,
    ``,
    `Visits and page views come from Cloudflare Web Analytics (real browsers only).`,
    `IPs is every distinct address that made a request, crawlers and all.`,
    ...(days.some(d => d.state === "sampled") ? [`~ marks a day Cloudflare only gave a 1-in-10 sampled estimate for; it can be well off.`] : []),
    ...(days.some(d => d.state === "none") ? [`? marks a day Cloudflare gave no usable count for this morning.`] : []),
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
  const { since, until } = window();
  const yesterday = isoDay(new Date(until.getTime() - 86400e3));
  const state = await loadState();
  const scheduled = !event.dryRun && !event.resend;
  if (scheduled && state.sent === yesterday) {
    console.log(`the email for ${yesterday} already went out`);
    return { sent: false, reason: "already sent", date: yesterday };
  }

  const token = await cloudflareToken();
  const zone  = await zoneId(token);
  const [visits, uniques] = await Promise.all([
    visitsByDay(token, since, until, state.days),
    uniquesByDay(token, zone, since, until)
  ]);

  let learned = 0;
  for (const [date, v] of visits) {
    if (v.state === "exact" && !state.days[date]) { state.days[date] = [v.visits, v.pageViews]; learned++; }
  }

  const days = [];
  for (let t = since.getTime(); t < until.getTime(); t += 86400e3) {
    const date = isoDay(new Date(t));
    const u = uniques.get(date) || { uniques: 0, requests: 0 };
    days.push({ date, ...visits.get(date), ...u });
  }
  const y = days[days.length - 1];

  const mail = render(days);
  console.log(mail.subject);
  console.log(mail.text);

  if (event.dryRun) {
    if (learned) await saveState(state);
    return { dryRun: true, ...mail, days };
  }
  if (scheduled && y.state !== "exact" && !event.lastChance) {
    if (learned) await saveState(state);
    console.warn(`no exact count for ${yesterday} yet (${y.state}); not sending, the next run asks again`);
    return { sent: false, reason: "waiting for an exact count", date: yesterday, state: y.state };
  }

  // Record the day as sent before sending: if the record cannot be written
  // the run fails here, instead of mailing again every 15 minutes.
  const before = state.sent;
  state.sent = yesterday;
  await saveState(state);
  try {
    await sendEmail(mail);
  } catch (e) {
    state.sent = before;
    await saveState(state).catch(() => {});
    throw e;
  }
  return { sent: true, to: EMAIL_TO, subject: mail.subject };
};
