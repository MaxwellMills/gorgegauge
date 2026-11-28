#!/usr/bin/env python3
"""
Run the Trout Creek reader over every photo in the archive, as the Lambda
would have run it, and say how it did.

    venv/bin/python scripts/evaluate_trout_archive.py
    venv/bin/python scripts/evaluate_trout_archive.py --since 2026-07-01 --worst 20

Nobody stood at the staff for these photos, so the reader is checked against
itself where it is strongest. A photo taken in the dark shows the strip
stopping dead at the water, and those repeat to 0.03 ft from one night to
the next on a steady creek. So:

  * each photo is read once (cached in .trout_eval.json, keyed by the code
    that reads a frame, so a change to the gate re-reads nothing);
  * the runs are replayed in order, one new photo at a time, with the page's
    JSON carried from run to run exactly as trout_reader.main() does;
  * every daytime reading is compared with the night readings either side
    of it. A creek does not go below both and come back between two nights
    a day apart;
  * it prints how many photos were read, how the nights repeat, how far the
    daytime readings sit from them, the longest stretches with no reading
    at all, and the photos furthest out, with links.

Run it before and after any change to src/trout_reader.py. The photos at
the bottom of the list are the ones to look at.

It writes nothing to the site. Needs AWS credentials that can list and read
the photo bucket (the default profile can).
"""

import argparse
import bisect
import hashlib
import inspect
import json
import logging
import os
import sys
from collections import Counter
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-2")

import requests                       # noqa: E402
from src import trout_reader as t     # noqa: E402

CACHE = os.path.join(ROOT, ".trout_eval.json")
USGS = "https://nwis.waterservices.usgs.gov/nwis/iv/"
NIGHTS_APART_H = 36         # two night readings further apart than this say nothing about the day between
STEADY_FT = 0.15            # ... and the creek "held still" if they are within this of each other


def read_fingerprint():
    """Changes when the code that reads a single frame does; the gate can change freely."""
    src = inspect.getsource(t.read_frame) + inspect.getsource(t._ridge)
    consts = repr((t.PX_PER_FT, t.ANCHOR_FT, t.ANCHOR_LEN, t.BOARD_LEN, t.STAIN_TOP_FT,
                   t.WIN_X0, t.WIN_X1, t.WIN_Y0, t.WIN_Y1, t.TOP_ROWS, t.SLOPES))
    return hashlib.sha1((src + consts).encode()).hexdigest()[:12]


def flows(start, end):
    """[(datetime, cfs)] at Underwood between two dates, on the gauge's own clock."""
    out = []
    day = start
    while day <= end:
        stop = min(end, day + timedelta(days=100))
        r = requests.get(USGS, params={"format": "json", "sites": t.USGS_SITE, "parameterCd": "00060",
                                       "startDT": day.strftime("%Y-%m-%d"), "endDT": stop.strftime("%Y-%m-%d")},
                         timeout=120)
        r.raise_for_status()
        for ts in r.json()["value"]["timeSeries"]:
            for v in ts["values"][0]["value"]:
                out.append((datetime.fromisoformat(v["dateTime"]).replace(tzinfo=None), float(v["value"])))
        day = stop + timedelta(days=1)
    return sorted(out)


