"""
Checks for the Husum gauge reader. Run from the repo root:

    python -m unittest discover -s tests -v

scripts/deploy_gauge_reader.sh runs them and will not deploy if one fails.

Three kinds:

  * Known frames. Real photos (fetched from the public image bucket and
    cached) whose level is known, including the two that have gone wrong on
    the page: the wet-staff frame of 2026-11-26 10:59 that was published as
    1.9 ft on a river at 1.1, and a sun-glare frame that must be skipped.

  * High water. There is no footage of the staff in flood, so the water is
    raised synthetically in a real frame and the reader must follow it.

  * The wet staff. Wet, the board is dark from 1.92 ft down and so is the
    water; the frames here are real wet-staff frames with the water raised
    through that stretch, where the reader used to answer 1.9 for anything.

  * The plausibility gate and a whole run against a fake bucket: what gets
    published, what is held, and what the page is told.
"""

import io
import json
import logging
import os
import random
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-2")
os.environ.pop("ANTHROPIC_API_KEY", None)
logging.disable(logging.CRITICAL)

import requests                      # noqa: E402
from PIL import Image                # noqa: E402

from src import gauge_reader as g    # noqa: E402

TRUSS = "016578004123334"
DRY = f"{TRUSS}-94-4-11252026155848-V-SYFW00294.jpg"     # 2026-11-25 15:58, dry staff, 0.98 ft
FOG = f"{TRUSS}-91-3-11262026092337-C-SYFW00297.jpg"     # 2026-11-26 09:23, fog, wet staff
WET = f"{TRUSS}-88-4-11262026105931-OD-SYFW00312.jpg"    # 2026-11-26 10:59, the 1.9 ft misread
GLARE = f"{TRUSS}-99-4-11252026092439-C-SYFW00283.jpg"   # 2026-11-25 09:24, sun on the wall, 0.98 ft that day
WASHED = f"{TRUSS}-100-4-11202026092430-C-SYFW00206.jpg" # 2026-11-20 09:24, sun full on staff and rock alike
SHADOW = f"{TRUSS}-100-4-11142026122734-SYFW00138.jpg"   # 2026-11-14 12:27, staff half in sun; 1.0 ft that day
STORM = f"{TRUSS}-77-3-11272026152204-V-SYFW00343.jpg"   # 2026-11-27 15:22, brown water at the foot of the "2"
NIGHT = f"{TRUSS}-76-4-11282026071228-OD-SYFW00346.jpg"  # 2026-11-28 07:12, infrared, a third of the "2" covered
DARK = f"{TRUSS}-70-4-11282026212437-C-SYFW00355.jpg"    # 2026-11-28 21:24, infrared in full dark, water at the foot of the "2"
DUSK = f"{TRUSS}-100-4-11242026160446-V-SYFW00279.jpg"   # 2026-11-24 16:04, infrared, river at 1.01 ft
DAWN = f"{TRUSS}-100-4-11252026071931-OD-SYFW00282.jpg"  # 2026-11-25 07:19, infrared, the same river
CLEAR = f"{TRUSS}-68-4-11292026092440-C-SYFW00357.jpg"   # 2026-11-29 09:24, the whole "2" over wet board, river back down to 1.74
RAIN = f"{TRUSS}-64-3-11292026212429-C-SYFW00378.jpg"    # 2026-11-29 21:24, infrared in rain, a bright blur right of the staff, river at 1.7

CACHE = os.path.join(tempfile.gettempdir(), "gorgegauge-test-frames")


def frame(name):
    """Bytes of a real camera frame, downloaded once."""
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, name)
    if not os.path.exists(path):
        resp = requests.get(f"{g.PUBLIC_IMAGE_BASE}/{g.SOURCE_PREFIX}{name}", timeout=60)
        resp.raise_for_status()
        with open(path, "wb") as f:
            f.write(resp.content)
    with open(path, "rb") as f:
        return f.read()


OLD = "865509053179515"      # the camera that watched the staff until 2026-11-14


def old_frame(name, dx, dy):
    """
    A photo from the old camera, moved to its calibration frame's view. That
    camera was re-aimed many times; (dx, dy) is where this photo's rock sits
    relative to the calibration frame's, found by matching the rock around
    the top of the staff.
    """
    img = Image.open(io.BytesIO(frame(name))).convert("RGB")
    out = Image.new("RGB", img.size, (0, 0, 0))
    out.paste(img, (-dx, -dy))
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    return buf.getvalue()


def registered(name):
    img = Image.open(io.BytesIO(frame(name))).convert("RGB")
    cal = g.calibration_for(TRUSS, img.size)
    dy, _ = g.register_frame(frame(name), cal)
    return img, g.shift_calibration(cal, dy)


def flooded(name, level, surface_row=None):
    """
    The frame with flat, muddy, unreflecting water from `level` ft down,
    right across it: what a storm puts in front of the staff.
    """
    img, cal = registered(name)
    top = int(round(cal["a"] + cal["b"] * level))
    rnd = random.Random(1)
    px = img.load()
    for y in range(top, img.size[1] - 20):
        for x in range(img.size[0]):
            n = rnd.randint(-14, 14)
            px[x, y] = (150 + n, 135 + n, 112 + n)
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=85)
    return out.getvalue()


def wet_board(name):
    """
    The frame with the WHOLE board wet: dark, with only the numerals bright.
    That is how the staff looks in every photo the old camera took of it in
    flood (2026-03-16 to 18, river falling through 5.3 to 4.3 ft), and it
    does not match the dry reference the reader registers on. The frame's
    own wet stretch between the "3" and the "2" is copied over each stretch
    between numerals above it and over the top of the board.
    """
    img, cal = registered(name)

    def row(ft):
        return int(round(cal["a"] + cal["b"] * ft))

    x0, x1 = 540, 558
    patch = img.crop((x0, row(2.90), x1, row(2.52)))
    for foot in (3, 4, 5, 6):
        top = row(foot + 0.90)
        img.paste(patch.resize((x1 - x0, row(foot + 0.52) - top)), (x0, top))
    top = cal["staff_top_y"] + 1
    img.paste(patch.resize((x1 - x0, max(2, row(6.52) - top))), (x0, top))
    return img


def raised(name, level, wet=False):
    """
    The frame with its own water (dark strip under the surface, reflections
    and all) moved up to `level` ft: the river higher on the same day, in
    the same light, with the staff in the same state (or, with wet=True,
    with the whole board wet). Lossless, so the frame is not put through
    JPEG a second time.
    """
    img, cal = registered(name)
    if wet:
        img = wet_board(name)
    surface = int(g.read_one(frame(name), TRUSS)["pixel_waterline_y"])
    top = int(round(cal["a"] + cal["b"] * level))
    W, H = img.size
    water = img.crop((0, surface, W, H - 20))
    out_img = img.copy()
    out_img.paste(water.crop((0, 0, W, min(water.height, H - 20 - top))), (0, top))
    out = io.BytesIO()
    out_img.save(out, format="PNG")
    return out.getvalue()


def mirrored(name, level, gain=1.0, wet=False):
    """
    The frame with a true mirror for water: everything above `level` ft
    again below it, upside down, at `gain` of its brightness. Flat water in
    flat daylight does this (2026-11-28, 8:12 and 9:24), and it is the case
    the reader was never shown before it met it: the other two kinds of
    synthetic water here are dark under the surface.
    """
    from PIL import ImageOps
    img, cal = registered(name)
    if wet:
        img = wet_board(name)
    s = int(round(cal["a"] + cal["b"] * level))
    W, H = img.size
    flip = ImageOps.flip(img.crop((0, max(0, 2 * s - (H - 20)), W, s)))
    if gain != 1.0:
        flip = flip.point(lambda v: int(v * gain))
    img.paste(flip, (0, s))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


class KnownFrames(unittest.TestCase):

    def test_dry_staff(self):
        r = g.read_one(frame(DRY), TRUSS)
        self.assertAlmostEqual(r["level"], 1.01, delta=0.05)
        self.assertEqual(r["confidence"], "high")

    def test_fog(self):
        r = g.read_one(frame(FOG), TRUSS)
        self.assertAlmostEqual(r["level"], 1.09, delta=0.06)

    def test_wet_staff_is_not_read_at_the_band_top(self):
        # Published as 1.9 ft at 11:04 on 2026-11-26. The dark band under
        # the 2 ft numeral is wet board, not water; the water is at 1.1.
        r = g.read_one(frame(WET), TRUSS)
        self.assertLess(r["level"], 1.3, "the wet band's top edge (1.96 ft) was read as the waterline")
        self.assertAlmostEqual(r["level"], 1.13, delta=0.08)
        self.assertTrue(r["under_wet_band"])

    def test_glare_on_the_staff_with_the_wall_still_matching(self):
        # The staff does not match its reference (0.59) but the wall beside
        # it does, and registered on the wall the staff reads the 0.98 ft the
        # dry frame six hours later gives. Skipped until 2026-11-28.
        r = g.read_one(frame(GLARE), TRUSS)
        self.assertAlmostEqual(r["level"], 1.01, delta=0.08)
        self.assertNotEqual(r["confidence"], "high")

    def test_frames_the_sun_has_really_spoiled_are_skipped(self):
        # The wall matches in both; the staff gives nothing clean. The second
        # would read 1.9 ft on a 1.0 ft river as "an upper bound".
        for name in (WASHED, SHADOW):
            with self.subTest(frame=name):
                with self.assertRaises(ValueError):
                    g.read_one(frame(name), TRUSS)

    def test_camera_without_calibration_is_skipped_without_a_model_key(self):
        with self.assertRaises(ValueError):
            g.read_one(frame(DRY), "000000000000000")


# Real photos whose level has been read by eye off the numerals: the foot line
# is the bottom edge of its numeral, a numeral is half a foot tall. This list
# is meant to grow: when scripts/evaluate_archive.py turns up a photo the reader
# gets wrong, fix the reader and add the photo here with what it shows.
FALLEN = f"{TRUSS}-55-4-12022026074011-OD-SYFW00397.jpg"      # 2026-12-02 07:40, the river back down from 3.0 ft

