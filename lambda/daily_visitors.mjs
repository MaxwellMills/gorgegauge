// Daily visitor email for gorgegauge.com.
//
// Runs once a day (EventBridge Scheduler, see scripts/deploy_daily_visitors.sh),
// asks Cloudflare's GraphQL Analytics API how many unique visitors the zone had
// yesterday (plus a 7-day trend) and emails the answer through SES.
//
// Cloudflare fronts the site (the gorgegauge.com DNS is on Cloudflare and the
// orange cloud is on), so every request already passes through it; no beacon
// or script on the site is needed. "Unique visitors" is Cloudflare's own
// figure: distinct client IPs for the day, the same number the Cloudflare
// dashboard shows. It counts crawlers too.
//
// Config (environment): EMAIL_TO, ZONE_NAME, TOKEN_PARAM (SSM SecureString
// holding a Cloudflare API token with Zone:Read + Analytics:Read on the zone).

import { SSMClient, GetParameterCommand } from "@aws-sdk/client-ssm";
import { SESv2Client, SendEmailCommand } from "@aws-sdk/client-sesv2";

const REGION      = process.env.AWS_REGION || "us-east-2";
const EMAIL_TO    = process.env.EMAIL_TO;
const EMAIL_FROM  = process.env.EMAIL_FROM || EMAIL_TO;
const ZONE_NAME   = process.env.ZONE_NAME || "gorgegauge.com";
const TOKEN_PARAM = process.env.TOKEN_PARAM || "/gorgegauge/cloudflare-api-token";
const DAYS        = 7;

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

async function zoneId(token) {
  const body = await cf(token, `/zones?name=${encodeURIComponent(ZONE_NAME)}`);
  const z = body.result?.[0];
  if (!z) throw new Error(`Zone ${ZONE_NAME} not visible to this token (needs Zone:Read)`);
  return z.id;
}

const isoDay = (d) => d.toISOString().slice(0, 10);

async function dailyStats(token, zone) {
  const until = new Date();                       // today (UTC), partial
  const since = new Date(until.getTime() - DAYS * 86400e3);
  const query = `
    query($zone: String!, $since: Date!, $until: Date!) {
      viewer { zones(filter: { zoneTag: $zone }) {
        httpRequests1dGroups(limit: 31, orderBy: [date_ASC],
                             filter: { date_geq: $since, date_leq: $until }) {
          dimensions { date }
          uniq { uniques }
          sum { requests pageViews }
        }
      } }
    }`;
  const body = await cf(token, "/graphql", {
    method: "POST",
    body: JSON.stringify({ query, variables: { zone, since: isoDay(since), until: isoDay(until) } })
  });
  const rows = body.data?.viewer?.zones?.[0]?.httpRequests1dGroups || [];
  return rows.map(r => ({
    date: r.dimensions.date,
    uniques: r.uniq.uniques,
    requests: r.sum.requests,
    pageViews: r.sum.pageViews
  }));
}

function render(rows) {
  const yesterday = isoDay(new Date(Date.now() - 86400e3));
  const y = rows.find(r => r.date === yesterday) || { uniques: 0, requests: 0, pageViews: 0 };
  const subject = `GorgeGauge: ${y.uniques} visitor${y.uniques === 1 ? "" : "s"} yesterday`;

  const lines = rows
    .filter(r => r.date !== isoDay(new Date()))   // today is a partial day; leave it out
    .map(r => `${r.date}  ${String(r.uniques).padStart(5)} visitors  ${String(r.pageViews).padStart(6)} page views`);

  const text = [
    `${y.uniques} unique visitors to gorgegauge.com yesterday (${yesterday}, Cloudflare's UTC day).`,
    `${y.pageViews} page views, ${y.requests} requests.`,
    ``,
    `Last ${lines.length} days:`,
    ...lines,
    ``,
    `Visitors = distinct IP addresses as counted by Cloudflare (includes crawlers).`,
    `Full dashboard: https://dash.cloudflare.com -> gorgegauge.com -> Analytics & Logs`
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
  const rows  = await dailyStats(token, zone);
  const mail  = render(rows);
  console.log(mail.subject);
  console.log(mail.text);
  if (event.dryRun) return { dryRun: true, ...mail, rows };
  await sendEmail(mail);
  return { sent: true, to: EMAIL_TO, subject: mail.subject };
};
