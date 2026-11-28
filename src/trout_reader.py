#!/usr/bin/env python3
"""
Trout Creek staff gauge reader.

The Trout Creek camera (IMEI 016578000423746) looks across a pool at a 10 ft
staff on the far wall. At that distance the staff is a white strip six pixels
wide and its numerals cannot be read by any processing. They do not need to
be: the reading is HOW MUCH OF THE STAFF IS SHOWING.

    level = ANCHOR_FT + (ANCHOR_LEN - pixels of staff above the water) / PX_PER_FT

Where the three numbers come from (worked out 2026-11-28 on the 682 photos
then in the bucket):

  * ANCHOR. Max read the staff at exactly 2.6 ft at 11:56 AM on 2026-11-27.
    A paddler's helmet hides the waterline in that frame, but the frames at
    10:45 and 16:44 that day and at 04:45 the next morning all show the same
    189 px of staff, so 189 px showing is 2.6 ft.

  * SCALE, 25.18 px to the foot, three ways that agree. (1) Night frames,
    110 of them, lined up on the top of the staff and averaged, show a dark
    mark every 25.18 px down the board: the foot numerals. The pattern keeps
    its place on the staff while the camera's aim wanders 27 rows and 12
    columns, so it is paint and not the pixel grid. (2) A paddler sitting in
    a kayak at the staff is 68 px tall, about 2.7 ft. (3) The whole board is
    252 px, ten of those marks: a 10 ft staff with its foot at about 0.1 ft.

  * The length is measured from the staff's own top, so the camera drifting
    (the top has sat anywhere from row 157 to 184) does not matter.

What a frame looks like, and what goes wrong:

  * Infrared frames (the 04:45 scheduled photo; 16:45 too in winter) show
    the staff as a bright strip that stops dead at the water. These are the
    backbone: night to night they move a median of 1 px.

  * Muddy or rough water by day reads the same way. The March 2026 flood
    read 4.8 to 5.0 ft from night and day frames alike.

  * Calm clear water by day mirrors the staff, and the strip appears to
    carry on below the surface. Sometimes a dark gap marks the surface (a
    "dip"); sometimes nothing does, and the end of the reflection reads a
    foot or more LOW. Anything longer than the board itself is certainly
    reflection. The rest is caught by the river: see THE GATE.

  * The bottom foot of the board is stained and vanishes in summer shade,
    which reads about a foot HIGH at base flow. Paddlers park in front of
    the staff. A patch of sun on the top of the board looks like a step.
    All of these are a jump the creek did not make: THE GATE again.

Above about 8 ft too little of the board shows to find it, and the photo is
reported unreadable. Nothing that high has been photographed.

Output: troutCreekGauge.json (what site/troutcreek.html shows),
troutCreekGaugeHistory.json, and a close-up of the staff with the foot marks
drawn on (gauge/troutcreek-closeup.jpg). Run it by hand without writing:

    DRY_RUN=1 venv/bin/python -m src.trout_reader
"""

import os
import re
import json
import math
import bisect
import logging
from io import BytesIO
from datetime import datetime, timedelta
from urllib.parse import quote

import boto3
import requests
import pytz
from PIL import Image, ImageDraw, ImageFont, ImageOps

logging.basicConfig(level=logging.INFO)
logging.getLogger().setLevel(logging.INFO)     # Lambda installs its own root handler first
log = logging.getLogger(__name__)

PACIFIC = pytz.timezone("America/Los_Angeles")

CAMERA = os.environ.get("TROUT_CAMERA", "016578000423746")
SOURCE_BUCKET = os.environ.get("SOURCE_BUCKET", "gorgewhitewater")
SOURCE_PREFIX = os.environ.get("SOURCE_PREFIX", "tactacam/Husum/")   # the scraper files every camera here
OUTPUT_BUCKET = os.environ.get("OUTPUT_BUCKET", "gorgegauge.com")
OUTPUT_KEY = os.environ.get("TROUT_OUTPUT_KEY", "troutCreekGauge.json")
HISTORY_KEY = os.environ.get("TROUT_HISTORY_KEY", "troutCreekGaugeHistory.json")
CLOSEUP_KEY = os.environ.get("TROUT_CLOSEUP_KEY", "gauge/troutcreek-closeup.jpg")
CLOSEUP_LOCAL = os.environ.get("TROUT_CLOSEUP_LOCAL", "troutcreek-closeup.jpg")   # DRY_RUN output
PUBLIC_IMAGE_BASE = os.environ.get("PUBLIC_IMAGE_BASE", "https://gorgewhitewater.s3.us-east-2.amazonaws.com")
USGS_SITE = os.environ.get("USGS_SITE", "14123500")      # White Salmon nr Underwood: the nearest live flow

DRY_RUN = os.environ.get("DRY_RUN", "").strip().lower() in ("1", "true", "yes", "on")
REREAD = os.environ.get("REREAD", "").strip().lower() in ("1", "true", "yes", "on")
FORCE_PUBLISH = os.environ.get("FORCE_PUBLISH", "").strip().lower() in ("1", "true", "yes", "on")

READER_VERSION = 1
STAMP_FMT = "%m%d%Y%H%M%S"
HISTORY_MAX = int(os.environ.get("HISTORY_MAX", "4000"))
MAX_FRAMES = int(os.environ.get("TROUT_MAX_FRAMES", "12"))        # new photos read in one run
SEED_DAYS = float(os.environ.get("TROUT_SEED_DAYS", "4"))         # first run: how far back to look for a night frame

# -- Calibration --------------------------------------------------------------

PX_PER_FT = float(os.environ.get("TROUT_PX_PER_FT", "25.18"))
ANCHOR_FT = float(os.environ.get("TROUT_ANCHOR_FT", "2.6"))
ANCHOR_LEN = float(os.environ.get("TROUT_ANCHOR_LEN", "188.7"))
BOARD_LEN = float(os.environ.get("TROUT_BOARD_LEN", "252.5"))     # top of the board to its foot, px
TOP_FT = ANCHOR_FT + ANCHOR_LEN / PX_PER_FT                       # what the top of the board reads: 10.1
FOOT_FT = ANCHOR_FT + (ANCHOR_LEN - BOARD_LEN) / PX_PER_FT        # and its foot: 0.1

FRAME = (1280, 720)
# Where the staff is looked for. Its top has been between rows 157 and 184
# and columns 755 and 790 since March 2026; a camera bumped further than this
# window finds no staff and says so.
WIN_X0, WIN_X1 = 690, 890
WIN_Y0, WIN_Y1 = 100, 500
TOP_ROWS = (135, 210)             # a "top" outside these rows is not this staff
SLOPES = [0.040 + 0.005 * i for i in range(17)]     # the strip leans 0.07 to 0.09 px a row


def level_of(length_px):
    return ANCHOR_FT + (ANCHOR_LEN - length_px) / PX_PER_FT


def length_of(level_ft):
    return ANCHOR_LEN - (level_ft - ANCHOR_FT) * PX_PER_FT


def round_tenth(x):
    return round(round(x / 0.1) * 0.1, 2)