READ_BY_EYE = [
    # file, level, tolerance, what the photo shows
    (f"{TRUSS}-82-3-11272026092420-C-SYFW00331.jpg", 2.0, 0.06, "water at the foot of the 2, board wet to under the 3"),
    (f"{TRUSS}-81-3-11272026102817-OD-SYFW00332.jpg", 2.0, 0.06, "the same an hour later"),
    (f"{TRUSS}-80-3-11272026120436-V-SYFW00335.jpg", 2.0, 0.06, "the 2 runs straight into its own reflection"),
    (f"{TRUSS}-78-4-11272026125935-V-SYFW00337.jpg", 2.0, 0.06, "foot of the 2"),
    (f"{TRUSS}-77-3-11272026134421-V-SYFW00341.jpg", 2.0, 0.06, "foot of the 2, bright brown water under it"),
    (STORM, 2.0, 0.06, "foot of the 2"),
    (NIGHT, 2.15, 0.08, "infrared; the foot of the 2 under water, the rest of it showing (Max: 2.25)"),
    (f"{TRUSS}-76-4-11282026081238-OD-SYFW00347.jpg", 2.18, 0.06,
     "daylight: the foot of the 2 still under water, its reflection as bright as the paint (read 1.92)"),
    (f"{TRUSS}-76-4-11282026092448-C-SYFW00348.jpg", 2.18, 0.06, "the same an hour later, calmer water (read 2.27 off the wall; Max: 2.2)"),
    (DRY, 1.01, 0.05, "dry board, flat water"),
    (GLARE, 1.01, 0.08, "the same day, sun on the staff"),
    (WET, 1.13, 0.08, "wet band from the 2 down; published as 1.9 on 2026-11-26 (Max that morning: 1.2 ish)"),
    (DARK, 2.0, 0.08, "infrared in full dark: the whole 2 showing, black water at its foot (read 6.27 off the wall)"),
    (DUSK, 1.01, 0.06, "infrared at dusk; the river read 1.01 in daylight an hour before (read 0.81 down the reflection)"),
    (DAWN, 1.01, 0.06, "infrared at first light, the same river (read 0.89)"),
    (f"{TRUSS}-69-4-11292026065233-OD-SYFW00356.jpg", 1.83, 0.08,
     "infrared at first light: the whole 2 and a strip of board under it (the deployed reader said 6.27 again)"),
    (CLEAR, 1.74, 0.08, "daylight, 2.5 h later: the whole 2, a quarter foot of wet board under it, then both "
                        "upside down in flat water (read 2.00, the foot of the 2; Max: the pic doesn't back that up)"),
    (f"{TRUSS}-52-4-12012026121702-OD-SYFW00386.jpg", 2.97, 0.06, "the peak of 2026-12-01: water at the foot of the 3"),
    (f"{TRUSS}-51-4-12012026152145-V-SYFW00394.jpg", 2.97, 0.06, "the same that afternoon, a kayak in the frame"),
    (FALLEN, 2.38, 0.08, "the next morning, grey light: the whole 3, half a foot of wet board under it, the top of "
                         "the 2, then water (read 3.00 at high confidence; Max: we are nowhere near 3 anymore)"),
    (f"{TRUSS}-54-4-12022026092418-C-SYFW00398.jpg", 2.36, 0.08, "the same at 9:24, the flow down another 3% (read 3.00)"),
]


class ReadByEye(unittest.TestCase):

    def test_the_marks_are_the_bottom_edges_of_the_numerals(self):
        # Measured in five wet-board and infrared photos, calibration rows.
        cal = g.calibration_for(TRUSS, (1280, 720))
        for foot, edge in ((6, 249.8), (5, 274.8), (4, 299.8), (3, 324.9), (2, 350.2)):
            with self.subTest(numeral=foot):
                self.assertAlmostEqual(cal["a"] + cal["b"] * foot, edge, delta=0.25)
        self.assertAlmostEqual(cal["px_per_ft"], 25.09, delta=0.05)

    def test_every_photo_read_by_eye(self):
        for name, level, tol, shows in READ_BY_EYE:
            with self.subTest(photo=name[16:], shows=shows):
                self.assertAlmostEqual(g.read_one(frame(name), TRUSS)["level"], level, delta=tol)


class ReflectionIsNotTheStaff(unittest.TestCase):
    """
    The old camera's summer photos: clear water, sun on it, the staff's
    reflection bright and long. Levels are what a year of photos says the
    staff reads at that day's flow (g.RATING_CURVE); the two from 07-17 and
    07-29 were also checked by eye.
    """

    # file, dx, dy, level, what the reader said before 2026-11-28
    IN_THE_REFLECTION = [
        (f"{OLD}-60-4-07142026140031-W1004040.JPG", -4, -1, 1.55, 0.64),
        (f"{OLD}-60-4-07172026140033-W1004070.JPG", -4, -1, 1.59, 0.69),
        (f"{OLD}-50-4-07232026140037-W1004130.JPG", -3, -1, 1.55, 0.53),
        (f"{OLD}-40-3-07292026140038-W1004190.JPG", -1, 0, 1.43, 0.58),
        (f"{OLD}-10-4-08202026171932-W1004412.JPG", 1, 0, 1.01, 0.04),
        (f"{OLD}-20-4-08272026163126-W1004481.JPG", 1, 0, 1.01, 0.09),
        (f"{OLD}-60-4-10082026142406-W1004703.JPG", -1, -7, 0.98, None),
    ]
    # ... and three the cure must not spoil: the river really at the board's
    # band edge, and two days with a stain on the staff above the water.
    STILL_RIGHT = [
        (f"{OLD}-10-4-06202026140037-W1003801.JPG", -5, -1, 1.93, "river at 2 ft, dry board"),
        (f"{OLD}-10-4-11132026114128-W1004972.JPG", 0, -6, 1.0, "stain from 1.8 ft down"),
        (f"{OLD}-10-4-10312026111712-W1004879.JPG", -1, -6, 1.01, "stain from 1.5 ft down"),
    ]

    def test_the_end_of_the_staff_not_the_end_of_its_reflection(self):
        for name, dx, dy, level, was in self.IN_THE_REFLECTION:
            with self.subTest(photo=name[16:], was=was):
                r = g.read_one(old_frame(name, dx, dy), OLD)
                self.assertAlmostEqual(r["level"], level, delta=0.15)

    def test_a_surface_under_a_stain_is_still_found(self):
        for name, dx, dy, level, shows in self.STILL_RIGHT:
            with self.subTest(photo=name[16:], shows=shows):
                self.assertAlmostEqual(g.read_one(old_frame(name, dx, dy), OLD)["level"], level, delta=0.12)


class Storm(unittest.TestCase):
    """
    The first storm, 2026-11-27/28: brown water, the board wet to under the
    "3", the staff's reflection starting right at the surface.
    """

    def test_water_at_the_foot_of_the_2(self):
        r = g.read_one(frame(STORM), TRUSS)
        self.assertAlmostEqual(r["level"], 2.0, delta=0.06)

    def test_infrared_frame_with_the_2_part_covered(self):
        # Read 0.67 ft (a ripple in the staff's reflection) and was held by
        # the gate, leaving the page a day old at 1.9 while Max read 2.25 off
        # the photo. The foot of the "2" is under water and the rest is not.
        r = g.read_one(frame(NIGHT), TRUSS)
        self.assertGreater(r["level"], 2.0, "read below the foot of the 2, which is under water")
        self.assertLess(r["level"], 2.3)
        self.assertNotEqual(r["confidence"], "low")

    def test_brown_water_is_followed_up_the_wet_staff(self):
        # The same afternoon with the river higher. Used to come out a foot
        # low from 3 ft up: the lower edge of a numeral's reflection.
        for level in (2.2, 3.0, 3.4, 3.8, 4.5):
            with self.subTest(level=level):
                r = g.read_one(raised(STORM, level), TRUSS)
                self.assertAlmostEqual(r["level"], level, delta=0.2)

    def test_and_in_infrared(self):
        # In infrared the staff fades into its reflection over half a dozen
        # rows, and the staff's column took the bottom of the fade: 0.15 ft
        # low to 4 ft and up to 0.45 ft low above that. The rock beside the
        # board shows the surface itself (THE ROCK GOES DARK).
        for name in (NIGHT, DARK, DUSK):
            for level in (2.5, 3.0, 3.6, 4.2, 4.5, 5.0, 5.5, 6.0):
                with self.subTest(photo=name[16:30], level=level):
                    r = g.read_one(raised(name, level), TRUSS)
                    self.assertAlmostEqual(r["level"], level, delta=0.15)

    def test_three_photos_of_a_river_that_did_not_move_read_the_same(self):
        # 7:12 (infrared), 8:12 and 9:24 on 2026-11-28, flow at Underwood 860
        # to 851 cfs. The page went 2.1, 1.9 and would have gone 2.3.
        names = (NIGHT, f"{TRUSS}-76-4-11282026081238-OD-SYFW00347.jpg", f"{TRUSS}-76-4-11282026092448-C-SYFW00348.jpg")
        levels = [g.read_one(frame(n), TRUSS)["level"] for n in names]
        self.assertLess(max(levels) - min(levels), 0.1, levels)

    def test_a_whole_numeral_over_dark_water_is_not_taken_for_a_mirror_image(self):
        for name, level, tol, shows in READ_BY_EYE[:6]:          # the six of 2026-11-27, water at the foot of the 2
            with self.subTest(photo=name[16:]):
                img, cal = registered(name)
                self.assertIsNone(g.numeral_and_reflection(frame(name), cal, 0, 9999))

    def test_a_board_wet_from_top_to_bottom_is_still_read(self):
        # Went unread from 2 to 3.4 ft: "does not match the calibrated view".
        for name in (STORM, NIGHT):
            for level in (2.3, 3.0, 3.8, 4.6, 5.5):
                with self.subTest(frame=name[16:30], level=level):
                    r = g.read_one(raised(name, level, wet=True), TRUSS)
                    self.assertAlmostEqual(r["level"], level, delta=0.25)
                    self.assertNotEqual(r["confidence"], "high")


class MirrorWater(unittest.TestCase):
    """
    Water that mirrors the staff at full brightness. See mirrored(). What
    is asserted is what the reader does today; the gaps are written down as
    expected failures so that closing one shows up here.
    """

    def test_a_numeral_on_wet_board_and_its_mirror_image(self):
        for wet in (False, True):
            for level in (2.0, 2.1, 2.2, 2.3):
                with self.subTest(level=level, whole_board_wet=wet):
                    r = g.read_one(mirrored(STORM, level, wet=wet), TRUSS)
                    self.assertAlmostEqual(r["level"], level, delta=0.12)

    def test_up_the_staff_it_is_never_a_foot_out(self):
        # 0.3 ft is not good enough, and is where things stand: against a
        # mirror the reader has the wall and whatever numeral is in reach.
        for name, wet in ((STORM, False), (STORM, True), (DRY, False)):
            for level in (2.4, 2.6, 2.8, 3.0, 3.2, 3.4, 3.7, 4.0, 4.3, 4.6, 5.0):
                with self.subTest(frame=name[16:30], whole_board_wet=wet, level=level):
                    r = g.read_one(mirrored(name, level, wet=wet), TRUSS)
                    self.assertAlmostEqual(r["level"], level, delta=0.3)

    def test_a_perfect_mirror_under_a_dry_board_at_low_water_is_refused_not_guessed(self):
        for level in (1.3, 1.6, 2.0):
            with self.subTest(level=level):
                with self.assertRaises(ValueError):
                    g.read_one(mirrored(DRY, level), TRUSS)

    @unittest.expectedFailure
    def test_GAP_a_dim_mirror_under_a_dry_board_just_over_two_feet(self):
        # Reads 0.3 to 0.4 ft low: the board runs into a reflection four
        # fifths as bright and the reader takes the reflection for board.
        for level in (2.1, 2.2, 2.3):
            r = g.read_one(mirrored(DRY, level, gain=0.8), TRUSS)
            self.assertAlmostEqual(r["level"], level, delta=0.15)


