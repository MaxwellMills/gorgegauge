#!/usr/bin/env python3
"""
Read the Husum Falls staff gauge from recent trail-cam photos.

Rewritten 2026-09-02. What changed and why:

  * Readings are now measured DOWNWARD from the nearest whole-foot hashmark
    ABOVE the waterline. That mark is always dry and legible.

    The previous prompt derived a *lower* bound from label visibility
    ("'2' visible above water -> reading MUST be >= 2.0"). That is backwards.
    A number label is printed above its hashmark, so it stays dry and readable
    as the water falls. Seeing it is an upper bound, not a floor. The rule
    clamped every low-water reading at 2.0 and the site sat at 2.1 for months.

  * Each run only looks at photos taken since the previous run's newest photo,
    so consecutive daily readings share no input images. The old code took the
    newest five regardless of date, which overlapped ~3 of 5 images day to day
    and damped out any real change.

  * The camera uploads 880x660 JPEGs, roughly 30 px per foot of staff. Readings
    are therefore reported to 0.1 ft, and the spread across images is published
    as an honest error bar instead of being hidden behind a median.

  * Every run is appended to husumGaugeHistory.json, and the concurrent USGS
    reading at White Salmon nr Underwood is recorded alongside it, so a stuck
    value is detectable instead of invisible.

Revised 2026-11-13, after the page sat at 2.2 ft for three days on a river
near 0.9:

  * Each frame is registered to the calibration frame before it is read.
    The camera's view had shifted up by 7 rows between 2026-09-15 and
    2026-10-03, which the fixed calibration turned into a 0.4 ft overread
    for six weeks. Frames that do not match the calibrated view (glare on
    the wall) are skipped instead of read.

  * The waterline detector now tells a wet, silt-stained band on the lower
    staff from the water below it, by requiring water-dark rows under the
    step and using the staff's reflection as confirmation. See the notes
    above detect_waterline for what it can and cannot separate.

  * A calibrated camera's frame that the pixel path cannot read is skipped;
    it is no longer handed to the model, whose readings on this camera were
    off by a foot or more in either direction.

Revised 2026-11-14, the day the Truss camera (016578004123334) went in:

  * The window is per camera. It used to be the IMAGE_COUNT newest exposures
    over all cameras; the Truss fires twice an hour, so those were always
    its frames and the old camera stopped being read the day it was installed.

  * Only calibrated cameras can reach the published number. The old fallback
    counted every camera when the primary had too few frames, which put five
    model-read Truss frames (0.05 to 1.7 ft, two of them setup shots of a
    ceiling and a mis-aimed wall) behind a 1.2 ft reading on a river at 0.9.

  * The Truss has a calibration (see DEFAULT_CALIBRATION) taken from two
    fixed references rather than the numerals, which it cannot resolve.

  * Both cameras are anchored to a reading of the staff by eye: 1.0 ft on
    2026-11-14, a flat day. The 2026-09-02 rows were the centres of the
    painted numerals; the foot line is at the bottom of each numeral, 0.15 ft
    lower, which is where the anchor puts it. Readings from 2026-09-03 to
    2026-11-14 are about 0.15 ft low. READER_VERSION went to 4 so the jump
    check does not compare across the change.

  * The waterline is refined to the bright-to-dark edge at the water rather
    than the steepest drop near the candidate step: a wet strip of board
    above the water is dark too, and the old rule landed anywhere in it.

  * A close-up of the staff is published next to the JSON: the frame the
    number came from, enlarged, with the calibrated foot marks and the
    detected waterline drawn on. Readers can check the number against the
    picture without reading paint the camera cannot show them.

Revised 2026-11-26, ahead of the first storm with the Truss as the only camera:

  * The number follows the newest photo. Frames more than FRESH_HOURS older
    than a camera's newest new frame do not vote, and a single new photo is
    no longer topped up with the last one already read: on 2026-11-26 the
    only new frame (9:23 AM, 1.06 ft) would have been outvoted by the
    previous afternoon's 0.98 ft frame, leaving the page at 1.0 ft with
    yesterday's close-up. The close-up is the newest frame that agrees with
    the number.

  * The reader is meant to run every few minutes (see handler and
    scripts/deploy_gauge_reader.sh) and does nothing when there is no new
    photo. GitHub's scheduler was firing the daily run 4 to 10 hours late.
    "previous_level" is therefore the last reading from an earlier day, so
    the trend on the page still means "since yesterday".

  * A frame whose upper staff is partly under water is still registered, on
    the part that is dry. Until now the registration needed the staff from
    3.7 ft up to match, so from about 4 ft every frame was rejected and the
    page would have frozen on its last low reading as the river peaked.

  * When there are new photos and none can be read, the published JSON is
    marked ("unread") so the page can say so instead of showing an old
    number as if it were current.

  * A reading the river could not have produced is held, not published.
    See check_plausibility: at 11:04 that morning 1.9 ft went on the page,
    0.8 ft above the reading from 96 minutes earlier, with the flow gauge
    downstream up 1%. It had been published "at low confidence", which on a
    phone looked like any other number.

  * The wet staff. Wet, the board is dark brown from 1.92 ft down and the
    water under it is dark too; with the surface between about 1.4 and
    1.9 ft the reader said 1.9 whatever the river was doing. Three things
    now work on that, each described where it lives: the band edge gives
    way to a confirmed surface below it (WET BAND IMPOSTOR), the surface is
    looked for in plain brightness where whiteness shows nothing (WET BAND,
    NUMERAL UNDER WATER), and a reading that puts water where the rock wall
    beside the staff is visibly dry is rejected (THE WALL BESIDE THE STAFF).
    What is left: fog thick enough to flatten the board against the water,
    and flat muddy water in the band, where the reading stays at the band
    edge as an upper bound.

Revised 2026-11-28, in the first storm, against the photo archive (1,995
photos of this staff from the old camera, 394 to 5,240 cfs, two floods):

  * Storm water. Brown water is bright under the surface and the staff's
    reflection starts at once, so the surface failed the "water-dark below"
    test while the lower edge of a numeral's reflection passed it. When the
    wall beside the staff goes under higher than it does at low water, the
    staff is read between the wall's two bounds and the highest step there
    is the surface (THE WALL FROM THE OTHER SIDE; NUMERAL GOING UNDER).

  * A wet board. After a peak, and in every flood photo in the archive, the
    whole board is dark with only the numerals bright, and does not match
    its dry reference. Such a frame is registered on the rock beside the
    staff instead of being thrown out (REGISTERING ON THE WALL).

  * The staff against the flow. A line through a year of readings says
    what the staff reads at each flow at Underwood; a reading the river
    cannot have produced at that flow is held with no baseline needed (THE
    STAFF AGAINST THE FLOW).

  * scripts/evaluate_archive.py reads the whole archive with the current
    reader and lists the photos furthest from that line. Those are the ones
    to look at next; each one settled by eye goes into READ_BY_EYE in the
    tests.

  * The staff's reflection. The first run of that script turned up eight
    of the old camera's summer photos read in the reflection (0.0 to 0.7 ft
    on a river at 1.0 to 2.0). Six are cured: which of two candidates is
    the surface is now decided by whether the column between them is board
    or water, not by which has more brightening under it (THE END OF THE
    STAFF). The two left are described there.

Revised 2026-11-29, after the first photo taken in full dark:

  * Infrared. The board runs into its own reflection and the wall, lit by
    the flash, does not match its daylight reference, so the staff's column
    read low and the wall read a flood (6.3 ft on a river at 2.0). In an
    infrared frame the level now comes from the rock right beside the
    board, which is lit down to the water and black from there (THE ROCK
    GOES DARK). All four infrared photos of this staff read within 0.05 ft
    of what they show.

  * The river on its way back down. With the board still dark from the
    flood, the foot of the "2" was taken for the water: 2.00 on the page
    with a quarter foot of wet board showing under the numeral. A reading
    on a numeral's foot mark now looks under it for that board (A WHOLE
    NUMERAL WITH WET BOARD UNDER IT).

  * A photo already published can be read again by the reader that has
    just been deployed: invoke the Lambda with {"reread": true}.
"""

import os
import re
import math
import json
import time
import base64
import logging
import statistics
from datetime import datetime, timedelta
from urllib.parse import quote

import boto3
import requests
import pytz

logging.basicConfig(level=logging.INFO)
# Lambda installs its own root handler before this module loads, which makes
# basicConfig a no-op and leaves the level at WARNING; the per-frame lines
# (which frames, registration, why one was skipped) are INFO.
logging.getLogger().setLevel(logging.INFO)
log = logging.getLogger(__name__)

PACIFIC =pytz.timezone("America/Los_Angeles")

SOURCE_BUCKET  = os.environ.get("SOURCE_BUCKET",  "gorgewhitewater")
SOURCE_PREFIX  = os.environ.get("SOURCE_PREFIX",  "tactacam/Husum/")
OUTPUT_BUCKET  = os.environ.get("OUTPUT_BUCKET",  "gorgegauge.com")
OUTPUT_KEY     = os.environ.get("OUTPUT_KEY",     "husumGauge.json")
HISTORY_KEY    = os.environ.get("HISTORY_KEY",    "husumGaugeHistory.json")

IMAGE_COUNT    = int(os.environ.get("IMAGE_COUNT", "5"))      # per camera
STALE_CAMERA_DAYS = int(os.environ.get("STALE_CAMERA_DAYS", "7"))
STALE_FRAME_DAYS = float(os.environ.get("STALE_FRAME_DAYS", "1.5"))
# Frames older than this, measured back from a camera's newest new frame, do
# not vote: the published number is the river as of the newest photo.
FRESH_HOURS    = float(os.environ.get("FRESH_HOURS", "3"))
# One entry per published reading. With a reading per new photo that is
# several a day, so the cap is in the thousands and only the newest
# HISTORY_SAMPLES entries keep their per-frame samples.
HISTORY_MAX    = int(os.environ.get("HISTORY_MAX", "4000"))
HISTORY_SAMPLES = int(os.environ.get("HISTORY_SAMPLES", "150"))

# Independent cross-check: USGS White Salmon River nr Underwood, WA.
USGS_SITE      = os.environ.get("USGS_SITE", "14123500")
USGS_TRIES     = int(os.environ.get("USGS_TRIES", "3"))
USGS_KEEP_H    = float(os.environ.get("USGS_KEEP_H", "3"))      # a flow this old still judges a reading
HEALTH_KEY     = os.environ.get("HEALTH_KEY", "husumReader.json")   # written every run: see THE READER'S PULSE
BY_EYE_KEY     = os.environ.get("BY_EYE_KEY", "husumByEye.json")    # every number set by hand, with its photo

DRY_RUN = os.environ.get("DRY_RUN", "").strip().lower() in ("1", "true", "yes", "on")

# Ignore the previous run's cutoff and read the newest IMAGE_COUNT exposures
# regardless. For re-reading after a reader change, not for daily use. The
# Lambda takes the same as {"reread": true} in its event, for one run.
REREAD = os.environ.get("REREAD", "").strip().lower() in ("1", "true", "yes", "on")

PUBLIC_IMAGE_BASE = os.environ.get(
    "PUBLIC_IMAGE_BASE",
    "https://gorgewhitewater.s3.us-east-2.amazonaws.com"
)

ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6")

STAMP_FMT = "%m%d%Y%H%M%S"

s3 = boto3.client("s3")


# -- S3 helpers ---------------------------------------------------------------

def list_s3_images():
    """List images using boto3 (requires ListBucket on SOURCE_BUCKET)."""
    keys = []
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=SOURCE_BUCKET, Prefix=SOURCE_PREFIX):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if key.lower().endswith((".jpg", ".jpeg")):
                keys.append(key)
    return keys


def parse_stamp(key):
    """Pull the MMDDYYYYHHMMSS stamp out of a Tactacam filename."""
    match = re.search(r"-(\d{14})-", key)
    if not match:
        return None, None
    raw = match.group(1)
    try:
        return datetime.strptime(raw, STAMP_FMT), raw
    except ValueError:
        return None, None


def parse_timestamp(key):
    return parse_stamp(key)[0]


def camera_id(key):
    """Tactacam IMEI, the leading field of the filename."""
    return key.split("/")[-1].split("-")[0]


def photo_serial(key):
    """
    The camera's own photo counter, last four digits of the final token:
    W1004540 and SYEW4540 are the same exposure. Tactacam uploads a small
    frame first and, on request, an HD copy of the same exposure later under
    a new filename whose timestamp is the request time, not the capture time.
    """
    stem = key.split("/")[-1].rsplit(".", 1)[0]
    m = re.search(r"(\d{4})$", stem.split("-")[-1])
    return m.group(1) if m else None


def is_hd(key):
    return "-HD-" in key.split("/")[-1].upper()


def dedupe_exposures(dated):
    """
    Collapse each exposure to one entry: (key_to_read, capture_time). The HD
    copy is read when there is one; the capture time is the earliest stamp in
    the group, so an HD re-upload never masquerades as a newer photo.
    """
    groups = {}
    for k, t in dated:
        serial = photo_serial(k)
        gid = (camera_id(k), t.strftime("%m%d%Y"), serial) if serial else (k,)
        groups.setdefault(gid, []).append((k, t))

    out = []
    for members in groups.values():
        capture = min(t for _, t in members)
        hd = [k for k, _ in members if is_hd(k)]
        pick = hd[0] if hd else min(members, key=lambda x: x[1])[0]
        if len(members) > 1:
            log.info("  exposure %s: %d uploads, reading %s (captured %s)",
                     photo_serial(pick), len(members), pick.split("/")[-1], capture)
        out.append((pick, capture))
    out.sort(key=lambda x: x[1], reverse=True)
    return out


def select_window(keys, prev_stamp, n):
    """
    Photos to read this run, newest first: up to n from each camera.

    Only photos newer than the previous run's newest photo are used, so two
    consecutive runs never share an input image. prev_stamp is the raw
    MMDDYYYYHHMMSS string carried forward in husumGauge.json, which sidesteps
    any timezone comparison between camera time and run time.

    The cap is per camera. Until 2026-11-14 it was the n newest exposures
    over all cameras, and a camera that fires twice an hour (the Truss)
    filled it every day, so the primary camera was never read again. A
    camera with nothing new is left out rather than topped up: a dead
    camera should not keep voting with yesterday's frames.

    Within a camera, only frames taken in the FRESH_HOURS before its newest
    new frame are read. The river can move a foot in an afternoon; a morning
    frame says little about where it is now.

    A single new photo is read on its own. It used to be topped up to two
    with the newest photo already read, which made the number the average
    of the latest photo and an older one: yesterday's, on 2026-11-26, when
    the one new frame (1.06 ft) would have lost to the previous afternoon's
    0.98 ft and left the page at 1.0 with yesterday's close-up beside it.
    """
    dated = [(k, parse_timestamp(k)) for k in keys]
    dated = [(k, t) for k, t in dated if t]
    dated = dedupe_exposures(dated)      # newest capture first

    if not dated:
        return []

    cutoff = None
    if prev_stamp:
        try:
            cutoff = datetime.strptime(prev_stamp, STAMP_FMT)
        except (ValueError, TypeError):
            log.warning("Unparseable previous stamp %r — falling back to newest %d per camera.",
                        prev_stamp, n)

    by_camera = {}
    for k, t in dated:
        if camera_id(k) in IGNORE_CAMERAS:
            continue
        by_camera.setdefault(camera_id(k), []).append((k, t))
    if not by_camera:
        return []

    # A camera that has not uploaded in a week is gone (retired, dead, or
    # moved); without a cutoff it would otherwise contribute its last n frames
    # from months ago and cost model calls to read them.
    stale_before = dated[0][1] - timedelta(days=STALE_CAMERA_DAYS)

    # Frames more than STALE_FRAME_DAYS older than the newest upload describe
    # a river that may no longer exist. Without a cutoff (first run, REREAD)
    # a camera that died two days ago would otherwise vote with its last
    # frames as if they were today's: 2026-11-16, the old camera silent since
    # the 14th, a re-read published 1.0 ft from its Nov 12-14 frames.
    old_before = dated[0][1] - timedelta(days=STALE_FRAME_DAYS)

    window = []
    for cam, frames in sorted(by_camera.items()):
        if frames[0][1] < stale_before:
            log.info("Camera %s: newest frame %s is over %d days older than the newest upload — ignoring it.",
                     cam, frames[0][1], STALE_CAMERA_DAYS)
            continue
        frames = [(k, t) for k, t in frames if t >= old_before]
        if not frames:
            continue
        recent_from = frames[0][1] - timedelta(hours=FRESH_HOURS)
        if cutoff is None:
            window += [(k, t) for k, t in frames if t >= recent_from][:n]
            continue
        fresh = [(k, t) for k, t in frames if t > cutoff]
        if not fresh:
            continue
        dropped = len([1 for _, t in fresh if t < recent_from])
        if dropped:
            log.info("Camera %s: %d new photo(s) from more than %g h before its newest are not read.",
                     cam, dropped, FRESH_HOURS)
        fresh = [(k, t) for k, t in fresh if t >= recent_from]
        window += fresh[:n]

    window.sort(key=lambda x: x[1], reverse=True)
    return window


# ONE PHOTO DOES NOT MOVE A STEADY RIVER (added 2026-11-28). On that morning
# three photos in two hours, with the flow at Underwood between 860 and 843
# cfs, read 2.08, 1.92 and 2.27 ft: three different mistakes about a river
# that had not moved, each published on its own, so the page went 2.1, 1.9,
# 2.3. Each photo was read alone and each was within the half foot the
# plausibility gate allows.
#
# So when the flow is within STEADY_FLOW of what it was at the last
# published reading, a new photo that has passed the gate votes together
# with the photos its camera took in the STEADY_HOURS before it, all read
# again by the current reader. One odd photo is then outvoted (or, against
# a single earlier one, halved), and a real move shows as soon as a second
# photo agrees with the first. When the flow is moving, the newest photo
# still leads on its own: that is the case select_window's last paragraph
# is about. The gate still judges the new photos by themselves first, so a
# gross misread is held, not averaged into something that slips under it.
STEADY_FLOW = float(os.environ.get("STEADY_FLOW", "0.04"))
STEADY_HOURS = float(os.environ.get("STEADY_HOURS", "2.5"))


def with_earlier_photos(window, keys, previous, cfs, n):
    """
    window (newest first) plus the photos the newest photo's camera took in
    the STEADY_HOURS before it, up to n in all, when the river is steady.
    Otherwise window as it is.
    """
    prev_cfs = previous.get("usgs_cfs")
    if not window or not cfs or not prev_cfs or abs(cfs / float(prev_cfs) - 1.0) > STEADY_FLOW:
        return window
    newest_key, newest_ts = window[0]
    cam = camera_id(newest_key)
    have = {k for k, _ in window}
    since = newest_ts - timedelta(hours=STEADY_HOURS)
    dated = [(k, parse_timestamp(k)) for k in keys if camera_id(k) == cam]
    earlier = [(k, t) for k, t in dedupe_exposures([(k, t) for k, t in dated if t])
               if k not in have and since <= t < newest_ts]
    room = max(0, n - len(window))
    if not earlier or not room:
        return window
    log.info("Flow is steady (%.0f cfs, %.0f at the last reading): reading %d earlier photo(s) from the "
             "last %g h along with the new one(s).", cfs, float(prev_cfs), min(room, len(earlier)), STEADY_HOURS)
    return sorted(window + earlier[:room], key=lambda x: x[1], reverse=True)


def fetch_image_bytes(key):
    url = f"{PUBLIC_IMAGE_BASE}/{quote(key)}"
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    return resp.content


def image_url_for_key(key):
    return f"{PUBLIC_IMAGE_BASE}/{quote(key)}"


# -- Claude reading -----------------------------------------------------------
#
# Two passes per photo.
#
#   Pass 1 looks at the full 880x660 frame and returns a bounding box for the
#   staff. The box is padded, cropped, and enlarged so the staff fills the
#   frame at several hundred pixels tall instead of ~120. Most of the reading
#   error was simply that 0.1 ft was three pixels.
#
#   Pass 2 reads the enlarged crop. It does not ask the model to guess "what
#   fraction of a foot" the water sits below a mark — that guess is what put
#   the reading at 1.4-1.8 ft on a day the water was just under 1.0. Instead
#   it asks for the pixel row of every whole-foot hashmark it can read, plus
#   the row of the waterline. Two readable marks a known number of feet apart
#   give the pixel-per-foot scale, and the waterline's distance below the
#   lowest readable mark converts to feet with arithmetic, in code, where it
#   can be checked. The model's own estimate is kept alongside as a fallback
#   and a cross-check.

LOCATE_PROMPT_TEMPLATE = (
    "This is a trail-camera photo of a river, {w} pixels wide by {h} pixels tall. Somewhere "
    "in it is a white vertical staff gauge with black hashmarks and numbers, mounted against "
    "the rock face and running down into the water. It is a tall thin white strip, much "
    "taller than it is wide. Return its bounding box in pixel coordinates of THIS image "
    "(0..{w} across, 0..{h} down, y increasing downward), from the top of the staff to where "
    "it meets the water. Be generous rather than tight. "
    "Respond ONLY with raw JSON, no markdown: "
    "{{\"x0\": 410, \"y0\": 230, \"x1\": 470, \"y1\": 390, \"found\": true}}. "
    "If there is no staff visible, respond {{\"found\": false}}."
)

READ_PROMPT_TEMPLATE = (
    "You are reading a river staff gauge at Husum Falls on the White Salmon River, WA. "
    "This image is a cropped and enlarged view of the staff, {w} pixels wide by {h} pixels "
    "tall. Every coordinate you report is a pixel position in THIS image, y increasing "
    "downward. "

    "STAFF LAYOUT: "
    "A white staff with a wide black hashmark at each whole foot and narrow hashmarks every "
    "0.25 ft between them. Whole-foot numbers increase going UP the staff. Each number is "
    "printed just ABOVE the wide hashmark it names. The spacing between whole-foot hashmarks "
    "is identical all the way down the staff. Do NOT assume which numbers are in view: the "
    "top of the staff may be out of frame, and the topmost visible mark is not necessarily "
    "the highest number on the staff. Report only numerals you can actually read. "

    "THE STAFF IS ITS OWN RULER. Read it this way: "
    "1. Find every whole-foot HASHMARK (the wide line, not the numeral above it) whose number "
    "   you can read with confidence. For each, report the number and the y pixel of the line. "
    "   Include as many as you can read; the more marks, the better the scale. "
    "2. Find the waterline: the y pixel where the water surface meets the staff. If the "
    "   surface is broken up, use the middle of the band. "
    "3. Take the two readable marks farthest apart, A above and B below. The pixel distance "
    "   between them is exactly (A minus B) feet, which gives you pixels per foot. "
    "4. Measure the pixel distance from mark B down to the waterline and divide by pixels "
    "   per foot. level = B minus that. This works whether or not the next mark down is "
    "   underwater, and whether or not you can read the '1'. "
    "5. If the narrow 0.25 ft ticks between B and the waterline are visible, count them as a "
    "   cross-check. "

    "A visible number is NOT a floor. The water is often below the lowest number you can "
    "read, and readings under 1.0 ft are normal in late summer. If the waterline is below "
    "the bottom end of the staff, report the y of the staff's bottom end as the waterline "
    "and say so in the notes. "

    "Only report a mark if you can read its number. A mark you are unsure of is worse than "
    "no mark. Use confidence \"high\" only when you read three or more marks and the "
    "waterline crosses the staff cleanly, \"low\" when glare, shadow, foam or reflection "
    "make the waterline a guess. "

    "Respond ONLY with raw JSON, no markdown, in exactly this shape: "
    "{{\"marks\": [{{\"value\": 5, \"y\": 88}}, {{\"value\": 4, \"y\": 206}}, "
    "{{\"value\": 3, \"y\": 325}}], \"waterline_y\": 384, \"level\": 2.5, "
    "\"confidence\": \"medium\", \"notes\": \"scale about 118 px/ft from the 5 and 3 marks; "
    "waterline 59 px below the 3 mark, so 3 minus 0.5\"}}"
)

READ_USER_PROMPT = (
    "Read the gauge. Report the y pixel of every whole-foot hashmark you can read and the y "
    "pixel of the waterline, then compute the level from the spacing between the marks. "
    "Return JSON only."
)

# Crop padding as a fraction of the located box, and target crop height after
# enlarging. The staff is ~120 px tall in the raw frame; ~900 px gives the
# model 0.1 ft at roughly 20 px.
CROP_PAD_X = float(os.environ.get("CROP_PAD_X", "0.6"))
CROP_PAD_Y = float(os.environ.get("CROP_PAD_Y", "0.2"))
CROP_TARGET_H = int(os.environ.get("CROP_TARGET_H", "900"))
CROP_MAX_SCALE = float(os.environ.get("CROP_MAX_SCALE", "5"))


def _client():
    # Imported here: only an uncalibrated camera is read by the model, and the
    # scheduled Lambda (calibrated cameras only) does not ship the package.
    import anthropic
    return anthropic.Anthropic()


def _ask(system, user_text, image_bytes, max_tokens=700):
    image_b64 = base64.standard_b64encode(image_bytes).decode("utf-8")
    message = _client().messages.create(
        model=ANTHROPIC_MODEL,
        max_tokens=max_tokens,
        system=system,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image",
                 "source": {"type": "base64", "media_type": "image/jpeg", "data": image_b64}},
                {"type": "text", "text": user_text},
            ],
        }],
    )
    text = message.content[0].text.strip()
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError(f"No JSON in response: {text!r}")
    return json.loads(match.group())


def image_size(image_bytes):
    from io import BytesIO
    from PIL import Image
    return Image.open(BytesIO(image_bytes)).size


def locate_staff(image_bytes):
    """
    Pass 1: bounding box of the staff in full-frame pixels, or None.

    The box is rejected if it does not look like a staff: it must lie inside
    the frame, be taller than it is wide, and span between 4% and 70% of the
    frame height. On 2026-09-02 two frames came back with boxes on bare rock,
    one of them an HD frame the model had evidently boxed at 880x660 scale.
    """
    W, H = image_size(image_bytes)
    prompt = LOCATE_PROMPT_TEMPLATE.format(w=W, h=H)
    box = _ask(prompt, "Where is the staff gauge? JSON only.", image_bytes, max_tokens=200)
    if not box.get("found", True):
        return None
    try:
        x0, y0, x1, y1 = (float(box[k]) for k in ("x0", "y0", "x1", "y1"))
    except (KeyError, TypeError, ValueError):
        return None
    bw, bh = x1 - x0, y1 - y0
    if bw <= 0 or bh <= 0:
        return None
    if x1 > W * 1.05 or y1 > H * 1.05 or x0 < -0.05 * W or y0 < -0.05 * H:
        log.info("    locate box %s falls outside the %dx%d frame — ignoring it",
                 [round(v) for v in (x0, y0, x1, y1)], W, H)
        return None
    if bh < bw or not (0.04 * H <= bh <= 0.70 * H):
        log.info("    locate box %s is not staff-shaped for a %dx%d frame — ignoring it",
                 [round(v) for v in (x0, y0, x1, y1)], W, H)
        return None
    return x0, y0, x1, y1


def crop_and_enlarge(image_bytes, box):
    """
    Pad the located box, crop, and enlarge with a smooth resampler. Returns
    (jpeg_bytes, width, height, scale, origin, frame_size), where origin is
    the crop's top-left in full-frame pixels, so a y in the crop maps back to
    the frame as origin_y + y / scale. Falls back to the full frame if the
    box is degenerate.
    """
    from io import BytesIO
    from PIL import Image

    img = Image.open(BytesIO(image_bytes)).convert("RGB")
    W, H = img.size
    origin = (0, 0)

    if box is None:
        crop = img
        scale = 1.0
    else:
        x0, y0, x1, y1 = box
        bw, bh = x1 - x0, y1 - y0
        x0 = max(0, int(x0 - bw * CROP_PAD_X))
        x1 = min(W, int(x1 + bw * CROP_PAD_X))
        y0 = max(0, int(y0 - bh * CROP_PAD_Y))
        y1 = min(H, int(y1 + bh * CROP_PAD_Y))
        if x1 - x0 < 20 or y1 - y0 < 40:
            crop, scale = img, 1.0
        else:
            crop = img.crop((x0, y0, x1, y1))
            origin = (x0, y0)
            scale = max(1.0, min(CROP_MAX_SCALE, CROP_TARGET_H / crop.height))

    if scale > 1.0:
        crop = crop.resize((round(crop.width * scale), round(crop.height * scale)),
                           Image.LANCZOS)

    out = BytesIO()
    crop.save(out, format="JPEG", quality=92)
    return out.getvalue(), crop.width, crop.height, scale, origin, (W, H)