def _med(v):
    s = sorted(v)
    return s[len(s) // 2]


# -- One frame ----------------------------------------------------------------
#
# Find the line the strip lies on, then walk down it. The strip is judged
# against the dark backing board immediately either side of it (two pixels at
# +-5 and +-6): a wider flank takes in the grey stilling-well pipe on the
# left and loses the strip beside it.
#
# The water is offered as CANDIDATES, in px of staff showing:
#
#   end    the strip stops for good
#   step   the strip drops sharply and stays dim (a faint reflection goes on)
#   dip    a narrow dark gap with brightness again below (a mirror image)
#   tint   the strip stops being white and goes dim (daylight only, and
#          only above the stained foot of the board)
#
# and which one is believed is decided in pick(), with the last trusted
# reading in hand.
#
# TINT (added 2026-11-28, from the first photo to arrive after this went
# live). At 09:44 the creek was at 2.3 ft and the reader said 1.9: under the
# surface the strip carried on for ten rows as foam and reflection, bright
# enough that nothing "ended". What does change at the surface is colour.
# The board is white paint, the same in red, green and blue to within a
# few counts; its reflection and the foam over it take the colour of the
# water. So by day the first rows where the strip's colour moves well clear
# of the board's own (more than its scatter over the 27 rows above) are the
# surface: 2.4 ft that morning, and 2.2 and 1.7 ft on the two March photos
# (03-17, 03-10) where the end of a long reflection read 0.9 and 0.7.
#
# Colour alone is not enough. Sun and shade falling across the dry board
# change its colour too (and did, at 5 to 7 ft, in a dozen summer photos
# and two of the March flood). There the board stays as bright as it was;
# at the water it goes dim and ragged, 10 to 17 of the next 20 rows against
# none. So the change of colour has to come with that.
#
# The bottom two feet of the board are stained and tinted themselves, and
# the top of the stain (anywhere from 1.0 to 1.8 ft as the light changes)
# passes both tests on a creek at 0.1 ft: it did in 100 of the 446 daytime
# photos. Below STAIN_TOP_FT the cue cannot tell stain from water and is
# not used; there the night frames carry the reading as before.

STAIN_TOP_FT = float(os.environ.get("TROUT_STAIN_TOP_FT", "1.9"))

def _ridge(rows, W):
    """Per window row, strip-minus-flanks at every column (5 px against 5 px each side)."""
    out = []
    for r in rows:
        ps = [0]
        for v in r:
            ps.append(ps[-1] + v)
        resp = [0.0] * W
        for x in range(10, W - 10):
            c = (ps[x + 3] - ps[x - 2]) / 5.0
            fl = (ps[x - 4] - ps[x - 9] + ps[x + 10] - ps[x + 5]) / 10.0
            resp[x] = c - fl
        out.append(resp)
    return out


def read_frame(image_bytes):
    """
    What one photo shows of the staff. Returns a dict: ok False with "why"
    when there is no staff to measure, otherwise

      top, a, b      staff top row and the line x = a + b*y it lies on (frame px)
      ir             an infrared (grey) frame
      contrast       how far the strip stands out from the board beside it
      cands          [(kind, px of staff showing, strength)], top to bottom,
                     none longer than the board
      mirrored       something bright carried on past the board's foot
      first_break    px showing at the first candidate of any kind, or None
      blocked        something colourful sits where the strip ends (a boat)
    """
    img = Image.open(BytesIO(image_bytes)).convert("RGB")
    if img.size != FRAME:
        img = img.resize(FRAME, Image.LANCZOS)
    gray = img.convert("L")
    px = gray.load()
    crop = gray.crop((WIN_X0, WIN_Y0, WIN_X1, WIN_Y1))
    W, H = crop.size
    raw = crop.tobytes()
    rows = [raw[i * W:(i + 1) * W] for i in range(H)]
    small = img.crop((WIN_X0, WIN_Y0, WIN_X1, WIN_Y1)).resize((30, 30)).tobytes()
    sat = sum(max(small[i:i + 3]) - min(small[i:i + 3]) for i in range(0, len(small), 3)) / (len(small) / 3.0)
    out = {"ok": False, "ir": sat < 1.0, "sat": round(sat, 1)}

    ridge = _ridge(rows, W)
    # The line: most strip summed along it over the rows the staff's upper
    # part is always in. One glare row must not win it, so rows are capped.
    ya, yb = 150 - WIN_Y0, 300 - WIN_Y0
    best = (-1e18, 0.0, 0.0)
    for b in SLOPES:
        for a2 in range(24, 2 * (W - 12)):
            a = a2 / 2.0
            s = 0.0
            for y in range(ya, yb, 2):
                x = int(a + b * y + 0.5)
                if 0 <= x < W:
                    v = ridge[y][x]
                    s += v if v < 60 else 60
            if s > best[0]:
                best = (s, a, b)
    _, a_w, b = best
    prof = []
    for y in range(H):
        x = int(a_w + b * y + 0.5)
        prof.append(max(ridge[y][xx] for xx in (x - 1, x, x + 1) if 0 <= xx < W))
    # Roughly where the strip starts. With most of the board showing, the
    # middle of these rows is strip: take half its usual strength as "on"
    # and walk up from row 220 to where it stops. (The strip's strength
    # varies a lot down its length with what is behind it, so the usual
    # value has to be the median, not the best.) In a flood only the top of
    # the board shows and the median is water; then the strip is the first
    # solid run of rows from the top.
    seg = sorted(prof[ya + 10:yb])
    plateau = seg[len(seg) // 2]
    hi = seg[int(0.8 * len(seg))]
    rough_top = None
    if plateau >= 4:
        thr = 0.4 * plateau
        y = 220 - WIN_Y0
        while y > 2:
            if prof[y] < thr and prof[y - 1] < thr and prof[y - 2] < thr:
                rough_top = y + 1
                break
            y -= 1
    elif hi >= 4:
        thr = 0.4 * hi
        y = 2
        while y < H - 14:
            if prof[y] >= thr and sum(1 for v in prof[y:y + 12] if v >= thr) >= 10:
                rough_top = y
                break
            y += 1
    else:
        out["why"] = "no staff in view"
        return out
    if rough_top is None:
        out["why"] = "staff top not found"
        return out
    e = rough_top
    while e < H - 12 and not all(prof[e + k] < thr for k in range(12)):
        e += 1
    if e - rough_top < 30:
        out["why"] = "too little of the staff showing"
        return out
    rough_top += WIN_Y0
    run = e + WIN_Y0 - rough_top
    a = a_w + WIN_X0 - b * WIN_Y0            # frame coordinates from here on

    def fit(pts):
        my = sum(p[0] for p in pts) / len(pts)
        mx = sum(p[1] for p in pts) / len(pts)
        den = sum((p[0] - my) ** 2 for p in pts)
        bb = sum((p[0] - my) * (p[1] - mx) for p in pts) / den
        return mx - bb * my, bb

    def centroids(y0, y1, half, tol):
        got = []
        for yy in range(y0, y1):
            xc = a + b * yy
            xs = range(int(xc) - half, int(xc) + half + 1)
            vals = [px[x, yy] for x in xs]
            base = sorted(vals)[2]
            w = [max(0, v - base) for v in vals]
            if sum(w) > 20:
                cx = sum(x * wi for x, wi in zip(xs, w)) / float(sum(w))
                if abs(cx - xc) < tol:
                    got.append((yy, cx))
        return got

    # Refit on the part that is surely staff, then follow the strip down in
    # 40-row stretches so a small slope error cannot walk off a 6 px strip.
    sure = min(100, run - 6)
    pts = centroids(rough_top + 8, rough_top + sure, 6, 6.5)
    if len(pts) >= 15:
        a, b = fit(pts)
        y0 = rough_top + sure
        while y0 < 690:
            more = centroids(y0, min(y0 + 40, 700), 5, 1.5)
            if len(more) < 20:
                break
            pts += more
            a, b = fit(pts)
            y0 += 40

    y_lo, y_hi = min(rough_top - 12, TOP_ROWS[0] - 8), min(700, WIN_Y1 + 10)
    C, K = {}, {}
    for yy in range(y_lo, y_hi):
        xi = int(a + b * yy + 0.5)
        c = (px[xi - 1, yy] + px[xi, yy] + px[xi + 1, yy]) / 3.0
        left = (px[xi - 6, yy] + px[xi - 5, yy]) / 2.0
        right = (px[xi + 5, yy] + px[xi + 6, yy]) / 2.0
        C[yy] = c
        K[yy] = c - max(left, right)
    ys = range(y_lo + 1, y_hi - 1)
    Cs = {yy: _med([C[yy - 1], C[yy], C[yy + 1]]) for yy in ys}
    Ks = {yy: _med([K[yy - 1], K[yy], K[yy + 1]]) for yy in ys}

    kp = _med([Ks[yy] for yy in range(rough_top + 10, rough_top + max(sure - 10, 16))])
    if kp < 3:
        out["why"] = "staff too faint"
        return out
    # The top of the board: coming down from above, the first rows where the
    # strip stands out and keeps standing out. The bar is low (a third of
    # the strip's usual strength) because in grey daylight frames the moss
    # behind the upper board is as bright as the board and the strip is
    # faint there; the walk up from row 220 stops short in those.
    on = 0.3 * kp
    first = None
    for yy in range(y_lo + 2, rough_top + 12):
        if Ks[yy] > on and sum(1 for v in range(yy, yy + 8) if Ks[v] > on) >= 6:
            first = yy
            break
    if first is None:
        out["why"] = "staff top not found"
        return out
    half = 0.5 * min(kp, _med([Ks[v] for v in range(first, first + 8)]))
    yy = first
    while yy < first + 6 and Ks[yy] <= half:
        yy += 1
    lo, hi_ = Ks[yy - 1], Ks[yy]
    top = yy - 1 + (half - lo) / (hi_ - lo) if lo < half < hi_ else float(yy)
    if not (TOP_ROWS[0] <= top <= TOP_ROWS[1]):
        out["why"] = "staff top not found"
        return out

    start = int(top) + 15
    cands = []
    end = None
    for yy in range(start, y_hi - 8):
        local = _med([Ks[v] for v in range(yy - 25, yy - 4) if v in Ks])
        ref = max(0.2 * local, 0.08 * kp)
        if all(Ks[v] < ref for v in range(yy, yy + 6)):
            y2 = yy
            while y2 > start and Ks[y2 - 1] < 0.5 * local:
                y2 -= 1
            lo, hi_ = Ks[y2], Ks[y2 - 1]
            end = y2 - 1 + (hi_ - 0.5 * local) / (hi_ - lo) if hi_ != lo else float(y2)
            break
    last = int(end) if end is not None else y_hi - 16
    for yy in range(start, last - 1):
        above = _med([Cs[v] for v in range(yy - 9, yy - 2)])
        below = [Cs[v] for v in range(yy + 1, yy + 7) if v in Cs]
        if below and _med(below) < 0.55 * above and Cs[yy] < 0.75 * above and Cs[yy - 1] >= 0.75 * above:
            cands.append(("step", yy - 0.5, _med(below) / above))
            break
    dips = []
    for yy in range(start, last - 3):
        if Cs[yy] > min(Cs[yy - 1], Cs[yy + 1]):
            continue
        above = _med([Cs[v] for v in range(yy - 12, yy - 3)])
        under = max(Cs[v] for v in range(yy + 3, min(yy + 15, y_hi - 2)))
        if Cs[yy] < 0.72 * above and Cs[yy] < 0.80 * under:
            if dips and yy - dips[-1][1] < 6:
                if Cs[yy] < dips[-1][3]:
                    dips[-1] = ("dip", float(yy), Cs[yy] / above, Cs[yy])
                continue
            dips.append(("dip", float(yy), Cs[yy] / above, Cs[yy]))
    cands += [d[:3] for d in dips]
    if end is not None:
        cands.append(("end", end, 0.0))
    if not out["ir"]:
        rgb = img.load()
        tint = {}
        for yy in range(int(top) + 5, min(last + 8, y_hi - 1)):
            xi = int(a + b * yy + 0.5)
            m = [(rgb[xi - 1, yy][i] + rgb[xi, yy][i] + rgb[xi + 1, yy][i]) / 3.0 for i in range(3)]
            tint[yy] = max(m) - min(m)
        for yy in range(start + 20, min(last + 1, y_hi - 8)):
            above = [tint[v] for v in range(yy - 30, yy - 3) if v in tint]
            base = _med(above)
            scatter = _med([abs(v - base) for v in above])
            bar = base + max(20.0, 4.0 * scatter)
            if tint[yy] > bar and sum(1 for v in range(yy, yy + 6) if tint.get(v, 0) > bar) >= 5:
                bright = _med([Cs[v] for v in range(yy - 22, yy - 2) if v in Cs])
                dim = sum(1 for v in range(yy + 2, yy + 22) if Cs.get(v, 0.0) < 0.8 * bright)
                if dim >= 8:
                    if level_of(yy - 0.5 - top) >= STAIN_TOP_FT:
                        cands.append(("tint", yy - 0.5, (tint[yy] - base) / 100.0))
                    break
    cands = sorted(((k, yv - top, round(s, 2)) for k, yv, s in cands), key=lambda c: c[1])
    first_break = cands[0][1] if cands else None
    mirrored = any(c[1] > BOARD_LEN + 4 for c in cands)
    cands = [c for c in cands if c[1] <= BOARD_LEN + 4]

    # A boat in front of the staff: vivid colour right where the strip stops.
    blocked = False
    if end is not None and not out["ir"]:
        rgb = img.load()
        vivid = n = 0
        for yy in range(int(end) + 1, min(int(end) + 9, FRAME[1] - 1)):
            xc = int(a + b * yy + 0.5)
            for xx in range(xc - 8, xc + 9):
                p = rgb[xx, yy]
                n += 1
                if max(p) - min(p) > 90:
                    vivid += 1
        blocked = n > 0 and vivid > 0.3 * n

    out.update({"ok": True, "top": round(top, 2), "a": a, "b": b, "contrast": round(kp, 1),
                "cands": cands, "mirrored": mirrored, "first_break": first_break, "blocked": blocked})
    return out


# -- Which candidate ----------------------------------------------------------

AGREE_FT = float(os.environ.get("TROUT_AGREE_FT", "0.35"))
# A DIP HAS TO AGREE MORE CLOSELY (2026-11-28, from all 682 photos). Against
# the night frames either side on days the creek held still, the end of the
# strip is within 0.15 ft of the level in 95 daytime photos of 100, a dip in
# 27: most dips are a stain or a shadow. Let in at 0.35 ft they made the
# worst readings in the archive, 0.25 to 0.45 ft low on 2026-11-09 to 18,
# and each one became the baseline for the next. At 0.15 ft every daytime
# reading more than 0.15 ft outside the nights around it goes (six of them),
# and nineteen photos say "the level stands" where they gave a number.
DIP_AGREE_FT = float(os.environ.get("TROUT_DIP_AGREE_FT", "0.15"))


def pick(frame, expect_len=None):
    """
    (px of staff showing, how) or (None, why).

      "agrees"   a candidate within AGREE_FT of the last trusted reading
                 (DIP_AGREE_FT for a dip)
      "clean"    the strip stops being white, steps down, or simply stops with
                 nothing to say mirror
      "no rise"  no surface found, but the strip runs unbroken to at least
                 where the water last was: the water has not come up

    A dip alone is not believed without something to agree with: stains and
    shadows on the board make dips too.
    """
    cands = frame.get("cands") or []
    tol = AGREE_FT * PX_PER_FT
    if expect_len is not None and cands:
        near = [c for c in cands
                if abs(c[1] - expect_len) <= (DIP_AGREE_FT if c[0] == "dip" else AGREE_FT) * PX_PER_FT]
        if near:
            return min(near, key=lambda c: abs(c[1] - expect_len))[1], "agrees"
    # Where the white stops is the surface if anything is; then a step; the
    # end of the strip only when nothing says mirror (a reflection gives
    # itself away by outrunning the board).
    for kind in ("tint", "step") if frame.get("mirrored") else ("tint", "step", "end"):
        for c in cands:
            if c[0] == kind:
                return c[1], "clean"
    fb = frame.get("first_break")
    if expect_len is not None and (fb is None or fb >= expect_len - tol):
        return None, "no rise"
    return None, "mirror" if frame.get("mirrored") else "no surface"


# -- THE GATE -----------------------------------------------------------------
#
# A candidate is a place the strip changes, and several things that are not
# the water change it: the end of a reflection (reads low), the stained foot
# of the board going dark in shade (reads high), a kayak parked in front
# (reads high), sun on the top of the board (reads very high). More frames do
# not vote these away. What does is that each of them is a move the creek
# did not make, judged against the last trusted reading:
#
#   * Down. The creek drains slowly and more slowly the lower it is. From
#     the March 2026 flood and the November rains, night frame to night
#     frame: 1.4 ft a day from 5 ft, 0.6 from 3, about 0.25 from 1.5. A
#     reading further down than that allows is a reflection.
#
#   * Up. A boat in front of the staff is colourful, and a rise of more
#     than 0.6 ft an hour is not water (the motion-triggered frames are the
#     ones with paddlers in them). Past that, a rise has to be backed by
#     rain: the White Salmon at Underwood coming up at least 6% over the
#     same hours. That river is spring fed and climbs that much in about
#     one six-hour stretch in ten, while the rises here since March 2026
#     came with 7% to 140% (2026-03-05, +1.3 ft: 6.8%; yesterday's storm,
#     +1.7 ft: 44%), and the yellow leaf that hung on the staff at 1.9 ft on
#     2026-10-23 came with 4%. It is a different river and says nothing
#     about HOW FAR this one rose (2.6 ft here has come with 900 cfs there
#     and 1.2 ft with 1,500), only that something fell from the sky.
#
#   * A frame taken in the dark is believed for a rise of up to a foot on
#     its own. They are the clean ones, and the creek can come up overnight
#     before Underwood shows it.
#
#   * Two photos against the baseline. The baseline can be the wrong one.
#     A held reading is remembered, and a later one taken in the dark that
#     agrees with it is published: for a rise the first may be any photo,
#     for a fall both must be dark ones, because two daytime photos of the
#     same calm pool show the same reflection (and two of the same shaded
#     afternoon lose the same stained foot of the board).
#
# A held photo is read again every run, so a real rise is published as soon
# as the flow shows it or the next night frame agrees. The baseline is
# dropped after four days of nothing agreeing with it.
#
# The top of the staff is the other thing everything hangs from (the grid
# as well as the number). It moves a pixel or two a week as the camera
# settles and several at once when the camera is handled, and a fogged lens
# can put it anywhere. A top more than TOP_JUMP_PX from the last one is not
# used until a second photo puts it in the same new place.
#
# STARTING FROM DAYLIGHT (added 2026-11-28). A first reading has to come
# from the dark, and a baseline lapses after four days. From 2026-05-08 to
# 07-11 the camera's schedule had no photo in the dark at all, and on those
# rules the 104 photos of those 65 days give no reading: nothing to start
# from, though the same mark on the strip showed morning after morning as
# the creek fell from 0.6 ft to the foot of the board.
#
# What is not water does not keep its place. A shadow moves with the sun,
# the stained foot of the board goes dark only in afternoon shade, a boat
# leaves. So with no baseline, a mark found in three daytime photos within
# DAY_START_FT of itself, on two different days and at times of day at
# least DAY_START_HOURS apart, is the surface; of two such marks the lower
# is (the upper is the stain's edge: taking the higher is a foot out three
# times in the archive). Tried at every daytime photo that has night
# readings either side, 300 of them: it finds such a mark in 204, never
# more than 0.3 ft outside the two nights (0.2 at worst), and about 0.07 ft
# low, as every daytime reading here is. Replayed run by run, those 65 days
# read 0.5 ft on 05-21 falling to 0.0 by 07-10, and the night frames pick
# up at 0.15 on 07-12. The reading is published at low confidence and
# judged like any other from then on, so the first night frame to come
# back takes over. It follows a falling creek; a rise it is as slow to
# believe as any daytime photo is (see Up, above).

MAX_RISE_FT_PER_H = float(os.environ.get("TROUT_MAX_RISE_FT_PER_H", "0.6"))
NIGHT_FREE_RISE_FT = float(os.environ.get("TROUT_NIGHT_FREE_RISE_FT", "1.0"))
FLOW_RISE = float(os.environ.get("TROUT_FLOW_RISE", "0.06"))
STALE_TRUST_H = float(os.environ.get("TROUT_STALE_TRUST_H", "96"))
CONFIRM_GAP_H = float(os.environ.get("TROUT_CONFIRM_GAP_H", "2"))
TOP_JUMP_PX = float(os.environ.get("TROUT_TOP_JUMP_PX", "6"))
DAY_START_FT = float(os.environ.get("TROUT_DAY_START_FT", "0.10"))
DAY_START_PHOTOS = int(os.environ.get("TROUT_DAY_START_PHOTOS", "3"))
DAY_START_HOURS = float(os.environ.get("TROUT_DAY_START_HOURS", "2"))


def is_dark(frame, taken):
    """Infrared and well clear of dusk and dawn: no daylight to mirror the staff."""
    return bool(frame.get("ir")) and (taken.hour >= 21 or taken.hour <= 5)


def recession_allowance(level, hours):
    """How far the creek can have fallen from `level` in `hours`, ft."""
    return (0.3 * max(level - 1.0, 0.0) + 0.25) * hours / 24.0 + 0.15


def daylight_start(frame, taken, earlier):
    """
    px of staff showing, for a daytime photo with no baseline to check it
    against, or None. earlier: [(taken, cands)] for the daytime photos
    before this one. See STARTING FROM DAYLIGHT.
    """
    if frame.get("blocked"):
        return None
    tol = DAY_START_FT * PX_PER_FT
    recent = [(t0, c0) for t0, c0 in earlier or []
              if 0 <= (taken - t0).total_seconds() <= STALE_TRUST_H * 3600]
    best = None
    for _, length, _ in frame.get("cands") or []:
        when = [t0 for t0, c0 in recent if any(abs(c[1] - length) <= tol for c in c0)] + [taken]
        clock = [w.hour + w.minute / 60.0 for w in when]
        if (len(when) >= DAY_START_PHOTOS and len({w.date() for w in when}) >= 2
                and max(clock) - min(clock) >= DAY_START_HOURS):
            best = length if best is None else max(best, length)
    return best


def judge(frame, taken, trusted, flow_rise=None, earlier=None):
    """
    What to do with one photo. trusted is the last believed reading
    ({"level", "length", "taken"}) or None; flow_rise(t0, t1) is the
    fractional rise at Underwood over those hours, or None if unknown;
    earlier is [(taken, cands)] for the daytime photos before this one,
    for daylight_start.

    Returns {"outcome": ...}:
      "read"        publish "level" (with "length", "how", "confidence")
      "same"        no surface found but the water has not come up: the level stands
      "held"        read, and not believed ("level", "why")
      "unreadable"  nothing to go on ("why")
    """
    if not frame.get("ok"):
        return {"outcome": "unreadable", "why": frame.get("why", "no staff")}
    if trusted is not None and (taken - trusted["taken"]).total_seconds() > STALE_TRUST_H * 3600:
        trusted = None                               # too long ago to argue with
    if trusted is None and not is_dark(frame, taken):
        length = daylight_start(frame, taken, earlier)
        if length is not None:
            return {"outcome": "read", "level": level_of(length), "length": length,
                    "how": "daylight", "confidence": "low"}
    length, how = pick(frame, trusted["length"] if trusted else None)
    if length is None:
        if how == "no rise":
            return {"outcome": "same", "how": how}
        return {"outcome": "unreadable", "why": how}
    level = level_of(length)
    dark = is_dark(frame, taken)
    read = {"outcome": "read", "level": level, "length": length, "how": how}
    if trusted is None:
        if dark and how == "clean":
            return dict(read, confidence="medium")
        return {"outcome": "unreadable", "why": "nothing to check a daytime photo against yet"}
    if how == "agrees":
        return dict(read, confidence="high" if dark or abs(level - trusted["level"]) <= 0.15 else "medium")

    jump = level - trusted["level"]
    hours = max((taken - trusted["taken"]).total_seconds() / 3600.0, 1.0 / 6.0)
    held = {"outcome": "held", "level": level, "length": length, "jump": jump}
    if jump < 0:
        allowed = recession_allowance(trusted["level"], hours)
        if -jump <= allowed:
            return dict(read, confidence="medium")
        return dict(held, why=(f"{level:.1f} ft is {-jump:.1f} ft down in {hours:.0f} h; the creek drains "
                               f"{allowed:.1f} ft in that time at most (the end of a reflection?)"))
    if frame.get("blocked"):
        return dict(held, why="something colourful is in front of the staff")
    if jump / hours > MAX_RISE_FT_PER_H:
        return dict(held, why=(f"{level:.1f} ft is {jump:.1f} ft up in {hours:.1f} h, "
                               f"faster than {MAX_RISE_FT_PER_H:g} ft an hour"))
    if dark and jump <= NIGHT_FREE_RISE_FT:
        return dict(read, confidence="medium")
    rise = flow_rise(trusted["taken"], taken) if flow_rise else None
    if rise is None:
        return dict(held, why=f"{level:.1f} ft is {jump:.1f} ft up and there is no flow reading to back a rise")
    if rise >= FLOW_RISE:
        return dict(read, confidence="medium")
    return dict(held, why=(f"{level:.1f} ft is {jump:.1f} ft up while the White Salmon moved {rise:+.0%}: "
                           f"no rain, so not a rise"))


# -- Flow at Underwood --------------------------------------------------------

def fetch_flow_series(days=7):
    """[(camera-clock datetime, cfs)] for the last week at Underwood, or [] if USGS is down."""
    try:
        url = ("https://waterservices.usgs.gov/nwis/iv/"
               f"?sites={USGS_SITE}&parameterCd=00060&period=P{int(days)}D&format=json")
        data = requests.get(url, timeout=30).json()
        out = []
        for v in data["value"]["timeSeries"][0]["values"][0]["value"]:
            q = float(v["value"])
            if q <= -999:
                continue
            t = datetime.fromisoformat(v["dateTime"]).astimezone(PACIFIC).replace(tzinfo=None)
            out.append((t, q))
        out.sort()
        return out
    except Exception as e:
        log.warning("USGS flow unavailable: %s", e)
        return []


def flow_at(series, when):
    """The flow at Underwood nearest `when` (camera clock), or None with nothing within three hours of it."""
    if not series:
        return None
    i = bisect.bisect_left([s[0] for s in series], when)
    near = [series[j] for j in (i - 1, i) if 0 <= j < len(series)]
    at, q = min(near, key=lambda s: abs((s[0] - when).total_seconds()))
    return q if abs((at - when).total_seconds()) <= 3 * 3600 else None


def flow_rise_from(series, lead_h=6.0, lag_h=3.0):
    """
    A flow_rise(t0, t1) for judge(): the biggest climb at Underwood from a
    low to a later high between lead_h before t0 and lag_h after t1.
    """
    times = [s[0] for s in series]

    def rise(t0, t1):
        i = bisect.bisect_left(times, t0 - timedelta(hours=lead_h))
        j = bisect.bisect_right(times, t1 + timedelta(hours=lag_h))
        seg = [s[1] for s in series[i:j]]
        if len(seg) < 4 or not series or t1 - series[-1][0] > timedelta(hours=6):
            return None
        best, low = 0.0, seg[0]
        for q in seg:
            low = min(low, q)
            if low > 0:
                best = max(best, q / low - 1.0)
        return best
    return rise


# -- The foot grid on the photo -----------------------------------------------
#
# The point of the page. Nobody can read the staff's numerals from this
# camera, so the calibration is drawn onto the photo: a line at every foot,
# a tick at every tenth beside the strip, the numerals on a ruler down the
# left. It needs only the top of the staff and the scale, not the waterline,
# so every photo with the staff in view gets one, including the ones whose
# automatic reading was not believed: a person can read those off the grid.
# The lines stop short of the strip either side so the staff and the water
# on it are not drawn over.

CLOSEUP_HEIGHT = int(os.environ.get("TROUT_CLOSEUP_HEIGHT", "1100"))
ACCENT = (59, 130, 246)        # the page's blue


def render_closeup(image_bytes, frame, caption="", length=None, approx=False):
    """JPEG bytes: the staff, enlarged, with the foot grid; the waterline and level too when `length` is given."""
    img = Image.open(BytesIO(image_bytes)).convert("RGB")
    if img.size != FRAME:
        img = img.resize(FRAME, Image.LANCZOS)
    top, a, b = frame["top"], frame["a"], frame["b"]

    def row(ft):
        return top + (TOP_FT - ft) * PX_PER_FT

    # Down to a little below the water when the reading is drawn; the whole
    # board when it is not, since then the water is for the reader to find.
    low = top + (length if length is not None else BOARD_LEN)
    y0 = int(top - 0.9 * PX_PER_FT)
    y1 = int(max(low + 1.4 * PX_PER_FT, y0 + 5.0 * PX_PER_FT))
    y1 = min(y1, FRAME[1] - 32)                        # the camera's own caption bar
    y0 = max(0, y0)
    ch = y1 - y0
    cw = int(ch * 0.66)
    xc = a + b * (y0 + ch / 2.0)
    x0 = int(max(0, min(FRAME[0] - cw, xc - cw * 0.42)))
    x1 = x0 + cw

    CAP = round(CLOSEUP_HEIGHT * 0.042)
    PH = CLOSEUP_HEIGHT - CAP
    scale = PH / float(ch)
    RB = round(PH * 0.075)
    pw = max(1, round(cw * scale))
    crop = img.crop((x0, y0, x1, y1))
    try:                                                # lift fog and night frames without tinting them
        crop = ImageOps.autocontrast(crop, cutoff=0.5, preserve_tone=True)
    except TypeError:                                   # Pillow < 8.2
        crop = ImageOps.autocontrast(crop.convert("L"), cutoff=0.5).convert("RGB")
    crop = crop.resize((pw, PH), Image.LANCZOS)

    NAVY, CARD = (11, 17, 32), (15, 23, 42)
    TEXT, MUTED, SLATE = (229, 231, 235), (156, 163, 175), (148, 163, 184)
    canvas = Image.new("RGB", (RB + pw, CAP + PH), CARD)
    canvas.paste(crop, (RB, CAP))
    over = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(over)

    def font(px_):
        try:
            return ImageFont.load_default(size=px_)
        except TypeError:                               # Pillow < 10.1
            return ImageFont.load_default()

    f_num = font(round(RB * 0.5))
    f_tag = font(round(PH * 0.021))
    f_big = font(round(PH * 0.044))
    f_cap = font(round(CAP * 0.5))

    def X(x):
        return RB + (x - x0) * scale

    def Y(y):
        return CAP + (y - y0) * scale

    def tsize(s, fnt):
        bx0, by0, bx1, by1 = d.textbbox((0, 0), s, font=fnt)
        return bx1 - bx0, by1 - by0, bx0, by0

    gap = 6.5 * scale                                  # keep clear of the 6 px strip
    right = RB + pw
    d.rectangle([0, CAP, RB - 1, CAP + PH], fill=CARD + (255,))
    d.line([(RB - 1, CAP), (RB - 1, CAP + PH)], fill=SLATE + (255,), width=1)
    for tenth in range(0, int(TOP_FT * 10) + 1):
        ft = tenth / 10.0
        yf = row(ft)
        y = Y(yf)
        if not (CAP + 2 <= y < CAP + PH - 1):
            continue
        xs = X(a + b * yf)
        if tenth % 10 == 0:
            d.line([(0, y), (RB, y)], fill=TEXT + (255,), width=3)
            label = str(tenth // 10)
            tw, th, ox, oy = tsize(label, f_num)
            ty = y - th - oy - 5
            if ty >= CAP:
                d.text(((RB - tw) / 2.0 - ox, ty), label, font=f_num, fill=TEXT + (255,))
            for xa, xb in ((RB, xs - gap), (xs + gap, right)):
                d.line([(xa, y), (xb, y)], fill=NAVY + (190,), width=4)
                d.line([(xa, y), (xb, y)], fill=TEXT + (235,), width=2)
            tw, th, ox, oy = tsize(label, f_tag)
            d.text((xs + gap + 30 - ox, y - th - oy - 4), label, font=f_tag, fill=TEXT + (255,),
                   stroke_width=2, stroke_fill=NAVY + (255,))
        elif tenth % 5 == 0:
            d.line([(RB - round(RB * 0.45), y), (RB, y)], fill=TEXT + (255,), width=2)
            for xa, xb in ((xs - gap - 20, xs - gap), (xs + gap, xs + gap + 20)):
                d.line([(xa, y), (xb, y)], fill=NAVY + (170,), width=4)
                d.line([(xa, y), (xb, y)], fill=TEXT + (235,), width=2)
        else:
            d.line([(RB - round(RB * 0.22), y), (RB, y)], fill=SLATE + (255,), width=1)
            d.line([(xs + gap, y), (xs + gap + 9, y)], fill=NAVY + (150,), width=3)
            d.line([(xs + gap, y), (xs + gap + 9, y)], fill=TEXT + (220,), width=1)

    if length is not None:
        yf = top + length
        wy = Y(yf)
        xs = X(a + b * yf)
        level = level_of(length)
        for xa, xb in ((0, xs - gap), (xs + gap, right)):
            d.line([(xa, wy), (xb, wy)], fill=NAVY + (220,), width=7)
            d.line([(xa, wy), (xb, wy)], fill=ACCENT + (255,), width=3)
        d.polygon([(RB - 3, wy), (RB - 17, wy - 8), (RB - 17, wy + 8)], fill=ACCENT + (255,))
        big = f"{'~' if approx else ''}{level:.1f} ft"
        bw, bh, bx, by = tsize(big, f_big)
        pad = round(PH * 0.012)
        pill_w, pill_h = bw + 2 * pad + 10, bh + 2 * pad + 6
        px_ = right - pill_w - 10
        py = wy + 12 if wy + 12 + pill_h < CAP + PH - 4 else wy - pill_h - 12
        d.rounded_rectangle([px_, py, px_ + pill_w, py + pill_h], radius=round(pill_h * 0.3),
                            fill=CARD + (235,), outline=ACCENT + (255,), width=2)
        d.text((px_ + (pill_w - bw) / 2.0 - bx, py + (pill_h - bh) / 2.0 - by), big, font=f_big,
               fill=ACCENT + (255,))

    d.rectangle([0, 0, canvas.width, CAP], fill=NAVY + (255,))
    wm = "GORGEGAUGE"
    ww, wh, wox, woy = tsize(wm, f_cap)
    d.text((10 - wox, (CAP - wh) / 2.0 - woy), wm, font=f_cap, fill=TEXT + (255,))
    sub = "Trout Creek staff" + (f" · {caption}" if caption else "")
    sw, sh, sox, soy = tsize(sub, f_cap)
    if 10 + ww + 24 + sw + 10 > canvas.width and caption:
        sub = caption
        sw, sh, sox, soy = tsize(sub, f_cap)
    d.text((canvas.width - sw - 10 - sox, (CAP - sh) / 2.0 - soy), sub, font=f_cap, fill=MUTED + (255,))

    canvas = Image.alpha_composite(canvas.convert("RGBA"), over).convert("RGB")
    out = BytesIO()
    canvas.save(out, format="JPEG", quality=90)
    return out.getvalue()


# -- S3 -----------------------------------------------------------------------

_s3 = None


def s3():
    global _s3
    if _s3 is None:
        _s3 = boto3.client("s3")
    return _s3


def parse_stamp(key):
    m = re.search(r"-(\d{14})-", key)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), STAMP_FMT)
    except ValueError:
        return None


def list_frames():
    """[(key, taken)] for this camera, oldest first."""
    out = []
    paginator = s3().get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=SOURCE_BUCKET, Prefix=SOURCE_PREFIX + CAMERA):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if not key.lower().endswith((".jpg", ".jpeg")):
                continue
            ts = parse_stamp(key)
            if ts:
                out.append((key, ts))
    out.sort(key=lambda kt: kt[1])
    return out


