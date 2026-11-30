"""
The Husum reader's watchdog: a second, much smaller Lambda that looks at what
the reader says about itself and at what the page is showing, and sends one
plain email when something is off.

Why a second Lambda: on 2026-11-30 the reader held a photo that read 6.3 ft
for a hundred minutes, then published it, and the first anyone knew was the
number on the page. The reader cannot be the one to report that it has
stopped, and nothing was reporting what it doubted.

Every WATCH_MINUTES (scripts/deploy_gauge_watchdog.sh puts it on a schedule)
it reads three small files from the site bucket:

  husumReader.json    the reader's pulse (src/gauge_reader.py, THE READER'S
                      PULSE): when it last ran, and its own list of problems
                      (a photo read and not believed, no photo for most of a
                      day, the camera's battery, no flow from USGS)
  husumGauge.json     what the page shows
  husumWatchdog.json  its own notes: what it last saw and what it last mailed

and adds two things only an outsider can see: the reader has stopped (no
pulse for STOPPED_MIN minutes), and the number on the page moved more than
MOVED_FT between two looks.

It mails when a kind of problem appears that was not there at the last look,
again every REMIND_HOURS while problems last, and once when all is clear. So
a bad night is two or three emails, not one every half hour. Nothing is sent
unless EMAIL_TO is set; with dryRun in the event it returns what it would
have sent.
"""

import os
import json
import logging
from datetime import datetime, timezone

import boto3

log = logging.getLogger()
log.setLevel(logging.INFO)

REGION = os.environ.get("AWS_REGION", "us-east-2")
BUCKET = os.environ.get("OUTPUT_BUCKET", "gorgegauge.com")
PULSE_KEY = os.environ.get("HEALTH_KEY", "husumReader.json")
PAGE_KEY = os.environ.get("OUTPUT_KEY", "husumGauge.json")
NOTES_KEY = os.environ.get("WATCHDOG_KEY", "husumWatchdog.json")
EMAIL_TO = os.environ.get("EMAIL_TO", "").strip()
EMAIL_FROM = os.environ.get("EMAIL_FROM", "").strip() or EMAIL_TO
SITE_URL = os.environ.get("SITE_URL", "https://gorgegauge.com")
STOPPED_MIN = float(os.environ.get("STOPPED_MIN", "45"))
MOVED_FT = float(os.environ.get("MOVED_FT", "1.0"))
REMIND_HOURS = float(os.environ.get("REMIND_HOURS", "12"))

s3 = boto3.client("s3", region_name=REGION)
ses = boto3.client("sesv2", region_name=REGION)


def _read(key):
    try:
        return json.loads(s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())
    except Exception:
        return None


def _hours_since(iso, now):
    try:
        then = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return (now - then).total_seconds() / 3600.0


def kind_of(problem):
    """One word for a problem, so the same trouble reworded is not news."""
    p = problem.lower()
    for word, kind in (("has not run", "stopped"), ("reader failed", "failed"), ("no photo for", "photos"),
                       ("battery", "battery"), ("usgs", "flow"), ("the page went", "moved"),
                       ("not believed", "held"), ("could not be read", "unread")):
        if word in p:
            return kind
    return "other"


def look(pulse, page, notes, now):
    """Everything wrong right now, in plain words, worst first."""
    problems = []
    quiet = _hours_since((pulse or {}).get("checked_at_iso"), now)
    if quiet is None:
        problems.append("the reader has not run: it has written no pulse at all")
    elif quiet * 60.0 > STOPPED_MIN:
        problems.append(f"the reader has not run for {quiet:.1f} hours")
    was, shows = (notes or {}).get("level"), (page or {}).get("level")
    if was is not None and shows is not None and abs(float(shows) - float(was)) >= MOVED_FT:
        problems.append(f"the page went from {float(was):.1f} to {float(shows):.1f} ft since the last look")
    if quiet is not None:
        problems.extend(str(p) for p in (pulse.get("problems") or []))
    return problems


def decide(problems, notes, now):
    """("problem" | "reminder" | "clear" | None, kinds): whether this look is worth an email."""
    kinds = sorted({kind_of(p) for p in problems})
    before = set((notes or {}).get("kinds") or [])
    since = _hours_since((notes or {}).get("mailed_at_iso"), now)
    if kinds and not set(kinds) <= before:
        return "problem", kinds
    if kinds and (since is None or since >= REMIND_HOURS):
        return "reminder", kinds
    if not kinds and before:
        return "clear", kinds
    return None, kinds


def compose(why, problems, page, pulse):
    shows = (page or {}).get("level")
    number = "no number" if shows is None else f"{float(shows):.1f} ft"
    if why == "clear":
        subject = f"GorgeGauge: all clear, Husum at {number}"
        lines = ["Everything the watchdog checks is back to normal."]
    else:
        subject = f"GorgeGauge: {problems[0]}"
        if why == "reminder":
            subject = f"GorgeGauge (still): {problems[0]}"
        lines = ["The Husum gauge needs a look:", ""] + [f"  - {p}" for p in problems]
    lines += ["", f"The page shows {number}" + (f", read {page['read_at']}." if (page or {}).get("read_at") else "."),
              f"Confidence: {(page or {}).get('confidence', 'unknown')}."]
    camera = (pulse or {}).get("camera") or {}
    if camera.get("battery_pct") is not None:
        lines.append(f"Camera battery: {camera['battery_pct']}%"
                     + (f", about {camera['days_left']:.0f} days left." if camera.get("days_left") is not None else "."))
    lines += ["", SITE_URL, "",
              "To put a number on the page by hand, invoke gorgegauge-gauge-reader with {\"set_level\": 1.75}."]
    return subject[:200], "\n".join(lines)


def handler(event=None, context=None):
    now = datetime.now(timezone.utc)
    dry = bool(isinstance(event, dict) and event.get("dryRun"))
    pulse, page, notes = _read(PULSE_KEY), _read(PAGE_KEY), _read(NOTES_KEY) or {}
    problems = look(pulse, page, notes, now)
    why, kinds = decide(problems, notes, now)
    out = {"problems": problems, "mail": why}
    mailed = False
    if why and EMAIL_TO:
        subject, body = compose(why, problems, page, pulse)
        out["subject"] = subject
        if not dry:
            ses.send_email(FromEmailAddress=EMAIL_FROM, Destination={"ToAddresses": [EMAIL_TO]},
                           Content={"Simple": {"Subject": {"Data": subject}, "Body": {"Text": {"Data": body}}}})
            mailed = True
            log.info("Mailed: %s", subject)
    if not dry:
        new_notes = {"looked_at_iso": now.isoformat(), "level": (page or {}).get("level"),
                     "kinds": kinds if (mailed or not why) else sorted(set(notes.get("kinds") or [])),
                     "mailed_at_iso": now.isoformat() if mailed else notes.get("mailed_at_iso")}
        if why == "clear" and not EMAIL_TO:
            new_notes["kinds"] = []
        s3.put_object(Bucket=BUCKET, Key=NOTES_KEY, Body=json.dumps(new_notes, indent=2).encode("utf-8"),
                      ContentType="application/json")
    if problems:
        log.warning("Watchdog: %s", "; ".join(problems))
    return out