def wet_above(name):
    """
    The frame with the board between the "3" and the top of the "2" as dark
    as its own wet band: how the flood of 2026-11-27/28 left the board, on a
    photo from before it (so the river can be anywhere under the "2").
    """
    img, cal = registered(name)

    def row(ft):
        return int(round(cal["a"] + cal["b"] * ft))

    x0, x1 = 540, 558
    patch = img.crop((x0, row(1.90), x1, row(1.58)))
    top, bottom = row(3.0), row(2.53)
    img.paste(patch.resize((x1 - x0, bottom - top)), (x0, top))
    return img, cal


def foot_mirror(img, cal, level, gain=1.0):
    """
    Flat water at `level` ft for a foot: the foot of board and wall above it
    again below it, upside down, at `gain` of its brightness, and the
    frame's own water under that. (mirrored() turns the whole frame over,
    dry white board and all, which no photo has shown.)
    """
    from PIL import ImageOps
    img = img.copy()
    s = int(round(cal["a"] + cal["b"] * level))
    depth = int(round(cal["px_per_ft"]))
    flip = ImageOps.flip(img.crop((0, s - depth, img.size[0], s)))
    if gain != 1.0:
        flip = flip.point(lambda v: int(v * gain))
    img.paste(flip, (0, s))
    return png(img)


def water_moved_up(img, cal, surface, level):
    """The image with its own water, from frame row `surface` down, moved up to `level` ft."""
    top = int(round(cal["a"] + cal["b"] * level))
    W, H = img.size
    water = img.crop((0, surface, W, H - 20))
    out = img.copy()
    out.paste(water.crop((0, 0, W, min(water.height, H - 20 - top))), (0, top))
    return png(out)


def png(img):
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class TheWayBackDown(unittest.TestCase):
    """
    The morning after the storm, 2026-11-29: the river dropping under a board
    still dark from the flood, the "2" whole with wet board under its foot.
    The page said 2.00, the foot of the "2", and Max said the picture did
    not back that up. It would have gone on saying it down to 1.5 ft.
    """

    def test_the_photo(self):
        r = g.read_one(frame(CLEAR), TRUSS)
        self.assertAlmostEqual(r["level"], 1.74, delta=0.08)
        self.assertEqual(r["confidence"], "medium")
        self.assertIn("mirror image", r["notes"])

    def test_the_afternoon_it_swung(self):
        # 2026-11-29, 11:35 to 14:16, and the next morning: a ripple on the
        # water, the mirror image of the "2" dim and running on down the
        # column. Read that day as 2.00 (four, at high confidence), 1.52,
        # 1.44, 1.52 and 1.68; the river was near 1.70 throughout (infrared
        # photos at 15:41 and 15:59 read 1.70 and 1.68 from the rock).
        afternoon = ("66-4-11292026113547-V-SYFW00358", "66-4-11292026115529-V-SYFW00360",
                     "66-4-11292026121653-OD-SYFW00362", "65-4-11292026122835-V-SYFW00363",
                     "66-4-11292026133215-V-SYFW00365", "66-4-11292026133318-V-SYFW00367",
                     "65-4-11292026134420-V-SYFW00369", "65-4-11292026141654-OD-SYFW00371")
        read = []
        for name in afternoon:
            with self.subTest(photo=name):
                r = g.read_one(frame(f"{TRUSS}-{name}.jpg"), TRUSS)
                self.assertAlmostEqual(r["level"], 1.70, delta=0.07)
                self.assertEqual(r["confidence"], "medium")
                read.append(r["level"])
        self.assertLessEqual(max(read) - min(read), 0.1, "one river, one afternoon")
        r = g.read_one(frame(f"{TRUSS}-61-3-11302026082214-OD-SYFW00379.jpg"), TRUSS)
        self.assertAlmostEqual(r["level"], 1.78, delta=0.06)       # the flow was up 12%

    def test_flat_water_under_the_2_at_other_levels(self):
        img, cal = registered(CLEAR)
        for level in (1.75, 1.8, 1.85, 1.9):
            for gain in (1.0, 0.85, 0.7):
                with self.subTest(level=level, gain=gain):
                    r = g.read_one(foot_mirror(img, cal, level, gain), TRUSS)
                    self.assertAlmostEqual(r["level"], level, delta=0.1)

    def test_and_on_a_photo_with_more_board_to_show(self):
        img, cal = wet_above(WET)
        for level in (1.6, 1.7, 1.8, 1.9):
            with self.subTest(level=level):
                r = g.read_one(foot_mirror(img, cal, level, 0.85), TRUSS)
                self.assertAlmostEqual(r["level"], level, delta=0.1)

    def test_dark_water_under_the_wet_board(self):
        # No mirror image at all: open water from beside the staff, which
        # shows no board in it, under the "2". (The photo's own water from
        # under the staff will not do: it starts with a dark strip and then
        # the staff's reflection, which is a mirror by another name.) No
        # real photo has shown this, so whatever is read is low confidence.
        # The water goes right across the wall beside the staff, as a river
        # does: with rock left standing under the "surface" either side, the
        # wall says the water is lower (THE WALL IS STILL ROCK UNDER IT).
        img, cal = wet_above(WET)
        surface = int(g.read_one(frame(WET), TRUSS)["pixel_waterline_y"])
        x0, x1 = cal["staff_x"]
        for level in (1.6, 1.7, 1.8):
            with self.subTest(level=level):
                out = img.copy()
                top = int(round(cal["a"] + cal["b"] * level))
                W, H = out.size
                open_water = img.crop((x0 - 110, surface + 4, x0 - 30, H - 20))
                for x in range(x0 - 200, x1 + 200, 80):
                    out.paste(open_water.crop((0, 0, 80, min(open_water.height, H - 20 - top))), (x, top))
                r = g.read_one(png(out), TRUSS)
                self.assertAlmostEqual(r["level"], level, delta=0.1)
                self.assertEqual(r["confidence"], "low")

    def test_water_at_the_foot_of_the_2_is_left_there(self):
        for name, level, tol, shows in READ_BY_EYE[:6]:          # 2026-11-27, the river at the "2"
            with self.subTest(photo=name[16:]):
                img, cal = registered(name)
                self.assertIsNone(g.under_a_whole_numeral(frame(name), cal, cal["a"] + cal["b"] * 2.0))

    def test_only_a_reading_on_a_foot_mark_is_looked_under(self):
        img, cal = registered(CLEAR)
        on_the_mark = cal["a"] + cal["b"] * 2.0
        self.assertEqual(g.under_a_whole_numeral(frame(CLEAR), cal, on_the_mark)["how"], "mirror")
        for level in (2.2, 1.8, 2.6):
            with self.subTest(level=level):
                self.assertIsNone(g.under_a_whole_numeral(frame(CLEAR), cal, cal["a"] + cal["b"] * level))

    def test_a_dry_board_shows_no_numeral_to_look_under(self):
        img, cal = registered(DRY)
        self.assertIsNone(g.under_a_whole_numeral(frame(DRY), cal, cal["a"] + cal["b"] * 1.0))


def moved(name, dx):
    """The frame as the camera would take it turned dx pixels: everything dx columns to the right."""
    img = Image.open(io.BytesIO(frame(name))).convert("RGB")
    out = Image.new("RGB", img.size, (0, 0, 0))
    out.paste(img, (dx, 0))
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    return buf.getvalue()


class Sideways(unittest.TestCase):
    """
    The staff's column is eight pixels wide and the wet-board rules belong
    to the columns they were worked out on: read one or two columns over,
    25 of the 68 photos of November 2026 changed, up to 0.9 ft. The reader
    holds the column where it has been since 2026-11-18 by the board's
    right-hand edge.
    """

    def test_the_settled_view_is_left_alone(self):
        # Every frame since 2026-11-18 sits within half a column of the reference.
        for name in (DRY, WET, GLARE, STORM, NIGHT):
            with self.subTest(photo=name[16:]):
                cal = g.register_sideways(frame(name), g.calibration_for(TRUSS, (1280, 720)))
                self.assertEqual(cal["side"], 0)
                self.assertLess(abs(cal["side_measured"]), 0.5)

    def test_a_camera_that_turns_a_few_columns_reads_the_same(self):
        for name in (DRY, WET, STORM, NIGHT):
            was = g.read_one(frame(name), TRUSS)
            for dx in (-3, -2, 2, 3, 5):
                with self.subTest(photo=name[16:], columns=dx):
                    r = g.read_one(moved(name, dx), TRUSS)
                    self.assertEqual(r["registration_side"], dx)
                    self.assertAlmostEqual(r["level"], was["level"], delta=0.045)

    def test_the_first_day_is_read_on_the_same_columns_of_the_board(self):
        # The calibration frame itself, taken before the view settled 1.4 columns over.
        first = f"{TRUSS}-100-4-11142026130143-SYFW00141.jpg"
        r = g.read_one(frame(first), TRUSS)
        self.assertEqual(r["registration_side"], -1)
        self.assertAlmostEqual(r["level"], 1.01, delta=0.05)          # the day Max read 1.0 ft

    def test_no_edge_no_move(self):
        # The old camera has no edge in its calibration, and a blank frame shows none.
        self.assertEqual(g.register_sideways(frame(DRY), g.calibration_for(OLD, (880, 660)))["side"], 0)
        blank = io.BytesIO()
        Image.new("RGB", (1280, 720), (120, 120, 120)).save(blank, format="PNG")
        cal = g.register_sideways(blank.getvalue(), g.calibration_for(TRUSS, (1280, 720)))
        self.assertEqual((cal["side"], cal["side_measured"]), (0, None))