def fetch_image_bytes(key):
    resp = requests.get(f"{PUBLIC_IMAGE_BASE}/{quote(key)}", timeout=30)
    resp.raise_for_status()
    return resp.content


def image_url_for_key(key):
    return f"{PUBLIC_IMAGE_BASE}/{quote(key)}"


def read_json(key, default):
    try:
        obj = s3().get_object(Bucket=OUTPUT_BUCKET, Key=key)
        return json.loads(obj["Body"].read())
    except Exception as e:
        log.info("No %s yet (%s)", key, type(e).__name__)
        return default


def put_json(key, payload, max_age=60):
    s3().put_object(Bucket=OUTPUT_BUCKET, Key=key, Body=json.dumps(payload, indent=2).encode("utf-8"),
                    ContentType="application/json", CacheControl=f"no-cache, max-age={max_age}")
    log.info("Wrote s3://%s/%s", OUTPUT_BUCKET, key)


# -- A run --------------------------------------------------------------------

def _when(ts):
    return ts.strftime("%b %-d, %Y at %-I:%M %p")


def process(frames, previous, flow_rise=None, fetch=fetch_image_bytes):
    """
    Read new photos in the order they were taken and work out what the page
    should say. frames: [(key, taken)] oldest first, all newer than the last
    run's cutoff. previous: the JSON now on the page ({} on the first run).
    Returns (payload or None, events, closeup): the payload to publish (None
    if nothing changes), one event per photo, and (key, taken, frame, length
    or None) for the newest photo with the staff in view. Touches nothing.
    """
    trusted = None
    if previous.get("trusted_level") is not None and previous.get("trusted_stamp"):
        trusted = {"level": float(previous["trusted_level"]), "length": float(previous["trusted_length"]),
                   "taken": datetime.strptime(previous["trusted_stamp"], STAMP_FMT)}
    events = []
    closeup = None
    pending = []                                         # held readings, for a later one to agree with
    seen = []                                            # (taken, cands) of daytime photos, for daylight_start
    last_top = previous.get("staff_top_row")
    odd_top = None
    for key, taken in frames:
        try:
            frame = read_frame(fetch(key))
        except Exception as e:                           # a truncated upload, a 403
            frame = {"ok": False, "why": f"could not open the photo ({type(e).__name__})", "ir": False}
        if frame.get("ok"):
            if last_top is not None and abs(frame["top"] - last_top) > TOP_JUMP_PX:
                if odd_top is not None and abs(frame["top"] - odd_top) <= TOP_JUMP_PX / 2.0:
                    last_top, odd_top = frame["top"], None       # twice in the same new place: the camera moved
                else:
                    odd_top = frame["top"]
                    frame = {"ok": False, "ir": frame["ir"],
                             "why": f"the staff's top is {abs(frame['top'] - last_top):.0f} px from where it was"}
            else:
                last_top, odd_top = frame["top"], None
        verdict = judge(frame, taken, trusted, flow_rise, seen)
        if frame.get("ok") and frame.get("cands") and not is_dark(frame, taken):
            seen.append((taken, frame["cands"]))
        if verdict["outcome"] == "held":
            dark = is_dark(frame, taken)
            backed = [p for p in pending
                      if abs(verdict["level"] - p["level"]) <= AGREE_FT
                      and (taken - p["taken"]).total_seconds() >= CONFIRM_GAP_H * 3600
                      and (verdict["jump"] > 0 or p["dark"])]
            if dark and backed:
                verdict = {"outcome": "read", "level": verdict["level"], "length": verdict["length"],
                           "how": "confirmed", "confidence": "medium"}
            else:
                pending.append({"level": verdict["level"], "taken": taken, "dark": dark})
        ev = dict(verdict, key=key, taken=taken, ir=frame.get("ir"), top=frame.get("top"))
        events.append(ev)
        log.info("  %s  %s  %s", key.split("/")[-1], verdict["outcome"],
                 f"{verdict['level']:.2f} ft ({verdict.get('how', 'held')})" if "level" in verdict
                 else verdict.get("why") or verdict.get("how"))
        if verdict["outcome"] == "read":
            trusted = {"level": verdict["level"], "length": verdict["length"], "taken": taken}
            pending = []
        if frame.get("ok"):
            closeup = (key, taken, frame, verdict["length"] if verdict["outcome"] == "read" else None)

    settled = [e for e in events if e["outcome"] in ("read", "same")]
    reads = [e for e in events if e["outcome"] == "read"]
    tail = events[len(events) - next((i for i, e in enumerate(reversed(events))
                                      if e["outcome"] in ("read", "same")), len(events)):]
    if not settled and previous.get("level") is None:
        return None, events, closeup                     # nothing to show yet

    payload = dict(previous)
    payload.pop("unread", None)
    if settled:
        # The cutoff moves past every photo that was settled one way or the
        # other. "Read from" stays with the photo the number came from: a
        # later one that only showed no rise is recorded as checked.
        last = settled[-1]
        payload["newest_image_stamp"] = last["taken"].strftime(STAMP_FMT)
        payload["checked_at_iso"] = PACIFIC.localize(last["taken"]).isoformat()
    if reads:
        # The trend arrow compares with the last reading from an earlier day
        # (camera time), which may be one made earlier in this same run.
        cur = (previous.get("level"), str(previous.get("level_stamp") or ""), previous.get("level_read_at_iso"))
        for r in reads:
            stamp = r["taken"].strftime(STAMP_FMT)
            if cur[0] is not None and cur[1][:8] != stamp[:8]:
                payload["previous_level"] = cur[0]
                payload["previous_read_at_iso"] = cur[2]
            cur = (max(round_tenth(r["level"]), 0.0), stamp, PACIFIC.localize(r["taken"]).isoformat())
        level = max(round_tenth(r["level"]), 0.0)
        payload.update({
            "read_at": _when(r["taken"]),
            "read_at_iso": PACIFIC.localize(r["taken"]).isoformat(),
            "photo_timestamp": _when(r["taken"]),
            "image_key": r["key"],
            "image_url": image_url_for_key(r["key"]),
            "level": level,
            "level_exact": round(r["level"], 2),
            "level_stamp": r["taken"].strftime(STAMP_FMT),
            "level_read_at_iso": PACIFIC.localize(r["taken"]).isoformat(),
            "length_px": round(r["length"], 1),
            "confidence": r["confidence"],
            "how": r["how"],
            "infrared": bool(r["ir"]),
            "at_foot": r["length"] >= BOARD_LEN - 3,
            "trusted_level": round(r["level"], 3),
            "trusted_length": round(r["length"], 2),
            "trusted_stamp": r["taken"].strftime(STAMP_FMT),
            "summary": ("At or below the foot of the staff." if r["length"] >= BOARD_LEN - 3
                        else f"From the {r['taken'].strftime('%-I:%M %p')} photo."),
            "notes": f"{r['length']:.0f} px of staff showing, {r['how']}",
        })
    if tail:
        newest = tail[-1]
        note = {
            "stamp": newest["taken"].strftime(STAMP_FMT),
            "kind": "held" if newest["outcome"] == "held" else "unreadable",
            "held_level": round_tenth(newest["level"]) if newest["outcome"] == "held" else None,
            "photo_timestamp": _when(newest["taken"]),
            "photo_time": newest["taken"].strftime("%-I:%M %p"),
            "image_url": image_url_for_key(newest["key"]),
            "photos": len(tail),
            "reason": newest.get("why", ""),
        }
        said = previous.get("unread") or {}
        if not settled and all(said.get(k) == note[k] for k in ("stamp", "kind", "held_level")):
            payload["unread"] = said                     # already said so for this photo
        else:
            payload["unread"] = note
    if last_top is not None:
        payload["staff_top_row"] = round(last_top, 1)
    payload["reader_version"] = READER_VERSION
    return payload, events, closeup