def replay(frames, read, flow_rise):
    """
    The Lambda's runs, one per new photo. Returns {key: event}: what the
    reader last said about each photo (a held photo is judged again on
    later runs, as it is live).
    """
    real = t.read_frame
    t.read_frame = lambda key: read[key]
    said = {}
    previous = {}
    try:
        for i in range(len(frames)):
            arrived = frames[:i + 1]
            if previous.get("newest_image_stamp"):
                cutoff = datetime.strptime(previous["newest_image_stamp"], t.STAMP_FMT)
                new = [f for f in arrived if f[1] > cutoff][-t.MAX_FRAMES:]
            else:
                cutoff = arrived[-1][1] - timedelta(days=t.SEED_DAYS)
                new = [f for f in arrived if f[1] > cutoff]
            if not new:
                continue
            payload, events, _ = t.process(new, previous, flow_rise, fetch=lambda key: key)
            for e in events:
                said[e["key"]] = e
            if payload is not None:
                previous = payload
    finally:
        t.read_frame = real
    return said


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--since", help="only photos taken on or after this date (YYYY-MM-DD)")
    ap.add_argument("--worst", type=int, default=12, help="how many of the furthest daytime photos to list")
    args = ap.parse_args()
    logging.disable(logging.CRITICAL)

    frames = t.list_frames()
    if args.since:
        frames = [f for f in frames if f[1].strftime("%Y-%m-%d") >= args.since]
    if not frames:
        print("No photos in that range.")
        return
    fp = read_fingerprint()
    cache = {}
    if os.path.exists(CACHE):
        with open(CACHE) as f:
            cache = json.load(f)
    if cache.get("reader") != fp:
        cache = {"reader": fp, "frames": {}}
    print(f"{len(frames)} photos from {frames[0][1]:%Y-%m-%d} to {frames[-1][1]:%Y-%m-%d}; frame reader {fp}")

    fresh = 0
    for key, _ in frames:
        if key in cache["frames"]:
            continue
        try:
            cache["frames"][key] = t.read_frame(t.fetch_image_bytes(key))
        except Exception as e:
            cache["frames"][key] = {"ok": False, "why": f"could not open the photo ({type(e).__name__})", "ir": False}
        fresh += 1
        if fresh % 100 == 0:
            print(f"  read {fresh} ...", flush=True)
            with open(CACHE, "w") as f:
                json.dump(cache, f)
    with open(CACHE, "w") as f:
        json.dump(cache, f)
    read = {}
    for key, _ in frames:
        fr = dict(cache["frames"][key])
        fr["cands"] = [tuple(c) for c in fr.get("cands") or []]
        read[key] = fr

    series = flows(frames[0][1] - timedelta(days=2), frames[-1][1] + timedelta(days=1))
    said = replay(frames, read, t.flow_rise_from(series))
    events = [said[k] for k, _ in frames if k in said]

    n = Counter(e["outcome"] for e in events)
    print(f"read {n['read']}, level stands {n['same']}, held {n['held']}, unreadable {n['unreadable']}")
    print("  how:", ", ".join(f"{k} {v}" for k, v in Counter(e["how"] for e in events if e["outcome"] == "read").most_common()))
    why = Counter((e.get("why") or "")[:44] for e in events if e["outcome"] == "unreadable")
    print("  unreadable:", ", ".join(f"{k} {v}" for k, v in why.most_common(5)))

    def dark(e):
        return t.is_dark(read[e["key"]], e["taken"])

    nights = [e for e in events if e["outcome"] == "read" and dark(e)]
    gaps = sorted(abs(b["level"] - a["level"]) for a, b in zip(nights, nights[1:])
                  if (b["taken"] - a["taken"]).total_seconds() <= 30 * 3600)
    if gaps:
        print(f"night to night ({len(gaps)} pairs a day apart): half within {gaps[len(gaps) // 2]:.2f} ft, "
              f"nine in ten within {gaps[int(0.9 * (len(gaps) - 1))]:.2f}")

    # Daytime readings against the nights either side.
    when = [e["taken"] for e in nights]
    rows = []
    for e in events:
        if e["outcome"] != "read" or dark(e):
            continue
        i = bisect.bisect_left(when, e["taken"])
        if i == 0 or i >= len(nights):
            continue
        a, b = nights[i - 1], nights[i]
        if (b["taken"] - a["taken"]).total_seconds() > NIGHTS_APART_H * 3600:
            continue
        lo, hi = min(a["level"], b["level"]), max(a["level"], b["level"])
        out = e["level"] - lo if e["level"] < lo else e["level"] - hi if e["level"] > hi else 0.0
        steady = (e["level"] - (a["level"] + b["level"]) / 2.0) if hi - lo <= STEADY_FT else None
        rows.append((out, steady, e, a, b))
    if rows:
        still = sorted(r[1] for r in rows if r[1] is not None)
        print(f"{len(rows)} daytime readings with a night reading either side: "
              f"{sum(1 for r in rows if abs(r[0]) > 0.15)} more than 0.15 ft outside the two, "
              f"{sum(1 for r in rows if abs(r[0]) > 0.3)} more than 0.3 ft")
        if still:
            print(f"  on a creek that held still ({len(still)}): daytime minus night, median {still[len(still) // 2]:+.2f} ft, "
                  f"5% {still[int(0.05 * (len(still) - 1))]:+.2f}, 95% {still[int(0.95 * (len(still) - 1))]:+.2f}")

    starts = [e for e in events if e.get("how") == "daylight"]
    if starts:
        print(f"started from daylight {len(starts)} time(s): "
              + ", ".join(f"{e['taken']:%Y-%m-%d %H:%M} at {e['level']:.2f} ft" for e in starts))

    # The longest stretches with photos coming in and no reading going out.
    dry, run = [], []
    for e in events:
        if e["outcome"] in ("read", "same"):
            if run:
                dry.append(run)
            run = []
        else:
            run.append(e)
    if run:
        dry.append(run)
    dry = sorted((r for r in dry if len(r) >= 4), key=lambda r: r[0]["taken"] - r[-1]["taken"])[:3]
    for r in dry:
        days = (r[-1]["taken"] - r[0]["taken"]).total_seconds() / 86400.0
        print(f"no reading from {r[0]['taken']:%Y-%m-%d} to {r[-1]['taken']:%Y-%m-%d}: {len(r)} photos over {days:.0f} days "
              f"({Counter((e.get('why') or e['outcome'])[:30] for e in r).most_common(1)[0][0]})")

    worst = sorted((r for r in rows if r[0]), key=lambda r: -abs(r[0]))[:args.worst]
    if worst:
        print(f"\nThe {len(worst)} daytime readings furthest outside the nights around them — look at these first:")
    for out, _, e, a, b in worst:
        print(f"  {e['taken']:%Y-%m-%d %H:%M}  read {e['level']:.2f} ft ({e['how']})  nights {a['level']:.2f} and {b['level']:.2f}  "
              f"{out:+.2f}\n      {t.image_url_for_key(e['key'])}")


if __name__ == "__main__":
    main()