def level_from_geometry(marks, waterline_y):
    """
    Fit y = a + b*value through the reported whole-foot marks and evaluate at
    the waterline. Returns (level, px_per_ft, reason) — level is None when
    the marks do not describe a sane staff.

    Checks: at least two distinct marks; y increases as the number decreases
    (the staff reads 6 at the top); consecutive spacings agree with the fitted
    pixels-per-foot within 30%; and the waterline is not above a mark the
    model claims to have read dry.
    """
    pts = {}
    for m in marks or []:
        try:
            v, y = float(m["value"]), float(m["y"])
        except (KeyError, TypeError, ValueError):
            continue
        if v.is_integer() and 0 <= v <= 6:
            pts[int(v)] = y
    if len(pts) < 2:
        return None, None, "fewer than two readable marks"

    seq = sorted(pts.items(), key=lambda kv: -kv[0])   # top of staff first
    for (v1, y1), (v2, y2) in zip(seq, seq[1:]):
        if y2 <= y1:
            return None, None, f"marks out of order: {v1} at y={y1:.0f}, {v2} at y={y2:.0f}"

    n = len(seq)
    xs = [v for v, _ in seq]; ys = [y for _, y in seq]
    mx = sum(xs) / n; my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    b = sxy / sxx
    a = my - b * mx
    px_per_ft = -b
    if px_per_ft <= 0:
        return None, None, "non-positive scale"

    for (v1, y1), (v2, y2) in zip(seq, seq[1:]):
        local = (y2 - y1) / (v1 - v2)
        if abs(local - px_per_ft) > 0.30 * px_per_ft:
            return None, None, (f"uneven spacing: {v1}->{v2} is {local:.0f} px/ft "
                                f"vs fit {px_per_ft:.0f}")

    try:
        wy = float(waterline_y)
    except (TypeError, ValueError):
        return None, px_per_ft, "no waterline"

    lowest_v, lowest_y = seq[-1]
    if wy < lowest_y - 0.10 * px_per_ft:
        return None, px_per_ft, (f"waterline y={wy:.0f} is above the {lowest_v} mark "
                                 f"at y={lowest_y:.0f}, which was reported dry")

    level = (wy - a) / b
    return level, px_per_ft, f"{n} marks, {px_per_ft:.0f} px/ft"


# -- Per-camera calibration ---------------------------------------------------
#
# The cameras do not move much, so from a given camera the staff occupies the
# same few columns in every frame and each whole-foot hashmark sits on a fixed
# row. With that pinned down, the waterline can be found from the pixels.
#
# Measured 2026-09-02 from a native-resolution copy of frame
# 865509053179515-20-4-09022026115308-W1004538.JPG: staff column x 349-358,
# staff top at row 232, numerals 6/5/4 readable at rows ~245/264/282, so
# 18.5 px per foot, whiteness cliff at rows 338-341 on a day the water was
# just under the 1 ft mark. Rows are believed good to about ±3 px, roughly
# ±0.15 ft. To refine: stand at the river, read the staff by eye at the
# moment a photo fires, and shift "marks" so the reading matches.
#
# CORRECTED 2026-11-14. Those rows were the centres of the painted numerals;
# the foot mark on this staff is the line at the BOTTOM of each numeral.
# ANCHORED the same day: Max read the staff by eye at 1.0 ft, on a day the
# USGS flow at Underwood held between 443 and 478 cfs. The surface rule
# (see detect_waterline) put the surface at calibration rows 340, 341, 342
# and 342 in the four frames of 2026-11-13/14, so the 1 ft mark is at their
# mean, 341.25, and the other marks follow at 18.5 px/ft. That is 2.75 px
# (0.15 ft) below the numeral centres, which makes the numerals about 0.3 ft
# tall with the foot line at their foot. Readings published between
# 2026-09-03 and 2026-11-14 (reader_version 2) are about 0.15 ft LOW; the
# single reader_version 3 run on 2026-11-14 was 0.1 ft HIGH.
#
# REGISTRATION (added 2026-11-13). Between 2026-09-15 and 2026-10-03 the
# camera's view moved up by 7 rows and stayed there, which put every reading
# about 0.4 ft high for six weeks. Each frame is now registered against the
# calibration frame before it is read: "ref_profile" is the brightness of the
# staff column over "ref_rows" (the dry upper staff, numerals 6 through 3) in
# the calibration frame, and the frame's own column is slid up and down to
# find the shift that best matches it. The calibration rows are moved by that
# shift. A frame whose best match correlates below "min_corr" is not the
# calibrated view (glare washing out the staff, camera knocked, lens blocked)
# and is not read.
#
# Rows and columns scale with frame size, so the 1920x1440 HD uploads work
# unchanged. Override with CALIBRATION_JSON in the environment.

DEFAULT_CALIBRATION = {
    "865509053179515": {
        "frame": [880, 660],
        "staff_x": [349, 358],
        "staff_top_y": 232,
        "scan_bottom_y": 430,
        # 1 ft at 341.25, anchored to a 1.0 ft reading by eye on 2026-11-14;
        # 18.5 px/ft from the 2026-09-02 numeral spacing.
        "marks": {"6": 248.75, "5": 267.25, "4": 285.75, "3": 304.25, "2": 322.75, "1": 341.25},
        # The same board as the Truss looks at: below the foot of the "2" it
        # darkens when wet or stained. This camera puts that edge at 1.93 to
        # 1.99 ft (five frames on 2026-11-10/11, the river near 1.3).
        "band_top": 1.96,
        # Grey-level mean of columns 351-357, rows 228-311, in the calibration
        # frame. The frame is registered to this before it is read.
        "ref_x": [351, 358],
        "ref_rows": [228, 312],
        "ref_profile": [
            64, 100, 104, 163, 137, 140, 141, 165, 154, 139, 112, 144, 179, 152,
            198, 137, 211, 187, 151, 187, 182, 221, 150, 163, 154, 158, 147, 176,
            182, 183, 218, 210, 207, 188, 228, 223, 195, 224, 222, 242, 176, 187,
            169, 191, 184, 168, 167, 180, 216, 197, 195, 200, 222, 234, 211, 187,
            195, 243, 198, 200, 209, 213, 214, 210, 218, 192, 211, 221, 239, 229,
            241, 242, 234, 239, 241, 243, 227, 223, 226, 227, 225, 220, 217, 221,
        ],
        "min_corr": 0.80,
    },
    # The Truss camera, installed 2026-11-14. It transmits 1280x720 (about
    # 25.6 px per foot of staff) at JPEG quality ~54; its "HD" request is a
    # 3840x2160 upscale at quality ~15 and the rows below scale to it. The
    # numerals are not resolvable at either size, so the marks come from two
    # fixed references tied to the old camera's calibration on the same day:
    # the top of the staff board (row 223 here) and the centre of the white
    # stripe painted across the rock (row 313 here), 3.52 ft apart on the old
    # camera, so 25.6 px/ft. ANCHORED 2026-11-14 to Max's 1.0 ft reading by
    # eye: the surface rule put the surface at rows 375, 375, 375, 374, 374
    # in the five clean frames that afternoon (two more sat on the top of
    # the wet band, as the old camera also does), so the 1 ft mark is at
    # 374.6. On that calibration the board top is 6.92 ft and the stripe
    # 3.41 ft; the old camera's say 6.91 and 3.39. Calibration frame:
    # 016578004123334-100-4-11142026130143-SYFW00141.jpg. Frames from before
    # the final aim that day (setup shots) correlate below 0.66.
    "016578004123334": {
        "frame": [1280, 720],
        "staff_x": [544, 552],
        "staff_top_y": 223,
        "scan_bottom_y": 420,
        # RECALIBRATED 2026-11-28 FROM THE NUMERALS THEMSELVES. They cannot
        # be made out on a dry board, which is why the marks above came
        # from two landmarks and the old camera. On a wet board and in
        # infrared they are sharp, and in five photos (2026-11-27 10:28,
        # 12:59 and 15:22, 2026-11-28 07:12 and 08:12) the bottom edges of
        # the 6, 5, 4, 3 and 2 fall at calibration rows 249.8, 274.8, 299.8,
        # 324.9 and 350.2, the same to a fifth of a row in every one. That
        # is 25.09 px to the foot, not 25.6: the white stripe is on the
        # rock, not in the staff's plane, and did not carry over from the
        # old camera's view. The foot line is the bottom edge of its
        # numeral, and the old marks sat above those edges by 1.1 rows at
        # 2 ft and 3.2 rows at 6 ft, so the reader ran low: 0.03 ft at
        # 1 ft, 0.05 at 2 ft, 0.13 at 6 ft. Max read each photo higher than
        # it did (1.2 for 1.06, 2.25 for 2.08, 2.2 for 2.12). The marks
        # below are the line through those edges, in the reader's
        # convention (the first row under the edge). On them the anchor day
        # of 2026-11-14 reads 1.03 ft, still 1.0 on the page; the board top
        # is 7.07 ft. Were 246.6, 272.2, 297.8, 323.4, 349.0, 374.6.
        "marks": {"6": 249.7, "5": 274.8, "4": 299.9, "3": 325.0, "2": 350.1, "1": 375.1},
        # Below the 2 ft numeral the board darkens to brown when it is wet
        # (rain, or a river that has just dropped); the edge of that band is
        # at 1.96 ft in every wet frame. See WET BAND IMPOSTOR below.
        "band_top": 1.96,
        # The rock wall either side of the staff and above it, from row 110
        # (about 11 ft by the staff's scale carried up the cliff) down to
        # just above the water on a 1.0 ft day: the per-pixel median of seven
        # dry frames from 2026-11-22/23, in calibration rows. See THE WALL
        # BESIDE THE STAFF below. skip_x is the staff and its shadow.
        # bound_rows is the part beside the staff, under the overhang, which
        # is what a staff reading is checked against; the whole of it is
        # what the level is taken from when the staff cannot be read.
        "wall": {"ref": "wall_ref/016578004123334.png", "x": [400, 700],
                 "skip_x": [536, 562], "rows": [110, 375], "bound_rows": [232, 375]},
        # The rock right beside the board, each side: how many columns of
        # it are averaged, and how many are left out next to the board for
        # its edge and its shadow. In infrared that rock is lit and the
        # water is black. See THE ROCK GOES DARK.
        "sides": {"band": 24, "gap": 6},
        # The right-hand edge of the board, where white paint meets the dark
        # gap between board and rock, in four bands of twelve rows down the
        # dry upper staff: what a frame is lined up on sideways. These are
        # the medians of the 44 frames from 2026-11-18 to 11-28, NOT the
        # calibration frame's (555.95, 555.45, 554.87, 554.53): the view
        # settled 1.4 columns to the right of that in its first four days,
        # and every rule in detect_waterline and every photo read by eye
        # belongs to the view it settled in. The board leans a column and a
        # half over these rows, so each band has its own column. The rows
        # stop short of the white stripe painted across the rock (from row
        # 283 down), where there is no dark gap to find. See FOLLOWING THE
        # STAFF SIDEWAYS.
        "edge": {"rows": [235, 283], "x": [557.35, 556.68, 556.36, 555.90]},
        "ref_x": [545, 552],
        "ref_rows": [219, 305],
        "ref_profile": [
            111, 125, 118, 115, 140, 188, 153, 155, 148, 145, 153, 144, 152, 154,
            157, 159, 167, 193, 222, 237, 237, 188, 224, 241, 240, 237, 241, 238,
            226, 246, 235, 142, 173, 183, 173, 164, 167, 194, 199, 196, 189, 196,
            221, 242, 251, 243, 227, 236, 250, 244, 243, 251, 250, 242, 253, 229,
            185, 190, 199, 190, 191, 198, 189, 174, 172, 188, 205, 217, 226, 220,
            220, 219, 227, 245, 248, 228, 203, 213, 207, 244, 246, 209, 216, 226,
            229, 226,
        ],
        "min_corr": 0.80,
    },
}

def load_calibration():
    raw = os.environ.get("CALIBRATION_JSON", "").strip()
    if not raw:
        return DEFAULT_CALIBRATION
    try:
        return json.loads(raw)
    except ValueError as e:
        log.warning("CALIBRATION_JSON is not valid JSON (%s) — using defaults", e)
        return DEFAULT_CALIBRATION

CALIBRATION = load_calibration()

# How far (in calibration-frame rows) the staff may have shifted and still be found.
REGISTER_SLACK = int(os.environ.get("REGISTER_SLACK", "12"))


def calibration_for(camera, frame_size):
    """
    Calibration for this camera scaled to this frame, or None. Returns a dict
    with the fitted (a, b) such that frame_y = a + b*value, plus the scaled
    staff column and scan rows. Rows are for the calibration frame's view;
    apply register_frame() and shift_calibration() before reading a frame.
    """
    cal = CALIBRATION.get(camera) if camera else None
    if not cal or not cal.get("marks"):
        return None
    fw, fh = cal.get("frame", [0, 0])
    kx = frame_size[0] / float(fw) if fw else 1.0
    ky = frame_size[1] / float(fh) if fh else 1.0

    pts = sorted((float(v), float(y) * ky) for v, y in cal["marks"].items())
    if len(pts) < 2:
        return None
    n = len(pts)
    mx = sum(v for v, _ in pts) / n; my = sum(y for _, y in pts) / n
    sxx = sum((v - mx) ** 2 for v, _ in pts)
    sxy = sum((v - mx) * (y - my) for v, y in pts)
    b = sxy / sxx
    a = my - b * mx

    sx = cal.get("staff_x")
    return {
        "a": a, "b": b, "px_per_ft": -b, "ky": ky, "kx": kx,
        "staff_x": (round(sx[0] * kx), round(sx[1] * kx)) if sx else None,
        "staff_top_y": round(cal["staff_top_y"] * ky) if cal.get("staff_top_y") is not None else None,
        "scan_bottom_y": round(cal["scan_bottom_y"] * ky) if cal.get("scan_bottom_y") is not None else None,
        "lowest_mark": min(v for v, _ in pts),
        "highest_mark": max(v for v, _ in pts),
        "band_top": cal.get("band_top"),
        "wall": cal.get("wall"),
        "sides": cal.get("sides"),
        "ref_profile": cal.get("ref_profile"),
        "ref_x": cal.get("ref_x"),
        "ref_rows": cal.get("ref_rows"),
        "edge": cal.get("edge"),
        "min_corr": float(cal.get("min_corr", 0.0)),
        "shift": 0.0,
        "side": 0,
        "corr": None,
    }


def level_at(cal, frame_y):
    return (float(frame_y) - cal["a"]) / cal["b"]


def register_frame(image_bytes, cal, rows=None):
    """
    Vertical offset of this frame's staff from the calibration frame, in
    frame pixels, and the correlation of the match (None when the calibration
    carries no reference profile). rows, if given, matches only the top that
    many rows of the reference (see register_upper).

    The reference is the grey-level profile of the staff column over the dry
    upper staff. The frame's column is sampled at calibration-row spacing
    (so HD frames compare like for like), slid up to REGISTER_SLACK rows
    either way, and the shift with the highest normalised correlation wins.
    Glare on the wall drops the correlation to ~0.75; a normal frame scores
    0.87-0.99.
    """
    from io import BytesIO
    from PIL import Image

    ref = cal.get("ref_profile")
    if not ref or not cal.get("ref_x") or not cal.get("ref_rows"):
        return 0.0, None
    img = Image.open(BytesIO(image_bytes)).convert("L")
    p = img.load()
    W, H = img.size
    kx, ky = cal["kx"], cal["ky"]
    rx0, rx1 = (round(v * kx) for v in cal["ref_x"])
    ry0, ry1 = cal["ref_rows"]
    if rows is not None:
        ref = ref[:max(2, int(rows))]
    n = len(ref)
    slack = REGISTER_SLACK

    def column(y):
        return sum(p[x, y] for x in range(rx0, rx1)) / float(rx1 - rx0)

    prof = []
    for j in range(-slack, n + slack):
        y = round((ry0 + j) * ky)
        prof.append(column(y) if 0 <= y < H else None)

    ma = sum(ref) / n
    va = sum((a - ma) ** 2 for a in ref) ** 0.5 or 1.0
    best = (-2.0, 0)
    for s in range(-slack, slack + 1):
        seg = prof[slack + s: slack + s + n]
        if len(seg) < n or any(v is None for v in seg):
            continue
        mb = sum(seg) / n
        vb = sum((b - mb) ** 2 for b in seg) ** 0.5 or 1.0
        c = sum((a - ma) * (b - mb) for a, b in zip(ref, seg)) / (va * vb)
        if c > best[0]:
            best = (c, s)
    return best[1] * ky, best[0]


# Fractions of the reference tried, longest first, when the whole of it does
# not match; the shortest is about a foot of staff under the top of the board.
PARTIAL_FRACTIONS = (0.85, 0.70, 0.55, 0.42, 0.30)
PARTIAL_MIN_CORR = float(os.environ.get("PARTIAL_MIN_CORR", "0.85"))
PARTIAL_MIN_ROWS = int(os.environ.get("PARTIAL_MIN_ROWS", "24"))


def register_upper(image_bytes, cal):
    """
    Registration for a frame whose reference rows are partly under water.

    The reference is the dry upper staff, from the top of the board down to
    about 3.7 ft on the Truss camera (2.6 ft on the old one). When the river
    is above that, the lower part of the reference is water and the full
    match fails, although the camera has not moved. The top of the board is
    still there, so the match is retried on the upper part alone, longest
    first. Returns (dy, corr, rows_used) for the longest part that matches at
    PARTIAL_MIN_CORR, or None.

    A partial match on its own proves little: glare can wash out the lower
    staff and leave the top intact. read_one accepts it only if the
    waterline then found is high enough to account for the part that did not
    match.
    """
    ref = cal.get("ref_profile")
    if not ref:
        return None
    floor = max(PARTIAL_MIN_CORR, cal.get("min_corr", 0.0))
    for frac in PARTIAL_FRACTIONS:
        rows = int(round(len(ref) * frac))
        if rows < PARTIAL_MIN_ROWS:
            break
        dy, corr = register_frame(image_bytes, cal, rows=rows)
        if corr is not None and corr >= floor:
            return dy, corr, rows
    return None


def shift_calibration(cal, dy):
    """The calibration with every row moved by dy frame pixels."""
    out = dict(cal)
    out["a"] = cal["a"] + dy
    out["shift"] = dy
    for k in ("staff_top_y", "scan_bottom_y"):
        if cal.get(k) is not None:
            out[k] = round(cal[k] + dy)
    return out


# FOLLOWING THE STAFF SIDEWAYS (added 2026-11-28). Registration above is up
# and down only, and the staff's column is eight pixels of a board twelve
# wide. As the Truss settled in its first days its view moved two rows down
# and, it turned out, sideways as well: the board's edge 0.6 of a column to
# the right of the calibration frame on 2026-11-15, 1.0 on the 17th, and 1.0
# to 1.6 in every frame since the 18th. Nothing was watching that.
#
# It matters more than a column sounds. Read one or two columns to the
# right of where they have been read since the 18th, 25 of the 68 photos
# change, and the wet-board ones by the most: 1.09 ft became 1.96, 1.13
# became 1.44, 2.19 became 1.96 and one went unread. The rules for a wet
# board were worked out on particular columns of it. So the aim here is
# not to put the column back where the calibration frame had it. It is to
# HOLD it where it has been since the 18th, which is where every one of
# those rules and every photo read by eye was got, if the camera moves
# again.
#
# The board's left edge is no use for this: against sunlit rock it
# disappears. Its right edge runs along a dark gap between board and wall
# and is sharp in every frame there is, sun, rain, glare and infrared alike.
# So that edge is found in each of the calibration's bands down the dry
# upper staff (half way from the paint to the gap, to a fraction of a
# column) and compared with where that band has had it. All but one of the
# bands must show it and they must agree within SIDE_SPREAD (they do within
# a third of a column in nine frames of ten; a paddler or a shadow across
# one band is three columns out). The staff's columns, its registration
# reference and the wall's search are then moved by the whole number of
# columns nearest the median, which is none for every frame since the 18th
# (they sit between -0.4 and +0.2). A frame where the edge cannot be found
# (thick fog, 2 of 68) is read where the calibration says, as before.
SIDE_SLACK = int(os.environ.get("SIDE_SLACK", "8"))              # calibration columns searched either way
SIDE_MIN_CONTRAST = float(os.environ.get("SIDE_MIN_CONTRAST", "30"))   # paint over gap, grey levels
SIDE_SPREAD = float(os.environ.get("SIDE_SPREAD", "1.0"))        # bands further apart than this found different things