class Infrared(unittest.TestCase):
    """
    In infrared the board's reflection is as bright as the board, and the
    staff's column read on into it in every infrared frame there was: 0.81
    and 0.89 ft on a river at 1.01, 0.69 on one at 2.15. Then the first
    frame in full dark, 2026-11-28 21:24: the wall, lit by the flash, did
    not match its daylight reference, the reader took that for a flood and
    said 6.3 ft on a river at 2.0. The page sat on the afternoon's number
    for fifteen hours. The rock right beside the board is lit down to the
    water and black from there, and that is what is read now.
    """

    ALL = ((DUSK, 1.01), (DAWN, 1.01), (NIGHT, 2.15), (DARK, 2.0))

    def test_infrared_is_told_from_daylight(self):
        for name, grey in ((DUSK, True), (DAWN, True), (NIGHT, True), (DARK, True), (DRY, False), (FOG, False),
                           (GLARE, False), (STORM, False)):
            with self.subTest(photo=name[16:]):
                self.assertEqual(g.is_infrared(frame(name)), grey)

    def test_every_infrared_photo_reads_where_the_rock_goes_dark(self):
        for name, level in self.ALL:
            with self.subTest(photo=name[16:]):
                r = g.read_one(frame(name), TRUSS)
                self.assertTrue(r["infrared"])
                self.assertEqual(r["wall_used"], "sides")
                self.assertAlmostEqual(r["level"], level, delta=0.08)
                self.assertEqual(r["confidence"], "medium")

    def test_the_dark_photo_is_not_a_flood(self):
        r = g.read_one(frame(DARK), TRUSS)
        self.assertLess(r["level"], 2.1, "the whole 2 is showing")
        self.assertGreater(r["level"], 1.9, "and the water is at its foot")

    def test_the_top_of_the_wet_band_is_not_the_surface(self):
        # On 2026-11-28 the rock was wet, and darker, from 3.1 ft down in
        # both photos: both sides fall there too.
        for name in (NIGHT, DARK):
            with self.subTest(photo=name[16:]):
                img, cal = registered(name)
                found = g.infrared_surface(frame(name), cal)
                self.assertLess(g.level_at(cal, found["y"]), 2.5)

    def test_daylight_is_left_alone(self):
        for name in (DRY, WET, STORM, FOG):
            with self.subTest(photo=name[16:]):
                try:
                    r = g.read_one(frame(name), TRUSS)
                except ValueError:
                    continue
                self.assertNotEqual(r["wall_used"], "sides")

    def test_a_camera_with_no_sides_named_is_read_as_before(self):
        cal = g.calibration_for(OLD, (880, 660))
        self.assertIsNone(g.infrared_surface(frame(DARK), cal))

    def test_nothing_found_and_it_is_not_leaned_on(self):
        # With the rule finding nothing, an infrared frame goes back to the
        # staff's column, and is low confidence unless the wall brackets it.
        keep = g.infrared_surface
        g.infrared_surface = lambda *a, **k: None
        try:
            for name in (DUSK, DAWN):
                with self.subTest(photo=name[16:]):
                    r = g.read_one(frame(name), TRUSS)
                    self.assertEqual(r["confidence"], "low")
            r = g.read_one(frame(NIGHT), TRUSS)
            self.assertEqual(r["wall_used"], "bracket")
            self.assertNotEqual(r["confidence"], "low")
        finally:
            g.infrared_surface = keep

    def test_rain_in_the_flash_and_the_wall_is_not_believed_alone(self):
        # Published as 6.3 ft on 2026-11-30 (Max: "oh my goodness the gauge
        # says 6.3 feet ... the gauge is at 1.75"). The rock right of the
        # staff is under a bright blur, so the sides show nothing; the wall
        # then "went under water" at 6.3 ft with no step on the staff there.
        r = g.read_one(frame(RAIN), TRUSS)
        self.assertAlmostEqual(r["level"], 1.75, delta=0.1)
        self.assertEqual(r["confidence"], "low")
        self.assertNotEqual(r["wall_used"], "estimate")

    def test_the_numerals_vouch_for_the_number(self):
        # The same photo, apart from the rule that keeps the wall out of
        # infrared: 6.3 ft is refused, flow or no flow, because the "2" to
        # the "5" stand on the board in plain sight under it.
        img, cal = registered(RAIN)
        self.assertEqual(g.numerals_standing(frame(RAIN), cal), [2, 3, 4, 5])
        self.assertEqual(g.numerals_veto(frame(RAIN), cal, 6.27), [2, 3, 4, 5])
        self.assertEqual(g.numerals_veto(frame(RAIN), cal, 1.68), [])
        self.assertEqual(g.numerals_veto(frame(RAIN), cal, 2.2), [], "numerals above it: those below may be mirrored")
        # And over the top of the board, where the wall alone is asked.
        self.assertEqual(g.numerals_veto(frame(RAIN), cal, 8.0), [2, 3, 4, 5])

    def test_no_numeral_speaks_against_a_reading_that_was_right(self):
        for name, level, tol, shows in READ_BY_EYE:
            if not name.startswith(TRUSS):
                continue
            with self.subTest(photo=name[16:]):
                img, cal = registered(name)
                self.assertEqual(g.numerals_veto(frame(name), cal, level + tol), [])

    def test_no_infrared_frame_takes_its_level_from_the_wall_alone(self):
        keep = g.infrared_surface
        g.infrared_surface = lambda *a, **k: None
        try:
            for name in (RAIN, DARK, NIGHT, DUSK, DAWN):
                with self.subTest(photo=name[16:]):
                    try:
                        r = g.read_one(frame(name), TRUSS)
                    except ValueError:
                        continue                    # unread is allowed; a number off the wall is not
                    self.assertNotEqual(r["wall_used"], "estimate")
        finally:
            g.infrared_surface = keep

    def test_a_daylight_frame_of_the_same_river_agrees_with_it(self):
        dusk = g.read_one(frame(DUSK), TRUSS)
        day = g.read_one(frame(DRY), TRUSS)
        self.assertAlmostEqual(dusk["level"], day["level"], delta=0.06)


class HighWater(unittest.TestCase):

    def test_follows_the_water_up_the_staff(self):
        # 4.5 and 5.5 ft put the lower registration rows under water; before
        # 2026-11-26 every frame above about 3.7 ft was rejected.
        for level in (1.5, 2.5, 3.5, 4.5, 5.5):
            with self.subTest(level=level):
                r = g.read_one(flooded(DRY, level, 376), TRUSS)
                self.assertAlmostEqual(r["level"], level, delta=0.1)

    def test_partial_registration_is_never_high_confidence(self):
        r = g.read_one(flooded(DRY, 4.5, 376), TRUSS)
        self.assertIsNotNone(r["registration_rows"])
        self.assertNotEqual(r["confidence"], "high")

    def test_staff_reading_is_used_while_the_staff_can_be_read(self):
        for level in (2.5, 4.5):
            with self.subTest(level=level):
                self.assertEqual(g.read_one(flooded(DRY, level), TRUSS)["method"], "pixels")


class OverTheStaff(unittest.TestCase):
    """
    From about 6 ft too little board shows to read, and at 7 ft it is under
    water. The level then comes from where the rock wall stops matching its
    dry reference, as an estimate. "The water can go all the way to 6 feet
    and even above the staff" (Max, 2026-11-26).
    """

    def test_top_of_the_staff_and_above(self):
        for level in (6.0, 6.5, 7.0, 7.5, 8.5, 10.0):
            for kind, image in (("muddy", flooded(DRY, level)), ("raised", raised(DRY, level))):
                with self.subTest(level=level, water=kind):
                    r = g.read_one(image, TRUSS)
                    self.assertAlmostEqual(r["level"], level, delta=0.2)
                    if level <= 6.0 and r["method"] == "pixels":
                        continue        # the last of the board, read between the wall's two bounds
                    self.assertEqual(r["method"], "wall")
                    self.assertEqual(r["confidence"], "low", "a wall estimate must never pass for a staff reading")
                    self.assertEqual(r["over_staff"], level > 7.1)       # the board's top is at 7.07 ft

    def test_wet_overcast_frame_too(self):
        for level in (6.5, 8.0):
            with self.subTest(level=level):
                r = g.read_one(flooded(WET, level), TRUSS)
                self.assertEqual(r["method"], "wall")
                self.assertAlmostEqual(r["level"], level, delta=0.25)

    def test_a_frame_unreadable_at_low_water_is_still_skipped(self):
        # Sun on staff and wall, river at 1 ft: the wall has nothing to say
        # below WALL_ONLY_MIN_FT and the frame must stay unread, not be
        # guessed at.
        with self.assertRaises(ValueError):
            g.read_one(frame(WASHED), TRUSS)

    def test_a_different_scene_gives_nothing(self):
        blank = io.BytesIO()
        Image.new("RGB", (1280, 720), (120, 110, 100)).save(blank, format="JPEG")
        with self.assertRaises(ValueError):
            g.read_one(blank.getvalue(), TRUSS)


class WetStaff(unittest.TestCase):

    def test_water_part_way_up_the_wet_band_is_found(self):
        # Before 2026-11-26 every one of these read 1.92 ft: the board from
        # the band edge down to the water is as dark as the water.
        for level in (1.4, 1.5, 1.6, 1.7, 1.8):
            with self.subTest(level=level):
                r = g.read_one(raised(WET, level), TRUSS)
                self.assertAlmostEqual(r["level"], level, delta=0.12)

    def test_a_surface_really_at_the_band_edge_is_left_alone(self):
        for name in (WET, DRY):
            for level in (1.9, 2.0, 2.2):
                with self.subTest(frame=name[16:30], level=level):
                    r = g.read_one(raised(name, level), TRUSS)
                    self.assertAlmostEqual(r["level"], level, delta=0.1)

    def test_muddy_water_in_the_band_is_never_read_below_the_water(self):
        # Flat brown water gives the board nothing to stand out against. The
        # reading may stay at the band edge; it must not drop under the river.
        for level in (1.5, 1.7):
            with self.subTest(level=level):
                r = g.read_one(flooded(WET, level), TRUSS)
                self.assertGreaterEqual(r["level"], level - 0.12)
                self.assertLessEqual(r["level"], 1.96)


class Wall(unittest.TestCase):
    """The rock wall beside the staff: a bound on where the water can be."""

    def bound(self, image_bytes):
        cal = g.calibration_for(TRUSS, g.image_size(image_bytes))
        dy, corr = g.register_frame(image_bytes, cal)
        if corr < cal["min_corr"]:                 # high water: register on the dry upper staff, as read_one does
            dy = g.register_upper(image_bytes, cal)[0]
        cal = g.shift_calibration(cal, dy)
        wall = g.wall_dry_extent(image_bytes, cal)
        return None if wall is None else g.level_at(cal, wall["dry_to_y"])

    def test_never_puts_the_wall_under_water_on_real_frames(self):
        for name in (DRY, WET, FOG):
            with self.subTest(frame=name[16:30]):
                level = g.read_one(frame(name), TRUSS)["level"]
                dry_to = self.bound(frame(name))
                self.assertIsNotNone(dry_to)
                self.assertGreaterEqual(dry_to, level - 0.05)

    def test_follows_a_flood_and_stays_on_the_dry_side(self):
        for level in (1.5, 2.5, 4.0, 5.0):
            for image in (flooded(DRY, level), raised(DRY, level)):
                with self.subTest(level=level):
                    dry_to = self.bound(image)
                    self.assertGreaterEqual(dry_to, level - 0.10, "wall called dry under the water")
                    self.assertLessEqual(dry_to, level + 0.6)

    def test_a_reading_in_dry_rock_is_not_accepted(self):
        # Fog, wet staff, water raised to 1.5: the staff column says 1.96
        # (the band edge) and the wall is dry well below that.
        r = g.read_one(raised(FOG, 1.5), TRUSS)
        self.assertLess(r["level"], 1.7)
        self.assertIsNotNone(r["wall_used"])


