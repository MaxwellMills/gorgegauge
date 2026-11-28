#!/usr/bin/env python3
"""
Read every photo in the archive with the current reader and say where it
disagrees with the river.

    venv/bin/python scripts/evaluate_archive.py            # calibrated cameras, everything
    venv/bin/python scripts/evaluate_archive.py --since 2026-11-01 --worst 30

This is how the reader gets better. Each run:

  * reads every archived photo from a calibrated camera (results are cached
    in .archive_eval.json next to this script's repo root, keyed by the
    reader's source, so a second run only reads what is new or what a change
    to the reader could have changed);
  * looks up the flow at Underwood (USGS 14123500) at the moment of each;
  * compares each reading with what a year of photos says the staff reads
    at that flow (gauge_reader.RATING_CURVE);
  * prints how many photos were read, how far the readings sit from the
    line, and the photos furthest from it, with links;
  * lists every pair of photos taken close together on a steady flow whose
    readings disagree. The river did not move, so one of them is wrong, and
    nobody has to know the true level to see it.

The photos at the top of that list are the ones to look at: either the
reader is wrong there (fix it, and add the photo to tests/test_gauge_reader.py
with the level read by eye), or the river did something the line does not
know about (a storm: Underwood is below Rattlesnake Creek, Husum is not).

It writes nothing to the site. Needs AWS credentials that can list and read
the photo bucket (the default profile can).
"""

import argparse
import bisect
import hashlib
import json
import logging
import os
import sys
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-2")

import requests                       # noqa: E402
from src import gauge_reader as g     # noqa: E402

CACHE = os.path.join(ROOT, ".archive_eval.json")
STEADY_FT = 0.12            # two readings of a steady river further apart than this: one is wrong
USGS = "https://nwis.waterservices.usgs.gov/nwis/iv/"


def reader_fingerprint():
    with open(os.path.join(ROOT, "src", "gauge_reader.py"), "rb") as f:
        return hashlib.sha1(f.read()).hexdigest()[:12]


def flows(start, end):
    """[(datetime, cfs)] at Underwood between two dates, in the gauge's local time."""
    out = []
    day = start
    while day <= end:                                     # the service is happier with a few months at a time
        stop = min(end, day + timedelta(days=100))
        r = requests.get(USGS, params={"format": "json", "sites": "14123500", "parameterCd": "00060",
                                       "startDT": day.strftime("%Y-%m-%d"), "endDT": stop.strftime("%Y-%m-%d")},
                         timeout=120)
        r.raise_for_status()
        for ts in r.json()["value"]["timeSeries"]:
            for v in ts["values"][0]["value"]:
                out.append((datetime.fromisoformat(v["dateTime"]).replace(tzinfo=None), float(v["value"])))
        day = stop + timedelta(days=1)
    return sorted(out)