def staff_edge(image_bytes, cal):
    """
    Calibration column, to a fraction, of the board's right-hand edge in
    each band of this frame (None for a band where it is not plainly
    there), or None when the calibration has no "edge". The board leans a
    column in forty rows, so each band has its own. See FOLLOWING THE STAFF
    SIDEWAYS.
    """
    from io import BytesIO
    from PIL import Image

    spec = cal.get("edge")
    if not spec:
        return None
    img = Image.open(BytesIO(image_bytes)).convert("L")
    W, H = img.size
    p = img.load()
    kx, ky = cal["kx"], cal["ky"]
    r0, r1 = spec["rows"]
    bands = len(spec["x"])
    c_lo = int(round(sum(spec["x"]) / bands)) - SIDE_SLACK - 5
    xs = [int(round(c * kx)) for c in range(c_lo, c_lo + 2 * (SIDE_SLACK + 5) + 1)]
    if xs[0] < 0 or xs[-1] >= W:
        return None
    edges = []
    for b in range(bands):
        edges.append(None)
        ys = [int(round(r * ky)) for r in range(r0 + b * (r1 - r0) // bands, r0 + (b + 1) * (r1 - r0) // bands)]
        ys = [y for y in ys if 0 <= y < H]
        if len(ys) < 4:
            continue
        prof = [sum(p[x, y] for y in ys) / float(len(ys)) for x in xs]
        i = max(range(5, len(prof) - 5), key=lambda k: prof[k - 1] - prof[k + 1])      # the steepest fall
        hi = sum(prof[i - 4:i - 1]) / 3.0
        lo = sum(prof[i + 2:i + 4]) / 2.0
        if hi - lo < SIDE_MIN_CONTRAST:
            continue
        mid = (hi + lo) / 2.0
        j = i - 2
        while j < i + 2 and prof[j + 1] >= mid:
            j += 1
        if prof[j] >= mid > prof[j + 1]:
            edges[-1] = c_lo + j + (prof[j] - mid) / (prof[j] - prof[j + 1])
    return edges


def shift_sideways(cal, dx):
    """The calibration with the staff moved dx calibration columns (rounded to a whole one)."""
    dx = int(round(dx))
    if not dx:
        return cal
    out = dict(cal)
    out["side"] = cal.get("side", 0) + dx
    if cal.get("staff_x"):
        k = int(round(dx * cal["kx"]))
        out["staff_x"] = (cal["staff_x"][0] + k, cal["staff_x"][1] + k)
    if cal.get("ref_x"):
        out["ref_x"] = [v + dx for v in cal["ref_x"]]
    return out


def register_sideways(image_bytes, cal):
    """
    The calibration moved to where this frame has the staff, sideways.
    "side_measured" is the offset found, in calibration columns, or None.
    """
    edges = staff_edge(image_bytes, cal)
    if edges is None:
        return dict(cal, side_measured=None)
    off = [e - x for e, x in zip(edges, cal["edge"]["x"]) if e is not None]
    if len(off) < len(edges) - 1 or max(off) - min(off) > SIDE_SPREAD:
        return dict(cal, side_measured=None)
    dx = statistics.median(off)
    return dict(shift_sideways(cal, dx), side_measured=round(dx, 2))


# -- The wall beside the staff ------------------------------------------------
#
# When the board is wet it is dark brown from 1.92 ft down, and so is the
# water. With the surface anywhere between about 1.4 and 1.9 ft the "1"
# numeral is under water, nothing in the staff's column marks where board
# ends and river begins, and the reader used to say 1.9. A person looking at
# the photo does not have that trouble: they see where the rock wall stops.
#
# So the wall either side of the staff is compared with a reference of the
# same wall on dry, low-water days. Rows that are still rock match it; rows
# that are now water do not. What "match" means took three tries, and the
# first two are worth knowing about (measured on the 50 readable Truss
# frames of November 2026, each also flooded synthetically with its own
# water and with flat muddy water at eight levels from 1.3 to 5 ft):
#
#   * The pattern along a row. The basalt is jointed vertically and its
#     reflection keeps the joints in the same columns, so water passes for
#     rock: the worst water window scored up to 0.93 of the rock above it.
#
#   * Windows of eight rows with each column's mean removed, which cancels
#     the joints (a reflection is a mirror image, so what is left is upside
#     down in the water). That separates rock from water, but a window
#     only a quarter rock still matches when the water under it is
#     featureless, so the edge came out up to 0.28 ft too low.
#
#   * What is used: for each row, the change from the row WALL_STEP above
#     it, correlated along the row with the same change in the reference.
#     Differencing down a column cancels the joints, a mirror image
#     reverses the sign, and it is one row's evidence rather than a
#     window's. Water rows scored at most 0.29 (median 0.11) against a
#     median of 0.45 for rock, and the last matching row fell within
#     0.13 ft of the true surface in all 800 floods bar one stray.
#
# What comes out is a bound, not a waterline: the deepest row at which the
# wall is still certainly rock. The surface is at or below it. On the real
# frames it sits a median 0.2 ft above the water (the foot of the wall is
# wet, dark and textureless) and never below it. It can stop well short (a
# kayak in front of the wall, low sun, an infrared night frame), which
# costs nothing; it must not run deep, which would push a correct reading
# down. read_one uses it one way only: a staff reading that puts water
# where the wall is visibly dry is wrong.

WALL_STEP = int(os.environ.get("WALL_STEP", "3"))                 # calibration rows between the rows differenced
WALL_MATCH = float(os.environ.get("WALL_MATCH", "0.30"))          # a row this good is rock
WALL_GAP = int(os.environ.get("WALL_GAP", "15"))                  # rows without a match that end the wall
WALL_TOL_FT = float(os.environ.get("WALL_TOL_FT", "0.10"))        # staff above the dry wall by more than this is wrong
WALL_FOOT_FT = float(os.environ.get("WALL_FOOT_FT", "0.30"))      # usual depth of the surface below the last dry row
WALL_REACH_FT = float(os.environ.get("WALL_REACH_FT", "0.75"))    # how far below it a surface on the staff is believed
# THE WALL FROM THE OTHER SIDE (added 2026-11-28, the first storm). At low
# water the wall matches its reference down to about 1.8 ft and no further:
# its foot is wet, dark and featureless in the reference too, so the last
# matching row sits up to 0.9 ft above a surface at 1.0 ft and says nothing
# about where below it the water is. When it stops WALL_HIGH_ROWS or more
# above the reference's bottom (2.16 ft and up), water has covered rock the
# reference shows dry, and the surface is not far under the last matching
# row: 0.17 to 0.59 ft in the seven storm frames of 2026-11-27/28.
#
# That brackets the surface from both sides, which the staff's column needs
# in storm water. Brown water is bright and the staff's reflection starts
# right at the surface, so the true surface fails the "water-dark below"
# test while the lower edge of a numeral's reflection, half a foot down,
# passes every test and shows "brightening under it" as well. At first light
# on 2026-11-28, in infrared, the river was a third of the way up the "2",
# the wall matched down to 2.55 ft, and the reader took a ripple at 0.67 ft
# over the step at the numeral; raising the water in the frames of the day
# before put it about a foot low anywhere from 3 to 4 ft.
#
# The wall says a little more than that. Below its last certain row its wet
# foot still matches faintly (0.1 to 0.3) and water does not match at all,
# and where the faint stretch ends was within 0.1 ft of the surface in six of
# those seven frames (0.2 ft below it in the infrared one).
#
# So when the wall stops high, the staff is read between WALL_TOL_FT above
# the last certain row and WALL_FAINT_FT below the end of the faint stretch
# (never more than WALL_REACH_FT below the certain row), and the highest
# step there with staff above it is the surface. Reflections are always
# below the surface; the only thing that can sit above it in that stretch is
# the foot of a numeral standing in wet board, which makes the reading an
# upper bound by at most the gap between numerals. If the staff has no step
# there (the surface is against wet board, or a numeral runs straight into
# its own reflection), the level is where the faint stretch ends, published
# as an estimate at low confidence. The wall can stop short for other
# reasons (a kayak in front of it, low sun); such an estimate is then too
# high, which is what the low confidence and check_plausibility are for.
WALL_FAINT = float(os.environ.get("WALL_FAINT", "0.10"))
WALL_FAINT_FT = float(os.environ.get("WALL_FAINT_FT", "0.20"))
WALL_HIGH_ROWS = int(os.environ.get("WALL_HIGH_ROWS", "30"))
# THE WALL IS STILL ROCK UNDER IT (added 2026-12-02, after Max: "we are
# nowhere near 3 anymore"). The river peaked at 3.0 ft on 2026-12-01 and by
# 7:40 the next morning had dropped to about 2.4: the "3" stood whole, the
# board under it was dark and wet for half a foot, the top of the "2" showed
# and then the water. The reader said 3.00, high confidence. Everything
# above reads the highest step in the stretch the wall brackets, and the
# highest step there was the foot of the "3": dry white paint ending on wet
# board, which to the staff's column is the same as ending on water. The
# rule for a numeral over wet board (A WHOLE NUMERAL WITH WET BOARD UNDER
# IT) knows a board that is wet above the numeral too, and tan; this one was
# dry above and grey in the dawn light.
#
# The wall had the answer and was only asked half the question. Rock the
# river has just left is wet and dark, and matches its dry reference at 0.15
# to 0.30: under WALL_MATCH, so "certainly dry" stopped at 3.08 ft, the old
# high-water line. But it matched like that for fourteen rows without a
# break, to 2.48 ft, and then not at all. In the two photos of the day
# before, river really at the foot of the "3", the rows under the certain
# wall are -0.14 to 0.07 from the first one down. Water does not match;
# wet rock does. A stray patch of water can (four rows at 0.15 to 0.27 in
# the reflection of the painted stripe), so what counts is the faint
# stretch as wall_dry_extent walks it, joined to the certain wall with never
# two rows running under WALL_FAINT, when it is WALL_WET_FT long and
# matches at WALL_WET on average. (Not every row of it: at 9:24 the same
# morning one row of the thirteen dipped to 0.10.) The two photos of that
# morning have 13 and 14 rows at 0.21 and 0.18, the reading 0.52 ft above
# the end of them. In the other 100 daylight photos to date no reading sits
# more than 0.12 ft above the end of the faint stretch, and the nearest a
# simulated flood comes is 8 rows at 0.16 with the reading 0.36 ft above.
# Only where the wall stops high: at its foot (under about 2.2 ft) the
# reference is itself wet and featureless and matches anything faintly.
#
# So: a daylight reading that sits WALL_WET_FT or more above the end of
# such a stretch is on the board above the water, not on the water. The
# surface is WALL_WET_FOOT_FT under the end of it (in the four photos
# measured, 0.06 to 0.15 ft: the rows right at the water are too dark to
# match), and
# the staff is asked for an edge within WALL_WET_EDGE_FT of that: paint
# going dark, which is the water cutting a numeral or a numeral's foot at
# the surface. With an edge there the two agree and it is a reading; with
# none it is the wall's estimate, at low confidence.
WALL_WET = float(os.environ.get("WALL_WET", "0.15"))
WALL_WET_FT = float(os.environ.get("WALL_WET_FT", "0.40"))
WALL_WET_FOOT_FT = float(os.environ.get("WALL_WET_FOOT_FT", "0.10"))
WALL_WET_EDGE_FT = float(os.environ.get("WALL_WET_EDGE_FT", "0.20"))
WALL_WET_EDGE = float(os.environ.get("WALL_WET_EDGE", "30"))      # paint over what is under it, grey levels
_WALL_CACHE = {}


def _wall_reference(cal):
    """(columns, rows of grey levels) for this camera's wall patch, or None."""
    spec = cal.get("wall")
    if not spec:
        return None
    key = spec["ref"]
    if key not in _WALL_CACHE:
        try:
            from PIL import Image
            img = Image.open(os.path.join(os.path.dirname(os.path.abspath(__file__)), key)).convert("L")
            x0, x1 = spec["x"]
            r0, r1 = spec["rows"]
            if img.size != (x1 - x0, r1 - r0):
                raise ValueError(f"{key} is {img.size}, calibration says {(x1 - x0, r1 - r0)}")
            skip = spec.get("skip_x") or [0, 0]
            cols = [x for x in range(x0, x1) if not (skip[0] <= x < skip[1])]
            px = img.load()
            _WALL_CACHE[key] = (cols, [[px[x - x0, j] for x in cols] for j in range(r1 - r0)])
        except Exception as e:
            log.warning("Wall reference %s unavailable (%s) — reading without it.", key, e)
            _WALL_CACHE[key] = None
    return _WALL_CACHE[key]


def _row_match(frame_rows, ref_rows, k):
    """
    For each row i >= k: correlation along the row of (row i minus row i-k)
    in the frame with the same difference in the reference, then a
    three-row mean. Rows before k are 0.
    """
    def corr(a, b):
        n = len(a)
        ma, mb = sum(a) / n, sum(b) / n
        sa = sb = sab = 0.0
        for x, y in zip(a, b):
            x -= ma
            y -= mb
            sa += x * x
            sb += y * y
            sab += x * y
        return sab / (sa * sb) ** 0.5 if sa > 1e-6 and sb > 1e-6 else 0.0

    raw = [0.0] * k
    for i in range(k, len(frame_rows)):
        raw.append(corr([a - b for a, b in zip(frame_rows[i], frame_rows[i - k])],
                        [a - b for a, b in zip(ref_rows[i], ref_rows[i - k])]))
    return [sum(raw[max(k, i - 1):i + 2]) / len(raw[max(k, i - 1):i + 2]) if i >= k else 0.0
            for i in range(len(raw))]


def _wall_last_dry(prof):
    """
    Index of the last row of the wall that matches, or None. A row counts
    with at least two more of the five rows ending at it; the wall is the
    run of such rows from the top, and ends at the first stretch of
    WALL_GAP rows with none, so a few rows deep in the water that happen to
    match (the reflection of the painted stripe did, once) are not the wall.
    """
    ok = [v >= WALL_MATCH for v in prof]
    solid = [i for i in range(4, len(prof)) if ok[i] and sum(ok[i - 4:i + 1]) >= 3]
    if len(solid) < 6:
        return None
    last = solid[0]
    for i in solid[1:]:
        if i - last > WALL_GAP:
            break
        last = i
    return last


def wall_dry_extent(image_bytes, cal):
    """
    How far down the wall beside the staff is certainly rock. cal must be
    registered to the frame. Returns None when there is no reference for
    this camera or the wall does not match it, otherwise a dict:

      dry_to_y   frame row of the last row that is certainly rock; the
                 surface is at or below it
      faint_to_y frame row where the wall's faint match (its wet foot) ends;
                 with the wall stopping high, the surface is about here
      to_limit   True when that is the bottom of the reference (the level
                 the reference frames were taken at), so the surface may be
                 anywhere below it
      rows       how many rows matched
    """
    from io import BytesIO
    from PIL import Image

    ref = _wall_reference(cal)
    if ref is None:
        return None
    cols, ref_rows = ref
    top = cal["wall"]["rows"][0]
    r0, r1 = cal["wall"].get("bound_rows") or cal["wall"]["rows"]
    ref_rows = ref_rows[r0 - top:r1 - top]
    img = Image.open(BytesIO(image_bytes)).convert("L")
    W, H = img.size
    px = img.load()
    kx, ky, dy = cal["kx"], cal["ky"], cal.get("shift", 0.0)

    ys = [int(round(r * ky + dy)) for r in range(r0, r1)]
    if ys[0] < 0 or ys[-1] >= H:
        return None
    best = None
    side = cal.get("side", 0)                    # where the staff's own edge put the frame: see register_sideways
    for dx in (0, -1, 1, -2, 2):                 # the camera's sideways play, in calibration columns
        xs = [min(W - 1, max(0, int(round((x + side + dx) * kx)))) for x in cols]
        prof = _row_match([[px[x, y] for x in xs] for y in ys], ref_rows, WALL_STEP)
        good = sum(1 for v in prof if v >= WALL_MATCH)
        if best is None or good > best[0]:
            best = (good, prof)
    good, prof = best
    last = _wall_last_dry(prof)
    if last is None:
        return None
    # The difference at row i needs rows i and i-WALL_STEP both rock, and the
    # three-row mean reaches one row past that: step back two rows to be sure.
    dry_to = r0 + last - 2
    # Below the last certain row the wall's wet foot still matches faintly,
    # down to about the water; water does not match at all. The faint
    # stretch ends at the first two rows running under WALL_FAINT.
    faint = last
    for i in range(last + 1, len(prof)):
        if prof[i] >= WALL_FAINT:
            faint = i
        elif i - faint >= 2:
            break
    # How long that stretch is and how well it matches on the whole: see THE
    # WALL IS STILL ROCK UNDER IT.
    stretch = prof[last + 1:faint + 1]
    return {
        "dry_to_y": dry_to * ky + dy,
        "faint_to_y": (r0 + faint) * ky + dy,
        "faint_rows": len(stretch) * ky,
        "faint_match": sum(stretch) / len(stretch) if stretch else 0.0,
        "to_limit": dry_to >= r1 - 8,
        "rows": good,
    }


# THE WALL ALONE (added 2026-11-26, after Max: "the water can go all the way
# to 6 feet and even above the staff"). The staff's column stops being
# readable somewhere between 5.5 and 6 ft, when too little board shows to
# tell it from the rock, and at about 7 ft the board is under water
# altogether. The wall is still there: the cliff above the staff is in frame
# to about 14 ft by the staff's scale carried upward. So when the staff
# cannot be read, the level is taken from where the wall stops matching its
# dry reference, and published as an estimate.
#
# Three differences from the bound above. It registers itself, sliding the
# reference up and down for the most matching rows, because with the board
# under water there is no staff to register on. It takes the deepest dense
# cluster of matching rows rather than walking down from the top, since a
# shadowed or mossy stretch high on the cliff should not end the wall. And
# it is only offered from WALL_ONLY_MIN_FT up: below that the staff should
# have been readable, and a frame it could not read (sun on the wall, fog)
# is one where nothing else should be trusted either.
#
# Above the top of the staff the scale is an extrapolation: the blocks up
# there do not stand in the staff's plane. "About 8 ft" is the claim, not
# 8.0. Checked by flooding real frames synthetically from 3.5 to 10.5 ft
# (see tests); never checked against a real flood, there being no footage
# of one from this camera.

WALL_ONLY_MIN_FT = float(os.environ.get("WALL_ONLY_MIN_FT", "3.5"))
WALL_ONLY_MIN_ROWS = int(os.environ.get("WALL_ONLY_MIN_ROWS", "25"))   # matching rows needed to believe it is this wall
WALL_ONLY_FOOT_FT = float(os.environ.get("WALL_ONLY_FOOT_FT", "0.1"))  # surface below the last matching row
WALL_REGISTER = int(os.environ.get("WALL_REGISTER", "6"))              # calibration rows searched either way


def _wall_register(px, W, H, cal, cols, ref_rows, r0, r1):
    """
    Slide the wall reference (calibration rows r0..r1) up and down the frame
    for the most matching rows, then try a column or two sideways. Returns
    (matching rows, dy in calibration rows, match profile) or None.
    """
    kx, ky = cal["kx"], cal["ky"]
    side = cal.get("side", 0)

    def profile(dy, dx):
        ys = [int(round((r + dy) * ky)) for r in range(r0, r1)]
        if ys[0] < 0 or ys[-1] >= H:
            return None
        xs = [min(W - 1, max(0, int(round((x + side + dx) * kx)))) for x in cols]
        return _row_match([[px[x, y] for x in xs] for y in ys], ref_rows, WALL_STEP)

    best = None
    for dy in range(-WALL_REGISTER, WALL_REGISTER + 1):
        prof = profile(dy, 0)
        if prof is None:
            continue
        good = sum(1 for v in prof if v >= WALL_MATCH)
        if best is None or good > best[0]:
            best = (good, dy, prof)
    if best is None:
        return None
    for dx in (-1, 1, -2, 2):
        prof = profile(best[1], dx)
        good = sum(1 for v in prof if v >= WALL_MATCH)
        if good > best[0]:
            best = (good, best[1], prof)
    return best


# REGISTERING ON THE WALL (added 2026-11-28, from the old camera's flood
# photos). The staff's own reference is the dry upper board. In every photo
# of this staff after a peak (2026-03-16 to 18, river falling through 5.3 to
# 4.3 ft) the whole board is wet: dark, with only the numerals, their
# underlines and the tick marks bright. Against the dry reference that scores
# 0.55 to 0.69 and the frame was thrown out as "does not match the calibrated
# view"; a Truss storm frame with its board made wet the same way scored 0.797
# against a floor of 0.80 and went unread from 2 to 3.4 ft. The camera has
# not moved when that happens, and the rock around the staff says so: it is
# matched against its own reference instead, and the frame is read at the
# shift the wall gives. WALL_REGISTER_MIN_ROWS of the wall beside the staff
# must match, far more than glare or fog leave (see the tests).
WALL_REGISTER_MIN_ROWS = int(os.environ.get("WALL_REGISTER_MIN_ROWS", "45"))


def register_by_wall(image_bytes, cal):
    """
    Vertical offset of the frame from the calibration frame by the rock wall
    beside the staff, for a frame whose staff does not match its reference.
    Returns (dy in frame pixels, matching rows) or None.
    """
    from io import BytesIO
    from PIL import Image

    ref = _wall_reference(cal)
    if ref is None:
        return None
    cols, ref_rows = ref
    top = cal["wall"]["rows"][0]
    r0, r1 = cal["wall"].get("bound_rows") or cal["wall"]["rows"]
    img = Image.open(BytesIO(image_bytes)).convert("L")
    W, H = img.size
    best = _wall_register(img.load(), W, H, cal, cols, ref_rows[r0 - top:r1 - top], r0, r1)
    if best is None or best[0] < WALL_REGISTER_MIN_ROWS:
        return None
    return best[1] * cal["ky"], best[0]


def wall_level(image_bytes, cal):
    """
    The level from the wall alone, or None. cal is the camera's calibration
    for this frame size; its registration, if any, is ignored. Returns
    {"level", "y" (frame row of the surface), "shift" (frame pixels),
    "rows" (how many rows of wall matched)}.
    """
    from io import BytesIO
    from PIL import Image

    ref = _wall_reference(cal)
    if ref is None:
        return None
    cols, ref_rows = ref
    r0, r1 = cal["wall"]["rows"]
    img = Image.open(BytesIO(image_bytes)).convert("L")
    W, H = img.size
    px = img.load()
    kx, ky = cal["kx"], cal["ky"]

    best = _wall_register(px, W, H, cal, cols, ref_rows, r0, r1)
    if best is None:
        return None
    good, dy, prof = best
    if good < WALL_ONLY_MIN_ROWS:
        return None

    # The deepest row with company: eight matching rows among the twelve
    # ending at it. A handful of stray matches down in the water is not that.
    ok = [v >= WALL_MATCH for v in prof]
    last = None
    for i in range(11, len(prof)):
        if ok[i] and sum(ok[i - 11:i + 1]) >= 8:
            last = i
    if last is None:
        return None
    row = r0 + last - 2 + WALL_ONLY_FOOT_FT * cal["px_per_ft"] / ky     # calibration row of the surface
    base = dict(cal, a=cal["a"] - cal.get("shift", 0.0), shift=0.0)      # the calibration unregistered
    return {
        "level": level_at(base, row * ky),
        "y": (row + dy) * ky,
        "shift": dy * ky,
        "rows": good,
    }


# -- Waterline from the pixels -----------------------------------------------
#
# Whiteness per row = brightness minus saturation. The dry staff scores high,
# water and the staff's reflection score much lower, so the waterline is a
# downward step in the whiteness profile of the staff's column.
#
# Two profiles are kept: the MEAN over the staff's columns, and the CORE, the
# mean of the three brightest pixels in the row. They agree on a clean staff.
# They differ when the lower staff is wet or silt-stained (seen 2026-10-27
# through 2026-11-13, after rain and at high flow): the stain darkens most
# of the staff's width but a white core survives, so the mean drops at the
# top of the stain while the core only drops at the water. On 2026-11-10 the
# mean step at the top of the stain read 2.2 ft on a day the water was near
# 0.9, and held there for three days.
#
# Every downward step in either profile is a candidate. A candidate is the
# waterline only if:
#   * there is staff within 20 rows above it (the lower edge of the staff's
#     reflection is a step too, but only reflection sits above it);
#   * the rows just below it are water-dark (the top of a stain is followed
#     by stained staff, which is dimmer than clean staff but not water);
#   * nothing below it is ever full white for three rows running (a numeral
#     or hashmark is dark, then the staff is white again).
# The staff's reflection makes the profile dip at the surface and brighten
# again a few rows down. Of the candidates that pass, the highest one that
# is followed by that brightening wins: the top of a wet band passes the
# tests (a dark band is as dark as water) but has stained staff under it,
# while the surface below it has the reflection. With no confirmed
# candidate the highest passing one is used at no better than medium
# confidence, since dark water on an overcast day shows no reflection at
# all. If nothing passes, the highest candidate that failed only the
# water-dark test is used and marked as a wet band (low confidence); its
# level is then an upper bound.
#
# Known limit: on an overcast day with a wet band as dark as the water
# (2026-11-11) nothing in the pixels separates the two, and the reading is
# the top of the wet band. The staff needs cleaning when that happens.
#
# Verified 2026-11-13 over 202 frames from 2026-09-01 to 2026-11-13 against
# USGS flow at Underwood: see the notes in the commit that added this.

CAND_FLOOR = float(os.environ.get("CAND_FLOOR", "0.15"))      # candidate step, fraction of range
STAFF_ABOVE = float(os.environ.get("STAFF_ABOVE", "0.60"))    # staff within 20 rows above
WATER_BELOW = float(os.environ.get("WATER_BELOW", "0.25"))    # rows just below are water-dark
WHITE_BELOW = float(os.environ.get("WHITE_BELOW", "0.80"))    # no full-white run below
REFLECT_RISE = float(os.environ.get("REFLECT_RISE", "0.10"))  # brightening under the surface

# WET BAND IMPOSTOR (added 2026-11-26). When the board is wet, the stretch
# from 1.92 ft down to the water is dark brown and the "1" numeral in it
# stays bright. To the reflection test that numeral looks like the staff's
# reflection brightening under a surface, so the top of the band can come
# out "confirmed" as well as the real surface below it: at 10:59 on
# 2026-11-26, after a night of rain, the band top (1.92 ft, rise 0.10) beat
# the surface (1.10 ft, rise 0.22) and 1.9 ft went on the page with the river
# near 1.1. The highest confirmed candidate therefore gives way to the next
# confirmed one below it when that one is out of the refinement's reach
# (more than SURFACE_REACH_FT lower) but within 1.5 ft, and either its
# reflection is clearly the stronger of the two, or the upper one sits on the
# board's known band edge and its reflection is no stronger. Of 203 readable
# frames from September to November 2026, sixteen have two confirmed
# candidates and this changes only that one.
SURFACE_REACH_FT = 0.4
# THE END OF THE STAFF (added 2026-11-28, from the old camera's summer
# photos). In clear water with the sun on it the staff's reflection is
# bright and long, and three rules above then picked an edge down in the
# reflection over the plain end of the staff, reading 0.0 to 0.7 ft on a
# river at 1.0 to 2.0 (eight of the 339 archive photos that read):
#
#   * "The surface has brightening under it; of two that do, a clearly
#     stronger brightening wins." Water gets brighter with distance from the
#     wall whatever is above it, so a faint edge a foot down in the
#     reflection beat the end of the staff four times in July 2026. A lower
#     candidate now displaces a higher one only on the board's calibrated
#     band edge, which is the case that rule was written for, and only
#     when what lies between them is board (see board_between): with the
#     river really at the band edge, 2 ft, the old camera's photo of
#     2026-06-20 has its darkest rows directly under the step.
#   * "A candidate the reflection confirms beats one it does not", and "below
#     an unconfirmed choice, look further down for the surface's signature."
#     Both are for a surface under a band. Where the column between the two
#     is water and not board, a strong step with staff directly above it is
#     the end of the staff and the edge below it is in the reflection.
#   * "Water-dark below" measures dark against the darkest tenth of the
#     column, which is open river, so water in the wall's lee that was a
#     shade brighter failed it. A strong staff-ending step may now sit on
#     water up to WATER_BELOW_SOFT of the range.
#
# Not cured, one archive photo each: a reflection as bright as the board
# with no dark line between them (2026-06-09 09:00, sun low on rippled
# water), and sun glinting on the river well below the staff, which the
# "nothing white below" test takes for more staff (2026-06-21 14:00).
# Looking for white only within a numeral's reach cures the second and
# breaks nine others: a staff half in shade is only white again far down.
BOARD_UNDER_WATER = float(os.environ.get("BOARD_UNDER_WATER", "15"))
STRONG_STEP = float(os.environ.get("STRONG_STEP", "0.60"))
SOFT_STEP = float(os.environ.get("SOFT_STEP", "0.45"))
WATER_BELOW_SOFT = float(os.environ.get("WATER_BELOW_SOFT", "0.45"))
CORE_DARK = float(os.environ.get("CORE_DARK", "0.45"))
BAND_TOP_TOL_FT = float(os.environ.get("BAND_TOP_TOL_FT", "0.12"))
# Each numeral stands on its foot mark and is about half a foot tall. The
# board between its top and the next foot mark (feet above its own mark) is
# white when dry and dark when wet; this is how white counts as dry.
NUMERAL_HEIGHT_FT = 0.55
NUMERAL_GAP_FT = (0.60, 0.90)
BAND_DRY_WHITE = float(os.environ.get("BAND_DRY_WHITE", "0.55"))
# NUMERAL GOING UNDER (added 2026-11-28). A refinement window whose strongest
# edge is under BLUR_EDGE of the column's range has no edge in it; when the
# candidate is also a strong step (BLUR_MIN_STEP) under a numeral standing in
# wet board, the surface is taken half way down the fade instead. See the
# end of detect_waterline.
BLUR_EDGE = float(os.environ.get("BLUR_EDGE", "0.30"))
BLUR_MIN_STEP = float(os.environ.get("BLUR_MIN_STEP", "0.50"))


def _whiteness(c):
    return (c[0] + c[1] + c[2]) / 3.0 - (max(c) - min(c))


def _smooth3(v):
    if len(v) < 3:
        return list(v)
    return [v[0]] + [(v[i - 1] + v[i] + v[i + 1]) / 3.0 for i in range(1, len(v) - 1)] + [v[-1]]


def _refs(sm):
    srt = sorted(sm)
    n = len(srt)
    staff_ref = srt[int(0.9 * (n - 1))]
    water_ref = srt[int(0.1 * (n - 1))]
    return staff_ref, water_ref, staff_ref - water_ref


def _step_candidates(sm, up, down, floor, nb=3):
    steps = [(sum(sm[i - up:i]) / up - sum(sm[i + 1:i + 1 + down]) / down, i)
             for i in range(up, len(sm) - down)]
    out = []
    for k, (s, i) in enumerate(steps):
        if s < floor:
            continue
        if all(s >= steps[j][0] for j in range(max(0, k - nb), min(len(steps), k + nb + 1))):
            out.append((s, i))
    return out


# WET BAND, NUMERAL UNDER WATER (added 2026-11-26). With the board wet and the
# surface between about 1.55 and 1.9 ft, the "1" is submerged and the stretch
# of board between the band edge and the water is plain dark brown. Whiteness
# (brightness minus saturation) cannot tell it from water: the board is a
# little brighter but its colour cancels that. Plain brightness can. In every
# wet frame of November 2026 the board in the band reads 135 to 180 and the
# first rows of water under it 112 to 128, a dark strip a few rows deep
# before the staff's reflection brightens again.
#
# So from a candidate on the band edge, look down for the lowest place where
# brightness drops into the darkest stretch of the column AND every row from
# the band edge to there is brighter than that stretch: board all the way.
# The second condition is what tells a band from a surface that really is at
# the band edge, where the dark strip starts immediately and nothing below
# it qualifies. In flat muddy water there is no drop and nothing changes.
BOARD_END_REACH_FT = float(os.environ.get("BOARD_END_REACH_FT", "0.6"))
BOARD_END_DROP = float(os.environ.get("BOARD_END_DROP", "12"))


def _board_end_below(value, i, px_per_ft):
    """
    (row index, drop) of the end of the wet board below index i in the
    brightness profile, or None. See the notes above.
    """
    n = len(value)

    def m3(a):
        return sum(value[a:a + 3]) / 3.0

    reach = max(6, int(round(BOARD_END_REACH_FT * px_per_ft)))
    far = min(n - 3, i + int(round(1.2 * px_per_ft)))
    if far <= i + 4:
        return None
    floor = min(m3(a) for a in range(i + 1, far))
    for j in range(min(n - 4, i + reach), i + 3, -1):          # lowest first
        above, below = m3(j - 3), m3(j)
        if (above - below >= BOARD_END_DROP and below <= floor + 8
                and min(value[i + 1:j]) >= below + 6):
            return j, above - below
    return None


def detect_waterline(image_bytes, cal, debug=None, min_y=None, max_y=None, highest=False):
    """
    Find the waterline from the pixels in the staff's column. See the notes
    above. cal must already be registered to the frame. min_y, if given, is
    a frame row above which the surface cannot be (the wall beside the staff
    is dry there): candidates above it are not considered. max_y is the
    same from the other side: nothing below it is considered or searched.
    highest=True is for a stretch the wall has bracketed from both sides
    (see THE WALL FROM THE OTHER SIDE): the highest step there with staff
    above it and no white below is the surface, whatever is under it.

    Returns (frame_y, detail, quality, flags) or (None, reason, 0.0, {}).
    quality is the chosen step as a fraction of the profile's range, scaled
    down when the reflection is missing or the rows below the step look like
    wet staff rather than water; flags carries "reflection" and "band".
    debug, if a list, receives every judged candidate (for offline study).
    """
    from io import BytesIO
    from PIL import Image

    if not cal or not cal.get("staff_x") or cal.get("staff_top_y") is None:
        return None, "no staff column in calibration", 0.0, {}

    img = Image.open(BytesIO(image_bytes)).convert("RGB")
    W, H = img.size
    x0, x1 = cal["staff_x"]
    y0 = max(0, cal["staff_top_y"])
    y1 = min(H, cal["scan_bottom_y"] or H)
    if x1 - x0 < 2 or y1 - y0 < 30:
        return None, "staff column out of frame", 0.0, {}
    p = img.load()
    ky = cal["ky"]

    def whiteness_rows(bx0, bx1):
        return [sum(_whiteness(p[x, y]) for x in range(bx0, bx1)) / float(bx1 - bx0)
                for y in range(y0, y1)]

    rows = []
    core = []
    value = []          # brightness regardless of colour: see _board_end_below
    for y in range(y0, y1):
        ws = sorted((_whiteness(p[x, y]) for x in range(x0, x1)), reverse=True)
        rows.append(sum(ws) / len(ws))
        core.append(sum(ws[:3]) / len(ws[:3]))
        value.append(sum(max(p[x, y]) for x in range(x0, x1)) / float(x1 - x0))

    # The staff must stand out from the rock either side of it. If it does
    # not, the camera has moved or something is in the way, and any step we
    # find would be rock-meets-water, not staff-meets-water.
    gap = max(3, round(4 * ky))
    wide = max(6, round((x1 - x0) * 1.0))
    flank = []
    if x0 - gap - wide >= 0:
        flank += whiteness_rows(x0 - gap - wide, x0 - gap)
    if x1 + gap + wide <= W:
        flank += whiteness_rows(x1 + gap, x1 + gap + wide)
    if flank:
        fs = sorted(flank)
        flank_ref = fs[int(0.9 * (len(fs) - 1))]
        rs = sorted(rows)
        col_ref = rs[int(0.9 * (len(rs) - 1))]
        if col_ref - flank_ref < 0.15 * col_ref:
            return None, (f"staff column ({col_ref:.0f}) is no whiter than the rock beside it "
                          f"({flank_ref:.0f}) — camera moved or staff obscured"), 0.0, {}

    sm = _smooth3(rows)
    sc = _smooth3(core)
    n = len(sm)
    staff_ref, water_ref, rng = _refs(sm)
    if rng < 40:
        return None, (f"no contrast in staff column (staff {staff_ref:.0f}, water {water_ref:.0f}) "
                      f"— staff not where the calibration expects it, or fully submerged"), 0.0, {}
    c_staff, c_water, c_rng = _refs(sc)

    up = max(6, round(10 * ky))
    down = max(5, round(8 * ky))
    dark_n = max(4, round(6 * ky))
    refl_n = max(8, round(20 * ky))
    look_up = max(12, round(20 * ky))
    white_run = max(2, round(3 * ky))

    # Candidates from both profiles, merged within two rows.
    cands = {}
    for s, i in _step_candidates(sm, up, down, CAND_FLOOR * rng):
        cands[i] = max(cands.get(i, 0.0), s / rng)
    if c_rng >= 40:
        for s, i in _step_candidates(sc, up, down, CAND_FLOOR * c_rng):
            near = [j for j in cands if abs(j - i) <= 2]
            if near:
                j = near[0]
                cands[j] = max(cands[j], s / c_rng)
            else:
                cands[i] = s / c_rng
    if not cands:
        return None, (f"no clear step in profile (range {rng:.0f}) "
                      f"— glare on the water, or staff obscured"), 0.0, {}

    white_level = water_ref + WHITE_BELOW * rng
    look_far = max(look_up, round(1.5 * cal["px_per_ft"]))
    judged = []
    for i, strength in cands.items():
        if min_y is not None and y0 + i < min_y:
            continue
        if max_y is not None and y0 + i > max_y:
            continue
        above = max(sm[max(0, i - look_up):i])
        staff_above = above >= water_ref + STAFF_ABOVE * rng
        # Staff anywhere in the 1.5 ft above: true of the surface under a
        # wet band (band directly above, white staff above that), false of
        # an edge down in the reflection.
        staff_far_above = max(sm[max(0, i - look_far):i]) >= water_ref + STAFF_ABOVE * rng
        dz = sm[i + 1:i + 1 + dark_n]
        if len(dz) < 3:
            continue
        dark = statistics.median(dz)
        water_below = dark <= water_ref + WATER_BELOW * rng
        # Do even the staff's brightest pixels go dark under the step? Under
        # the top of a stain they do not (a white core survives it); under
        # the end of the staff they do.
        cz = sc[i + 1:i + 1 + dark_n]
        core_dark = (c_rng >= 40 and len(cz) >= 3
                     and statistics.median(cz) <= c_water + CORE_DARK * c_rng)
        if (not water_below and core_dark and strength >= SOFT_STEP
                and dark <= water_ref + WATER_BELOW_SOFT * rng):
            # The staff ends here, on water a little brighter than the
            # darkest tenth of the column (which is open river far below
            # the staff): see THE END OF THE STAFF.
            water_below = True
        run = 0
        white_below = False
        # Bracketed by the wall, white below the bracket is reflection.
        w_end = n if not (highest and max_y is not None) else max(i + 1, int(max_y - y0) + 1)
        for v in sm[i + 1:w_end]:
            run = run + 1 if v >= white_level else 0
            if run >= white_run:
                white_below = True
                break
        rz = sm[i + 1 + dark_n:i + 1 + dark_n + refl_n]
        rise = (sum(rz) / len(rz) - dark) / rng if len(rz) >= 4 else None
        judged.append({
            "i": i, "strength": strength, "staff_above": staff_above,
            "staff_far_above": staff_far_above,
            "water_below": water_below, "white_below": white_below,
            "core_dark": core_dark,
            "dark": (dark - water_ref) / rng, "rise": rise,
        })

    if debug is not None:
        debug.extend(dict(c, row=y0 + c["i"], level=level_at(cal, y0 + c["i"] + 1)) for c in judged)

    def wet_above_numeral(foot_ft):
        """
        Is the board between the numeral standing on foot_ft and the next
        numeral up wet (dark)? None when that stretch is out of the column.
        """
        r_a = int(round(cal["a"] + cal["b"] * (foot_ft + NUMERAL_GAP_FT[1]))) - y0
        r_b = int(round(cal["a"] + cal["b"] * (foot_ft + NUMERAL_GAP_FT[0]))) - y0
        stretch = sm[max(0, r_a):max(0, r_b)]
        if len(stretch) < 3:
            return None
        return statistics.median(stretch) < water_ref + BAND_DRY_WHITE * rng

    def on_band_edge(idx):
        """
        Is the step at idx the top of the wet band? Only at the calibrated
        band edge, and only while the board above the numeral that stands on
        it is dry. With the river at 2 ft (2026-11-27) the board was wet to
        just under the "3"; the step at 1.92 ft was then the foot of the "2"
        standing in the band, or the surface itself, and not an edge with
        wet board to look for the water under.
        """
        bt = cal.get("band_top")
        if bt is None or abs(level_at(cal, y0 + idx + 1) - bt) > BAND_TOP_TOL_FT:
            return False
        return not wet_above_numeral(round(bt))

    def board_between(a, b):
        """
        Is the column from just under index a down to index b board (wet,
        or stained) rather than water? Board is at least about as bright as
        the water under its end: 0 to 50 grey levels brighter in the wet and
        stained frames of October and November 2026. A surface has its
        darkest rows directly under it, 45 to 50 darker than the water a
        foot further down in the old camera's summer photos. The line is
        drawn between the two, at BOARD_UNDER_WATER.
        """
        under = value[b + 1:b + 4]
        between = value[a + 2:b]
        if len(under) < 2 or len(between) < 3:
            return False
        return min(between) >= sum(under) / len(under) - BOARD_UNDER_WATER

    def numeral_in_band(idx):
        """
        Is the white directly above idx a numeral standing in wet board?
        idx must be within the numeral's height of a foot mark, and the
        board above that numeral wet. Paint does not darken when wet, so
        where such a numeral stops is where the water starts.
        """
        lvl = level_at(cal, y0 + idx + 1)
        foot = math.floor(lvl + BAND_TOP_TOL_FT)
        if lvl - foot > NUMERAL_HEIGHT_FT:
            return False
        return bool(wet_above_numeral(foot))

    passing = [c for c in judged if c["staff_above"] and c["water_below"] and not c["white_below"]]
    # The surface's own signature: water-dark below, no white below, the
    # staff's reflection under it, and staff somewhere within 1.5 ft above.
    # It need not have staff in the 20 rows directly above, because a wet
    # band as dark as the water can sit there: on 2026-11-15 the Truss read
    # 2.0 ft on a river at 1.2 ft for exactly that reason, the band top
    # passing every test and the real surface 0.7 ft lower failing only
    # staff_above while showing a 0.3 reflection rise.
    confirmed = [c for c in judged if c["water_below"] and not c["white_below"]
                 and c["staff_far_above"] and c["rise"] is not None and c["rise"] >= REFLECT_RISE]
    band = False
    under_band = False
    if highest:
        eligible = [c for c in judged if c["staff_above"] and not c["white_below"]]
        if not eligible:
            return None, "no step on the staff in the stretch the wall allows", 0.0, {}
        best = min(eligible, key=lambda c: c["i"])
    elif confirmed:
        # The highest candidate the reflection confirms. The top of a wet
        # band passes the plain tests but has stained staff under it, not a
        # reflection; the surface has both.
        best = min(confirmed, key=lambda c: c["i"])
        # ... unless the staff plainly ends above it, on water and not on
        # more board: see THE END OF THE STAFF.
        ends = [c for c in passing if c["i"] < best["i"] and c["strength"] >= STRONG_STEP
                and not board_between(c["i"], best["i"])]
        lower = sorted((c for c in confirmed if c["i"] > best["i"]), key=lambda c: c["i"])
        if ends:
            best = min(ends, key=lambda c: c["i"])
        elif lower:
            nxt = lower[0]
            gap_ft = (nxt["i"] - best["i"]) / cal["px_per_ft"]
            if SURFACE_REACH_FT < gap_ft <= 1.5:
                if (on_band_edge(best["i"]) and nxt["rise"] >= best["rise"]
                        and board_between(best["i"], nxt["i"])):
                    under_band = True
                    best = nxt
    elif passing:
        # No reflection anywhere (dark overcast water): the highest passing
        # candidate. The reflection's lower edge is always lower, so it
        # never wins by default.
        best = min(passing, key=lambda c: c["i"])
    else:
        fallback = [c for c in judged if c["staff_above"] and not c["white_below"]]
        if not fallback:
            return None, (f"no step looks like a surface ({len(judged)} candidates)"), 0.0, {}
        best = min(fallback, key=lambda c: c["i"])
        band = True

    i = best["i"]
    reflection = best["rise"] is not None and best["rise"] >= REFLECT_RISE
    water_lim = water_ref + WATER_BELOW * rng

    def best_dark(idx):
        dz = sm[idx + 1:idx + 1 + dark_n]
        return statistics.median(dz) if dz else sm[min(idx, n - 1)]

    # On the board's band edge with the "1" under water there is no step in
    # whiteness at the surface to find. There is one in plain brightness.
    # Where it is found, that row is the surface: the two searches below
    # work in whiteness and from there would only wander into the reflection
    # (they took three of 880 synthetic cases a foot too deep).
    i_max = n if max_y is None else int(max_y - y0)
    board_end = None
    if not band and not highest and on_band_edge(i):
        end = _board_end_below(value, i, cal["px_per_ft"])
        if end is not None and end[0] <= i_max:
            j, drop = end
            srt = sorted(value)
            v_rng = max(1.0, srt[int(0.95 * (len(srt) - 1))] - srt[int(0.05 * (len(srt) - 1))])
            best = dict(best, i=j, strength=min(best["strength"], drop / v_rng))
            i = board_end = j
            under_band = True

    # A wet band as dark as the water hides the surface from the candidate
    # search: the step from band to water is too small to be a candidate, so
    # the band top is chosen with nothing confirming it. Below an unconfirmed
    # choice, look up to 1.5 ft down for the surface's own signature (a
    # strong bright-to-dark edge, the dark side water, the staff's reflection
    # brightening beneath it) and take the strongest such edge if there is one.
    if not reflection and not band and board_end is None and not highest:
        far = max(8, round(1.5 * cal["px_per_ft"]))
        found, found_edge = None, 0.0
        for j in range(i + dark_n, min(n - refl_n - dark_n - 2, i + far, i_max + 1)):
            edge = max(rows[j - 2], rows[j - 1]) - min(rows[j], rows[j + 1])
            if edge < 0.3 * rng or min(rows[j], rows[j + 1]) > water_lim:
                continue
            dark_j = statistics.median(sm[j + 1:j + 1 + dark_n])
            rz = sm[j + 1 + dark_n:j + 1 + dark_n + refl_n]
            rise_j = (sum(rz) / len(rz) - dark_j) / rng if len(rz) >= 4 else None
            if rise_j is not None and rise_j >= REFLECT_RISE and edge > found_edge:
                found, found_edge = j, edge
        if found is not None and not board_between(i, found):
            found = None            # water all the way down from the choice: an edge in the reflection
        if found is not None:
            best = dict(best, i=found, rise=None, strength=found_edge / rng)
            i = found
            reflection = True

    # Refine to the surface itself. The candidate step is the top of the
    # transition, and a wet, darkened strip of board sits just above the
    # water (up to 0.3 ft of it from the Truss camera), so the step can land
    # anywhere in that strip. The surface shows as a bright row (the
    # specular line where the board meets the water) followed by the
    # darkest rows in the column. Take the lowest bright-to-dark edge within
    # 0.4 ft below the candidate that is at least 60% as strong as the
    # strongest and whose dark side is water. On 2026-11-14, a flat day read
    # at 1.0 ft by eye, this put the surface on the same row in all seven
    # Truss frames; the previous rule spread them over 0.27 ft.
    w_down = max(4, round(0.4 * cal["px_per_ft"]))
    lo, hi = max(2, i - 1), min(n - 2, i + w_down, i_max + 2)
    edges = [(max(rows[j - 2], rows[j - 1]) - min(rows[j], rows[j + 1]), j)
             for j in range(lo, hi) if min(rows[j], rows[j + 1]) <= water_lim]
    blurred = False
    if board_end is not None:
        ref = board_end
    elif edges:
        strongest = max(e for e, _ in edges)
        ref = max(j for e, j in edges if e >= 0.6 * strongest)
        blurred = strongest < BLUR_EDGE * rng
    else:
        ref = i + 1
        blurred = True
    if (blurred and not band and i == best["i"] and best["staff_above"]
            and best["strength"] >= BLUR_MIN_STEP and numeral_in_band(i)):
        # A numeral standing in wet board, bright right above the candidate,
        # and no edge to refine to: it fades into the water over several
        # rows. First seen in an infrared frame at first light on 2026-11-28,
        # the foot of the "2" under water: eleven rows from numeral-white to
        # water with no step among them bigger than a fifth of the range.
        # The lowest of several faint edges is then the bottom of the fade
        # (the numeral's own reflection), 0.2 ft under the surface, and the
        # reading was 1.9 with a third of the "2" covered. Paint does not
        # darken when wet, so the numeral stops where the water starts: take
        # the row where the column falls half way from the numeral to the
        # water below it. On a dry board the fade above the water is wet
        # wood and the lowest edge is right, which is why this is only for a
        # numeral in the band.
        above_rows = sorted(sm[max(0, i - up):i + 1], reverse=True)[:3]
        top_v = sum(above_rows) / len(above_rows)
        mid = (top_v + best_dark(i)) / 2.0
        k = min(i + 1, n - 1)
        while k > max(1, i - up) and sm[k - 1] < mid:
            k -= 1
        ref = k
    frame_y = y0 + float(ref)

    quality = best["strength"]
    tags = []
    if under_band:
        tags.append("surface under a wet band on the staff")
    if reflection:
        tags.append("reflection below")
    else:
        quality *= 0.6
        tags.append("no reflection below")
    if band:
        quality *= 0.5
        tags.append("rows below are wet staff, not water — reading is an upper bound")
    detail = (f"whiteness staff {staff_ref:.0f} / water {water_ref:.0f}, step {best['strength']:.2f} "
              f"of range at row {frame_y:.0f}; {'; '.join(tags)}")
    return frame_y, detail, quality, {"reflection": reflection, "band": band, "under_band": under_band}


# A NUMERAL AND ITS REFLECTION (added 2026-11-28, after Max: "why did you go
# back down to 1.9, it's still 2.1"). With the board wet, a numeral is the
# only bright thing on it. In flat daylight the water at its foot mirrors it
# at full brightness, and the paint runs straight into its own reflection
# with no dark line between: at 8:12 and 9:24 that morning the foot of the
# "2" was under water, as it had been at 7:12, and the bright run down the
# column was the top two thirds of the "2" and then the same again upside
# down. The reader measured to the bottom of the run and said 1.92 ft; the
# river was at 2.1 and had not moved.
#
# A numeral is NUMERAL_TALL_FT tall and its bottom edge is its foot mark, so a bright
# run that starts where a numeral starts and goes on past its foot is
# numeral plus mirror image, and the surface is the middle of the run. The
# six photos of the day before, with the whole "2" showing, all have three
# or more dark rows under its foot before any reflection begins, and their
# runs are exactly a numeral long. Only looked for where the wall has
# bracketed the surface, and only on wet board, where a numeral stands out.
NUMERAL_TALL_FT = 0.49          # top edge to bottom edge: 12.3 rows on the Truss, the same for all five
MIRROR_PAST_FT = 0.07           # the run must pass the foot mark by this much
MIRROR_CONTRAST = float(os.environ.get("MIRROR_CONTRAST", "30"))   # numeral over wet board, grey levels
MIRROR_WET = 0.35               # board above the numeral no whiter than this, as a fraction of the range
MIRROR_BRIGHT = 0.70            # a row of the run is at least this far from board to numeral


def numeral_and_reflection(image_bytes, cal, min_y, max_y):
    """
    A numeral on wet board running into its own reflection, with the middle
    of the run (the surface) between frame rows min_y and max_y. cal must be
    registered. Returns {"y" (frame row of the surface), "foot" (the
    numeral), "rows" (length of the run)} or None.
    """
    from io import BytesIO
    from PIL import Image

    if not cal or not cal.get("staff_x") or cal.get("staff_top_y") is None:
        return None
    img = Image.open(BytesIO(image_bytes)).convert("RGB")
    W, H = img.size
    x0, x1 = cal["staff_x"]
    p = img.load()
    y_top = max(0, cal["staff_top_y"])
    y_bot = min(H, cal["scan_bottom_y"] or H)

    def white(y):
        return sum(_whiteness(p[x, y]) for x in range(x0, x1)) / float(x1 - x0)

    prof = {y: white(y) for y in range(y_top, y_bot)}
    if len(prof) < 30:
        return None
    _, water_ref, rng = _refs(_smooth3([prof[y] for y in range(y_top, y_bot)]))
    if rng < 40:
        return None
    ppf = cal["px_per_ft"]
    tall = max(4, int(round(NUMERAL_TALL_FT * ppf)))
    past = max(2, int(round(MIRROR_PAST_FT * ppf)))
    for foot in range(int(cal["lowest_mark"]), int(cal["highest_mark"]) + 1):
        # A mark is the first row under its numeral's bottom edge.
        yn = int(math.floor(cal["a"] + cal["b"] * foot - 0.5))  # the numeral's last row
        board_rows = range(yn - 2 * tall + 1, yn - tall - 1)    # between it and the numeral above
        upper = range(yn - tall + 1, yn - tall // 2 + 1)        # its upper half
        if board_rows[0] not in prof or yn + 2 * tall + 4 not in prof:
            continue
        board = statistics.median(prof[y] for y in board_rows)
        bright = sum(sorted((prof[y] for y in upper), reverse=True)[:3]) / 3.0
        if board > water_ref + MIRROR_WET * rng or bright - board < MIRROR_CONTRAST:
            continue                                            # dry board, or no numeral showing
        # As bright as the numeral, not merely brighter than the board:
        # ripples further down are that, for as far as the column goes.
        thr = board + MIRROR_BRIGHT * (bright - board)
        start = next((y for y in range(yn - tall - 1, yn - tall + 4) if prof[y] >= thr), None)
        if start is None:
            continue
        last, miss = start, 0
        for y in range(start + 1, start + 2 * tall + 5):
            if prof[y] >= thr:
                last, miss = y, 0
            else:
                miss += 1
                if miss >= 3:           # a numeral's own thin strokes dim two rows, never three
                    break
        run = last - start + 1
        if run < tall + past or run > 2 * tall + 3:
            continue                    # the numeral alone, or something that is not a mirror image
        # Measured down from the numeral's own top edge, which is the ruler
        # here: half the run below it. (The registration can be a row out,
        # as it was at 9:24, and the numeral is not.) Never below the foot.
        level = max(foot + NUMERAL_TALL_FT - (run / 2.0) / ppf, float(foot))
        surface = cal["a"] + cal["b"] * level
        if min_y <= surface <= max_y:
            return {"y": surface, "foot": foot, "rows": run}
    return None


# A WHOLE NUMERAL WITH WET BOARD UNDER IT (added 2026-11-29, after Max: "it
# says 2.00 and the pic doesn't back that up"). The morning after the storm
# the river had dropped to about 1.75 ft and the board was still dark from
# under the "3" down. The "2" stood whole in it with a quarter foot of wet
# board under its foot, and the reader said 2.00 at 9:24: wet board is as
# dark as water to the whiteness profile, so the bottom edge of the paint is
# a full step with "water" under it, and the numeral's reflection further
# down is the "brightening under the surface" that confirms it. The one rule
# that looks under such a step for more board (on_band_edge) stands down
# when the board above the "2" is wet, because on 2026-11-27 that meant the
# river was AT the "2". It does not mean that on the way back down, and the
# page would have said 2.0 for as long as the board stayed dark.
#
# What the photo shows under the foot of the "2" is eleven rows of tan board,
# a dark bar three rows deep, and then a bright run the width of the board
# and a little longer than a numeral. The flat water mirrors the staff, as
# it did on the morning of the 28th: the tan stretch is board and then the
# same board upside down, the bright run is the "2" upside down, and the
# surface is half way between the bottom edge of the paint and the top edge
# of its mirror image, 1.74 ft. (The dark bar is not the waterline. Taking
# it for one puts the river at 1.56, a quarter foot down in 2.5 hours on a
# flow that fell 2%; the infrared photo of 6:52 had it at 1.82.)
#
# So, for a reading that sits on a numeral's foot mark:
#
#   * the numeral must stand out from the board above it and, by a third of
#     its own whiteness, from what is under it (a dry white board ending on
#     dark water does only the second; the sunlit part of a dry board over
#     its shaded part, mirrored, does neither well enough), its paint must
#     end within two rows of the mark, and the CLEAR_GAP_ROWS rows under
#     that must be dark. In the six photos of 2026-11-27, river at the foot
#     of the "2", the reflection starts within three rows or is too faint
#     to count.
#   * then the first bright row further down starts a run at least 0.6 of a
#     numeral long: the mirror image. The surface is the middle of the gap.
#   * with no mirror image (dark water), the board's own end is looked for
#     the way it is under the band edge (_board_end_below): a drop into the
#     darkest stretch of the column with board all the way down to it.
#
# One photo is what the mirror rule rested on at first, and none the second;
# the synthetic frames in the tests were the rest.
#
# RIPPLED WATER (revised 2026-11-30). The ten daylight photos that followed
# showed what one photo could not. That afternoon the river sat near 1.70 ft
# on a flow that moved 2%, and the page went 2.0, 1.5, 2.0: four photos read
# 2.00 at high confidence and three read 1.44 to 1.52. In all seven the
# water had a ripple on it. The mirror image of the "2" was there, starting
# 15 to 18 rows under the paint as in the flat-water photo, but it was
# dimmer (a third of the way from the wet board to the paint, not a half)
# and it had no end: it ran on into the smeared reflection of the rest of
# the board, far longer than a numeral. The first rule asked for a bright
# run of about a numeral's length, found none, and handed the photo to the
# dark-water rule, which found "the end of the board" in the darkest rows of
# the gap (the mirror image of the fringe under the paint) and put the river
# a quarter foot too low; or that found nothing either and the reading
# stayed on the foot of the "2".
#
#   * the mirror image is now where the column brightens under the gap and
#     stays bright (CLEAR_STAY), brighter than the water either side of the
#     staff (CLEAR_OVER): the staff's own reflection, not glare off the
#     river. How long it stays bright is not asked.
#   * both edges are taken to a fraction of a row, at half height: the
#     bottom edge of the paint and the top edge of the image. The surface is
#     half way. On the ten photos that is 1.66 to 1.74 ft the first day and
#     1.79 the next morning, flow up 12%; the infrared photos between them
#     read 1.68 to 1.82 from the rock.
#   * the dark rows under the paint must be tan (CLEAR_TAN): the colour of
#     wet wood, which water under a white board is not. Without this the
#     gentler test for the image takes the flood of 2026-11-27, river at
#     the foot of the "2" and brightness returning eight rows down, for a
#     mirror. (Colour cannot place the surface: the JPEG keeps it in blocks
#     of sixteen rows. It can say what a stretch of the board is.)
#   * the dark-water rule has still never been right on a real photo. It is
#     kept for water that shows no reflection at all, at low confidence.
#   * a numeral that stands whole over a dark stretch with neither under it
#     is not at the water: its reading stays, at low confidence.
CLEAR_FOOT_FT = (0.10, 0.06)    # a reading this far under / over a foot mark is on it
CLEAR_GAP_ROWS = 4              # dark rows under the paint before anything else counts
CLEAR_WET = 0.35                # wet board under the foot is darker than the paint by this fraction of the paint
CLEAR_DARK = 0.35               # "dark": this far from the board under the foot to the numeral, at most
CLEAR_ONSET = 0.35              # the mirror image is at least this far up the same scale
CLEAR_STAY = (5, 7, 0.20)       # and stays this far up it for this many of this many rows
CLEAR_OVER = 25.0               # and is brighter than the water either side by this many grey levels
CLEAR_SIDE = (8, 10)            # where "either side" is: columns clear of the board, columns wide
CLEAR_TAN = 13.0                # wet board under the paint: red over blue by this many levels
CLEAR_REACH_FT = 0.8            # how far under the foot mark the surface is looked for


def _half_height(v, lo, hi, level, rising):
    """
    Where the profile v crosses `level` between indexes lo and hi, going up
    (rising) or down, to a fraction of a row, with row k spanning k to k + 1
    (so a step between rows k - 1 and k is at k). The lowest such crossing;
    None if there is none.
    """
    for k in range(min(len(v) - 1, hi), max(0, lo), -1):
        a, b = v[k - 1], v[k]
        if (a < level <= b) if rising else (a >= level > b):
            return (k - 0.5) + (level - a) / (b - a)
    return None


def under_a_whole_numeral(image_bytes, cal, px_y):
    """
    px_y is a reading on a numeral's foot mark. If that numeral stands clear
    of the water with wet board under it, where the surface is: {"y" (frame
    row), "foot", "how" ("mirror" or "board"), "rows" (of board showing
    under the foot)}. None when the reading is not on a foot mark, no
    numeral shows there, or nothing under it says the water is lower. cal
    must be registered. See the notes above.
    """
    from io import BytesIO
    from PIL import Image

    if not cal or not cal.get("staff_x") or cal.get("staff_top_y") is None:
        return None
    level = level_at(cal, px_y)
    foot = int(round(level))
    if not (cal["lowest_mark"] <= foot <= cal["highest_mark"]):
        return None
    if not (-CLEAR_FOOT_FT[0] <= level - foot <= CLEAR_FOOT_FT[1]):
        return None
    img = Image.open(BytesIO(image_bytes)).convert("RGB")
    W, H = img.size
    x0, x1 = cal["staff_x"]
    p = img.load()
    y_top = max(0, cal["staff_top_y"])
    y_bot = min(H, cal["scan_bottom_y"] or H)
    if y_bot - y_top < 30:
        return None
    white = [sum(_whiteness(p[x, y]) for x in range(x0, x1)) / float(x1 - x0) for y in range(y_top, y_bot)]
    value = [sum(max(p[x, y]) for x in range(x0, x1)) / float(x1 - x0) for y in range(y_top, y_bot)]
    n = len(white)
    ppf = cal["px_per_ft"]
    tall = max(4, int(round(NUMERAL_TALL_FT * ppf)))
    reach = int(round(CLEAR_REACH_FT * ppf))
    yn = int(math.floor(cal["a"] + cal["b"] * foot - 0.5)) - y_top     # the numeral's last row, as an index
    if yn - 2 * tall + 1 < 0 or yn + 2 * reach + 4 >= n:
        return None
    bright = sum(sorted(white[yn - tall + 1:yn - tall // 2 + 1], reverse=True)[:3]) / 3.0
    above = statistics.median(white[yn - 2 * tall + 1:yn - tall - 1])      # board between it and the numeral above
    under = statistics.median(white[yn + 2:yn + 2 + CLEAR_GAP_ROWS])
    if bright - above < MIRROR_CONTRAST or bright - under < max(MIRROR_CONTRAST, CLEAR_WET * bright):
        return None                         # a dry board (ending on water, or part in shade), or no numeral showing
    paint = under + 0.6 * (bright - under)
    last = next((y for y in range(yn + 2, yn - 3, -1) if white[y] >= paint), None)
    if last is None:
        return None                         # the paint does not end at the mark, give or take two rows
    dark = under + CLEAR_DARK * (bright - under)
    if max(white[last + 2:last + 2 + CLEAR_GAP_ROWS]) > dark:
        return None                         # the paint runs into its reflection: the water is at the foot
    # Wet wood is tan and water under a white board is grey. Dark rows under
    # the paint are board only if they are the colour of board: on
    # 2026-11-27, river at the foot of the "2", the rows under it were as
    # dark and red less blue was -7 to +3; over wet board it is +16 to +27.
    under_rows = range(y_top + last + 3, y_top + last + 3 + CLEAR_GAP_ROWS)     # clear of the paint's own fringe
    count = float(len(under_rows) * (x1 - x0))
    tan = (sum(p[x, y][0] for y in under_rows for x in range(x0, x1))
           - sum(p[x, y][2] for y in under_rows for x in range(x0, x1))) / count
    if tan < CLEAR_TAN:
        return None

    # The mirror image: where the column brightens again under the gap and
    # stays bright, brighter than the water either side. See RIPPLED WATER.
    # Measured against the brightest row of the paint, at its foot: the
    # numeral's upper strokes are thinner in this column and a glare on the
    # mirrored board comes a third of the way up to them (13:32, 11-29).
    peak = max(white[yn - tall + 1:yn + 1])
    onset_at = under + CLEAR_ONSET * (peak - under)
    need, of, stay = CLEAR_STAY
    stay_at = under + stay * (peak - under)
    first = next((y for y in range(last + 2 + CLEAR_GAP_ROWS, min(n - of, last + 2 * reach + 1))
                  if white[y] >= onset_at and sum(1 for v in white[y:y + of] if v >= stay_at) >= need), None)
    if first is not None:
        clear_of, wide = CLEAR_SIDE
        sides = [(x0 - clear_of - wide, x0 - clear_of), (x1 + clear_of, x1 + clear_of + wide)]
        rows = range(y_top + first, min(H, y_top + first + 5))

        def grey(xa, xb):
            return sum(sum(p[x, y]) / 3.0 for y in rows for x in range(xa, xb)) / float(len(rows) * (xb - xa))

        if all(0 <= xa and xb <= W for xa, xb in sides) \
                and grey(x0, x1) - max(grey(xa, xb) for xa, xb in sides) >= CLEAR_OVER:
            before = statistics.median(white[first - 6:first - 1])
            image_level = sum(white[first:first + 5]) / 5.0
            top = _half_height(white, last - 1, last + 3, (bright + under) / 2.0, rising=False)
            bottom = _half_height(white, first - 3, first + 1, (before + image_level) / 2.0, rising=True)
            if bottom is None:
                bottom = float(first)
            if top is not None and bottom - top >= CLEAR_GAP_ROWS + 1:
                return {"y": y_top + (top + bottom) / 2.0, "foot": foot, "how": "mirror",
                        "rows": (bottom - top) / 2.0}
    # No mirror image: dark water under the end of the board.
    found = _board_end_below(value, last + 1, ppf)
    if first is None and found is not None and found[0] - last - 1 >= CLEAR_GAP_ROWS:
        return {"y": y_top + float(found[0]), "foot": foot, "how": "board", "rows": float(found[0] - last - 1)}
    # Neither: the paint ends over a dark stretch that is not the surface
    # the reading on its foot says it is.
    return {"y": None, "foot": foot, "how": "unknown", "rows": None}


# INFRARED WITH ONLY THE STAFF TO GO ON (added 2026-11-28). At dusk, at
# first light and in the dark the camera shoots in infrared, and in infrared
# the board's reflection is nearly as bright as the board with no dark line
# at the surface. The staff's column read on into it in all three infrared
# frames there are: 0.81 and 0.89 ft on a river at 1.01 (2026-11-24 16:04,
# 11-25 07:19) and 0.69 ft on one at 2.15 (11-28 07:12). The third was put
# right by the wall beside the staff, which went under water at 2.2 ft. The
# first two had no such help: at low water the wall is dry to the bottom of
# its reference and has nothing to say, and they were published as they
# stood, at medium confidence.
#
# Three frames are too few to write a rule for the surface from. What they
# do show is when not to lean on the number: an infrared frame whose
# reading the wall has not bracketed is low confidence, so a daylight frame
# of the same steady river outvotes it and it never becomes the baseline.
#
# 2026-11-29: the fourth frame brought the rule (THE ROCK GOES DARK, below),
# and all four now read where the river was. This still holds for an
# infrared frame that rule finds nothing in.
INFRARED_SATURATION = float(os.environ.get("INFRARED_SATURATION", "1.5"))


def is_infrared(image_bytes):
    """
    A frame with no colour in it: the camera's night mode. Mean spread of
    red, green and blue over a thumbnail is 0.2 to 0.8 in the infrared
    frames of both cameras and never under 2.7 in a daylight one.
    """
    from io import BytesIO
    from PIL import Image

    small = Image.open(BytesIO(image_bytes)).convert("RGB").resize((32, 18)).tobytes()
    spread = sum(max(small[i:i + 3]) - min(small[i:i + 3]) for i in range(0, len(small), 3))
    return spread / (len(small) / 3.0) < INFRARED_SATURATION


# THE ROCK GOES DARK (added 2026-11-29). The fourth infrared photo of this
# staff, 2026-11-28 21:24, the first taken in full dark: the river at the
# foot of the "2", and the reader said 6.3 ft. The staff's column had read
# on down the board's reflection to 0.97 ft, as it does in infrared; the
# wall beside it, lit flat by the flash, matched its daylight reference for
# a few rows at the top and no further, which the reader took for a river
# over the "6"; and with "no step on the staff" up there the level came from
# the wall. The gate refused it, and the page sat on the afternoon's number
# for fifteen hours saying a photo had been skipped.
#
# What an infrared photo does show is plainer than either. The flash lights
# the rock and the board; still water sends it away and is black, except
# where it mirrors the board. So the board's column is the one place the
# surface cannot be seen, and the rock right beside it, on both sides, is
# where it can: lit down to the water, dark from there. In all four infrared
# photos the two sides fall by a quarter to a third within a row or two of
# each other, at the surface:
#
#     2026-11-24 16:04   river 1.01 ft   rock goes dark at 0.97   (was read 0.81)
#     2026-11-25 07:19         1.01                        1.01   (0.89)
#     2026-11-28 07:12         2.15                        2.20   (2.12, by the wall)
#     2026-11-28 21:24         2.0                         1.96   (6.27)
#
# Wet rock is darker than dry rock too, and the rock is wet to the same
# height as the board: both sides also fall at the top of the wet band (at
# 3.1 ft in the two photos of the 28th). The surface is always under that,
# and what is under it is black water, where under the band top it is wet
# rock, still lit: 20 to 55 grey levels brighter than the darkest rows
# further down that side, against 0 to 4 under the surface. So the surface
# is the highest place where both sides fall, the board's column falls with
# them (board above, its dimmer reflection below), and the rows under the
# fall are as dark as that side gets. "The lowest fall" was tried first and
# is wrong: with the river higher there is more open water in view, its
# ripples fall on all three columns at once somewhere, and the reader went
# to the bottom of the frame in simulation.
#
# Only in infrared, where there is no sun, sky or brown water to make the
# river brighter than the rock, and only for a camera whose calibration
# names its "sides". Four photos is what this rests on; each new infrared
# photo should be looked at and added to READ_BY_EYE in the tests.
SIDE_FALL = float(os.environ.get("SIDE_FALL", "0.18"))            # each side falls by this fraction of itself
SIDE_FALL_MIN = float(os.environ.get("SIDE_FALL_MIN", "12"))      # and by this many grey levels
SIDE_STAFF_FALL = float(os.environ.get("SIDE_STAFF_FALL", "25"))  # board over its reflection, grey levels
SIDE_APART = 2                                                    # rows the two sides may differ by
SIDE_WATER = float(os.environ.get("SIDE_WATER", "10"))            # water under the fall: this near the darkest rows below


def infrared_surface(image_bytes, cal):
    """
    Frame row of the surface in an infrared frame, from the rock either side
    of the staff going dark, or None when the calibration names no sides or
    no row shows it. cal must be registered to the frame.
    """
    from io import BytesIO
    from PIL import Image

    spec = cal.get("sides")
    if not spec or not cal.get("staff_x") or cal.get("staff_top_y") is None:
        return None
    img = Image.open(BytesIO(image_bytes)).convert("L")
    W, H = img.size
    px = img.load()
    x0, x1 = cal["staff_x"]
    band = max(4, int(round(spec["band"] * cal["kx"])))
    gap = max(1, int(round(spec["gap"] * cal["kx"])))
    if x0 - gap - band < 0 or x1 + 1 + gap + band > W:
        return None
    # From just over the highest numeral down: at the very top of the board
    # the rock has a dark seam on both sides (6.6 to 6.8 ft on the Truss)
    # that looks the same as a surface to this test.
    top = max(0, int(cal["staff_top_y"]), int(cal["a"] + cal["b"] * (cal["highest_mark"] + 0.3)))
    bottom = min(H - 1, int(cal["a"] + cal["b"] * (cal["lowest_mark"] - 1.5)))
    ys = list(range(top, bottom))
    if len(ys) < 20:
        return None

    def column(xa, xb):
        return [sum(px[x, y] for x in range(xa, xb)) / float(xb - xa) for y in ys]

    left = column(x0 - gap - band, x0 - gap)
    right = column(x1 + 1 + gap, x1 + 1 + gap + band)
    board = column(x0, x1 + 1)

    def fall(v, i):
        """Grey levels lost across row i (four rows over it, four under), if that is a fall."""
        above = sum(v[i - 4:i]) / 4.0
        lost = above - sum(v[i + 1:i + 5]) / 4.0
        return lost if lost >= max(SIDE_FALL_MIN, SIDE_FALL * above) else None

    def darkest_under(v, i):
        """The darkest five rows of this side anywhere under row i."""
        return min(sum(v[j:j + 5]) / 5.0 for j in range(i + 2, len(v) - 4))

    found = []
    for i in range(6, len(ys) - 12):
        on_left = fall(left, i)
        if on_left is None:
            continue
        on_right = [f for f in (fall(right, i + d) for d in range(-SIDE_APART, SIDE_APART + 1)) if f is not None]
        if not on_right:
            continue
        if sum(board[i - 6:i - 1]) / 5.0 - sum(board[i + 3:i + 8]) / 5.0 < SIDE_STAFF_FALL:
            continue
        # Under it is water, not wet rock: on one side at least, as dark as
        # that side gets anywhere below. (The other may be mirroring a
        # bright ledge: the left side does at 1 ft.) Under the top of the
        # wet band both sides are 20 to 55 grey levels short of that.
        if min(sum(v[i + 2:i + 7]) / 5.0 - darkest_under(v, i) for v in (left, right)) > SIDE_WATER:
            continue
        found.append((i, on_left + max(on_right)))
    if not found:
        return None
    # The highest stretch of such rows (anything lower is a ripple in open
    # water), and the middle of it by weight of the fall.
    run = [found[0]]
    for item in found[1:]:
        if item[0] - run[-1][0] > 2:
            break
        run.append(item)
    centre = sum(ys[i] * f for i, f in run) / sum(f for _, f in run)
    return {"y": round(centre, 1), "rows": len(run)}


# THE NUMERALS VOUCH FOR THE NUMBER (added 2026-11-30). Every other check on
# a reading goes through the flow, and the morning USGS did not answer, 6.3
# ft went onto the page from a photo in which the "2", "3", "4" and "5" all
# stood in plain sight on the board. A numeral that stands whole in its
# place (its paint brighter than the board above and below it, ending on
# its foot mark) is above the water, so the water is below its foot. When
# two or more stand whole more than NUMERAL_VETO_FT under where a reading
# puts the surface, the reading is wrong whatever produced it, and the frame
# is left unread. Two, because one numeral's worth of bright rows can be
# chance. And only when no numeral stands at or above the reading: the
# marks are a foot apart, so flat water with its surface a quarter or three
# quarters of the way between two of them puts every numeral's mirror image
# on another's place, and numerals under a surface cannot be told from
# those. That leaves it blind to a reading part way up the board. It speaks
# when a reading at or over the top of the board has the board standing dry
# under it, which is the case it is for. And only where numerals show at
# all: on this board, when it is wet or the photo is infrared.
NUMERAL_VETO_FT = float(os.environ.get("NUMERAL_VETO_FT", "0.25"))
NUMERAL_VETO_COUNT = int(os.environ.get("NUMERAL_VETO_COUNT", "2"))


def numerals_standing(image_bytes, cal):
    """Foot marks whose numeral stands whole in its place. cal must be registered to the frame."""
    from io import BytesIO
    from PIL import Image

    if not cal or not cal.get("staff_x") or cal.get("staff_top_y") is None:
        return []
    img = Image.open(BytesIO(image_bytes)).convert("RGB")
    W, H = img.size
    x0, x1 = cal["staff_x"]
    p = img.load()
    y_top = max(0, cal["staff_top_y"])
    y_bot = min(H, cal["scan_bottom_y"] or H)
    white = [sum(_whiteness(p[x, y]) for x in range(x0, x1)) / float(x1 - x0) for y in range(y_top, y_bot)]
    n = len(white)
    tall = max(4, int(round(NUMERAL_TALL_FT * cal["px_per_ft"])))
    standing = []
    for foot in range(int(cal["lowest_mark"]), int(cal["highest_mark"]) + 1):
        yn = int(math.floor(cal["a"] + cal["b"] * foot - 0.5)) - y_top
        if yn - 2 * tall + 1 < 0 or yn + 2 + CLEAR_GAP_ROWS >= n:
            continue
        bright = sum(sorted(white[yn - tall + 1:yn - tall // 2 + 1], reverse=True)[:3]) / 3.0
        above = statistics.median(white[yn - 2 * tall + 1:yn - tall - 1])
        under = statistics.median(white[yn + 2:yn + 2 + CLEAR_GAP_ROWS])
        if bright - above < MIRROR_CONTRAST or bright - under < MIRROR_CONTRAST:
            continue
        paint = under + 0.6 * (bright - under)
        if any(white[y] >= paint for y in range(yn + 2, yn - 3, -1)) and white[yn + 3] < paint:
            standing.append(foot)
    return standing


def numerals_veto(image_bytes, cal, level):
    """The foot marks that say `level` is too high, if they can say so; else []."""
    standing = numerals_standing(image_bytes, cal)
    if any(level - foot <= NUMERAL_VETO_FT for foot in standing):
        return []           # numerals above the reading: those below it may be their mirror images
    return standing if len(standing) >= NUMERAL_VETO_COUNT else []


def staff_edge_near(image_bytes, cal, y, reach):
    """
    The strongest place within `reach` rows of frame row y where the staff's
    column goes from paint to dark (two rows against the two under them, by
    WALL_WET_EDGE grey levels or more), as a frame row to a fraction, at
    half height; None if there is none. cal must be registered. See THE
    WALL IS STILL ROCK UNDER IT.
    """
    from io import BytesIO
    from PIL import Image

    if not cal or not cal.get("staff_x"):
        return None
    img = Image.open(BytesIO(image_bytes)).convert("RGB")
    W, H = img.size
    x0, x1 = cal["staff_x"]
    p = img.load()
    lo = max(2, int(math.floor(y - reach)))
    hi = min(H - 2, int(math.ceil(y + reach)))
    if hi - lo < 2:
        return None
    top = lo - 2
    white = [sum(_whiteness(p[x, r]) for x in range(x0, x1)) / float(x1 - x0) for r in range(top, hi + 2)]
    best = None
    for k in range(lo - top, hi - top + 1):
        fall = (white[k - 2] + white[k - 1]) / 2.0 - (white[k] + white[k + 1]) / 2.0
        if fall >= WALL_WET_EDGE and (best is None or fall > best[0]):
            best = (fall, k)
    if best is None:
        return None
    k = best[1]
    over, under = max(white[k - 2], white[k - 1]), min(white[k], white[k + 1])
    at = _half_height(white, k - 2, k + 1, (over + under) / 2.0, rising=False)
    return top + (at if at is not None else float(k))


def _read_staff(image_bytes, cal, frame):
    """
    The staff's column: registration, waterline, the wall as a check on it.
    Raises ValueError when the frame cannot be read this way.
    """
    base = cal
    dy, corr = register_frame(image_bytes, cal)
    partial_rows = None
    wall_rows = None            # set when the frame is registered on the wall, not the staff
    mismatch = None
    if corr is not None:
        if corr < cal["min_corr"]:
            mismatch = (f"frame does not match the calibrated view "
                        f"(correlation {corr:.2f} at shift {dy:+.0f} px)")
            upper = register_upper(image_bytes, cal)
            if upper is not None:
                dy, corr, partial_rows = upper
                log.info("    registered on the top %d reference rows only: shift %+.0f px, "
                         "correlation %.2f", partial_rows, dy, corr)
            else:
                # A wet board does not look like its dry reference. The
                # rock beside it still looks like rock: see REGISTERING ON
                # THE WALL.
                by_wall = register_by_wall(image_bytes, cal)
                if by_wall is None:
                    raise ValueError(mismatch)
                dy, wall_rows = by_wall
                log.info("    the staff does not match its dry reference (correlation %.2f) but %d rows "
                         "of the wall beside it match theirs: registered on the wall, shift %+.0f px",
                         corr, wall_rows, dy)
        else:
            log.info("    registered: shift %+.0f px, correlation %.2f", dy, corr)
    cal = shift_calibration(cal, dy)

    floor = cal["lowest_mark"] - 1.0
    ceiling = cal["highest_mark"] + 0.5
    px_y, px_detail, px_q, flags = detect_waterline(image_bytes, cal)
    first_error = None if px_y is not None else px_detail

    # The wall beside the staff: water cannot be where it is visibly dry.
    wall = wall_dry_extent(image_bytes, cal)
    wall_used = None
    infrared = is_infrared(image_bytes)
    beside = infrared_surface(image_bytes, cal) if infrared else None
    if beside is not None:
        # In infrared the board runs into its own reflection and the wall
        # does not look like its daylight self; the rock right beside the
        # board shows the surface. See THE ROCK GOES DARK.
        first = "nothing" if px_y is None else f"{level_at(cal, px_y):.2f} ft"
        log.info("    infrared: the rock either side of the staff goes dark at %.2f ft "
                 "(the staff's own column said %s)", level_at(cal, beside["y"]), first)
        px_y, px_q = beside["y"], 0.30
        px_detail = (f"infrared: the rock on both sides of the staff goes dark here, which is the "
                     f"surface; the staff's own column, reading into its reflection, said {first}")
        flags = {"reflection": False, "band": False, "under_band": False, "sides": True}
        wall_used = "sides"
    # When the wall stops well above where it does at low water, the surface
    # is just under where it stops: read the staff in that stretch. See THE
    # WALL FROM THE OTHER SIDE.
    elif (wall is not None and not wall["to_limit"]
            and wall["dry_to_y"] <= (cal["wall"]["rows"][1] - WALL_HIGH_ROWS) * cal["ky"] + dy):
        ppf = cal["px_per_ft"]
        top_y = wall["dry_to_y"] - WALL_TOL_FT * ppf
        reach_y = wall["dry_to_y"] + WALL_REACH_FT * ppf
        bottom_y = min(reach_y, wall["faint_to_y"] + WALL_FAINT_FT * ppf)
        first = "nothing" if px_y is None else f"{level_at(cal, px_y):.2f} ft"
        mirror = numeral_and_reflection(image_bytes, cal, top_y, bottom_y)
        y3, d3, q3, f3 = detect_waterline(image_bytes, cal, highest=True, min_y=top_y, max_y=bottom_y)
        if mirror is not None:
            log.info("    the %d ft numeral runs %d rows into its own reflection: the surface is the "
                     "middle of the run, %.2f ft (the staff's own steps said %s)", mirror["foot"],
                     mirror["rows"], level_at(cal, mirror["y"]),
                     "nothing" if y3 is None else f"{level_at(cal, y3):.2f} ft")
            px_y, px_q = mirror["y"], 0.30
            px_detail = (f"the {mirror['foot']} ft numeral and its reflection make one bright run of "
                         f"{mirror['rows']} rows on the wet board; the surface is the middle of it")
            flags = {"reflection": True, "band": False, "under_band": False, "mirror": True}
            wall_used = "bracket"
        elif y3 is not None:
            if px_y is None or abs(y3 - px_y) > 1.5:
                log.info("    staff read %s, but the wall beside it goes under water between %.2f "
                         "and %.2f ft — reading the staff there: %.2f ft", first,
                         level_at(cal, top_y), level_at(cal, bottom_y), level_at(cal, y3))
                d3 = f"{d3}; first read {first}, which the wall beside the staff rules out"
                wall_used = "bracket"
            else:
                wall_used = "agrees"
            px_y, px_q, px_detail, flags = y3, q3, d3, f3
        elif infrared:
            # NEVER THE WALL ALONE IN INFRARED (added 2026-11-30). The wall
            # is compared with its daylight self. On 2026-11-29 21:24, rain
            # in the flash and a bright blur over the rock right of the
            # staff, it "went under water" at 6.3 ft with the river at 1.7
            # and nothing on the staff to agree with it, and the page said
            # 6.3. With a step on the staff inside the stretch the wall
            # names, the wall is believed (above); without one, what is left
            # is the staff's own column, which in infrared can run into its
            # reflection: a low-confidence reading.
            if px_y is not None:
                log.info("    infrared: the wall beside the staff seems to go under water between "
                         "%.2f and %.2f ft, but the staff shows no step there and the rock beside "
                         "it shows no surface — keeping the staff's own column, %s, at low confidence",
                         level_at(cal, top_y), level_at(cal, bottom_y), first)
                px_q = min(px_q, 0.25)
                px_detail = (f"{px_detail}; infrared with the rock beside the staff unreadable "
                             f"(rain or glare in the flash): the staff's own column alone")
                wall_used = "infrared"
        elif px_y is None or not (top_y <= px_y <= bottom_y):
            log.info("    staff read %s, but the wall beside it goes under water between %.2f and "
                     "%.2f ft and the staff shows no step there — taking the level from the wall",
                     first, level_at(cal, top_y), level_at(cal, bottom_y))
            px_y = max(wall["faint_to_y"], wall["dry_to_y"] + 1.0)
            px_q = 0.25
            px_detail = (f"no step on the staff where the rock wall beside it goes under water "
                         f"(first read {first}); level taken from the wall — an estimate")
            flags = {"reflection": False, "band": False, "under_band": False, "wall": True}
            wall_used = "estimate"
    if px_y is None:
        raise ValueError(f"pixel waterline unavailable: {first_error}")
    if wall_used is None and wall is not None and px_y < wall["dry_to_y"] - WALL_TOL_FT * cal["px_per_ft"]:
        claimed = level_at(cal, px_y)
        dry_level = level_at(cal, wall["dry_to_y"])
        floor_y = wall["dry_to_y"] - WALL_TOL_FT * cal["px_per_ft"]
        y2, d2, q2, f2 = detect_waterline(image_bytes, cal, min_y=floor_y)
        reach = None if wall["to_limit"] else wall["dry_to_y"] + WALL_REACH_FT * cal["px_per_ft"]
        if y2 is not None and (reach is None or y2 <= reach):
            log.info("    staff read %.2f ft, but the wall beside it is dry down to %.2f ft — "
                     "reading the staff below that", claimed, dry_level)
            px_y, px_q = y2, q2
            px_detail = f"{d2}; first read {claimed:.2f} ft, where the wall beside the staff is dry"
            flags = dict(f2, under_band=True)
            wall_used = "floor"
        elif not wall["to_limit"]:
            # Nothing on the staff marks the surface (a wet band runs
            # into the water). The wall does: the surface is just under
            # the last row that is still rock.
            log.info("    staff read %.2f ft, but the wall beside it is dry down to %.2f ft and the "
                     "staff shows no surface below — taking the level from the wall", claimed, dry_level)
            px_y = wall["dry_to_y"] + WALL_FOOT_FT * cal["px_per_ft"]
            px_q = 0.25
            px_detail = (f"the staff is a wet band with no surface in it (first read {claimed:.2f} ft); "
                         f"level taken from where the rock wall beside it stops being dry — an estimate")
            flags = {"reflection": False, "band": False, "under_band": True, "wall": True}
            wall_used = "estimate"
        else:
            raise ValueError(f"the staff reads {claimed:.2f} ft where the wall beside it is dry "
                             f"(to {dry_level:.2f} ft or lower), and shows no surface below that")

    # Rock, wet or dry, is not water: see THE WALL IS STILL ROCK UNDER IT.
    ppf = cal["px_per_ft"]
    if (not infrared and wall is not None and not flags.get("sides")
            and wall["faint_to_y"] <= (cal["wall"]["rows"][1] - WALL_HIGH_ROWS) * cal["ky"] + dy
            and wall["faint_rows"] >= WALL_WET_FT * ppf and wall["faint_match"] >= WALL_WET
            and wall["faint_to_y"] - px_y >= WALL_WET_FT * ppf):
        claimed = level_at(cal, px_y)
        about = wall["faint_to_y"] + WALL_WET_FOOT_FT * ppf
        edge = staff_edge_near(image_bytes, cal, about, WALL_WET_EDGE_FT * ppf)
        if edge is not None and edge > px_y + 0.5 * WALL_WET_FT * ppf:
            log.info("    staff read %.2f ft, but the wall beside it is still rock, wet, down to %.2f ft, "
                     "and the staff's paint goes dark at %.2f ft: that is the surface", claimed,
                     level_at(cal, wall["faint_to_y"]), level_at(cal, edge))
            px_y, px_q = edge, 0.30
            px_detail = (f"the rock wall beside the staff is wet rock, not water, down to "
                         f"{level_at(cal, wall['faint_to_y']):.2f} ft, and the staff's paint goes dark just "
                         f"under that (first read {claimed:.2f} ft, the end of the dry board)")
            flags = {"reflection": False, "band": False, "under_band": True, "wet_wall": True}
            wall_used = "wet"
        else:
            log.info("    staff read %.2f ft, but the wall beside it is still rock, wet, down to %.2f ft "
                     "and the staff shows no edge there — taking the level from the wall", claimed,
                     level_at(cal, wall["faint_to_y"]))
            px_y, px_q = about, 0.25
            px_detail = (f"the rock wall beside the staff is wet rock, not water, down to "
                         f"{level_at(cal, wall['faint_to_y']):.2f} ft (first read {claimed:.2f} ft, the end "
                         f"of the dry board); level taken from where the wall goes under — an estimate")
            flags = {"reflection": False, "band": False, "under_band": True, "wall": True, "wet_wall": True}
            wall_used = "estimate"

    # A step on a numeral's foot mark is where its paint ends. With wet
    # board under it the water is lower: see A WHOLE NUMERAL WITH WET BOARD
    # UNDER IT.
    if not infrared and not (flags.get("wall") or flags.get("mirror") or flags.get("band")
                             or flags.get("wet_wall")):
        clear = under_a_whole_numeral(image_bytes, cal, px_y)
        if clear is not None and clear["y"] is not None and wall is not None and not wall["to_limit"] \
                and clear["y"] > wall["dry_to_y"] + WALL_REACH_FT * cal["px_per_ft"]:
            clear = None            # further under the dry wall than a surface is believed
        if clear is not None and clear["y"] is None:
            log.info("    staff read %.2f ft, the foot of the %d, but that numeral stands over a dark "
                     "stretch with no mirror image and no end of the board under it: kept, at low "
                     "confidence", level_at(cal, px_y), clear["foot"])
            px_q = min(px_q, 0.25)
            px_detail = (f"{px_detail}; the {clear['foot']} ft numeral stands whole over a dark stretch that "
                         f"shows neither its mirror image nor the end of the board: the surface may be lower")
            flags = dict(flags, unsure=True)
        elif clear is not None:
            claimed = level_at(cal, px_y)
            log.info("    staff read %.2f ft, the foot of the %d, but that numeral stands clear of the water "
                     "with %.1f rows of wet board under it (%s): %.2f ft", claimed, clear["foot"],
                     clear["rows"], clear["how"], level_at(cal, clear["y"]))
            px_y = clear["y"]
            if clear["how"] == "mirror":
                px_q = 0.30
                px_detail = (f"the {clear['foot']} ft numeral stands whole over wet board and its mirror image; "
                             f"the surface is half way between them (the step at its foot read {claimed:.2f} ft)")
            else:
                px_q = 0.25         # never yet right on a real photo: see RIPPLED WATER
                px_detail = (f"the {clear['foot']} ft numeral stands whole over wet board that ends on dark "
                             f"water (the step at its foot read {claimed:.2f} ft)")
            flags = {"reflection": clear["how"] == "mirror", "band": False, "under_band": True, "clear": True,
                     "unsure": clear["how"] != "mirror"}
            wall_used = wall_used or "clear"
    px_level = level_at(cal, px_y)
    if not (floor <= px_level <= ceiling):
        raise ValueError(f"pixel level {px_level:.2f} outside {floor:.1f}..{ceiling:.1f} "
                         f"— {px_detail}")
    standing = numerals_veto(image_bytes, cal, px_level)
    if standing:
        # See THE NUMERALS VOUCH FOR THE NUMBER.
        raise ValueError(f"read {px_level:.2f} ft, but the {', '.join(str(f) for f in standing)} ft numerals "
                         f"stand whole on the board below that — {px_detail}")

    if partial_rows is not None:
        # Only water over the lower reference rows excuses their not
        # matching. If the surface found is below them, they were dry
        # and should have matched: glare, or something in the way.
        ref_bottom = cal["ref_rows"][1] * cal["ky"] + dy
        if px_y > ref_bottom + 0.25 * cal["px_per_ft"]:
            # ... or a wet board over them, which the wall can vouch for.
            by_wall = register_by_wall(image_bytes, base)
            if by_wall is None or abs(by_wall[0] - dy) > 2.0 * cal["ky"]:
                raise ValueError(f"{mismatch}; its top {partial_rows} rows match but the waterline "
                                 f"found at row {px_y:.0f} ({px_level:.2f} ft) is below the "
                                 f"reference rows, so high water does not explain it")
            wall_rows = by_wall[1]

    if (wall_rows is not None and wall_used is None and not flags.get("wall")
            and (flags.get("band") or px_q < 0.20)):
        # Registered on the wall because the staff does not look like its
        # reference: that is a wet board when the staff then reads cleanly
        # or the wall puts the water in the same place, and glare or shadow
        # on the staff when neither is so.
        raise ValueError(f"{mismatch}; the wall beside the staff matches, but the staff gives "
                         f"no clear waterline ({px_detail})")

    if flags.get("band") or flags.get("wall") or flags.get("unsure"):
        conf = "low"
    elif flags.get("sides") and (partial_rows is not None or wall_rows is not None):
        # The rock shows which row the surface is on; what level that row
        # is depends on the registration, and this one is not the staff's
        # own full reference. (A simulated wet board at dusk registered
        # twelve rows out and read half a foot low.)
        conf = "low"
    elif partial_rows is not None or wall_rows is not None:
        # Read, but on a shorter registration than the calibration was
        # validated with, or on the wall's.
        conf = "medium" if px_q >= 0.20 else "low"
    elif px_q >= 0.42 and flags.get("reflection") and (corr is None or corr >= 0.88):
        conf = "high"
    elif px_q >= 0.20:
        conf = "medium"
    else:
        conf = "low"
    if infrared and wall_used not in ("bracket", "agrees", "sides") and conf != "low":
        # See INFRARED WITH ONLY THE STAFF TO GO ON.
        conf = "low"
        px_detail = f"{px_detail}; infrared, and neither the rock nor the wall beside the staff brackets it"
    return {
        "level": round(max(px_level, 0.0), 2),
        "method": "pixels",
        "confidence": conf,
        "infrared": infrared,
        "notes": f"waterline from the pixel profile at row {px_y:.0f} ({px_detail})",
        "pixel_level": round(px_level, 2),
        "pixel_waterline_y": round(px_y, 1),
        "pixel_detail": px_detail,
        "pixel_quality": round(px_q, 2),
        "reflection": bool(flags.get("reflection")),
        "wet_band": bool(flags.get("band")),
        "under_wet_band": bool(flags.get("under_band")),
        "wall_dry_level": round(level_at(cal, wall["dry_to_y"]), 2) if wall else None,
        "wall_used": wall_used,
        "registration_shift": round(dy, 1),
        "registration_corr": round(corr, 3) if corr is not None else None,
        "registration_rows": partial_rows,
        "registered_on_wall_rows": wall_rows,
        "registration_side": cal.get("side", 0),
        "registration_side_measured": cal.get("side_measured"),
        "frame": list(frame),
    }


def _read_wall_only(image_bytes, cal, frame, why):
    """
    A reading from the wall alone, for a frame whose staff could not be read
    (why says why), or None when the wall has nothing to offer: it does not
    match its reference, or the level it gives is below WALL_ONLY_MIN_FT.
    Always low confidence: it is an estimate, and says so in the notes.
    """
    est = wall_level(image_bytes, cal)
    if est is None or est["level"] < WALL_ONLY_MIN_FT:
        return None
    base = dict(cal, a=cal["a"] - cal.get("shift", 0.0), shift=0.0)
    staff_top = level_at(base, cal["staff_top_y"] - cal.get("shift", 0.0)) if cal.get("staff_top_y") is not None else None
    over = staff_top is not None and est["level"] >= staff_top - 0.1
    detail = (f"{'the water is over the top of the staff; ' if over else 'the staff could not be read; '}"
              f"level estimated from where the rock wall stops matching its dry reference "
              f"({est['rows']} rows of wall matched)")
    return {
        "level": round(est["level"], 2),
        "method": "wall",
        "confidence": "low",
        "notes": detail,
        "pixel_level": round(est["level"], 2),
        "pixel_waterline_y": round(est["y"], 1),
        "pixel_detail": detail,
        "pixel_quality": 0.2,
        "reflection": False,
        "wet_band": False,
        "under_wet_band": False,
        "wall_dry_level": round(est["level"], 2),
        "wall_used": "only",
        "over_staff": bool(over),
        "staff_error": why[:200],
        "registration_shift": round(est["shift"], 1),
        "registration_corr": None,
        "registration_rows": None,
        "frame": list(frame),
    }


def read_one(image_bytes, camera=None):
    """
    Read one photo. Returns a dict with the chosen level, how it was chosen,
    and everything that went into it, so a bad day is diagnosable.

    Calibrated camera: the frame is registered to the calibration frame, the
    waterline comes from the pixel profile and the level from the
    calibration. That is the answer; the model is not asked. A frame that
    does not match the calibrated view, or whose column has no readable
    step, raises ValueError and is skipped by read_consensus. It is not
    handed to the model: on this camera the model's readings have been off
    by a foot or more either way (5.25, 0.25 and -1.35 ft on the primary
    camera in early November 2026), and a wrong number at low confidence
    still moves the weighted median.

    Uncalibrated camera: locate + read + geometry, as before.
    """
    frame = image_size(image_bytes)
    cal = calibration_for(camera, frame)

    # ---- pixel path (calibrated cameras) ----
    if cal is not None:
        # Sideways first, by the board's own edge. Only the staff is read
        # that way: with the board under water there is no edge to find,
        # what is found is in its reflection, and the wall alone has its
        # own sideways search.
        on_staff = register_sideways(image_bytes, cal)
        if on_staff.get("side"):
            log.info("    the staff is %+.1f columns from where it has been read: reading %+d over",
                     on_staff["side_measured"], on_staff["side"])
        try:
            return _read_staff(image_bytes, on_staff, frame)
        except ValueError as e:
            from_wall = _read_wall_only(image_bytes, cal, frame, str(e))
            if from_wall is None:
                raise
            # The wall alone is not believed over numerals in plain sight
            # either (THE NUMERALS VOUCH FOR THE NUMBER), where the board
            # still registers well enough to say which rows are theirs.
            dy, corr = register_frame(image_bytes, on_staff)
            if corr is not None and corr >= on_staff["min_corr"]:
                standing = numerals_veto(image_bytes, shift_calibration(on_staff, dy), from_wall["level"])
                if standing:
                    raise ValueError(f"{e}; the wall alone would say {from_wall['level']:.2f} ft, with the "
                                     f"{', '.join(str(f) for f in standing)} ft numerals standing whole below that")
            log.info("    staff not read (%s) — level taken from the rock wall: %.2f ft",
                     str(e)[:90], from_wall["level"])
            return from_wall

    # ---- model path (uncalibrated cameras) ----
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise ValueError("camera has no calibration, and no ANTHROPIC_API_KEY is set to read it with")
    box = None
    try:
        box = locate_staff(image_bytes)
    except Exception as e:
        log.warning("    locate pass failed (%s) — reading the full frame", e)

    crop_bytes, w, h, scale, origin, frame = crop_and_enlarge(image_bytes, box)
    system = READ_PROMPT_TEMPLATE.format(w=w, h=h)
    result = _ask(system, READ_USER_PROMPT, crop_bytes)

    if box is not None and not result.get("marks"):
        log.info("    crop showed no marks — retrying on the full frame")
        box = None
        crop_bytes, w, h, scale, origin, frame = crop_and_enlarge(image_bytes, None)
        system = READ_PROMPT_TEMPLATE.format(w=w, h=h)
        result = _ask(system, READ_USER_PROMPT, crop_bytes)

    model_level = result.get("level")
    try:
        model_level = float(model_level) if model_level is not None else None
    except (TypeError, ValueError):
        model_level = None

    geom_level, px_per_ft, reason = level_from_geometry(
        result.get("marks"), result.get("waterline_y"))

    conf = str(result.get("confidence", "")).strip().lower() or "unknown"
    n_marks = len([m for m in (result.get("marks") or []) if isinstance(m, dict)])
    lowest_mark = None
    try:
        lowest_mark = min(float(m["value"]) for m in result.get("marks") or [] if isinstance(m, dict))
    except (ValueError, KeyError, TypeError):
        pass

    if geom_level is not None and 0.0 <= geom_level <= 6.5:
        level, method = geom_level, "geometry"
        if n_marks < 3:
            conf = "low"
        if lowest_mark is not None and lowest_mark - geom_level > 1.6:
            conf = "low"
        if model_level is not None and abs(model_level - geom_level) > 0.4:
            conf = "low" if conf == "high" else conf
    elif model_level is not None:
        level, method = model_level, "model"
        conf = "low"
    else:
        raise ValueError(f"no usable level in response: {result!r}")

    return {
        "level": round(max(level, 0.0), 2),
        "method": method,
        "confidence": conf,
        "notes": result.get("notes", ""),
        "model_level": model_level,
        "geometry_level": round(geom_level, 2) if geom_level is not None else None,
        "px_per_ft": round(px_per_ft, 1) if px_per_ft else None,
        "geometry_note": reason,
        "marks": result.get("marks"),
        "waterline_y": result.get("waterline_y"),
        "crop_box": [round(v) for v in box] if box else None,
        "crop_scale": round(scale, 2),
        "frame": list(frame),
    }


# -- Consensus logic ----------------------------------------------------------

def round_tenth(x):
    return round(round(x / 0.1) * 0.1, 2)


def confidence_from_spread(spread, n):
    if n < 2:
        return "low"
    if spread <= 0.15:
        return "high"
    if spread <= 0.35:
        return "medium"
    return "low"


MIN_KEPT = int(os.environ.get("MIN_KEPT", "2"))

# A change bigger than JUMP_FT from the last trusted reading, without the
# USGS flow having moved JUMP_FLOW_FRACTION the same way, is not published
# (see check_plausibility).
JUMP_FT = float(os.environ.get("JUMP_FT", "0.5"))
# Bumped when readings stop being comparable with the previous run's (a
# new detector, a new calibration). The jump check only compares like with
# like; the first run after a bump is never flagged against the old reader.
# 3: 2026-11-14, foot rows moved 0.25 ft down to the line under each numeral.
# 4: 2026-11-14, both cameras anchored to a 1.0 ft reading by eye, and the
#    surface refined to the bright-to-dark edge at the water.
READER_VERSION = 4
JUMP_FLOW_FRACTION = float(os.environ.get("JUMP_FLOW_FRACTION", "0.25"))

# The staff is watched by two cameras: 865509053179515, the original, and
# 016578004123334, the Truss (from 2026-11-14). The primary is the one the
# published number comes from while it delivers MIN_KEPT frames a run; the
# other calibrated camera is read and recorded every run and takes over when
# it does not.
PRIMARY_CAMERA = os.environ.get("PRIMARY_CAMERA", "865509053179515").strip()

# Cameras under SOURCE_PREFIX that are not at Husum at all. The scraper files
# every camera in the Reveal account under tactacam/Husum/, and 016578000423746
# is the Trout Creek camera: a different river, a different staff. Until
# 2026-11-14 the reader modelled it every run as a "second Husum camera that
# reads half a foot high". Its frames are not read.
IGNORE_CAMERAS = {c.strip() for c in os.environ.get("IGNORE_CAMERAS", "016578000423746").split(",") if c.strip()}

CONF_WEIGHT = {"high": 3, "medium": 2, "low": 1}


def weighted_median(pairs):
    """
    pairs: [(value, weight)]. Median of the values under integer weights.
    When the weight splits exactly in half (two lows against one medium, say)
    the lower and upper medians differ and their mean is returned.
    """
    pairs = sorted(pairs)
    total = sum(w for _, w in pairs)
    lower = upper = None
    acc = 0
    for v, w in pairs:
        acc += w
        if lower is None and acc * 2 >= total:
            lower = v
        if acc * 2 > total:
            upper = v
            break
    if upper is None:
        upper = pairs[-1][0]
    return (lower + upper) / 2


def read_consensus(image_list):
    """
    Read each image independently and reduce to one number plus an error bar.

    The published level is a confidence-weighted median (high=3, medium=2,
    low=1) over the primary camera's frames. Nothing is discarded, but a clean
    midday frame outvotes a pre-dawn guess. The spread is taken over the
    medium-or-better frames when there are at least two, otherwise over all,
    so a single bad frame does not paint the whole day as uncertain.

    Every sample is recorded with camera id, method, both levels, scale, the
    marks and waterline the model reported, and the crop box, so any bad day
    can be traced to the step that went wrong.
    """
    samples = []
    skipped = []

    for key, ts in image_list:
        filename = key.split("/")[-1]
        try:
            r = read_one(fetch_image_bytes(key), camera_id(key))
            sample = {
                "file": filename,
                "key": key,
                "camera": camera_id(key),
                "taken": ts.isoformat() if ts else None,
            }
            sample.update(r)
            samples.append(sample)
            log.info("  %s -> %.2f ft (%s, %s%s)", filename, r["level"], r["confidence"],
                     r["method"],
                     f", {r['px_per_ft']} px/ft" if r.get("px_per_ft") else "")
        except Exception as e:
            log.warning("  %s -> skipped: %s", filename, e)
            skipped.append((filename, str(e)))

    if not samples:
        why = f" (newest: {skipped[0][1]})" if skipped else ""
        raise RuntimeError(f"No valid readings obtained from any image{why}")

    by_camera = {}
    for smp in samples:
        by_camera.setdefault(smp["camera"], []).append(smp)
    if len(by_camera) > 1:
        log.info("Per-camera medians: %s",
                 {c: round(statistics.median(x["level"] for x in v), 2)
                  for c, v in by_camera.items()})

    # Only calibrated cameras (method "pixels") can reach the published
    # number. An uncalibrated camera is read by the model and recorded so a
    # bad day is diagnosable, but its readings are not comparable: five of
    # them put 1.2 ft on the page the day the Truss went in, on a river at 0.9.
    primary = [smp for smp in samples if smp["camera"] == PRIMARY_CAMERA]
    calibrated = [smp for smp in samples if smp["method"] in ("pixels", "wall")]
    used_primary = len(primary) >= MIN_KEPT
    if used_primary:
        counted = primary
        counted_camera = PRIMARY_CAMERA
    elif calibrated:
        counted = calibrated
        counted_camera = ",".join(sorted({smp["camera"] for smp in calibrated}))
        log.warning("Only %d usable frame(s) from primary camera %s — counting %d frame(s) "
                    "from calibrated camera(s) %s.", len(primary), PRIMARY_CAMERA,
                    len(calibrated), counted_camera)
    else:
        raise RuntimeError(
            f"no usable frames from a calibrated camera "
            f"({len(samples)} model-read frame(s) from other cameras are not published)")

    counted = sorted(counted, key=lambda x: x["level"])
    weighted = [(x["level"], CONF_WEIGHT.get(x["confidence"], 1)) for x in counted]
    median = round_tenth(weighted_median(weighted))

    good = [x for x in counted if x["confidence"] in ("high", "medium")]
    basis = good if len(good) >= 2 else counted
    levels = [x["level"] for x in basis]
    spread = round(max(levels) - min(levels), 2)

    # The frame the close-up is drawn from: the newest one that shows the
    # published number (rounds to it), so the picture beside the number is
    # the latest photo whenever the latest photo agrees. Otherwise the
    # nearest frame, newest first among equals.
    newest_first = sorted(counted, key=lambda x: x.get("taken") or "", reverse=True)
    agreeing = [x for x in newest_first if abs(x["level"] - median) <= 0.05 + 1e-9]
    closest = agreeing[0] if agreeing else min(
        newest_first, key=lambda x: (abs(x["level"] - median),
                                     -CONF_WEIGHT.get(x["confidence"], 1)))

    # A single frame has no spread to judge by. From a calibrated camera it
    # is still a measurement (0.06 ft RMS against the flow record for
    # medium-or-better frames), so it carries its own confidence, capped at
    # medium; with a run per new photo, one frame is the usual case.
    if len(basis) >= 2:
        confidence = confidence_from_spread(spread, len(basis))
    elif counted[0]["method"] == "pixels" and counted[0]["confidence"] in ("high", "medium"):
        confidence = "medium"
    else:
        confidence = "low"

    log.info("Counted %d/%d (%s): %s -> weighted median %.1f ft (spread %.2f over %d)",
             len(counted), len(samples),
             "primary" if used_primary else f"calibrated: {counted_camera}",
             [(x["level"], x["confidence"][0]) for x in counted], median, spread, len(basis))

    return {
        "level": median,
        "readings": [x["level"] for x in counted],
        "samples": samples,
        "cameras": sorted(by_camera),
        "counted_camera": counted_camera,
        "low": round_tenth(min(levels)),
        "high": round_tenth(max(levels)),
        "spread": spread,
        "confidence": confidence,
        "notes": closest["notes"],
        # The frame that best represents the published number; the close-up
        # is drawn from it.
        "closest": closest,
    }


def reader_summary(result):
    """
    One plain sentence for the page about where the number came from. The
    technical detail stays in "notes" and "samples" for diagnosis.
    """
    counted = [s for s in result["samples"]
               if s["camera"] in result["counted_camera"].split(",")]
    n = len(result["readings"])
    taken = sorted(s["taken"] for s in counted if s.get("taken"))
    span = ""
    if taken:
        try:
            t0, t1 = datetime.fromisoformat(taken[0]), datetime.fromisoformat(taken[-1])
            clock = "%-I:%M %p"
            if t0 == t1:
                span = f" taken {t1.strftime('%b %-d')} at {t1.strftime(clock)}"
            elif t0.date() == t1.date():
                span = (f" taken {t1.strftime('%b %-d')}, "
                        f"{t0.strftime(clock)} to {t1.strftime(clock)}")
            else:
                span = f" taken {t0.strftime('%b %-d')} to {t1.strftime('%b %-d')}"
        except ValueError:
            pass
    text = f"Read from {n} photo{'s' if n != 1 else ''}{span}."
    if result["spread"] >= 0.15:
        text += f" The readings ranged {result['low']:.1f} to {result['high']:.1f} ft."
    return text


# -- Cross-check --------------------------------------------------------------

# THE FLOW MUST NOT GO DARK (added 2026-12-02). Every check on a reading
# that is not in the photo goes through the flow, and on 2026-12-01 at 2:24
# PM USGS answered 4,830 cfs for a river at 1,170, then gave no usable value
# for eighteen hours (it filled the gap in afterwards). The kept flow ran
# out after USGS_KEEP_H, and from then until 9 the next morning no rule that
# needs a flow could speak: a photo read 3.0 ft on a river that had dropped
# to 2.4 and nothing questioned it. Three changes:
#
#   * the newest value is the newest VALID one in the answer (the last entry
#     can be a missing-data marker while good ones stand before it), it has
#     to be under USGS_FRESH_H old, and it has to sit within USGS_SPIKE of
#     the median of the two hours before it. The fastest hour of the largest
#     storms on record here is a 17% rise; four times the flow in fifteen
#     minutes is the telemetry, not the river.
#   * when USGS has nothing and the kept flow has run out, the flow is the
#     Northwest River Forecast Center's forecast for the same gauge (NWS
#     location UNDW1), which is a model and needs no telemetry. On the
#     morning this was written it had 918 cfs for 10 AM against USGS's 962
#     at 9. It is marked as a forecast: good for "has the river moved, and
#     which way", too loose for the steady rule's 5% and never a baseline.
#   * with no flow from anywhere, a reading is still published (the page
#     must not freeze for want of USGS) but at low confidence: nothing but
#     the photo stands behind it.
USGS_FRESH_H = float(os.environ.get("USGS_FRESH_H", "3"))      # USGS posts hourly, often an hour behind
USGS_SPIKE = float(os.environ.get("USGS_SPIKE", "0.5"))
FORECAST_GAUGE = os.environ.get("FORECAST_GAUGE", "UNDW1")
FORECAST_MAX_AGE_H = float(os.environ.get("FORECAST_MAX_AGE_H", "36"))
FORECAST_REACH_H = float(os.environ.get("FORECAST_REACH_H", "6"))


def _when(text):
    """A timestamp from USGS or the Weather Service as an aware datetime, or None."""
    try:
        t = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else pytz.utc.localize(t)


def flow_from_usgs(data, now=None):
    """
    {"usgs_cfs", "usgs_stage_ft", "usgs_flow_at_iso"} from a USGS instantaneous
    values answer: the newest value that is valid, fresh and not a spike.
    Without such a flow, {} or the stage alone. See THE FLOW MUST NOT GO DARK.
    """
    now = now or datetime.now(PACIFIC)
    out = {}
    for series in data["value"]["timeSeries"]:
        code = series["variable"]["variableCode"][0]["value"]
        good = []
        for item in (series.get("values") or [{}])[0].get("value") or []:
            try:
                v = float(item["value"])
            except (KeyError, TypeError, ValueError):
                continue
            t = _when(item.get("dateTime"))
            if t is not None and v > -999:
                good.append((t, v))
        good.sort()
        if code == "00060":
            while good:
                t, v = good[-1]
                before = [q for bt, q in good[:-1] if (t - bt).total_seconds() <= 2 * 3600.0]
                usual = statistics.median(before) if len(before) >= 3 else None
                if usual and not (usual / (1.0 + USGS_SPIKE) <= v <= usual * (1.0 + USGS_SPIKE)):
                    log.warning("USGS's value for %s is %.0f cfs with %.0f in the two hours before it: "
                                "not believed.", t.astimezone(PACIFIC).strftime("%-I:%M %p"), v, usual)
                    good.pop()
                    continue
                break
            if not good or v <= 0:
                continue
            age = (now - t).total_seconds() / 3600.0
            if age > USGS_FRESH_H:
                log.warning("USGS's newest flow is from %.1f hours ago: no flow from it this run.", age)
                continue
            out["usgs_cfs"] = v
            out["usgs_flow_at_iso"] = t.isoformat()
        elif code == "00065" and good and (now - good[-1][0]).total_seconds() <= USGS_FRESH_H * 3600.0:
            out["usgs_stage_ft"] = good[-1][1]
    return out


def fetch_usgs():
    """
    Concurrent USGS reading, recorded alongside ours. Not used to correct the
    staff reading — it is the independent signal the plausibility gate
    judges a reading against.
    """
    url = ("https://waterservices.usgs.gov/nwis/iv/"
           f"?sites={USGS_SITE}&parameterCd=00060,00065&period=PT6H&format=json")
    out = {}
    for attempt in range(USGS_TRIES):       # one bad answer must not cost the run its flow
        out = {}
        try:
            out = flow_from_usgs(requests.get(url, timeout=20).json())
            if out.get("usgs_cfs"):
                return out
        except Exception as e:
            log.warning("USGS cross-check unavailable (try %d of %d): %s", attempt + 1, USGS_TRIES, e)
        if attempt + 1 < USGS_TRIES:
            time.sleep(2)
    return out


def flow_from_forecast(data, now=None):
    """
    The flow the river forecast gives for `now`, from a Weather Service
    stageflow/forecast answer: {"usgs_cfs", "flow_source": "forecast", ...},
    or {} when the forecast is old, in units not known here, or does not
    reach within FORECAST_REACH_H of now.
    """
    now = now or datetime.now(PACIFIC)
    issued = _when(data.get("issuedTime"))
    if issued is None or (now - issued).total_seconds() > FORECAST_MAX_AGE_H * 3600.0:
        return {}
    scale = {"kcfs": 1000.0, "cfs": 1.0}.get(str(data.get("secondaryUnits") or "").strip().lower())
    if scale is None:
        return {}
    points = []
    for item in data.get("data") or []:
        t = _when(item.get("validTime"))
        try:
            q = float(item.get("secondary")) * scale
        except (TypeError, ValueError):
            continue
        if t is not None and q > 0:         # missing values are -999
            points.append((t, q))
    points.sort()
    before = [pt for pt in points if pt[0] <= now]
    after = [pt for pt in points if pt[0] > now]
    reach = FORECAST_REACH_H * 3600.0
    if before and after:
        (t0, q0), (t1, q1) = before[-1], after[0]
        cfs = q0 + (q1 - q0) * (now - t0).total_seconds() / (t1 - t0).total_seconds()
    elif after and (after[0][0] - now).total_seconds() <= reach:
        cfs = after[0][1]
    elif before and (now - before[-1][0]).total_seconds() <= reach:
        cfs = before[-1][1]
    else:
        return {}
    return {"usgs_cfs": float(round(cfs)), "flow_source": "forecast", "flow_forecast_issued_iso": issued.isoformat()}


def fetch_forecast(now=None):
    """The forecast flow at Underwood for now, or {}. See THE FLOW MUST NOT GO DARK."""
    url = f"https://api.water.noaa.gov/nwps/v1/gauges/{FORECAST_GAUGE}/stageflow/forecast"
    try:
        return flow_from_forecast(requests.get(url, timeout=20).json(), now)
    except Exception as e:
        log.warning("River forecast unavailable: %s", e)
        return {}


# -- The flow kept, and the reader's pulse ------------------------------------
#
# THE READER'S PULSE (added 2026-11-30). Every run, whatever it found, writes
# HEALTH_KEY: when the reader last ran and what came of it, the newest photo
# and how old it is, what the page is showing, the flow, the camera's
# battery, and a list of "problems" in plain words. Three things lean on it:
#
#   * the flow. One failed USGS request put 6.3 ft on the page. A run with
#     no answer from USGS now judges its reading against the last flow a run
#     did get, if that is under USGS_KEEP_H hours old (the river's flow moves
#     a few percent an hour at most outside a storm, and in one the rating
#     rule has a foot of room). Every run asks, new photo or not, so the kept
#     flow is ten minutes old on a normal day.
#   * the page, which can tell a reader that has stopped from a river with no
#     new photo, and says so in its confidence word.
#   * the watchdog (src/gauge_watchdog.py), which mails the problems.
#
# The camera names its files IMEI-battery-signal-stamp-code-serial. The
# battery went from 100 on 2026-11-24 to 61 on 11-30, about six a day while
# photos were being asked for by the hour; at that rate it is flat in under
# two weeks, and a dead camera is the one failure no reading rule survives.
_RUN = {}       # what main() learned this run, for the pulse
PHOTO_SILENT_H = float(os.environ.get("PHOTO_SILENT_H", "20"))
HELD_ALERT_MIN = float(os.environ.get("HELD_ALERT_MIN", "45"))
BATTERY_LOW = float(os.environ.get("BATTERY_LOW", "25"))
BATTERY_FLAT = float(os.environ.get("BATTERY_FLAT", "10"))
BATTERY_DAYS = float(os.environ.get("BATTERY_DAYS", "5"))
_NAME_RE = re.compile(r"^(\d{15})-(\d{1,3})-(\d)-(\d{14})-")


def read_health():
    try:
        return json.loads(s3.get_object(Bucket=OUTPUT_BUCKET, Key=HEALTH_KEY)["Body"].read())
    except Exception:
        return {}


def kept_flow(now=None):
    """The last flow a run got from USGS, if it is still young enough to judge with."""
    flow = read_health().get("flow") or {}
    try:
        age = ((now or datetime.now(PACIFIC)) - datetime.fromisoformat(flow["at_iso"])).total_seconds() / 3600.0
    except (KeyError, TypeError, ValueError):
        return None
    if not flow.get("cfs") or not (0 <= age <= USGS_KEEP_H):
        return None
    return dict(flow, age_h=round(age, 2))


def flow_for_run():
    """
    This run's USGS reading; failing that, the kept one; failing that, the
    river forecast's. See THE READER'S PULSE and THE FLOW MUST NOT GO DARK.
    """
    usgs = fetch_usgs()
    if usgs.get("usgs_cfs"):
        return usgs
    kept = kept_flow()
    if kept is not None:
        log.warning("USGS gave no flow this run: judging against the %.0f cfs of %.1f h ago.",
                    kept["cfs"], kept["age_h"])
        return {"usgs_cfs": float(kept["cfs"]), "usgs_flow_kept_from": kept["at_iso"]}
    forecast = fetch_forecast()
    if forecast.get("usgs_cfs"):
        log.warning("USGS has given no flow for over %g hours: judging against the river forecast "
                    "for Underwood, %.0f cfs.", USGS_KEEP_H, forecast["usgs_cfs"])
        return forecast
    return usgs


def camera_battery(keys, now=None):
    """
    The newest photo's camera: its battery and signal as the file name gives
    them, how fast the battery has been falling over the last week, and the
    days left at that rate. {} when the names do not carry them.
    """
    seen = []
    for key in keys or []:
        m = _NAME_RE.match(key.split("/")[-1])
        if m:
            try:
                seen.append((datetime.strptime(m.group(4), STAMP_FMT), m.group(1), int(m.group(2)), int(m.group(3))))
            except ValueError:
                pass
    if not seen:
        return {}
    seen.sort()
    newest, camera, pct, signal = seen[-1]
    out = {"id": camera, "battery_pct": pct, "signal": signal}
    week = [(t, b) for t, c, b, _ in seen if c == camera and (newest - t).total_seconds() <= 7 * 86400]
    span = (week[-1][0] - week[0][0]).total_seconds() / 86400.0
    if len(week) >= 4 and span >= 1.0:
        xs = [(t - week[0][0]).total_seconds() / 86400.0 for t, _ in week]
        ys = [float(b) for _, b in week]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        var = sum((x - mx) ** 2 for x in xs)
        slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / var if var else 0.0
        out["battery_per_day"] = round(slope, 1)
        if slope < -0.2:
            out["days_left"] = round(max(0.0, (pct - BATTERY_FLAT) / -slope), 1)
    return out


def write_pulse(outcome, error=None, now=None):
    """Write HEALTH_KEY for this run and return it. See THE READER'S PULSE."""
    now = now or datetime.now(PACIFIC)
    before = read_health()
    usgs = _RUN.get("usgs")
    if usgs is None:
        usgs = fetch_usgs()                 # a run with no new photo still keeps the flow fresh
    if usgs.get("usgs_cfs") and not usgs.get("usgs_flow_kept_from") and usgs.get("flow_source") != "forecast":
        flow = {"cfs": usgs["usgs_cfs"], "at_iso": now.isoformat()}
    else:
        flow = before.get("flow") or {}
    keys = _RUN.get("keys") or []
    stamps = [(parse_stamp(k)[0], k) for k in keys]
    stamps = [(t, k) for t, k in stamps if t is not None]
    newest_ts, newest_key = max(stamps) if stamps else (None, None)
    page = read_previous()
    held = page.get("unread") or None
    problems = []
    if error:
        problems.append(f"the reader failed: {error}")
    photo_age = None
    if newest_ts is not None:
        photo_age = (now.replace(tzinfo=None) - newest_ts).total_seconds() / 3600.0
        if photo_age > PHOTO_SILENT_H:
            problems.append(f"no photo for {photo_age:.0f} hours (the newest is from "
                            f"{newest_ts.strftime('%b %-d, %-I:%M %p')})")
    camera = camera_battery(keys, now)
    if camera.get("battery_pct") is not None and camera["battery_pct"] <= BATTERY_LOW:
        problems.append(f"the camera's battery is at {camera['battery_pct']}%")
    elif camera.get("days_left") is not None and camera["days_left"] <= BATTERY_DAYS:
        problems.append(f"the camera's battery is at {camera['battery_pct']}% and falling "
                        f"{-camera['battery_per_day']:.0f} a day: about {camera['days_left']:.0f} days left")
    if held:
        try:
            waiting = (now - datetime.fromisoformat(held["flagged_at_iso"])).total_seconds() / 60.0
        except (KeyError, TypeError, ValueError):
            waiting = None
        if waiting is not None and waiting >= HELD_ALERT_MIN:
            what = (f"read {held['held_level']} ft and was not believed" if held.get("kind") == "held"
                    else "could not be read")
            problems.append(f"the {held.get('photo_time') or 'newest'} photo {what}; the page has shown "
                            f"{page.get('level')} ft for {waiting / 60.0:.1f} hours since")
    try:
        flow_age = (now - datetime.fromisoformat(flow["at_iso"])).total_seconds() / 3600.0
    except (KeyError, TypeError, ValueError):
        flow_age = None
    if flow_age is None or flow_age > USGS_KEEP_H:
        problems.append("USGS has given no flow for " + ("this reader yet" if flow_age is None else f"{flow_age:.1f} hours"))
    pulse = {
        "checked_at_iso": now.isoformat(),
        "outcome": "error" if error else (outcome or "unchanged"),
        "reader_version": READER_VERSION,
        "newest_photo": None if newest_ts is None else {
            "key": newest_key, "stamp": newest_ts.strftime(STAMP_FMT), "age_h": round(photo_age, 1)},
        "page": {"level": page.get("level"), "confidence": page.get("confidence"),
                 "photo_stamp": page.get("newest_image_stamp"), "read_at_iso": page.get("read_at_iso"),
                 "by_hand": bool(page.get("by_hand")), "held": held},
        "flow": flow,
        "camera": camera,
        "problems": problems,
    }
    if DRY_RUN:
        log.info("DRY_RUN — pulse not written: %s", json.dumps(pulse)[:400])
        return pulse
    s3.put_object(Bucket=OUTPUT_BUCKET, Key=HEALTH_KEY, Body=json.dumps(pulse, indent=2).encode("utf-8"),
                  ContentType="application/json", CacheControl="no-cache, max-age=60")
    if problems:
        log.warning("Pulse: %s", "; ".join(problems))
    return pulse


# -- A number set by hand -------------------------------------------------------
#
# SET BY HAND (added 2026-11-30, after "the gauge is at 1.75 change now").
# There was no way to do that: the only road to the page was to fix the
# reader, deploy it and read the photo again, ten minutes with a wrong
# number showing. {"set_level": 1.75} in the Lambda's event now puts that
# number on the page at once, against the newest photo already read. It
# becomes the baseline, so the next photos are judged against what a person
# saw (THE RIVER'S TRACK), and it is written to BY_EYE_KEY with its photo:
# every correction is a photo with a known answer for the reader's tests.
def set_by_hand(level, note=None, now=None):
    level = round(float(level), 2)
    if not (0.0 <= level <= 12.0):
        raise ValueError(f"{level} ft is not a level this staff or wall can show")
    now = now or datetime.now(PACIFIC)
    page = read_previous()
    usgs = flow_for_run()
    cfs = usgs.get("usgs_cfs")
    stamp = page.get("newest_image_stamp")
    was = page.get("level")
    page = {k: v for k, v in page.items() if k not in ("unread", "estimate_note")}
    page.update({
        "level": round(level, 1), "low": level, "high": level, "spread": 0.0, "confidence": "high",
        "readings": [level], "notes": f"set by hand to {level:.2f} ft" + (f": {note}" if note else ""),
        "summary": "Read by eye" + (f" from the photo taken {page['photo_timestamp']}." if page.get("photo_timestamp") else "."),
        "read_at": now.strftime("%b %d, %Y at %-I:%M %p PT"), "read_at_iso": now.isoformat(),
        "reader_version": READER_VERSION,
        "by_hand": {"level": level, "at_iso": now.isoformat(), "photo_stamp": stamp, "was": was, "note": note},
        "baseline_level": level, "baseline_read_at_iso": now.isoformat(),
    })
    if stamp:
        page["baseline_photo_stamp"] = stamp
    if cfs and usgs.get("flow_source") != "forecast":
        page["baseline_cfs"] = cfs
        page["usgs_cfs"] = cfs
    else:
        cfs = None
    if DRY_RUN:
        log.info("DRY_RUN — would have set the page to %.2f ft by hand.", level)
        return page
    write_gauge_json(page)
    append_history({"read_at_iso": page["read_at_iso"], "level": page["level"], "low": level, "high": level,
                    "spread": 0.0, "confidence": "high", "reader_version": READER_VERSION, "readings": [level],
                    "samples": [], "cameras": page.get("cameras"), "image_key": page.get("image_key"),
                    "usgs_cfs": cfs, "by_hand": True})
    try:
        by_eye = json.loads(s3.get_object(Bucket=OUTPUT_BUCKET, Key=BY_EYE_KEY)["Body"].read())
    except Exception:
        by_eye = []
    by_eye.append({"image_key": page.get("image_key"), "stamp": stamp, "level": level, "reader_said": was,
                   "at_iso": now.isoformat(), "usgs_cfs": cfs, "note": note})
    s3.put_object(Bucket=OUTPUT_BUCKET, Key=BY_EYE_KEY, Body=json.dumps(by_eye, indent=2).encode("utf-8"),
                  ContentType="application/json")
    log.info("Set by hand: %.2f ft (the page said %s).", level, was)
    return page


# -- Previous reading / history ----------------------------------------------

def read_previous():
    """Fetch the existing gauge JSON from S3. Returns {} if absent."""
    try:
        obj = s3.get_object(Bucket=OUTPUT_BUCKET, Key=OUTPUT_KEY)
        return json.loads(obj["Body"].read())
    except Exception as e:
        log.warning("Could not read previous gauge data: %s", e)
        return {}


def append_history(entry):
    try:
        obj = s3.get_object(Bucket=OUTPUT_BUCKET, Key=HISTORY_KEY)
        history = json.loads(obj["Body"].read())
        if not isinstance(history, list):
            history = []
    except Exception:
        history = []

    history.append(entry)
    history = history[-HISTORY_MAX:]
    # Per-frame samples are for diagnosing a recent bad reading; older
    # entries keep the level, range, confidence and flow.
    for old in history[:-HISTORY_SAMPLES]:
        old.pop("samples", None)

    s3.put_object(
        Bucket=OUTPUT_BUCKET,
        Key=HISTORY_KEY,
        Body=json.dumps(history, indent=2).encode("utf-8"),
        ContentType="application/json",
        CacheControl="no-cache, max-age=300",
    )
    log.info("Appended to s3://%s/%s (%d entries)", OUTPUT_BUCKET, HISTORY_KEY, len(history))


# -- Staff close-up -----------------------------------------------------------
#
# The numerals on the staff are not legible in what the Truss camera
# transmits, and are marginal from the old camera. The reader does not need
# them (it has the calibration), but a person checking the number does. So
# the frame the number came from is cut down to the staff, enlarged, and the
# calibrated foot marks are drawn on it along with the waterline the detector
# chose. Published beside the JSON; the page shows it next to the number.

CLOSEUP_KEY = os.environ.get("CLOSEUP_KEY", "gauge/husum-closeup.jpg")
CLOSEUP_HEIGHT = int(os.environ.get("CLOSEUP_HEIGHT", "1000"))
CLOSEUP_LOCAL = os.environ.get("CLOSEUP_LOCAL", "husum-closeup.jpg")   # DRY_RUN output


def level_color(level):
    """The page's level colours (see levelColor in site/appv6.js)."""
    if level < 2.5:
        return (34, 197, 94)
    if level < 4.0:
        return (59, 130, 246)
    if level < 6.0:
        return (249, 115, 22)
    return (239, 68, 68)


def level_mood(level):
    """The page's level words (see levelLabel in site/appv6.js)."""
    if level < 2.5:
        return "Chill"
    if level < 4.0:
        return "A Vibe"
    if level < 6.0:
        return "Spicy"
    return "Wildin'"


def render_closeup(image_bytes, cal, waterline_y, level, caption="", approx=False):
    """
    JPEG bytes: the staff cut out of the frame and enlarged, with a
    tape-measure ruler down the left side drawn from the calibration (every
    tenth of a foot, bigger at the half, a numeral above each whole-foot
    line, exactly as the staff itself is painted), the whole-foot lines
    carried across the photo so the ruler can be checked against the paint,
    the water tinted blue below the waterline the reader chose, and the
    level in a pill coloured the way the page colours it. cal must already
    be registered to the frame.

    Geometry: output row = CAP + (frame_row - top) * scale, so every line is
    placed from the same (a, b) fit the reading itself came from.
    """
    import math
    from io import BytesIO
    from PIL import Image, ImageDraw, ImageFont, ImageOps

    img = Image.open(BytesIO(image_bytes)).convert("RGB")
    W, H = img.size
    ky = cal["ky"]
    x0, x1 = cal["staff_x"]
    ppf = cal["px_per_ft"]

    def row(ft):
        return cal["a"] + cal["b"] * ft

    # From just above the top of the board to 0.7 ft under the surface; when
    # the surface is near or over the top of the board, from 3 ft of cliff
    # above the water, so there is something to see it against.
    top = int(max(0, min(cal["staff_top_y"] - 8 * ky, row(cal["highest_mark"] + 0.85),
                         waterline_y - 3.0 * ppf)))
    bottom = int(min(H, max(waterline_y + 0.7 * ppf, top + 30)))
    ch = max(bottom - top, 1)
    cw = max(int(ch * 0.40), (x1 - x0) * 4)
    cx = (x0 + x1) / 2.0
    left = int(max(0, cx - cw / 2.0))
    right = int(min(W, left + cw))
    left = max(0, right - cw)

    CAP = round(CLOSEUP_HEIGHT * 0.046)            # caption band
    PH = CLOSEUP_HEIGHT - CAP                      # photo height
    scale = PH / float(ch)
    RB = round(PH * 0.115)                         # ruler bar width
    pw = max(1, round((right - left) * scale))
    crop = ImageOps.autocontrast(img.crop((left, top, right, bottom)), cutoff=1)
    crop = crop.resize((pw, PH), Image.LANCZOS)

    canvas = Image.new("RGB", (RB + pw, CAP + PH), (15, 23, 42))
    canvas.paste(crop, (RB, CAP))
    d = ImageDraw.Draw(canvas)

    def font(px):
        try:
            return ImageFont.load_default(size=px)
        except TypeError:                           # Pillow < 10.1
            return ImageFont.load_default()

    f_num = font(round(RB * 0.58))
    f_big = font(round(PH * 0.05))
    f_mid = font(round(PH * 0.026))
    f_cap = font(round(CAP * 0.5))

    def Y(frame_y):
        return CAP + (frame_y - top) * scale

    def tsize(s, fnt):
        bx0, by0, bx1, by1 = d.textbbox((0, 0), s, font=fnt)
        return bx1 - bx0, by1 - by0, bx0, by0

    # The page's palette (site/stylesV2.css): page #0b1120, cards #0f172a,
    # slate borders, #e5e7eb text, #9ca3af muted, level colours for accents.
    NAVY, CARD = (11, 17, 32), (15, 23, 42)
    TEXT, MUTED, SLATE = (229, 231, 235), (156, 163, 175), (148, 163, 184)
    col = level_color(level)

    # Ruler bar: a dark card with slate graduations and light numerals. Each
    # numeral sits on top of its foot line, exactly as the paint on the staff
    # does (the foot mark is at the bottom of the number).
    d.rectangle([0, CAP, RB - 1, CAP + PH], fill=CARD)
    d.line([(RB - 1, CAP), (RB - 1, CAP + PH)], fill=SLATE, width=1)
    # The ruler runs as far up as the picture does: past the staff's 6 when
    # the river is over it, on the staff's scale carried up the cliff.
    top_tenth = max(int(round((cal["highest_mark"] + 1.0) * 10)),
                    int((top - cal["a"]) / cal["b"] * 10) + 1)
    for tenth in range(0, top_tenth + 1):
        ft = tenth / 10.0
        y = Y(row(ft))
        if not (CAP <= y < CAP + PH):
            continue
        if tenth % 10 == 0:
            d.line([(0, y), (RB, y)], fill=TEXT, width=3)
            label = str(tenth // 10)
            tw, th, ox, oy = tsize(label, f_num)
            ty = y - th - oy - 5
            if ty >= CAP:
                d.text(((RB - 24 - tw) / 2 - ox, ty), label, font=f_num, fill=TEXT,
                       stroke_width=1, stroke_fill=TEXT)
            # the same line carried across the photo, outlined so it reads on
            # white staff and dark rock alike
            d.line([(RB, y), (canvas.width, y)], fill=NAVY, width=4)
            d.line([(RB, y), (canvas.width, y)], fill=TEXT, width=2)
        elif tenth % 5 == 0:
            d.line([(RB - round(RB * 0.42), y), (RB, y)], fill=TEXT, width=3)
        else:
            d.line([(RB - round(RB * 0.2), y), (RB, y)], fill=SLATE, width=2)

    # Water: tint everything below the surface, ruler included, in the page's
    # blue, with a few waves.
    wy = Y(waterline_y)
    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rectangle([0, wy, canvas.width, canvas.height], fill=(59, 130, 246, 88))
    for k in range(3):
        yy = wy + 16 + k * 18
        pts = [(x, yy + 4 * math.sin(x / 16.0 + k * 1.3)) for x in range(RB, canvas.width + 3, 3)]
        od.line(pts, fill=(191, 219, 254, 120 - k * 30), width=2)
    canvas = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
    d = ImageDraw.Draw(canvas)

    # The waterline, in the page's colour for this level, with a pointer on the ruler.
    d.line([(0, wy), (canvas.width, wy)], fill=NAVY, width=8)
    d.line([(0, wy), (canvas.width, wy)], fill=col, width=4)
    d.polygon([(RB - 2, wy), (RB - 20, wy - 11), (RB - 20, wy + 11)], fill=NAVY)
    d.polygon([(RB - 4, wy), (RB - 17, wy - 7), (RB - 17, wy + 7)], fill=col)

    # Level pill, styled like the page's badge: dark card, coloured border,
    # the level in the level colour and the page's word for it beneath.
    big = f"{'~' if approx else ''}{level:.1f} ft"      # ~ for an estimate from the wall
    mood = level_mood(level)
    bw, bh, bx, by = tsize(big, f_big)
    mw, mh, mx, my = tsize(mood, f_mid)
    pad = round(PH * 0.014)
    pill_w = max(bw, mw) + 2 * pad + 8
    pill_h = bh + mh + 2 * pad + 8
    px = canvas.width - pill_w - 10
    py = wy - pill_h - 12
    if py < CAP + 4:
        py = wy + 12
    d.rounded_rectangle([px, py, px + pill_w, py + pill_h], radius=round(pill_h * 0.3),
                        fill=CARD, outline=col, width=2)
    d.text((px + (pill_w - bw) / 2 - bx, py + pad - by), big, font=f_big, fill=col,
           stroke_width=1, stroke_fill=col)
    d.text((px + (pill_w - mw) / 2 - mx, py + pad + bh + 6 - my), mood, font=f_mid, fill=TEXT)

    # Caption band: the wordmark and when the frame was taken.
    d.rectangle([0, 0, canvas.width, CAP], fill=NAVY)
    wm = "GORGEGAUGE"
    ww, wh, wox, woy = tsize(wm, f_cap)
    d.text((10 - wox, (CAP - wh) / 2 - woy), wm, font=f_cap, fill=TEXT, stroke_width=1, stroke_fill=TEXT)
    sub = "Husum staff" + (f" · {caption}" if caption else "")
    sw_, shh, sox, soy = tsize(sub, f_cap)
    if 10 + ww + 24 + sw_ + 10 > canvas.width and caption:
        sub = caption                      # not room for both; the time matters more
        sw_, shh, sox, soy = tsize(sub, f_cap)
    d.text((canvas.width - sw_ - 10 - sox, (CAP - shh) / 2 - soy), sub, font=f_cap, fill=MUTED)

    out = BytesIO()
    canvas.save(out, format="JPEG", quality=90)
    return out.getvalue()


def build_closeup(sample):
    """
    Close-up fields for the payload, rendered from the sample the published
    number is closest to. Only a pixel-path sample has the registered
    calibration and waterline this needs; anything else yields {}.
    """
    if not sample or sample.get("method") not in ("pixels", "wall") or not sample.get("key"):
        return {}
    try:
        image_bytes = fetch_image_bytes(sample["key"])
        cal = calibration_for(sample["camera"], image_size(image_bytes))
        cal = shift_sideways(cal, sample.get("registration_side") or 0)
        cal = shift_calibration(cal, float(sample.get("registration_shift") or 0.0))
        when = ""
        if sample.get("taken"):
            try:
                when = datetime.fromisoformat(sample["taken"]).strftime("%b %-d, %-I:%M %p")
            except ValueError:
                when = sample["taken"]
        caption = when
        jpeg = render_closeup(image_bytes, cal, float(sample["pixel_waterline_y"]),
                              float(sample["level"]), caption, approx=sample.get("method") == "wall")
    except Exception as e:
        log.warning("Close-up not rendered: %s", e)
        return {}

    if DRY_RUN:
        with open(CLOSEUP_LOCAL, "wb") as f:
            f.write(jpeg)
        log.info("DRY_RUN — close-up written to %s", CLOSEUP_LOCAL)
    else:
        s3.put_object(
            Bucket=OUTPUT_BUCKET,
            Key=CLOSEUP_KEY,
            Body=jpeg,
            ContentType="image/jpeg",
            CacheControl="no-cache, max-age=60",
        )
        log.info("Wrote s3://%s/%s", OUTPUT_BUCKET, CLOSEUP_KEY)
    return {
        "closeup_url": "/" + CLOSEUP_KEY,
        "closeup_frame": sample["file"],
        "closeup_camera": sample["camera"],
        "closeup_level": sample["level"],
        "closeup_taken": sample.get("taken"),
    }


# -- Output -------------------------------------------------------------------

def update_preview_image(source_key):
    try:
        s3.copy_object(
            Bucket=OUTPUT_BUCKET,
            CopySource={"Bucket": SOURCE_BUCKET, "Key": source_key},
            Key="husum-preview.jpg",
            ContentType="image/jpeg",
            MetadataDirective="REPLACE",
            CacheControl="max-age=3600",
        )
        log.info("Updated og:image -> s3://%s/husum-preview.jpg", OUTPUT_BUCKET)
    except Exception as e:
        log.warning("Could not update preview image: %s", e)


def write_gauge_json(payload):
    s3.put_object(
        Bucket=OUTPUT_BUCKET,
        Key=OUTPUT_KEY,
        Body=json.dumps(payload, indent=2).encode("utf-8"),
        ContentType="application/json",
        CacheControl="no-cache, max-age=60",
    )
    log.info("Wrote s3://%s/%s", OUTPUT_BUCKET, OUTPUT_KEY)


# -- Plausibility gate --------------------------------------------------------
#
# The staff is read from one column of pixels, and the ways that goes wrong
# (a wet band, a reflection edge) all produce a number that is steady, sharp
# and wrong by half a foot or more. More frames do not help: on 2026-11-15
# five in a row read the band top. What does help is that the river is not
# free to do what the misreading says it did.
#
#   * It does not move a foot in an hour. In the three largest storms of the
#     past year (peaks of 4,010, 5,300 and 5,010 cfs at Underwood, Dec 2025
#     and Mar 2026) the fastest hour was a 17% rise in flow, about 0.5 ft of
#     stage there and less than that here by the readings we have.
#
#   * It does not rise or fall half a foot here without the flow at
#     Underwood, six miles down, moving the same way. Around 1 ft on the
#     staff, 25% more flow is about 0.4 ft (430 cfs read 1.0, 527 read 1.4).
#
# A reading that breaks either rule against the last trusted reading (the
# "baseline": the last one published at medium or high confidence) is not
# published. The page keeps the old number and says a newer photo read X but
# was not believed; the photos stay new, so every run re-reads them against
# the current flow, and a real rise is published as soon as Underwood shows
# it (the flood wave takes an hour or two to get there). In a storm with a
# photo every hour or so the steps are under half a foot and nothing is held.
#
# The baseline itself can be wrong. If it is, every correct reading after it
# looks like a jump and the page would stay stuck on the bad number. So a
# reading that fits what this flow has read before (three or more trusted
# readings in the history at flows within 10%, median within 0.3 ft) is
# published whatever the baseline says.

# THE STAFF AGAINST THE FLOW, FROM A YEAR OF PHOTOS (added 2026-11-28). The
# old camera photographed this staff 1,995 times from November 2025 to
# November 2026, at flows from 394 to 5,240 cfs. Aligned to its calibration
# frame by the rock around the staff, 339 of them read cleanly; binned by
# flow their medians are the first thirteen points below, and nine readings
# in ten fall within 0.18 ft of the line through them. The last five points
# were read by eye off the numerals in photos from 2026-04-24, 04-03 and the
# flood of 2026-03-16 to 18, where the reader could not register. At 3,400
# cfs and up the staff is under water (2026-03-13 and 03-15).
#
# It is a line through snowmelt and summer flows. In a rain storm the staff
# runs below it: Underwood is below Rattlesnake Creek and Husum is not, and
# on 2026-11-26 to 28 the Truss read 0.1 to 0.4 ft under the line while the
# river rose. So it is not used to correct a reading, only to refuse one the
# river cannot have produced at any time of year: more than RATING_BELOW_FT
# under the line or RATING_ABOVE_FT over it. Above 1,250 cfs the line is
# five photos, all from a falling river, and the band is a foot wider each
# way: enough to stop a reading down in the reflection, not enough to hold
# a real one at the top of a flood. Of the 339 readings it refuses six, every one
# a misread: the staff's reflection taken for the staff (0.04 ft at 851
# cfs, 0.26 at 653, 0.53 at 546) or a stain or the painted stripe taken for
# the water (2.53 ft at 399 cfs, 2.91 at 756, 1.77 at 443). It would have
# refused the 0.67 ft of 2026-11-28 on its own, with no baseline to compare.
RATING_CURVE = [
    (399, 0.96), (443, 1.01), (461, 1.23), (502, 1.39), (546, 1.55), (578, 1.66), (636, 1.85),
    (703, 1.99), (756, 2.06), (856, 2.33), (944, 2.69), (1045, 2.88), (1140, 3.01),
    (1320, 3.2), (1460, 3.5), (2530, 4.3), (2780, 4.95), (3060, 5.3),
]
RATING_BELOW_FT = float(os.environ.get("RATING_BELOW_FT", "1.0"))
RATING_ABOVE_FT = float(os.environ.get("RATING_ABOVE_FT", "0.6"))
RATING_SPARSE_CFS = 1250.0          # above this the line is a handful of photos
RATING_SPARSE_EXTRA_FT = 1.0


def rating_level(cfs):
    """
    What the staff has read at this flow at Underwood (see RATING_CURVE), or
    None outside the flows the archive covers.
    """
    if not cfs or cfs < 0.9 * RATING_CURVE[0][0] or cfs > RATING_CURVE[-1][0]:
        return None
    if cfs <= RATING_CURVE[0][0]:
        return RATING_CURVE[0][1]
    for (q0, l0), (q1, l1) in zip(RATING_CURVE, RATING_CURVE[1:]):
        if q0 <= cfs <= q1:
            t = (math.log(cfs) - math.log(q0)) / (math.log(q1) - math.log(q0))
            return l0 + t * (l1 - l0)
    return None


MAX_RATE_FT_PER_H = float(os.environ.get("MAX_RATE_FT_PER_H", "1.0"))
RATING_FLOW_BAND = float(os.environ.get("RATING_FLOW_BAND", "0.10"))
RATING_MIN_READINGS = int(os.environ.get("RATING_MIN_READINGS", "3"))
RATING_AGREE_FT = float(os.environ.get("RATING_AGREE_FT", "0.3"))
# History entries carry reader_version from 2026-11-26. Before that, the
# ones from this date on were read by the current detector and calibration.
HISTORY_TRUSTED_FROM = os.environ.get("HISTORY_TRUSTED_FROM", "2026-11-17")
# Publish anyway (at low confidence, with the reason in the notes). For a
# person who has looked at the photo and knows the reading is right.
FORCE_PUBLISH = os.environ.get("FORCE_PUBLISH", "").strip().lower() in ("1", "true", "yes", "on")


def read_history():
    try:
        obj = s3.get_object(Bucket=OUTPUT_BUCKET, Key=HISTORY_KEY)
        history = json.loads(obj["Body"].read())
        return history if isinstance(history, list) else []
    except Exception:
        return []


def levels_at_similar_flow(history, cfs):
    """Trusted past readings taken at a flow within RATING_FLOW_BAND of cfs."""
    out = []
    for e in history or []:
        if not isinstance(e, dict) or e.get("confidence") not in ("high", "medium"):
            continue
        current = (e.get("reader_version") == READER_VERSION
                   or (e.get("reader_version") is None
                       and str(e.get("read_at_iso") or "")[:10] >= HISTORY_TRUSTED_FROM))
        q, lvl = e.get("usgs_cfs"), e.get("level")
        if not current or not q or lvl is None or e.get("flow_source") == "forecast":
            continue
        if abs(q / cfs - 1.0) <= RATING_FLOW_BAND:
            out.append(float(lvl))
    return out


def baseline_photo_time(previous):
    """Camera time of the newest photo behind the baseline reading, or None."""
    stamp = previous.get("baseline_photo_stamp")
    if not stamp and previous.get("baseline_read_at_iso") == previous.get("read_at_iso"):
        stamp = previous.get("newest_image_stamp")       # written before the field existed
    if stamp:
        try:
            return datetime.strptime(str(stamp), STAMP_FMT)
        except ValueError:
            pass
    iso = previous.get("baseline_read_at_iso")
    if iso:
        try:        # the run that read it, in camera (Pacific) time: close enough
            return datetime.fromisoformat(iso).astimezone(PACIFIC).replace(tzinfo=None)
        except ValueError:
            pass
    return None


# THE RIVER'S TRACK (added 2026-11-30). JUMP_FT left half a foot either way
# unjudged, and on 2026-11-29 the page used all of it: 1.8, 2.0, 1.5, 2.0,
# 1.8, 1.7 in six hours on a flow that moved 3%. With no dam above it the
# river does what the flow does. So while the flow is within TRACK_FLOW of
# what it was at the last trusted reading, the river is expected where that
# reading put it, moved by what the rating line gives for the change in
# flow (the line's slope is good over a few percent even where its height
# is not), and a reading more than TRACK_FT from there does not move the
# page. A wrong baseline must not hold the page for ever, so photos that
# agree with each other are believed over it: TRACK_PHOTOS of them at least
# TRACK_HOURS apart, in different light, within TRACK_SPREAD (the window is
# every photo since the page last moved, so two camps of misreads, as on
# the 29th, do not agree). And a number set by hand moves it at once.
#
# THE RIVER MOVED AND THE NUMBER DID NOT (added 2026-12-02). The rules above
# and below judge a reading that has moved: within TRACK_FLOW it must stay
# near the baseline, and a jump of more than JUMP_FT needs the flow behind
# it. Between them was a reading that sits still while the flow walks away.
# On 2026-12-02 the flow was down 15% from the baseline's 1,160 cfs, the
# river had dropped from 3.0 ft to 2.4, and the photo read 3.0: the foot of
# a numeral over wet board, the same number as the day before, so no rule
# was asked. That is what this class of misread looks like every time (the
# old high-water line stays on the board), and it is the easy one to catch:
# once the rating line makes the change in flow worth MOVE_FT, a reading
# that has not moved MOVE_MIN the same way is not believed. Holding it costs
# nothing, since it is the number already on the page. The line is used
# only for its direction and rough size: over that stretch it gave -0.26 ft
# for a river that dropped 0.6.
#
# And the other way about: JUMP_FLOW_FRACTION asked 25% of flow for any jump
# over JUMP_FT, and the right reading that morning (2.4 ft, down 0.6 with
# the flow down 17%) would have been held by it. Between 2.4 and 3 ft the
# staff moves about 3.5 ft for each e-fold of flow, twice what it does near
# 1 ft. So a jump needs the flow it would take at JUMP_SLOPE_MAX, the
# steepest the staff has shown, and never more than JUMP_FLOW_FRACTION.
MOVE_FT = float(os.environ.get("MOVE_FT", "0.20"))
MOVE_MIN = float(os.environ.get("MOVE_MIN", "0.05"))
JUMP_SLOPE_MAX = float(os.environ.get("JUMP_SLOPE_MAX", "4.0"))     # ft per e-fold of flow
TRACK_FLOW = float(os.environ.get("TRACK_FLOW", "0.05"))
TRACK_FT = float(os.environ.get("TRACK_FT", "0.15"))
TRACK_PHOTOS = int(os.environ.get("TRACK_PHOTOS", "2"))
TRACK_HOURS = float(os.environ.get("TRACK_HOURS", "1.0"))
TRACK_SPREAD = float(os.environ.get("TRACK_SPREAD", "0.15"))
TRACK_AGE_H = float(os.environ.get("TRACK_AGE_H", "12"))    # a baseline older than this has no track


def photo_support(result):
    """How many photos stand behind a consensus, over how long, how far apart."""
    taken = []
    for smp in result.get("samples") or []:
        try:
            taken.append(datetime.fromisoformat(str(smp.get("taken"))))
        except ValueError:
            pass
    readings = [float(v) for v in result.get("readings") or []]
    return {"photos": len(readings),
            "hours": (max(taken) - min(taken)).total_seconds() / 3600.0 if len(taken) > 1 else 0.0,
            "spread": max(readings) - min(readings) if readings else 0.0}


def _off_the_track(level, photo_ts, cfs, previous, support):
    """The steady rule's verdict on a reading, or None. See THE RIVER'S TRACK."""
    base_level = previous.get("baseline_level", previous.get("level"))
    base_cfs = previous.get("baseline_cfs", previous.get("usgs_cfs"))
    if base_level is None or previous.get("reader_version") != READER_VERSION or not cfs or not base_cfs:
        return None
    if abs(cfs / base_cfs - 1.0) > TRACK_FLOW:
        return None
    base_ts = baseline_photo_time(previous)
    if base_ts is not None and photo_ts is not None \
            and abs((photo_ts - base_ts).total_seconds()) > TRACK_AGE_H * 3600.0:
        return None
    here, there = rating_level(cfs), rating_level(base_cfs)
    expected = float(base_level) + ((here - there) if here is not None and there is not None else 0.0)
    off = float(level) - expected
    if abs(off) <= TRACK_FT:
        return None
    if (support is not None and support["photos"] >= TRACK_PHOTOS
            and support["hours"] >= TRACK_HOURS and support["spread"] <= TRACK_SPREAD):
        log.info("Reading %.2f ft is %+.2f ft off the river's track, but %d photos over %.1f h agree "
                 "on it within %.2f ft: publishing.", level, off, support["photos"],
                 support["hours"], support["spread"])
        return None
    return {"rule": "steady", "expected": round(expected, 2),
            "why": (f"{level:.2f} ft with the flow {cfs / base_cfs - 1.0:+.0%} from the last trusted "
                    f"reading ({float(base_level):.1f} ft), which puts the river near "
                    f"{expected:.2f} ft: {off:+.2f} ft on a steady river needs photos that agree")}


def _stuck(level, cfs, base_level, base_cfs):
    """The verdict on a reading that has not followed the flow, or None. See THE RIVER MOVED AND THE NUMBER DID NOT."""
    here, there = rating_level(cfs), rating_level(base_cfs)
    if here is None or there is None or abs(here - there) < MOVE_FT:
        return None
    worth = here - there
    moved = float(level) - float(base_level)
    if moved * (1.0 if worth > 0 else -1.0) >= MOVE_MIN:
        return None
    return {"rule": "stuck", "expected": round(float(base_level) + worth, 2),
            "flow_change": round(cfs / base_cfs - 1.0, 3),
            "why": (f"{level:.2f} ft with the flow {cfs / base_cfs - 1.0:+.0%} from the last trusted reading "
                    f"({float(base_level):.1f} ft): that much flow moves the staff about {worth:+.1f} ft or "
                    f"more, and this reading has not moved; the edge of a wet board may be reading as "
                    f"the waterline")}


def check_track(level, photo_ts, cfs, previous, history=None, support=None):
    """
    The steady rule alone, for a consensus the other rules have passed (main
    applies it after the earlier photos of a steady river have had their
    say). None, or a verdict like check_plausibility's.
    """
    return check_plausibility(level, photo_ts, cfs, previous, history, support, track="only")


def check_plausibility(level, photo_ts, cfs, previous, history=None, support=None, track=True):
    """
    None if this reading may be published. Otherwise a dict: "rule" ("rating",
    "steady", "stuck", "rate", "flow" or "noflow"), "why" (for the log and the notes),
    and the numbers behind it. history is a list of history entries or a
    function returning one; it is only consulted when a rule has been
    broken. support is photo_support() of the consensus being judged.
    track=False leaves the steady rule out, track="only" applies no other.
    """
    if track == "only":
        verdict = _off_the_track(level, photo_ts, cfs, previous, support)
        if verdict is None:
            return None
        past = levels_at_similar_flow(history() if callable(history) else history, cfs)
        if len(past) >= RATING_MIN_READINGS and abs(float(level) - statistics.median(past)) <= TRACK_FT:
            log.info("Reading %.2f ft is off the river's track, but %d earlier readings by this reader "
                     "near %.0f cfs put the staff there — publishing.", level, len(past), cfs)
            return None
        base = previous.get("baseline_level", previous.get("level"))
        verdict.update({"level": level, "baseline_level": float(base), "hours": None,
                        "jump": round(float(level) - float(base), 2)})
        return verdict
    verdict = None
    hours = None
    jump = None
    base_level = previous.get("baseline_level", previous.get("level"))
    base_cfs = previous.get("baseline_cfs", previous.get("usgs_cfs"))
    comparable = base_level is not None and previous.get("reader_version") == READER_VERSION

    # Against a year of photos: needs no baseline. See RATING_CURVE.
    usual_here = rating_level(cfs)
    if usual_here is not None:
        extra = RATING_SPARSE_EXTRA_FT if cfs > RATING_SPARSE_CFS else 0.0
        off = float(level) - usual_here
        if off < -(RATING_BELOW_FT + extra) or off > RATING_ABOVE_FT + extra:
            verdict = {"rule": "rating", "expected": round(usual_here, 2),
                       "why": (f"{level:.1f} ft at {cfs:.0f} cfs, where a year of photos puts the staff "
                               f"near {usual_here:.1f} ft: {off:+.1f} ft is further than the river strays")}

    elif cfs and verdict is None:
        # Off either end of the line the staff is still bounded on one side:
        # below the lowest flow in it the staff reads no higher than it did
        # there, above the highest no lower. Without this a flow outside the
        # line left only the rate and direction rules, which a slow enough
        # misread passes (added 2026-11-30).
        (lo_q, lo_l), (hi_q, hi_l) = RATING_CURVE[0], RATING_CURVE[-1]
        if cfs < lo_q and float(level) > lo_l + RATING_ABOVE_FT:
            verdict = {"rule": "rating", "expected": lo_l,
                       "why": (f"{level:.1f} ft at {cfs:.0f} cfs, when the staff reads {lo_l:.1f} ft at "
                               f"{lo_q:.0f} cfs and less below that")}
        elif cfs > hi_q and float(level) < hi_l - (RATING_BELOW_FT + RATING_SPARSE_EXTRA_FT):
            verdict = {"rule": "rating", "expected": hi_l,
                       "why": (f"{level:.1f} ft at {cfs:.0f} cfs, when the staff reads {hi_l:.1f} ft at "
                               f"{hi_q:.0f} cfs and more above that")}

    if verdict is None and track:
        verdict = _off_the_track(level, photo_ts, cfs, previous, support)

    if verdict is None and comparable and cfs and base_cfs:
        verdict = _stuck(level, cfs, base_level, base_cfs)

    if verdict is None:
        if not comparable:
            # Nothing comparable to judge against. With a flow the line above
            # has judged it; with none, it does not move the page's number
            # far: see NO FLOW, NO JUMP below.
            shown = previous.get("level")
            if cfs or shown is None or abs(float(level) - float(shown)) <= JUMP_FT:
                return None
            return {"rule": "noflow", "level": level, "baseline_level": None, "hours": None,
                    "jump": round(float(level) - float(shown), 2),
                    "why": (f"{level:.1f} ft is {float(level) - float(shown):+.2f} ft from the number on "
                            f"the page ({float(shown):.1f} ft), read by another version of this reader, "
                            f"and USGS gave no flow this run to check it against")}
        jump = float(level) - float(base_level)
        if abs(jump) <= JUMP_FT:
            return None
    elif comparable:
        jump = float(level) - float(base_level)

    base_ts = baseline_photo_time(previous) if comparable else None
    if verdict is None and base_ts is not None and photo_ts is not None:
        hours = max(abs((photo_ts - base_ts).total_seconds()) / 3600.0, 1.0 / 6.0)
        if abs(jump) / hours > MAX_RATE_FT_PER_H:
            verdict = {"rule": "rate",
                       "why": (f"{level:.1f} ft is {jump:+.2f} ft from the last trusted reading "
                               f"({float(base_level):.1f} ft) {hours:.1f} h earlier: "
                               f"{abs(jump) / hours:.1f} ft an hour, and the river does not move "
                               f"more than {MAX_RATE_FT_PER_H:g}")}
    if verdict is None and comparable and not cfs:
        # NO FLOW, NO JUMP (added 2026-11-30). The 6.3 ft of 2026-11-29 21:24
        # was refused ten runs running against the flow; on the eleventh the
        # USGS request failed, the two rules that need a flow were skipped,
        # and the rate rule alone (4.6 ft in 5.4 h) let it onto the page.
        # A jump is only believed with the flow behind it: without one this
        # run, it waits for the next.
        verdict = {"rule": "noflow",
                   "why": (f"{level:.1f} ft is {jump:+.2f} ft from the last trusted reading "
                           f"({float(base_level):.1f} ft) and USGS gave no flow this run to check "
                           f"it against")}
    if verdict is None and comparable and cfs and base_cfs:
        flow_change = cfs / base_cfs - 1.0
        need = min(JUMP_FLOW_FRACTION, math.exp(abs(jump) / JUMP_SLOPE_MAX) - 1.0)
        same_way = (flow_change >= need) if jump > 0 else (flow_change <= -need / (1.0 + need))
        if not same_way:
            verdict = {"rule": "flow", "flow_change": round(flow_change, 3),
                       "why": (f"{level:.1f} ft is {jump:+.2f} ft from the last trusted reading "
                               f"({float(base_level):.1f} ft) while USGS flow moved {flow_change:+.0%}; "
                               f"a wet band on the staff may be reading as the waterline")}
    if verdict is None:
        return None

    # A wrong baseline must not lock out right readings: believe one that
    # fits what this flow has read before (for the steady rule, as closely
    # as that rule asks: the looser fit would let through what it stops).
    if cfs:
        past = levels_at_similar_flow(history() if callable(history) else history, cfs)
        if len(past) >= RATING_MIN_READINGS:
            usual = statistics.median(past)
            if abs(float(level) - usual) <= (TRACK_FT if verdict["rule"] in ("steady", "stuck") else RATING_AGREE_FT):
                log.info("Reading %.1f ft breaks the %s rule, but %d earlier readings by this reader "
                         "near %.0f cfs put the staff at %.1f ft — publishing.",
                         level, verdict["rule"], len(past), cfs, usual)
                return None

    verdict.update({"level": level,
                    "baseline_level": float(base_level) if base_level is not None else None,
                    "jump": round(jump, 2) if jump is not None else None,
                    "hours": round(hours, 2) if hours is not None else None})
    return verdict


def flag_unread(previous, window, reason, held=None):
    """
    There are new photos and the page's number does not come from them:
    either none could be read, or (held: the verdict from
    check_plausibility) they were read and the reading was not believed.

    The published reading stays as it is (its number, its read time, its
    cutoff, so the same photos are tried again next run), with an "unread"
    note naming the newest photo, and the page says so. Without it the page
    shows the last number as if nothing had happened since: above about
    6 ft the staff is under water and nothing can be read, which is exactly
    when people are looking. Returns True if the note was written.
    """
    newest_key, newest_ts = window[0]
    stamp = newest_ts.strftime(STAMP_FMT)
    if previous.get("level") is None:
        return False
    kind = "held" if held else "unreadable"
    said = previous.get("unread") or {}
    if (said.get("stamp") == stamp and said.get("kind", "unreadable") == kind
            and said.get("held_level") == (held or {}).get("level")):
        return False                       # already said so for this photo
    note = {
        "stamp": stamp,
        "kind": kind,
        "held_level": (held or {}).get("level"),
        "rule": (held or {}).get("rule"),
        "photo_timestamp": newest_ts.strftime("%b %d, %Y at %-I:%M %p"),
        "photo_time": newest_ts.strftime("%-I:%M %p"),
        "image_url": image_url_for_key(newest_key),
        "photos": len(window),
        "reason": str(reason),
        "flagged_at_iso": datetime.now(PACIFIC).isoformat(),
    }
    if DRY_RUN:
        log.info("DRY_RUN — would have marked %s unread: %s", newest_key.split("/")[-1], note["reason"])
        return False
    marked = dict(previous)
    marked["unread"] = note
    write_gauge_json(marked)
    return True


# -- Entry point --------------------------------------------------------------

def main(reread=False):
    """
    One run. Returns "published" when a new reading was written, "unread"
    when new photos were found but none could be read, "held" when they
    were read and the reading was not believed (the page is told in both
    cases), and None when nothing changed.
    """
    if not os.environ.get("ANTHROPIC_API_KEY"):
        log.info("No ANTHROPIC_API_KEY — calibrated cameras only; a camera without a "
                 "calibration will be skipped.")

    if DRY_RUN:
        log.info("DRY_RUN is set — nothing will be written to S3.")

    _RUN.clear()
    keys = list_s3_images()
    if not keys:
        raise RuntimeError(f"No images found under {SOURCE_PREFIX}")
    _RUN["keys"] = keys

    previous = read_previous()
    prev_stamp = previous.get("newest_image_stamp")
    if (REREAD or reread) and prev_stamp:
        log.info("Reading again — ignoring previous cutoff %s", prev_stamp)
        prev_stamp = None

    window = select_window(keys, prev_stamp, IMAGE_COUNT)
    if not window:
        log.info(
            "No photos newer than %s. Leaving %s unchanged so the page shows a stale "
            "read time rather than a fresh-looking repeat.",
            prev_stamp, OUTPUT_KEY,
        )
        return None

    log.info("Analyzing %d image(s), newest first:", len(window))
    for k, ts in window:
        log.info("  %s  (%s)", k.split("/")[-1], ts)

    try:
        result = read_consensus(window)
    except RuntimeError as e:
        log.warning("%s. Leaving the reading in %s unchanged rather than publishing a "
                    "number nothing supports.", e, OUTPUT_KEY)
        return "unread" if flag_unread(previous, window, e) else None

    prev_level = previous.get("level")
    if prev_level is not None:
        log.info("Previous level: %.1f ft -> current: %.1f ft (delta %+.2f)",
                 prev_level, result["level"], result["level"] - prev_level)

    latest_key, photo_ts = window[0]
    newest_stamp = photo_ts.strftime(STAMP_FMT)
    now_pacific = datetime.now(PACIFIC)

    # Before anything is written (the close-up included): could the river
    # have done this? See the notes above check_plausibility.
    usgs = flow_for_run()
    _RUN["usgs"] = usgs
    cfs = usgs.get("usgs_cfs")
    judged_against = previous
    if (REREAD or reread) and previous.get("baseline_photo_stamp") in {ts.strftime(STAMP_FMT) for _, ts in window}:
        # READ AGAIN, THE BASELINE IS THE READING BEING CORRECTED (added
        # 2026-12-02). A photo is read again after the reader has been
        # fixed. If the wrong reading of that same photo became the
        # baseline, the right one is "a jump in no time at all" against it
        # and would be held by the rate rule, as 2.4 ft would have been
        # against the 3.0 the 9:24 photo had just put there. Such a reading
        # is judged by what needs no baseline: the year of photos against
        # the flow.
        log.info("Reading again, and the baseline (%.1f ft) came from one of these photos: "
                 "judging against the flow alone.", float(previous.get("baseline_level") or 0.0))
        judged_against = {}
    doubt = check_plausibility(result["level"], photo_ts, cfs, judged_against, read_history, track=False)
    if doubt and not FORCE_PUBLISH:
        log.warning("Not publishing: %s. Leaving the reading in %s unchanged; these photos "
                    "will be read again next run against the flow then.", doubt["why"], OUTPUT_KEY)
        return "held" if flag_unread(previous, window, doubt["why"], held=doubt) else None

    # The new photos have been read and believed. On a steady river they
    # do not move the page on their own: see ONE PHOTO DOES NOT MOVE A
    # STEADY RIVER.
    wider = window if doubt else with_earlier_photos(window, keys, previous, cfs, IMAGE_COUNT)
    if len(wider) > len(window):        # (a reading forced out past the gate goes out as it is)
        alone = result["level"]
        try:
            result = read_consensus(wider)
            log.info("The new photo(s) alone read %.2f ft; with the %d before, %.2f ft.",
                     alone, len(wider) - len(window), result["level"])
        except RuntimeError:
            pass                        # cannot happen: the new photos were just read

    # And with the earlier photos counted, the number still has to be where
    # a steady river can be: see THE RIVER'S TRACK. (Not when the photos are
    # being read again on request: that is done after the reader has been
    # fixed, and the baseline is then the reading being corrected.)
    if not doubt and not (REREAD or reread) and usgs.get("flow_source") != "forecast":
        doubt = check_track(result["level"], photo_ts, cfs, previous, read_history, photo_support(result))
        if doubt and not FORCE_PUBLISH:
            log.warning("Not publishing: %s. Leaving the reading in %s unchanged; these photos "
                        "will be read again next run.", doubt["why"], OUTPUT_KEY)
            return "held" if flag_unread(previous, window, doubt["why"], held=doubt) else None

    # The page's trend arrow is this reading against "previous_level". With a
    # run per new photo, the previous run is usually an hour ago and would
    # show "stable" all through a slow rise, so the comparison is held at
    # the last reading from an earlier day (camera time, which is Pacific):
    # the first reading of a day takes the previous run's, later ones that
    # day carry it forward.
    prior_stamp = str(previous.get("newest_image_stamp") or "")
    if prior_stamp[:8] != newest_stamp[:8] or previous.get("previous_level") is None:
        trend_level, trend_iso = prev_level, previous.get("read_at_iso")
    else:
        trend_level, trend_iso = previous.get("previous_level"), previous.get("previous_read_at_iso")

    payload = {
        "level": result["level"],
        "low": result["low"],
        "high": result["high"],
        "spread": result["spread"],
        "confidence": result["confidence"],
        "previous_level": trend_level,
        "previous_read_at_iso": trend_iso,
        "readings": result["readings"],
        "samples": result["samples"],
        "cameras": result["cameras"],
        "counted_camera": result["counted_camera"],
        "images_analyzed": len(result["readings"]),
        "images_read": len(result["samples"]),
        "notes": result["notes"],
        "image_url": image_url_for_key(latest_key),
        "image_key": latest_key,
        "newest_image_stamp": newest_stamp,
        "photo_timestamp": photo_ts.strftime("%b %d, %Y at %-I:%M %p") if photo_ts else None,
        "read_at": now_pacific.strftime("%b %d, %Y at %-I:%M %p PT"),
        "read_at_iso": now_pacific.isoformat(),
        "reader_version": READER_VERSION,
    }
    payload.update(usgs)
    payload.update(build_closeup(result.get("closest")))
    payload["summary"] = reader_summary(result)

    # When the staff could not be read and the number comes from the wall,
    # the page says so in a plain sentence.
    counted = [smp for smp in result["samples"]
               if smp["camera"] in result["counted_camera"].split(",") and smp["method"] in ("pixels", "wall")]
    from_wall = [smp for smp in counted if smp["method"] == "wall"]
    if from_wall and 2 * len(from_wall) >= len(counted):
        if any(smp.get("over_staff") for smp in from_wall):
            payload["estimate_note"] = "over the top of the staff, so this is an estimate"
        else:
            payload["estimate_note"] = "staff unreadable, estimated from the rock wall"

    # The baseline is the last reading published at medium or high
    # confidence, with the flow and the photo time it was taken at; the next
    # reading is judged against it. One forced through the gate is published
    # at low confidence and never becomes the baseline.
    if doubt:
        log.warning("FORCE_PUBLISH is set — publishing at low confidence although: %s", doubt["why"])
        payload["confidence"] = "low"
        payload["notes"] = f"{payload['notes']} | {doubt['why']}"
    if not cfs and payload["confidence"] != "low":
        # See THE FLOW MUST NOT GO DARK.
        log.warning("No flow from USGS, the kept flow or the forecast: publishing %.1f ft at low "
                    "confidence, with only the photo behind it.", payload["level"])
        payload["confidence"] = "low"
        payload["notes"] = f"{payload['notes']} | no flow this run to check the reading against"
    if payload["confidence"] in ("high", "medium") and cfs and usgs.get("flow_source") != "forecast":
        payload["baseline_level"] = payload["level"]
        payload["baseline_cfs"] = cfs
        payload["baseline_read_at_iso"] = payload["read_at_iso"]
        payload["baseline_photo_stamp"] = newest_stamp
    else:
        for k in ("baseline_level", "baseline_cfs", "baseline_read_at_iso", "baseline_photo_stamp"):
            if previous.get(k) is not None:
                payload[k] = previous[k]
        if payload.get("baseline_photo_stamp") is None and previous.get("baseline_level") is not None:
            bt = baseline_photo_time(previous)
            if bt is not None:
                payload["baseline_photo_stamp"] = bt.strftime(STAMP_FMT)

    if DRY_RUN:
        log.info("DRY_RUN — would have written husumGauge.json and appended history.")
        print(json.dumps(payload, indent=2))
        return None

    write_gauge_json(payload)
    append_history({
        "read_at_iso": payload["read_at_iso"],
        "level": payload["level"],
        "low": payload["low"],
        "high": payload["high"],
        "spread": payload["spread"],
        "confidence": payload["confidence"],
        "reader_version": READER_VERSION,
        "readings": payload["readings"],
        "samples": payload["samples"],
        "cameras": payload["cameras"],
        "image_key": payload["image_key"],
        "usgs_cfs": payload.get("usgs_cfs"),
        "usgs_stage_ft": payload.get("usgs_stage_ft"),
        "flow_source": payload.get("flow_source"),
    })
    update_preview_image(latest_key)
    print(json.dumps(payload, indent=2))
    return "published"


def handler(event=None, context=None):
    """
    AWS Lambda entry point (scripts/deploy_gauge_reader.sh puts it on a
    schedule). A run with no new photo lists the bucket and stops; a run
    that published, or first found photos it could not read, also rebuilds
    the date browser's index so the new photos are in it. {"reread": true}
    in the event reads the newest photos again although they have been read:
    for putting a reader fix on the page without waiting for the next photo.
    {"set_level": 1.75} puts that number on the page at once (SET BY HAND).
    Every run ends by writing its pulse (THE READER'S PULSE).
    """
    if isinstance(event, dict) and event.get("selftest"):
        return selftest(event.get("key"))
    if isinstance(event, dict) and event.get("set_level") is not None:
        _RUN.clear()
        page = set_by_hand(event["set_level"], event.get("note"))
        _RUN["keys"] = list_s3_images()
        write_pulse("set by hand")
        return {"outcome": "set by hand", "level": page["level"]}
    try:
        outcome = main(reread=bool(isinstance(event, dict) and event.get("reread")))
    except Exception as e:
        try:
            write_pulse(None, error=f"{type(e).__name__}: {e}"[:300])
        except Exception:
            log.exception("The pulse could not be written either.")
        raise
    try:
        write_pulse(outcome)
    except Exception:
        log.exception("The pulse could not be written.")     # never the reason a reading is lost
    if outcome:
        from src import build_index
        build_index.main()
    return {"outcome": outcome or "unchanged"}


def selftest(key=None):
    """
    Read one photo (the newest from a calibrated camera unless a key is
    given) and report what the reader makes of it, writing nothing. For
    checking a deployment: invoke the Lambda with {"selftest": true}.
    """
    if not key:
        dated = [(k, parse_timestamp(k)) for k in list_s3_images()
                 if camera_id(k) in CALIBRATION and camera_id(k) not in IGNORE_CAMERAS]
        key = max((kt for kt in dated if kt[1]), key=lambda kt: kt[1])[0]
    image = fetch_image_bytes(key)
    cal = calibration_for(camera_id(key), image_size(image))
    out = {"key": key, "wall_reference_loaded": bool(cal and _wall_reference(cal))}
    try:
        r = read_one(image, camera_id(key))
        out.update({k: r.get(k) for k in ("level", "confidence", "notes", "wall_dry_level", "wall_used",
                                          "under_wet_band", "registration_corr", "registration_rows",
                                          "registration_side_measured")})
    except Exception as e:
        out["skipped"] = str(e)
    return out


if __name__ == "__main__":
    main()