def baseline(level, cfs, stamp, version=None):
    return {"level": level, "baseline_level": level, "baseline_cfs": cfs,
            "baseline_photo_stamp": stamp, "newest_image_stamp": stamp,
            "reader_version": g.READER_VERSION if version is None else version}


def at(stamp):
    return datetime.strptime(stamp, g.STAMP_FMT)


class WetRockIsNotWater(unittest.TestCase):
    """2026-12-02: the river down from 3.0 ft to 2.4, the reader still on the foot of the 3."""

    def test_the_morning_the_river_had_dropped(self):
        for name in (FALLEN, f"{TRUSS}-54-4-12022026092418-C-SYFW00398.jpg"):
            with self.subTest(photo=name[16:]):
                r = g.read_one(frame(name), TRUSS)
                self.assertLess(r["level"], 2.5, "still reading the end of the dry board")
                self.assertGreater(r["level"], 2.25)
                self.assertEqual(r["wall_used"], "wet")
                self.assertNotEqual(r["confidence"], "high")
                self.assertIn("wet rock", r["notes"])

    def test_the_wall_says_how_far_down_it_is_still_rock(self):
        img, cal = registered(FALLEN)
        cal = dict(cal, **{k: v for k, v in g.register_sideways(frame(FALLEN), cal).items() if k.startswith("side")})
        wall = g.wall_dry_extent(frame(FALLEN), cal)
        self.assertAlmostEqual(g.level_at(cal, wall["dry_to_y"]), 3.08, delta=0.1)     # the old high-water line
        self.assertAlmostEqual(g.level_at(cal, wall["faint_to_y"]), 2.48, delta=0.1)   # where the rock goes under
        self.assertGreaterEqual(wall["faint_rows"], 10)
        self.assertGreaterEqual(wall["faint_match"], g.WALL_WET)

    def test_water_at_the_foot_of_the_3_is_left_there(self):
        # The day before: the same step on the staff, and it was the river.
        for name in (f"{TRUSS}-52-4-12012026121702-OD-SYFW00386.jpg", f"{TRUSS}-51-4-12012026152145-V-SYFW00394.jpg"):
            with self.subTest(photo=name[16:]):
                r = g.read_one(frame(name), TRUSS)
                self.assertAlmostEqual(r["level"], 2.97, delta=0.06)
                self.assertNotEqual(r["wall_used"], "wet")

    def test_no_other_daylight_photo_read_by_eye_is_touched(self):
        for name, level, tol, shows in READ_BY_EYE[:-2]:
            with self.subTest(photo=name[16:]):
                self.assertNotEqual(g.read_one(frame(name), TRUSS).get("wall_used"), "wet")


class TheFlowMustNotGoDark(unittest.TestCase):
    """USGS on 2026-12-01: 4,830 cfs for a river at 1,170, then nothing for eighteen hours."""

    NOW = datetime(2026, 12, 1, 14, 24, tzinfo=g.PACIFIC)

    def answer(self, flows, stage=4.27, step_min=15, end=None):
        end = end or self.NOW.replace(minute=15)
        times = [end - timedelta(minutes=step_min * (len(flows) - 1 - i)) for i in range(len(flows))]

        def series(code, values):
            return {"variable": {"variableCode": [{"value": code}]},
                    "values": [{"value": [{"value": str(v), "dateTime": t.isoformat()} for t, v in zip(times, values)]}]}
        return {"value": {"timeSeries": [series("00060", flows), series("00065", [stage] * len(flows))]}}

    def test_an_ordinary_answer(self):
        out = g.flow_from_usgs(self.answer([1150, 1160, 1170, 1160, 1180]), self.NOW)
        self.assertEqual(out["usgs_cfs"], 1180.0)
        self.assertEqual(out["usgs_stage_ft"], 4.27)

    def test_four_times_the_flow_in_fifteen_minutes_is_not_the_river(self):
        out = g.flow_from_usgs(self.answer([1150, 1160, 1170, 1160, 4830]), self.NOW)
        self.assertEqual(out["usgs_cfs"], 1160.0, "the value before the spike")
        # ... and a real storm rise, 17% in the hour, is.
        out = g.flow_from_usgs(self.answer([1000, 1040, 1080, 1120, 1170]), self.NOW)
        self.assertEqual(out["usgs_cfs"], 1170.0)

    def test_missing_markers_at_the_end_do_not_hide_the_values_before_them(self):
        out = g.flow_from_usgs(self.answer([1150, 1160, 1170, -999999, -999999]), self.NOW)
        self.assertEqual(out["usgs_cfs"], 1170.0)

    def test_a_flow_from_hours_back_is_no_flow(self):
        late = self.NOW + timedelta(hours=8)
        self.assertNotIn("usgs_cfs", g.flow_from_usgs(self.answer([1150, 1160, 1170, 1160, 1180]), late))
        self.assertNotIn("usgs_cfs", g.flow_from_usgs(self.answer([-999999] * 5), self.NOW))
        self.assertEqual(g.flow_from_usgs({"value": {"timeSeries": []}}, self.NOW), {})

    def forecast(self, issued="2026-12-02T15:53:00Z", units="kcfs"):
        return {"issuedTime": issued, "secondaryUnits": units, "data": [
            {"validTime": "2026-12-02T18:00:00Z", "primary": 3.99, "secondary": 0.918},
            {"validTime": "2026-12-03T00:00:00Z", "primary": 3.91, "secondary": 0.851},
            {"validTime": "2026-12-03T06:00:00Z", "primary": 3.85, "secondary": -999},
        ]}

    def test_the_forecast_stands_in(self):
        at_one = datetime(2026, 12, 2, 13, 0, tzinfo=g.PACIFIC)          # half way between the two points
        out = g.flow_from_forecast(self.forecast(), at_one)
        self.assertAlmostEqual(out["usgs_cfs"], 885.0, delta=1.0)
        self.assertEqual(out["flow_source"], "forecast")
        before_it = datetime(2026, 12, 2, 8, 0, tzinfo=g.PACIFIC)        # two hours before its first point
        self.assertEqual(g.flow_from_forecast(self.forecast(), before_it)["usgs_cfs"], 918.0)

    def test_an_old_forecast_or_one_that_does_not_reach_is_no_flow(self):
        at_one = datetime(2026, 12, 2, 13, 0, tzinfo=g.PACIFIC)
        self.assertEqual(g.flow_from_forecast(self.forecast(issued="2026-11-30T15:53:00Z"), at_one), {})
        self.assertEqual(g.flow_from_forecast(self.forecast(units="furlongs"), at_one), {})
        self.assertEqual(g.flow_from_forecast(self.forecast(), at_one + timedelta(hours=12)), {})
        self.assertEqual(g.flow_from_forecast({}, at_one), {})