def main(reread=False):
    """
    One run. Returns "published" when the page's JSON changed, None when it
    did not (no new photo, or nothing new to say). reread (or REREAD=1)
    forgets the page's state and starts again from a few days back: for
    after a change to the reader.
    """
    if DRY_RUN:
        log.info("DRY_RUN is set: nothing will be written to S3.")
    previous = read_json(OUTPUT_KEY, {})
    if REREAD or reread or previous.get("reader_version") != READER_VERSION:
        previous = {}
    frames = list_frames()
    if not frames:
        raise RuntimeError(f"No photos from camera {CAMERA} under {SOURCE_PREFIX}")
    if previous.get("newest_image_stamp"):
        cutoff = datetime.strptime(previous["newest_image_stamp"], STAMP_FMT)
        new = [f for f in frames if f[1] > cutoff][-MAX_FRAMES:]
    else:
        # First run: start a few days back so there is a night frame to stand on.
        cutoff = frames[-1][1] - timedelta(days=SEED_DAYS)
        new = [f for f in frames if f[1] > cutoff]
    if not new:
        log.info("No photos newer than %s.", previous.get("newest_image_stamp"))
        return None
    log.info("Reading %d photo(s), oldest first:", len(new))

    series = fetch_flow_series()
    payload, events, closeup = process(new, previous, flow_rise_from(series) if series else None)
    if payload is None:
        log.info("Nothing readable yet; the page stays as it is.")
        return None
    reads = [e for e in events if e["outcome"] == "read"]
    if series and reads:
        # The flow at Underwood when the photo was taken, not when it was
        # read: a held photo may be believed hours later, and a reread goes
        # back days (every history entry of 2026-11-25 to 28 said 843 cfs).
        payload["usgs_cfs"] = flow_at(series, reads[-1]["taken"]) or series[-1][1]

    # The grid goes on the newest photo that shows the staff, believed or
    # not. It is drawn again when that photo's reading comes to be believed
    # (a held photo is read again every run), so the waterline goes on it.
    drawn = round_tenth(level_of(closeup[3])) if closeup and closeup[3] is not None else None
    if closeup and (closeup[0] != previous.get("closeup_key") or drawn != previous.get("closeup_level")):
        key, taken, frame, length = closeup
        try:
            jpeg = render_closeup(fetch_image_bytes(key), frame, taken.strftime("%b %-d, %-I:%M %p"), length)
            if DRY_RUN:
                with open(CLOSEUP_LOCAL, "wb") as f:
                    f.write(jpeg)
                log.info("DRY_RUN: close-up written to %s", CLOSEUP_LOCAL)
            else:
                s3().put_object(Bucket=OUTPUT_BUCKET, Key=CLOSEUP_KEY, Body=jpeg, ContentType="image/jpeg",
                                CacheControl="no-cache, max-age=60")
                log.info("Wrote s3://%s/%s", OUTPUT_BUCKET, CLOSEUP_KEY)
            payload.update({
                "closeup_url": "/" + CLOSEUP_KEY,
                "closeup_key": key,
                "closeup_taken": taken.isoformat(),
                "closeup_time": taken.strftime("%b %-d, %-I:%M %p"),
                "closeup_level": drawn,
            })
        except Exception as e:
            log.warning("Close-up not rendered: %s", e)

    if payload == previous:
        log.info("Nothing new to say.")
        return None
    if DRY_RUN:
        print(json.dumps(payload, indent=2))
        return None
    put_json(OUTPUT_KEY, payload)
    if reads:
        history = read_json(HISTORY_KEY, [])
        if not isinstance(history, list):
            history = []
        again = {e["taken"].strftime(STAMP_FMT) for e in reads}       # a photo read again replaces its entry
        history = [h for h in history if h.get("photo_stamp") not in again]
        for e in reads:
            history.append({
                "photo_stamp": e["taken"].strftime(STAMP_FMT),
                "read_at_iso": PACIFIC.localize(e["taken"]).isoformat(),
                "level": round(e["level"], 2),
                "length_px": round(e["length"], 1),
                "how": e["how"],
                "confidence": e["confidence"],
                "infrared": bool(e["ir"]),
                "image_key": e["key"],
                "usgs_cfs": flow_at(series, e["taken"]),
                "reader_version": READER_VERSION,
            })
        history.sort(key=lambda h: datetime.strptime(h["photo_stamp"], STAMP_FMT))
        put_json(HISTORY_KEY, history[-HISTORY_MAX:], max_age=300)
    print(json.dumps(payload, indent=2))
    return "published"


def selftest(key=None):
    """Read one photo (the newest unless a key is given) and report, writing nothing."""
    if not key:
        key = list_frames()[-1][0]
    frame = read_frame(fetch_image_bytes(key))
    out = {"key": key, "ok": frame.get("ok"), "why": frame.get("why"), "infrared": frame.get("ir")}
    if frame.get("ok"):
        length, how = pick(frame)
        out.update({"top_row": frame["top"], "candidates": frame["cands"], "mirrored": frame["mirrored"],
                    "how": how, "level": round(level_of(length), 2) if length is not None else None})
    return out


def handler(event=None, context=None):
    """AWS Lambda entry point (scripts/deploy_trout_reader.sh puts it on a schedule)."""
    if isinstance(event, dict) and event.get("selftest"):
        return selftest(event.get("key"))
    return {"outcome": main(reread=bool(isinstance(event, dict) and event.get("reread"))) or "unchanged"}


if __name__ == "__main__":
    main()