def flow_at(series, when):
    times = [t for t, _ in series]
    i = bisect.bisect_left(times, when)
    near = [series[j] for j in (i - 1, i) if 0 <= j < len(series)]
    if not near:
        return None
    t, q = min(near, key=lambda p: abs((p[0] - when).total_seconds()))
    return q if abs((t - when).total_seconds()) <= 3 * 3600 else None


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--since", help="only photos taken on or after this date (YYYY-MM-DD)")
    ap.add_argument("--camera", help="only this camera's photos")
    ap.add_argument("--worst", type=int, default=20, help="how many of the furthest photos to list")
    ap.add_argument("--verbose", action="store_true", help="the reader's own log for each photo")
    args = ap.parse_args()
    logging.disable(logging.NOTSET if args.verbose else logging.CRITICAL)

    fp = reader_fingerprint()
    cache = {}
    if os.path.exists(CACHE):
        with open(CACHE) as f:
            cache = json.load(f)
    if cache.get("reader") != fp:
        cache = {"reader": fp, "photos": {}}

    keys = []
    for key in g.list_s3_images():
        cam, taken = g.camera_id(key), g.parse_timestamp(key)
        if not cam or not taken or g.is_hd(key) or cam not in g.CALIBRATION:
            continue
        if args.camera and cam != args.camera:
            continue
        if args.since and taken.strftime("%Y-%m-%d") < args.since:
            continue
        keys.append((taken, cam, key))
    keys.sort()
    if not keys:
        print("No photos from a calibrated camera in that range.")
        return
    print(f"{len(keys)} photos from {keys[0][0]:%Y-%m-%d} to {keys[-1][0]:%Y-%m-%d}; reader {fp}")

    fresh = 0
    for taken, cam, key in keys:
        name = os.path.basename(key)
        if name in cache["photos"]:
            continue
        try:
            r = g.read_one(g.fetch_image_bytes(key), cam)
            cache["photos"][name] = {"level": r["level"], "confidence": r["confidence"], "method": r["method"],
                                     "notes": r["notes"][:160]}
        except Exception as e:
            cache["photos"][name] = {"level": None, "why": str(e)[:160]}
        fresh += 1
        if fresh % 50 == 0:
            print(f"  read {fresh} ...", flush=True)
            with open(CACHE, "w") as f:
                json.dump(cache, f)
    with open(CACHE, "w") as f:
        json.dump(cache, f)

    series = flows(keys[0][0] - timedelta(days=1), keys[-1][0] + timedelta(days=1))
    rows, unread, no_line = [], 0, 0
    for taken, cam, key in keys:
        c = cache["photos"][os.path.basename(key)]
        if c.get("level") is None:
            unread += 1
            continue
        cfs = flow_at(series, taken)
        usual = g.rating_level(cfs) if cfs else None
        if usual is None:
            no_line += 1
            continue
        rows.append((c["level"] - usual, taken, cam, key, c, cfs, usual))

    print(f"read {len(keys) - unread} of {len(keys)} ({unread} unread); "
          f"{len(rows)} at a flow the line covers, {no_line} not")
    if not rows:
        return
    offs = sorted(r[0] for r in rows)

    def q(p):
        return offs[min(len(offs) - 1, int(p * (len(offs) - 1)))]

    print("reading minus the line, ft:  5%% %+.2f   25%% %+.2f   median %+.2f   75%% %+.2f   95%% %+.2f"
          % (q(.05), q(.25), q(.5), q(.75), q(.95)))
    for conf in ("high", "medium", "low"):
        part = [abs(r[0]) for r in rows if r[4]["confidence"] == conf]
        if part:
            part.sort()
            print(f"  {conf:6s} {len(part):4d} readings, half within {part[len(part) // 2]:.2f} ft of the line, "
                  f"{sum(1 for v in part if v > 0.5)} more than 0.5 ft from it")
    held = [r for r in rows if g.check_plausibility(r[4]["level"], None, r[5], {}) is not None]
    print(f"{len(held)} would be refused by the line on its own (see RATING_CURVE)")

    print(f"\nThe {min(args.worst, len(rows))} photos furthest from the line — look at these first:")
    for off, taken, cam, key, c, cfs, usual in sorted(rows, key=lambda r: -abs(r[0]))[:args.worst]:
        print(f"  {taken:%Y-%m-%d %H:%M}  read {c['level']:.2f} ft ({c['confidence']}, {c['method']})  "
              f"{cfs:.0f} cfs, line {usual:.2f}  {off:+.2f}\n      {g.image_url_for_key(key)}")

    # The river did not move and the reader did. This needs nobody to know
    # the true level: two photos from one camera within STEADY_HOURS of each
    # other, the flow within STEADY_FLOW, and readings more than STEADY_FT
    # apart. One of the two is wrong. On 2026-11-28 that was 2.08, 1.92 and
    # 2.27 ft from three photos of a river at 2.2, and nothing was counting.
    by_cam = {}
    for taken, cam, key in keys:
        c = cache["photos"][os.path.basename(key)]
        if c.get("level") is not None:
            by_cam.setdefault(cam, []).append((taken, key, c, flow_at(series, taken)))
    pairs = 0
    jumps = []
    for cam, seq in by_cam.items():
        for (t0, k0, c0, q0), (t1, k1, c1, q1) in zip(seq, seq[1:]):
            if not q0 or not q1 or (t1 - t0) > timedelta(hours=g.STEADY_HOURS):
                continue
            if abs(q1 / q0 - 1.0) > g.STEADY_FLOW:
                continue
            pairs += 1
            if abs(c1["level"] - c0["level"]) > STEADY_FT:
                jumps.append((abs(c1["level"] - c0["level"]), t0, k0, c0, t1, k1, c1, q0, q1))
    print(f"\nSteady river, unsteady reader: {len(jumps)} of {pairs} pairs of photos taken within "
          f"{g.STEADY_HOURS:g} h on a flow that held within {g.STEADY_FLOW:.0%} read more than "
          f"{STEADY_FT} ft apart.")
    for d, t0, k0, c0, t1, k1, c1, q0, q1 in sorted(jumps, key=lambda j: -j[0])[:args.worst]:
        print(f"  {t0:%Y-%m-%d %H:%M} {c0['level']:.2f} ft ({c0['confidence']})  ->  {t1:%H:%M} "
              f"{c1['level']:.2f} ft ({c1['confidence']})   {q0:.0f} -> {q1:.0f} cfs\n"
              f"      {g.image_url_for_key(k0)}\n      {g.image_url_for_key(k1)}")


if __name__ == "__main__":
    main()