class Plausibility(unittest.TestCase):

    def test_the_river_moved_and_the_number_did_not(self):
        # 2026-12-02: 3.0 ft at 1,160 cfs the day before; at 7:40 the flow is
        # 988 and the photo reads 3.0 again, the foot of the 3 over wet board.
        prev = baseline(3.0, 1160.0, "12012026121702")
        photo = at("12022026074011")
        doubt = g.check_plausibility(3.0, photo, 988.0, prev, [])
        self.assertEqual(doubt["rule"], "stuck")
        self.assertEqual(g.check_plausibility(3.0, photo, 962.0, prev, [], track=False)["rule"], "stuck")
        self.assertEqual(g.check_plausibility(3.04, photo, 918.0, prev, [])["rule"], "stuck")
        # A reading that has gone the way the flow went is not stuck ...
        for level in (2.9, 2.78, 2.6, 2.4):
            with self.subTest(level=level):
                self.assertIsNone(g.check_plausibility(level, photo, 988.0, prev, []))
        # ... nor is one on a flow that has not moved the river that far yet.
        self.assertIsNone(g.check_plausibility(3.0, at("12012026212359"), 1120.0, prev, []))
        self.assertIsNone(g.check_plausibility(3.0, at("12022026033000"), 1080.0, prev, []))

    def test_a_rising_river_and_a_number_that_did_not_rise(self):
        prev = baseline(2.0, 756.0, "11302026092422")
        self.assertEqual(g.check_plausibility(2.0, at("11302026170000"), 1040.0, prev, [])["rule"], "stuck")
        self.assertEqual(g.check_plausibility(1.9, at("11302026170000"), 1040.0, prev, [])["rule"], "stuck")
        self.assertIsNone(g.check_plausibility(2.4, at("11302026170000"), 1040.0, prev, []))

    def test_a_number_that_has_always_read_so_at_this_flow_is_not_stuck(self):
        prev = baseline(3.0, 1160.0, "12012026121702")
        history = [{"level": 3.0, "usgs_cfs": q, "confidence": "high",
                    "reader_version": g.READER_VERSION} for q in (960.0, 990.0, 1010.0)]
        self.assertIsNone(g.check_plausibility(3.0, at("12022026074011"), 988.0, prev, history))
        forecasts = [dict(e, flow_source="forecast") for e in history]
        self.assertEqual(g.check_plausibility(3.0, at("12022026074011"), 988.0, prev, forecasts)["rule"], "stuck")

    def test_a_drop_the_flow_explains_is_not_held(self):
        # The right reading that morning: down 0.6 ft with the flow down 15
        # to 17%. Until 2026-12-02 any jump over half a foot needed 25%.
        prev = baseline(3.0, 1160.0, "12012026121702")
        for cfs in (988.0, 962.0):
            with self.subTest(cfs=cfs):
                self.assertIsNone(g.check_plausibility(2.4, at("12022026074011"), cfs, prev, []))
        # The flow has to be there all the same.
        self.assertEqual(g.check_plausibility(2.4, at("12022026074011"), 1090.0, prev, [])["rule"], "flow")
        self.assertEqual(g.check_plausibility(1.9, at("12022026074011"), 988.0, prev, [])["rule"], "flow")

    def test_the_misread_of_2026_11_26_is_held(self):
        # 1.1 ft from the 9:23 photo at 508 cfs; 96 minutes later 1.9 at 514.
        prev = baseline(1.1, 508.0, "11262026092337")
        doubt = g.check_plausibility(1.9, at("11262026105931"), 514.0, prev, [])
        self.assertIsNotNone(doubt)
        self.assertEqual(doubt["rule"], "steady")
        with_track_off = g.TRACK_FLOW
        g.TRACK_FLOW = 0.0
        try:
            self.assertEqual(g.check_plausibility(1.9, at("11262026105931"), 514.0, prev, [])["rule"], "flow")
        finally:
            g.TRACK_FLOW = with_track_off

    def test_a_foot_in_an_hour_is_held_whatever_the_flow_says(self):
        prev = baseline(1.5, 600.0, "11262026120000")
        doubt = g.check_plausibility(2.6, at("11262026123000"), 900.0, prev, [])
        self.assertEqual(doubt["rule"], "rate")

    def test_small_steps_pass_when_the_flow_has_moved(self):
        prev = baseline(1.1, 508.0, "11262026092337")
        self.assertIsNone(g.check_plausibility(1.5, at("11262026105931"), 560.0, prev, []))
        self.assertIsNone(g.check_plausibility(1.2, at("11262026105931"), 514.0, prev, []))

    def test_the_afternoon_of_2026_11_29(self):
        # 1.8 ft at 667 cfs at 10:06. Then, flow within 3% all afternoon,
        # the photos read 2.0, 1.5, 2.0, 1.8, 1.7 and the page showed each.
        prev = baseline(1.8, 667.0, "11292026092440")
        for level, cfs in ((2.0, 660.0), (1.5, 653.0), (1.44, 653.0), (2.0, 646.0)):
            with self.subTest(level=level):
                doubt = g.check_plausibility(level, at("11292026121653"), cfs, prev, [])
                self.assertEqual(doubt["rule"], "steady")
        for level, cfs in ((1.7, 653.0), (1.68, 646.0), (1.74, 667.0), (1.85, 660.0)):
            with self.subTest(level=level):
                self.assertIsNone(g.check_plausibility(level, at("11292026141654"), cfs, prev, []))

    def test_photos_that_agree_move_a_steady_river(self):
        # The baseline is the wrong one: two photos an hour apart say so.
        prev = baseline(2.0, 667.0, "11292026092440")
        one = {"photos": 1, "hours": 0.0, "spread": 0.0}
        quick = {"photos": 3, "hours": 0.5, "spread": 0.08}
        apart = {"photos": 2, "hours": 1.2, "spread": 0.05}
        split = {"photos": 5, "hours": 2.7, "spread": 0.56}
        for support in (None, one, quick, split):
            self.assertEqual(g.check_plausibility(1.7, at("11292026133215"), 653.0, prev, [], support=support)["rule"],
                             "steady")
        self.assertIsNone(g.check_plausibility(1.7, at("11292026133215"), 653.0, prev, [], support=apart))
        # ... but not past the rules that stop the impossible.
        self.assertEqual(g.check_plausibility(6.3, at("11292026133215"), 653.0, prev, [], support=apart)["rule"],
                         "rating")

    def test_the_track_follows_the_flow(self):
        # 1.7 ft at 653 cfs; the next morning the flow is up 12% and the
        # photo reads 1.78. Up 4%, the line gives +0.06 ft: 1.9 is on the
        # track, 2.0 is not.
        prev = baseline(1.7, 653.0, "11292026160304")
        self.assertIsNone(g.check_plausibility(1.78, at("11302026082214"), 733.0, prev, []))
        self.assertIsNone(g.check_plausibility(1.9, at("11292026212429"), 680.0, prev, []))
        self.assertEqual(g.check_plausibility(2.0, at("11292026212429"), 680.0, prev, [])["rule"], "steady")
        # A baseline from more than half a day back has no track to hold to.
        self.assertIsNone(g.check_plausibility(2.0, at("11302026082214"), 680.0, prev, []))

    def test_a_storm_rise_the_flow_confirms_passes(self):
        # Overnight: 1.1 ft at 508 cfs, 2.5 ft the next morning at 1,050.
        prev = baseline(1.1, 508.0, "11262026155800")
        self.assertIsNone(g.check_plausibility(2.5, at("11272026092400"), 1050.0, prev, []))

    def test_a_rise_the_flow_has_not_shown_yet_is_held_then_released(self):
        prev = baseline(1.1, 508.0, "11262026090000")
        self.assertIsNotNone(g.check_plausibility(1.8, at("11262026130000"), 560.0, prev, []))
        self.assertIsNone(g.check_plausibility(1.8, at("11262026130000"), 660.0, prev, []))

    def test_a_drop_needs_the_flow_to_drop(self):
        prev = baseline(2.4, 1000.0, "11262026090000")
        self.assertIsNotNone(g.check_plausibility(1.6, at("11262026150000"), 980.0, prev, []))
        self.assertIsNone(g.check_plausibility(1.6, at("11262026150000"), 760.0, prev, []))

    def test_level_up_with_flow_down_is_held(self):
        prev = baseline(1.1, 600.0, "11262026090000")
        self.assertIsNotNone(g.check_plausibility(1.9, at("11262026150000"), 420.0, prev, []))

    def test_without_flow_a_jump_waits_for_one(self):
        # Until 2026-11-30 only the rate rule applied without a flow, and a
        # jump slow enough for it was published unchecked.
        prev = baseline(1.1, 508.0, "11262026090000")
        for when in ("11262026150000", "11262026093000"):
            doubt = g.check_plausibility(1.9, at(when), None, prev, [])
            self.assertIsNotNone(doubt)
        self.assertEqual(g.check_plausibility(1.9, at("11262026150000"), None, prev, [])["rule"], "noflow")
        self.assertIsNone(g.check_plausibility(1.3, at("11262026150000"), None, prev, []))

    def test_without_flow_or_a_baseline_the_page_still_does_not_jump(self):
        prev = baseline(1.7, 653.0, "11292026160304", version=g.READER_VERSION - 1)
        photo = at("11292026212429")
        self.assertEqual(g.check_plausibility(6.3, photo, None, prev, [])["rule"], "noflow")
        self.assertIsNone(g.check_plausibility(1.9, photo, None, prev, []))
        self.assertIsNone(g.check_plausibility(2.4, photo, 1000.0, prev, []))

    def test_a_flow_off_the_end_of_the_line_still_bounds_the_staff(self):
        # 300 cfs is below every flow in RATING_CURVE and 4,000 above them
        # all: the staff reads about 1 ft or less at the one and over 5 ft at
        # the other, whatever the baseline and however slowly it got there.
        low = baseline(0.9, 240.0, "11262026090000")
        self.assertEqual(g.check_plausibility(6.3, at("11272026090000"), 300.0, low, [])["rule"], "rating")
        self.assertIsNone(g.check_plausibility(0.8, at("11272026090000"), 300.0, low, []))
        high = baseline(5.4, 3000.0, "11262026090000")
        self.assertEqual(g.check_plausibility(2.0, at("11272026090000"), 4000.0, high, [])["rule"], "rating")
        self.assertIsNone(g.check_plausibility(5.8, at("11272026090000"), 4000.0, high, []))

    def test_the_six_feet_of_a_rainy_night(self):
        # 2026-11-30 07:44: the 21:24 photo read 6.3 ft off the wall, the
        # baseline was 1.7 ft from 16:03 at 653 cfs, and USGS did not answer.
        # Ten runs before it, with a flow, it had been refused each time.
        prev = baseline(1.7, 653.0, "11292026160304")
        photo = at("11292026212429")
        self.assertEqual(g.check_plausibility(6.3, photo, None, prev, [])["rule"], "noflow")
        self.assertEqual(g.check_plausibility(6.3, photo, 733.0, prev, [])["rule"], "rating")
        self.assertIsNone(g.check_plausibility(1.7, photo, None, prev, []))
        self.assertIsNone(g.check_plausibility(1.7, photo, 733.0, prev, []))

    def test_a_reading_from_another_reader_version_is_not_judged(self):
        prev = baseline(1.1, 508.0, "11262026092337", version=g.READER_VERSION - 1)
        self.assertIsNone(g.check_plausibility(1.9, at("11262026105931"), 514.0, prev, []))

    def test_a_wrong_baseline_does_not_lock_out_a_right_reading(self):
        # The page is stuck on a bad 1.9. The next photo reads 1.1 at the
        # same flow, where the history has always read about 1.1.
        prev = baseline(1.9, 514.0, "11262026105931")
        history = [{"level": 1.1, "usgs_cfs": q, "confidence": "high",
                    "reader_version": g.READER_VERSION} for q in (478.0, 508.0, 520.0)]
        self.assertIsNone(g.check_plausibility(1.1, at("11262026113000"), 514.0, prev, history))
        self.assertIsNotNone(g.check_plausibility(1.1, at("11262026113000"), 514.0, prev, []))

    def test_history_does_not_release_a_reading_that_does_not_fit_it(self):
        prev = baseline(1.1, 508.0, "11262026092337")
        history = [{"level": 1.1, "usgs_cfs": q, "confidence": "high",
                    "reader_version": g.READER_VERSION} for q in (478.0, 508.0, 520.0)]
        self.assertIsNotNone(g.check_plausibility(1.9, at("11262026105931"), 514.0, prev, history))

    def test_low_confidence_and_old_history_are_not_trusted(self):
        history = [
            {"level": 1.9, "usgs_cfs": 514.0, "confidence": "low", "reader_version": g.READER_VERSION},
            {"level": 1.9, "usgs_cfs": 514.0, "confidence": "high", "read_at_iso": "2026-11-10T12:00:00-08:00"},
            {"level": 1.1, "usgs_cfs": 514.0, "confidence": "high", "read_at_iso": "2026-11-20T12:00:00-08:00"},
        ]
        self.assertEqual(g.levels_at_similar_flow(history, 514.0), [1.1])


class Rating(unittest.TestCase):
    """The staff against the flow, from a year of the old camera's photos."""

    def test_the_line_goes_through_what_the_archive_shows(self):
        self.assertAlmostEqual(g.rating_level(430), 1.0, delta=0.05)
        self.assertAlmostEqual(g.rating_level(860), 2.35, delta=0.1)
        self.assertAlmostEqual(g.rating_level(2780), 4.95, delta=0.01)
        self.assertIsNone(g.rating_level(4500), "the staff is under water: nothing to compare with")
        self.assertIsNone(g.rating_level(200))

    def test_a_reading_in_the_reflection_is_held_with_no_baseline_at_all(self):
        # 2026-11-28 07:12: 0.67 ft at 860 cfs. And three from the archive.
        for level, cfs in ((0.67, 860), (0.04, 851), (0.26, 653), (0.53, 546)):
            with self.subTest(level=level, cfs=cfs):
                held = g.check_plausibility(level, datetime(2026, 11, 28, 7, 12), cfs, {})
                self.assertIsNotNone(held)
                self.assertEqual(held["rule"], "rating")

    def test_a_stain_or_the_stripe_read_as_water_is_held(self):
        for level, cfs in ((2.53, 399), (2.91, 756), (1.77, 443)):
            with self.subTest(level=level, cfs=cfs):
                self.assertEqual(g.check_plausibility(level, None, cfs, {})["rule"], "rating")

    def test_real_readings_pass_storm_or_summer(self):
        # The Truss in the storm of 2026-11-26/28 (under the line), the line
        # itself, and the flood photos of March 2026.
        for level, cfs in ((0.98, 430), (1.08, 520), (1.96, 741), (1.92, 764), (2.08, 860), (2.25, 860),
                           (1.55, 546), (2.7, 944), (3.5, 1460), (4.3, 2530), (5.3, 3060), (6.5, 3000)):
            with self.subTest(level=level, cfs=cfs):
                self.assertIsNone(g.check_plausibility(level, None, cfs, {}))

    def test_this_readers_own_history_at_the_flow_overrules_the_line(self):
        history = [{"level": 2.9, "usgs_cfs": q, "confidence": "high", "reader_version": g.READER_VERSION}
                   for q in (740, 760, 780)]
        self.assertIsNotNone(g.check_plausibility(2.9, None, 756, {}, []))
        self.assertIsNone(g.check_plausibility(2.9, None, 756, {}, history))


class FakeS3:
    """Enough of S3 for main(): a list of image keys and a dict of written objects."""

    def __init__(self):
        self.images = []
        self.out = {}
        self.puts = []

    def get_paginator(self, _):
        fake = self

        class Pages:
            def paginate(self, **kw):
                return [{"Contents": [{"Key": k} for k in fake.images]}]
        return Pages()

    def get_object(self, Bucket, Key):
        if Key not in self.out:
            raise KeyError(Key)
        return {"Body": io.BytesIO(self.out[Key])}

    def put_object(self, Bucket, Key, Body, **kw):
        self.out[Key] = Body
        self.puts.append(Key)

    def copy_object(self, **kw):
        pass


class WholeRun(unittest.TestCase):
    """main() against a fake bucket, with the per-frame reading canned."""

    def setUp(self):
        self.s3 = FakeS3()
        self.levels = {}
        self.cfs = 508.0
        self.saved = {k: getattr(g, k) for k in
                      ("s3", "read_one", "fetch_image_bytes", "fetch_usgs", "fetch_forecast", "build_closeup",
                       "print", "FORCE_PUBLISH") if hasattr(g, k)}
        self.forecast = None
        g.s3 = self.s3
        g.fetch_image_bytes = lambda key: key.encode()
        g.fetch_usgs = lambda: {"usgs_cfs": self.cfs} if self.cfs else {}
        g.fetch_forecast = lambda now=None: ({"usgs_cfs": self.forecast, "flow_source": "forecast"}
                                             if self.forecast else {})
        g.build_closeup = lambda sample: {"closeup_taken": (sample or {}).get("taken")}
        g.print = lambda *a, **k: None
        g.FORCE_PUBLISH = False

        def read_one(image_bytes, camera=None):
            level = self.levels[image_bytes.decode()]
            if level is None:
                raise ValueError("pixel waterline unavailable: test")
            if isinstance(level, dict):                # a canned sample, for readings that are not plain staff ones
                return dict({"method": "pixels", "confidence": "high", "notes": "test"}, **level)
            return {"level": level, "method": "pixels", "confidence": "high", "notes": "test"}
        g.read_one = read_one

    def tearDown(self):
        for k, v in self.saved.items():
            setattr(g, k, v)
        if "print" not in self.saved and hasattr(g, "print"):
            del g.print

    def photo(self, stamp, level):
        key = f"{g.SOURCE_PREFIX}{TRUSS}-90-4-{stamp}-V-SYFW{len(self.s3.images) + 300:05d}.jpg"
        self.s3.images.append(key)
        self.levels[key] = level

    def page(self):
        return json.loads(self.s3.out[g.OUTPUT_KEY])

    def history(self):
        return json.loads(self.s3.out.get(g.HISTORY_KEY, b"[]"))

    def test_the_morning_of_2026_11_26(self):
        self.photo("11252026151657", 0.98)
        self.photo("11252026155848", 0.98)
        self.assertEqual(g.main(), "published")
        self.assertEqual(self.page()["level"], 1.0)

        self.assertIsNone(g.main(), "a run with no new photo must change nothing")

        # One new photo: read on its own, not averaged with yesterday's.
        self.photo("11262026092337", 1.06)
        self.assertEqual(g.main(), "published")
        page = self.page()
        self.assertEqual(page["level"], 1.1)
        self.assertEqual(page["images_analyzed"], 1)
        self.assertEqual(page["closeup_taken"], "2026-11-26T09:23:37")
        self.assertEqual(page["previous_level"], 1.0)

        # The wet-band misread: 1.9 ft with the flow flat. Held.
        self.cfs = 514.0
        self.photo("11262026105931", 1.92)
        entries = len(self.history())
        self.assertEqual(g.main(), "held")
        page = self.page()
        self.assertEqual(page["level"], 1.1, "an implausible reading reached the page")
        self.assertEqual(page["newest_image_stamp"], "11262026092337")
        self.assertEqual(page["unread"]["kind"], "held")
        self.assertEqual(page["unread"]["held_level"], 1.9)
        self.assertEqual(page["unread"]["photo_time"], "10:59 AM")
        self.assertEqual(len(self.history()), entries, "a held reading went into the history")

        self.assertIsNone(g.main(), "the same held photo must not rewrite the page every run")

        # The flow gauge catches up: it was a real rise after all.
        self.cfs = 680.0
        self.assertEqual(g.main(), "published")
        page = self.page()
        self.assertEqual(page["level"], 1.9)
        self.assertNotIn("unread", page)
        self.assertEqual(page["previous_level"], 1.0, "the trend must stay against yesterday")

    def test_a_published_photo_is_read_again_when_asked(self):
        # After a reader fix: the same photo, the new reader's number.
        self.photo("11292026092440", 2.0)
        self.assertEqual(g.main(), "published")
        self.assertEqual(self.page()["level"], 2.0)
        self.levels[self.s3.images[-1]] = 1.74
        self.assertIsNone(g.main(), "a scheduled run must not read it twice")
        self.assertEqual(g.main(reread=True), "published")
        page = self.page()
        self.assertEqual(page["level"], 1.7)
        self.assertEqual(page["newest_image_stamp"], "11292026092440")

    def test_the_night_usgs_went_dark(self):
        # 2026-12-01/02. 3.0 ft at 1,160 cfs at midday; then no flow from
        # USGS until the next morning, the river down to 2.4.
        self.cfs = 1160.0
        self.photo("12012026121702", 2.96)
        self.assertEqual(g.main(), "published")
        self.assertEqual(self.page()["baseline_cfs"], 1160.0)
        self.cfs = None
        self.forecast = 990.0
        # The photo as it was read that morning: the foot of the 3 again.
        self.photo("12022026074011", 3.0)
        self.assertEqual(g.main(), "held")
        page = self.page()
        self.assertEqual(page["unread"]["rule"], "stuck")
        self.assertEqual(page["newest_image_stamp"], "12012026121702")
        # ... and as it reads now.
        self.levels[self.s3.images[-1]] = 2.39
        self.assertEqual(g.main(), "published")
        page = self.page()
        self.assertEqual(page["level"], 2.4)
        self.assertEqual(page["flow_source"], "forecast")
        self.assertEqual((page["baseline_level"], page["baseline_cfs"]), (3.0, 1160.0), "a forecast became the baseline")
        self.assertEqual(self.history()[-1]["flow_source"], "forecast")

    def test_with_no_flow_from_anywhere_the_page_says_so(self):
        self.cfs = 1160.0
        self.photo("12012026121702", 2.96)
        self.assertEqual(g.main(), "published")
        self.assertNotEqual(self.page()["confidence"], "low")
        self.cfs = None
        self.photo("12022026074011", 2.8)
        self.assertEqual(g.main(), "published")
        page = self.page()
        self.assertEqual(page["level"], 2.8)
        self.assertEqual(page["confidence"], "low", "nothing checked it and the page called it sure")
        self.assertEqual(page["baseline_level"], 3.0)

    def test_reading_again_corrects_a_baseline_that_came_from_the_same_photo(self):
        # 9:34 that morning: the 9:24 photo read 3.0 and became the baseline.
        # Read again after the fix it is 2.36, "0.6 ft in no time at all".
        self.cfs = 962.0
        self.photo("12022026092418", 3.0)
        self.assertEqual(g.main(), "published")
        self.assertEqual(self.page()["baseline_photo_stamp"], "12022026092418")
        self.levels[self.s3.images[-1]] = 2.36
        self.assertEqual(g.main(reread=True), "published")
        page = self.page()
        self.assertEqual((page["level"], page["baseline_level"]), (2.4, 2.4))
        # What needs no baseline still applies: 6.3 ft at 962 cfs is refused.
        self.levels[self.s3.images[-1]] = 6.3
        self.assertEqual(g.main(reread=True), "held")
        self.assertEqual(self.page()["level"], 2.4)

    def test_a_run_with_no_answer_from_usgs_uses_the_flow_it_kept(self):
        self.photo("11292026160304", 1.7)
        self.assertEqual(g.main(), "published")
        now = datetime(2026, 11, 30, 7, 44, tzinfo=g.PACIFIC)
        g._RUN.update(usgs={"usgs_cfs": 733.0})
        pulse = g.write_pulse("unchanged", now=now - timedelta(minutes=10))
        self.assertEqual(pulse["flow"]["cfs"], 733.0)
        # 7:44 on 2026-11-30: USGS does not answer and the photo reads 6.3.
        self.cfs = None
        self.assertEqual(g.kept_flow(now)["cfs"], 733.0)
        self.assertIsNone(g.kept_flow(now + timedelta(hours=4)), "a flow from hours back judges nothing")
        self.photo("11292026212429", 6.27)
        keep = g.kept_flow
        g.kept_flow = lambda now_=None: keep(now)
        try:
            self.assertEqual(g.main(), "held")
        finally:
            g.kept_flow = keep
        self.assertEqual(self.page()["level"], 1.7)
        self.assertEqual(self.page()["unread"]["rule"], "rating", "judged against the kept flow, not for want of one")

    def test_the_pulse_says_what_is_wrong(self):
        for day, battery in (("24", 100), ("25", 94), ("26", 88), ("27", 82), ("28", 76), ("29", 70)):
            key = f"{g.SOURCE_PREFIX}{TRUSS}-{battery}-4-11{day}2026092400-C-SYFW{len(self.s3.images) + 300:05d}.jpg"
            self.s3.images.append(key)
            self.levels[key] = 1.7
        g.main()
        g._RUN["keys"] = list(self.s3.images)
        quiet = g.write_pulse("published", now=datetime(2026, 11, 29, 10, 0, tzinfo=g.PACIFIC))
        self.assertEqual(quiet["problems"], [])
        self.assertEqual(quiet["camera"]["battery_pct"], 70)
        self.assertAlmostEqual(quiet["camera"]["battery_per_day"], -6.0, delta=0.2)
        self.assertAlmostEqual(quiet["camera"]["days_left"], 10.0, delta=0.5)
        self.assertEqual(json.loads(self.s3.out[g.HEALTH_KEY])["outcome"], "published")
        # A day and a half later: no photo since, and USGS quiet all that time.
        g._RUN.pop("usgs", None)
        self.cfs = None
        late = g.write_pulse(None, now=datetime(2026, 11, 30, 22, 0, tzinfo=g.PACIFIC))
        said = " | ".join(late["problems"])
        self.assertIn("no photo for 37 hours", said)
        self.assertIn("USGS has given no flow", said)
        failed = g.write_pulse(None, error="RuntimeError: boom", now=datetime(2026, 11, 29, 10, 0, tzinfo=g.PACIFIC))
        self.assertIn("the reader failed: RuntimeError: boom", failed["problems"])
        self.assertEqual(failed["outcome"], "error")

    def test_a_low_battery_is_a_problem_before_it_is_flat(self):
        for day, battery in (("24", 60), ("25", 52), ("26", 44), ("27", 36), ("28", 28)):
            self.s3.images.append(f"{g.SOURCE_PREFIX}{TRUSS}-{battery}-4-11{day}2026092400-C-SYFW00{day}0.jpg")
        cam = g.camera_battery(self.s3.images)
        self.assertEqual((cam["battery_pct"], cam["signal"]), (28, 4))
        self.assertAlmostEqual(cam["days_left"], 2.25, delta=0.3)
        self.assertEqual(g.camera_battery(["tactacam/Husum/odd-name.jpg"]), {})

    def test_a_number_set_by_hand(self):
        # "the gauge is at 1.75 change now" (2026-11-30, with 6.3 on the page).
        self.cfs = 653.0
        self.photo("11292026160304", 1.7)
        g.main()
        page = dict(self.page(), level=6.3, confidence="low", unread={"kind": "held"})
        self.s3.out[g.OUTPUT_KEY] = json.dumps(page).encode()
        self.cfs = 733.0
        g.set_by_hand(1.75, note="from the 9:24 PM photo")
        page = self.page()
        self.assertEqual((page["level"], page["confidence"]), (1.8, "high"))
        self.assertEqual((page["baseline_level"], page["baseline_cfs"]), (1.75, 733.0))
        self.assertNotIn("unread", page)
        self.assertEqual(page["newest_image_stamp"], "11292026160304", "the photo it was read from stays read")
        by_eye = json.loads(self.s3.out[g.BY_EYE_KEY])
        self.assertEqual((by_eye[-1]["level"], by_eye[-1]["reader_said"], by_eye[-1]["stamp"]),
                         (1.75, 6.3, "11292026160304"))
        self.assertTrue(self.history()[-1]["by_hand"])
        self.assertIsNone(g.main(), "nothing new to read: the number stays")
        # The next photo is judged against what a person saw.
        self.photo("11292026212429", 2.3)
        self.assertEqual(g.main(), "held")
        self.assertEqual(self.page()["level"], 1.8)
        with self.assertRaises(ValueError):
            g.set_by_hand(40)

    def test_the_lambda_takes_that_request_in_its_event(self):
        # main() is stubbed and returns None, so the handler does not go on
        # to rebuild the photo index: that writes to the real bucket.
        asked = []
        real = g.main
        g.main = lambda reread=False: asked.append(reread)
        try:
            for event in ({"reread": True}, {}, None):
                self.assertEqual(g.handler(event), {"outcome": "unchanged"})
        finally:
            g.main = real
        self.assertEqual(asked, [True, False, False])

    def test_steady_storm_rise_is_never_held(self):
        self.photo("11262026090000", 1.1)
        self.assertEqual(g.main(), "published")
        level, cfs = 1.1, 508.0
        for hour in range(10, 17):
            level += 0.3
            cfs *= 1.12
            self.cfs = cfs
            self.photo(f"11262026{hour}0000", round(level, 2))
            self.assertEqual(g.main(), "published", f"held a 0.3 ft/h rise at {hour}:00")
        self.assertAlmostEqual(self.page()["level"], 3.2, delta=0.11)

    def test_unreadable_photo_is_flagged_and_number_kept(self):
        self.photo("11262026090000", 1.1)
        g.main()
        self.photo("11262026140000", None)
        self.assertEqual(g.main(), "unread")
        page = self.page()
        self.assertEqual(page["level"], 1.1)
        self.assertEqual(page["unread"]["kind"], "unreadable")
        self.assertIsNone(g.main())

    def test_force_publish_goes_out_at_low_confidence(self):
        self.photo("11262026092337", 1.06)
        g.main()
        self.photo("11262026105931", 1.92)
        g.FORCE_PUBLISH = True
        self.assertEqual(g.main(), "published")
        page = self.page()
        self.assertEqual(page["level"], 1.9)
        self.assertEqual(page["confidence"], "low")
        self.assertIn("wet band", page["notes"])
        self.assertEqual(page["baseline_level"], 1.1, "a forced reading became the baseline")

    def test_river_over_the_staff_is_published_as_an_estimate(self):
        self.photo("11262026090000", 5.2)
        self.cfs = 3000.0
        self.assertEqual(g.main(), "published")
        self.cfs = 4200.0
        self.photo("11262026130000", {"level": 7.6, "method": "wall", "confidence": "low", "over_staff": True})
        self.assertEqual(g.main(), "published")
        page = self.page()
        self.assertEqual(page["level"], 7.6)
        self.assertEqual(page["confidence"], "low")
        self.assertIn("over the top of the staff", page["estimate_note"])
        self.assertEqual(page["baseline_level"], 5.2, "an estimate from the wall became the trusted baseline")

        # Back on the staff: the note goes.
        self.cfs = 2900.0
        self.photo("11272026090000", 5.0)
        self.assertEqual(g.main(), "published")
        self.assertNotIn("estimate_note", self.page())

    def test_a_wall_estimate_still_has_to_get_past_the_gate(self):
        # 1.1 ft, flow flat, and a frame the staff cannot read that the wall
        # puts at 4 ft: not believed.
        self.photo("11262026090000", 1.1)
        g.main()
        self.photo("11262026100000", {"level": 4.0, "method": "wall", "confidence": "low", "over_staff": False})
        self.assertEqual(g.main(), "held")
        self.assertEqual(self.page()["level"], 1.1)

    def test_one_odd_photo_does_not_move_a_steady_river(self):
        # 2026-11-28: three photos in two hours, flow 860 to 843 cfs, read
        # 2.08, 1.92 and 2.27 by the reader of the day. The page went 2.1,
        # 1.9, 2.3.
        self.cfs = 860.0
        self.photo("11282026071228", 2.08)
        self.assertEqual(g.main(), "published")
        self.assertEqual(self.page()["level"], 2.1)
        self.cfs = 851.0
        self.photo("11282026081238", 1.92)
        self.assertEqual(g.main(), "published")
        self.assertEqual(self.page()["level"], 2.0, "one photo against one: half way, not all the way")
        self.cfs = 843.0
        self.photo("11282026092448", 2.27)
        self.assertEqual(g.main(), "published")
        self.assertEqual(self.page()["level"], 2.1, "the two odd ones are outvoted by the middle")
        self.assertEqual(self.page()["newest_image_stamp"], "11282026092448")
        self.assertEqual(self.page()["images_read"], 3)

    def test_a_moving_river_follows_its_newest_photo(self):
        self.cfs = 860.0
        self.photo("11282026071228", 2.1)
        g.main()
        self.cfs = 960.0                                   # up 12% in the hour
        self.photo("11282026081238", 2.5)
        self.assertEqual(g.main(), "published")
        self.assertEqual(self.page()["level"], 2.5)
        self.assertEqual(self.page()["images_read"], 1)

    def test_a_misread_is_held_before_it_can_be_averaged_in(self):
        self.cfs = 508.0
        self.photo("11262026092337", 1.06)
        g.main()
        self.cfs = 514.0
        self.photo("11262026105931", 1.92)                 # the wet-band misread of that morning
        self.assertEqual(g.main(), "held")
        self.assertEqual(self.page()["level"], 1.1)

    def test_an_old_photo_does_not_steady_anything(self):
        self.cfs = 860.0
        self.photo("11282026051228", 2.0)                  # three hours before the next
        g.main()
        self.photo("11282026081238", 2.12)
        g.main()
        self.assertEqual(self.page()["level"], 2.1)
        self.assertEqual(self.page()["images_read"], 1)

    def test_a_steady_river_does_not_swing(self):
        # 2026-11-29 as it was read that day: 1.8 ft on the page at 10:06,
        # then single photos at 2.0 and 1.5 with the flow within 3%.
        self.cfs = 667.0
        self.photo("11292026092440", 1.78)
        self.assertEqual(g.main(), "published")
        self.cfs = 660.0
        self.photo("11292026133215", 2.0)                  # four hours on: nothing earlier to steady it
        self.assertEqual(g.main(), "held")
        self.assertEqual(self.page()["level"], 1.8)
        self.assertEqual(self.page()["unread"]["rule"], "steady")
        self.photo("11292026141654", 1.68)                 # 2.0 and 1.68 together: 1.84, on the track
        self.assertEqual(g.main(), "published")
        self.assertEqual(self.page()["level"], 1.8)
        self.assertIsNone(self.page().get("unread"))

    def test_stale_frames_do_not_vote(self):
        # A late run with a whole day of photos: only the last three hours count.
        self.photo("11252026155848", 0.98)
        g.main()
        self.cfs = 900.0
        for stamp, level in (("11262026092337", 1.1), ("11262026114200", 1.4),
                             ("11262026140000", 1.9), ("11262026155800", 2.2)):
            self.photo(stamp, level)
        self.assertEqual(g.main(), "published")
        page = self.page()
        self.assertEqual(page["images_analyzed"], 2)
        self.assertGreaterEqual(page["level"], 1.9)


if __name__ == "__main__":
    unittest.main()
