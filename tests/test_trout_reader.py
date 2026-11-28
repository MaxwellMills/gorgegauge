"""
Checks for the Trout Creek staff reader (src/trout_reader.py). Run from the
repo root with the rest:

    python -m unittest discover -s tests -v

Three kinds:

  * Known frames. Real photos from the public image bucket (downloaded once
    and cached): the day Max read the staff at 2.6 ft, the March 2026 flood,
    base flow with the board's foot out of the water, and the ones that go
    wrong: a paddler parked in front of the staff, a calm pool mirroring it,
    a leaf hanging on it, the stained foot lost in shade, a night misread.

  * The gate, on made-up frames: what is believed, what is held, and how a
    wrong baseline is got out of.

  * A whole run: what the page's JSON says after a storm morning, and that
    the foot grid is drawn for a photo whose reading was not believed.
"""

import io
import logging
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-2")
logging.disable(logging.CRITICAL)

import requests                      # noqa: E402
from PIL import Image                # noqa: E402

from src import trout_reader as t    # noqa: E402

CAM = "016578000423746"
STORM_AM = f"{CAM}-64-3-11272026104512-C-SYFW01197.jpg"    # 2026-11-27 10:45, fog; Max read 2.6 at 11:56
KAYAK = f"{CAM}-64-4-11272026115642-V-SYFW01198.jpg"       # 11:56 itself: a helmet over the waterline
STORM_PM = f"{CAM}-64-3-11272026164459-C-SYFW01200.jpg"    # 16:44, infrared at dusk, still 2.6
STORM_NIGHT = f"{CAM}-63-3-11282026044541-C-SYFW01202.jpg" # 2026-11-28 04:45, infrared, still 2.6
FLOOD = f"{CAM}-100-3-03122026124303-W1000062.jpg"         # 2026-03-12 12:43, 1920x1080, brown water near 5 ft
LOW_NIGHT = f"{CAM}-87-3-11222026044518-C-SYFW01174.jpg"   # 2026-11-22 04:45, 0.6 ft
MIRROR = f"{CAM}-95-4-11202026104512-C-SYFW01167.jpg"      # 2026-11-20 10:45, calm: the staff and its reflection
FOOT_NIGHT = f"{CAM}-100-3-08132026010212-SYFW00691.jpg"   # 2026-08-13 01:02, base flow, water below the board
SHADE = f"{CAM}-100-4-08222026160307-V-SYFW00727.jpg"      # 2026-08-22 16:03, stained foot of the board lost in shade
LEAF = f"{CAM}-100-3-10232026104538-C-SYFW01052.jpg"       # 2026-10-23 10:45, a yellow leaf on the staff at 1.9 ft
NIGHT_MISREAD = f"{CAM}-100-4-03202026234637-SYFW00109.jpg"  # 2026-03-20 23:46, reads the foot on a creek at 1.3 ft
FOG_NIGHT = f"{CAM}-65-3-11272026044459-C-SYFW01194.jpg"   # 2026-11-27 04:44, fog: no staff at all
RECEDING = f"{CAM}-63-4-11282026094436-OD-SYFW01203.jpg"   # 2026-11-28 09:44, foam under the surface; Max: "2.36 seems about right"
LONG_MIRROR = f"{CAM}-100-4-03172026104342-W1000096.JPG"   # 2026-03-17 10:43, reflection down to 0.9 ft on a creek at 2.2
DAPPLED = f"{CAM}-100-3-08132026142830-V-SYFW00695.jpg"    # 2026-08-13 14:28, sun and shade across the dry board

CACHE = os.path.join(tempfile.gettempdir(), "gorgegauge-test-frames")
_frames = {}


def raw(name):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, name)
    if not os.path.exists(path):
        resp = requests.get(f"{t.PUBLIC_IMAGE_BASE}/{t.SOURCE_PREFIX}{name}", timeout=60)
        resp.raise_for_status()
        with open(path, "wb") as f:
            f.write(resp.content)
    with open(path, "rb") as f:
        return f.read()


def frame(name):
    if name not in _frames:
        _frames[name] = t.read_frame(raw(name))
    return _frames[name]


def taken(name):
    return t.parse_stamp(name)


def clean_level(name):
    length, how = t.pick(frame(name))
    assert how == "clean", (name, how, frame(name))
    return t.level_of(length)


def made(length, ir=False, kind="end", **extra):
    """A frame as read_frame would return it, with one candidate."""
    f = {"ok": True, "ir": ir, "top": 162.0, "a": 760.0, "b": 0.08, "contrast": 30.0,
         "cands": [(kind, float(length), 0.0)], "mirrored": False, "first_break": float(length), "blocked": False}
    f.update(extra)
    return f


def rain(fraction):
    return lambda t0, t1: fraction


NIGHT = datetime(2026, 11, 20, 4, 45)
DAY = datetime(2026, 11, 20, 10, 45)


class KnownFrames(unittest.TestCase):

    def test_the_anchor_day_reads_2_6(self):
        """Fog by day, infrared at dusk, infrared at night: all 2.6 ft, the reading Max took in person."""
        for name in (STORM_AM, STORM_PM, STORM_NIGHT):
            self.assertAlmostEqual(clean_level(name), 2.6, delta=0.1, msg=name)

    def test_flood_reads_near_5(self):
        """Brown water, a 1920x1080 upload: 4.8 to 5.0 ft that day from every frame."""
        self.assertAlmostEqual(clean_level(FLOOD), 4.9, delta=0.15)

    def test_low_water_at_night(self):
        self.assertAlmostEqual(clean_level(LOW_NIGHT), 0.6, delta=0.15)

    def test_base_flow_shows_the_whole_board(self):
        """The foot is out of the water: the strip is the board, 252 px, and reads about 0.1."""
        length, how = t.pick(frame(FOOT_NIGHT))
        self.assertEqual(how, "clean")
        self.assertAlmostEqual(length, t.BOARD_LEN, delta=3.0)
        self.assertLess(t.level_of(length), 0.25)

    def test_infrared_is_told_from_daylight(self):
        self.assertTrue(frame(STORM_NIGHT)["ir"])
        self.assertFalse(frame(STORM_AM)["ir"])          # fog is grey, but not that grey

    def test_staff_top_is_where_the_camera_puts_it(self):
        for name in (STORM_AM, STORM_PM, STORM_NIGHT, KAYAK, LOW_NIGHT, MIRROR):
            self.assertAlmostEqual(frame(name)["top"], 161.5, delta=2.5, msg=name)

    def test_fog_at_night_has_no_staff(self):
        self.assertFalse(frame(FOG_NIGHT)["ok"])

    def test_a_kayak_in_front_is_seen_and_held(self):
        """11:56: the strip stops at a red helmet, 1.1 ft above the water. Not a rise."""
        f = frame(KAYAK)
        self.assertTrue(f["blocked"])
        length, how = t.pick(f)
        self.assertGreater(t.level_of(length), 3.4)                 # what a naive read would publish
        trusted = {"level": 2.6, "length": t.length_of(2.6), "taken": taken(STORM_AM)}
        v = t.judge(f, taken(KAYAK), trusted, rain(0.44))           # in a storm, with all the rain it wants
        self.assertEqual(v["outcome"], "held")

    def test_a_mirrored_staff_is_not_read_on_its_own(self):
        """Calm water: the strip runs past the board's foot. Only a dip marks the surface."""
        f = frame(MIRROR)
        self.assertTrue(f["mirrored"])
        self.assertEqual(t.pick(f)[0], None)
        length, how = t.pick(f, t.length_of(0.75))                  # the night before read 0.78
        self.assertEqual(how, "agrees")
        self.assertAlmostEqual(t.level_of(length), 0.7, delta=0.15)

    def test_where_the_white_stops_is_the_surface(self):
        """
        The first photo after going live. Foam and reflection carry the
        strip on to 1.9 ft, which was read, and held as a fall too fast to
        be true. The board stops being white at 2.4.
        """
        f = frame(RECEDING)
        at = {c[0]: t.level_of(c[1]) for c in f["cands"]}
        self.assertAlmostEqual(at["tint"], 2.36, delta=0.1)
        self.assertLess(at["end"], 2.0)
        self.assertAlmostEqual(clean_level(RECEDING), 2.36, delta=0.1)
        trusted = {"level": 2.58, "length": t.length_of(2.58), "taken": taken(STORM_NIGHT)}
        v = t.judge(f, taken(RECEDING), trusted, rain(0.0))
        self.assertEqual((v["outcome"], v["how"]), ("read", "agrees"))

    def test_a_long_reflection_is_not_read_to_its_end(self):
        """Calm green water mirrors the staff to 0.9 ft; the nights either side read 2.4 and 2.1."""
        at = {c[0]: t.level_of(c[1]) for c in frame(LONG_MIRROR)["cands"]}
        self.assertLess(at["end"], 1.0)
        self.assertAlmostEqual(clean_level(LONG_MIRROR), 2.2, delta=0.2)

    def test_light_on_the_dry_board_is_not_the_surface(self):
        """Colour changes with sun and shade too, but the board stays bright; and the stained foot is left alone."""
        for name in (FLOOD, DAPPLED, SHADE, LEAF, MIRROR, STORM_AM):
            self.assertFalse([c for c in frame(name)["cands"] if c[0] == "tint"], name)

    def test_a_leaf_on_the_staff_is_held(self):
        """10-23: the strip stops at a leaf, 1.9 ft on a creek at 0.1. Underwood was up 4%."""
        trusted = {"level": 0.1, "length": t.length_of(0.1), "taken": datetime(2026, 10, 23, 4, 45)}
        v = t.judge(frame(LEAF), taken(LEAF), trusted, rain(0.041))
        self.assertEqual(v["outcome"], "held")
        self.assertGreater(v["level"], 1.5)

    def test_the_stained_foot_in_shade_is_held(self):
        """Summer afternoon: the board's dark bottom foot vanishes and the strip ends at 1.2 ft."""
        trusted = {"level": 0.1, "length": t.length_of(0.1), "taken": datetime(2026, 8, 22, 1, 0)}
        v = t.judge(frame(SHADE), taken(SHADE), trusted, rain(0.01))
        self.assertEqual(v["outcome"], "held")

    def test_a_night_frame_reading_the_foot_on_a_full_creek_is_held(self):
        """03-20 23:46 reads 0.1 between nights at 1.1 and 1.6: the creek does not drain like that."""
        trusted = {"level": 1.1, "length": t.length_of(1.1), "taken": datetime(2026, 3, 19, 23, 45)}
        v = t.judge(frame(NIGHT_MISREAD), taken(NIGHT_MISREAD), trusted, rain(0.01))
        self.assertEqual(v["outcome"], "held")


class Gate(unittest.TestCase):

    def trusted(self, level, at=NIGHT):
        return {"level": level, "length": t.length_of(level), "taken": at}

    def test_first_reading_must_come_from_the_dark(self):
        self.assertEqual(t.judge(made(200), DAY, None)["outcome"], "unreadable")
        self.assertEqual(t.judge(made(200, ir=True), NIGHT, None)["outcome"], "read")

    def test_agreement_is_published(self):
        v = t.judge(made(t.length_of(1.2)), DAY, self.trusted(1.0), rain(0.0))
        self.assertEqual((v["outcome"], v["how"]), ("read", "agrees"))

    def test_a_fall_the_creek_can_make_is_published(self):
        """From 4 ft the creek drops about a foot a day."""
        v = t.judge(made(t.length_of(3.4)), NIGHT + timedelta(hours=12), self.trusted(4.0), rain(0.0))
        self.assertEqual(v["outcome"], "read")

    def test_a_fall_it_cannot_make_is_held(self):
        """Half a foot down in six hours from 1.5 ft is the end of a reflection."""
        v = t.judge(made(t.length_of(0.9)), DAY, self.trusted(1.5), rain(0.0))
        self.assertEqual(v["outcome"], "held")
        self.assertIn("drains", v["why"])

    def test_a_daytime_rise_needs_rain(self):
        up = made(t.length_of(2.0))
        self.assertEqual(t.judge(up, DAY, self.trusted(1.0), rain(0.02))["outcome"], "held")
        self.assertEqual(t.judge(up, DAY, self.trusted(1.0), rain(0.20))["outcome"], "read")
        self.assertEqual(t.judge(up, DAY, self.trusted(1.0), None)["outcome"], "held")       # USGS down

    def test_a_rise_in_the_dark_is_believed_up_to_a_foot(self):
        night2 = NIGHT + timedelta(hours=24)
        self.assertEqual(t.judge(made(t.length_of(1.8), ir=True), night2, self.trusted(1.0), rain(0.0))["outcome"], "read")
        self.assertEqual(t.judge(made(t.length_of(3.0), ir=True), night2, self.trusted(1.0), rain(0.0))["outcome"], "held")
        self.assertEqual(t.judge(made(t.length_of(3.0), ir=True), night2, self.trusted(1.0), rain(0.5))["outcome"], "read")

    def test_dusk_infrared_is_not_the_dark(self):
        """The 16:45 winter frame is infrared with daylight still on the water."""
        self.assertFalse(t.is_dark({"ir": True}, datetime(2026, 11, 20, 16, 45)))
        self.assertTrue(t.is_dark({"ir": True}, NIGHT))

    def test_nothing_rises_faster_than_the_creek(self):
        v = t.judge(made(t.length_of(2.5)), NIGHT + timedelta(hours=1), self.trusted(1.5), rain(0.5))
        self.assertEqual(v["outcome"], "held")
        self.assertIn("faster", v["why"])

    def test_no_surface_but_no_rise_leaves_the_level_standing(self):
        """A dip far below where the water was: the strip is unbroken to there, so it has not come up."""
        f = made(250, kind="dip", mirrored=True)
        self.assertEqual(t.judge(f, DAY, self.trusted(1.5), rain(0.0))["outcome"], "same")

    def test_an_old_baseline_is_dropped(self):
        v = t.judge(made(t.length_of(0.2), ir=True), NIGHT + timedelta(days=5), self.trusted(2.0), rain(0.0))
        self.assertEqual(v["outcome"], "read")

    def test_a_dip_has_to_agree_more_closely_than_the_end_of_the_strip(self):
        """
        A quarter of a foot under the last reading. Where the strip ends is
        believed; a dip there is more often a stain or a shadow, and only
        says the water has not come up. (2026-11-09 to 18: dips let in at
        0.35 ft published 0.25 to 0.45 ft low.)
        """
        end = t.judge(made(t.length_of(0.75)), DAY, self.trusted(1.0), rain(0.0))
        self.assertEqual((end["outcome"], end["how"]), ("read", "agrees"))
        dip = t.judge(made(t.length_of(0.75), kind="dip"), DAY, self.trusted(1.0), rain(0.0))
        self.assertEqual(dip["outcome"], "same")
        close = t.judge(made(t.length_of(0.9), kind="dip"), DAY, self.trusted(1.0), rain(0.0))
        self.assertEqual((close["outcome"], close["how"]), ("read", "agrees"))

    def test_the_flow_is_the_flow_when_the_photo_was_taken(self):
        series = [(datetime(2026, 11, 27, h), 700.0 + 10 * h) for h in range(24)]
        self.assertEqual(t.flow_at(series, datetime(2026, 11, 27, 10, 45)), 810.0)
        self.assertIsNone(t.flow_at(series, datetime(2026, 11, 29, 10, 45)))      # the record stops a day short
        self.assertIsNone(t.flow_at([], DAY))


class DaylightStart(unittest.TestCase):
    """
    No baseline and no photo in the dark to get one from, as from 2026-05-08
    to 07-11. A mark that keeps its place from day to day and hour to hour
    is the water; shadows, the stained foot in afternoon shade and boats do
    not.
    """

    def seen(self, *shots):
        return [(when, [(kind, t.length_of(level), 0.5)]) for when, kind, level in shots]

    def test_the_same_mark_on_two_days_at_different_hours(self):
        before = self.seen((datetime(2026, 5, 27, 10, 59), "dip", 0.33), (datetime(2026, 5, 28, 10, 59), "dip", 0.33))
        v = t.judge(made(t.length_of(0.32), kind="dip"), datetime(2026, 5, 28, 13, 19), None, rain(0.0), before)
        self.assertEqual((v["outcome"], v["how"], v["confidence"]), ("read", "daylight", "low"))
        self.assertAlmostEqual(v["level"], 0.32, delta=0.01)

    def test_two_photos_are_not_enough(self):
        before = self.seen((datetime(2026, 5, 27, 10, 59), "dip", 0.33))
        v = t.judge(made(t.length_of(0.32), kind="dip"), datetime(2026, 5, 28, 13, 19), None, rain(0.0), before)
        self.assertEqual(v["outcome"], "unreadable")

    def test_the_same_hour_every_afternoon_is_the_shade_not_the_water(self):
        """The stained foot of the board goes dark at three o'clock and reads 1.15 ft on a creek at 0.3."""
        before = self.seen((datetime(2026, 6, 19, 15, 1), "step", 1.15), (datetime(2026, 6, 20, 15, 2), "step", 1.16))
        v = t.judge(made(t.length_of(1.15), kind="step"), datetime(2026, 6, 21, 15, 30), None, rain(0.0), before)
        self.assertNotEqual(v.get("how"), "daylight")

    def test_of_two_marks_that_keep_their_place_the_lower_is_the_water(self):
        both = [("step", t.length_of(1.15), 0.5), ("end", t.length_of(0.29), 0.0)]
        before = [(datetime(2026, 6, 19, 10, 48), both), (datetime(2026, 6, 19, 15, 1), both)]
        f = made(t.length_of(0.29), cands=both, first_break=t.length_of(1.15))
        v = t.judge(f, datetime(2026, 6, 20, 15, 2), None, rain(0.0), before)
        self.assertEqual(v["how"], "daylight")
        self.assertAlmostEqual(v["level"], 0.29, delta=0.01)

    def test_photos_from_last_week_do_not_count(self):
        before = self.seen((datetime(2026, 5, 20, 10, 59), "dip", 0.33), (datetime(2026, 5, 21, 13, 0), "dip", 0.33))
        v = t.judge(made(t.length_of(0.32), kind="dip"), datetime(2026, 5, 28, 10, 59), None, rain(0.0), before)
        self.assertEqual(v["outcome"], "unreadable")

    def test_a_baseline_is_argued_with_as_before(self):
        """With a reading to stand on, three matching dips a foot above it are still not a rise."""
        before = self.seen((datetime(2026, 11, 19, 10, 45), "dip", 1.5), (datetime(2026, 11, 19, 14, 0), "dip", 1.5))
        trusted = {"level": 0.5, "length": t.length_of(0.5), "taken": NIGHT}
        v = t.judge(made(t.length_of(1.5), kind="dip"), DAY, trusted, rain(0.0), before)
        self.assertNotEqual(v["outcome"], "read")

    def test_a_boat_in_front_does_not_start_it(self):
        before = self.seen((datetime(2026, 5, 27, 10, 59), "end", 1.4), (datetime(2026, 5, 28, 10, 59), "end", 1.4))
        v = t.judge(made(t.length_of(1.4), blocked=True), datetime(2026, 5, 28, 13, 19), None, rain(0.0), before)
        self.assertEqual(v["outcome"], "unreadable")

    def test_three_mornings_of_may(self):
        """The real photos of 2026-05-27 and 28, ten days into the stretch with no night frame: 0.3 ft."""
        names = (f"{CAM}-100-4-05272026105955-SYFW00301.jpg", f"{CAM}-100-4-05282026105918-SYFW00303.jpg",
                 f"{CAM}-100-4-05282026131923-V-SYFW00304.jpg")
        shots = [(n, taken(n), frame(n)) for n in names]
        table = {k: f for k, _, f in shots}
        real = t.read_frame
        t.read_frame = lambda key: table[key]
        try:
            payload, events, _ = t.process([(k, ts) for k, ts, _ in shots], {}, rain(0.0), fetch=lambda k: k)
        finally:
            t.read_frame = real
        self.assertEqual([e["outcome"] for e in events], ["unreadable", "unreadable", "read"])
        self.assertEqual((payload["level"], payload["how"], payload["confidence"]), (0.3, "daylight", "low"))


class Runs(unittest.TestCase):

    def run_frames(self, shots, previous=None, flow=None):
        """shots: [(key, taken, frame)]. Returns process()'s result."""
        table = {k: f for k, _, f in shots}
        real = t.read_frame
        t.read_frame = lambda key: table[key]
        try:
            return t.process([(k, ts) for k, ts, _ in shots], previous or {}, flow, fetch=lambda k: k)
        finally:
            t.read_frame = real

    def test_the_storm_morning(self):
        """
        The real photos of 2026-11-26 and 27: a night frame at 0.9 ft seeds
        it, the foggy 10:45 reads 2.6 with Underwood up 44%, the 11:56 with
        the paddlers is not believed, the 16:44 agrees.
        """
        seed = (f"{CAM}-69-3-11262026044551-C-SYFW01190.jpg", datetime(2026, 11, 26, 4, 45))
        shots = [(seed[0], seed[1], frame(seed[0]))] + [(n, taken(n), frame(n)) for n in (STORM_AM, KAYAK)]
        payload, events, closeup = self.run_frames(shots, flow=rain(0.44))
        self.assertEqual([e["outcome"] for e in events], ["read", "read", "held"])
        self.assertEqual(payload["level"], 2.6)
        self.assertEqual(payload["newest_image_stamp"], "11272026104512")      # the 11:56 will be read again
        self.assertEqual(payload["unread"]["kind"], "held")
        self.assertEqual(payload["unread"]["photo_time"], "11:56 AM")
        self.assertEqual(payload["read_at"], "Nov 27, 2026 at 10:45 AM")
        self.assertEqual(closeup[0], KAYAK)                                    # the grid goes on the newest photo
        self.assertIsNone(closeup[3])                                          # with no waterline drawn on it

        again, events, _ = self.run_frames([(n, taken(n), frame(n)) for n in (KAYAK, STORM_PM)], payload, rain(0.44))
        self.assertEqual([e["outcome"] for e in events], ["held", "read"])
        self.assertEqual(again["level"], 2.6)
        self.assertNotIn("unread", again)
        self.assertEqual(again["previous_level"], 0.9)                         # the trend is against yesterday

    def test_two_dark_frames_get_out_from_under_a_wrong_baseline(self):
        prev = {"level": 2.2, "trusted_level": 2.2, "trusted_length": t.length_of(2.2),
                "trusted_stamp": "10042026073000", "newest_image_stamp": "10042026073000",
                "level_stamp": "10042026073000", "staff_top_row": 162.0, "reader_version": t.READER_VERSION}
        low = made(t.length_of(0.1), ir=True)
        shots = [("a", datetime(2026, 10, 5, 4, 45), low), ("b", datetime(2026, 10, 5, 10, 45), made(t.length_of(0.1))),
                 ("c", datetime(2026, 10, 6, 4, 45), low)]
        payload, events, _ = self.run_frames(shots, prev, rain(0.0))
        self.assertEqual([e["outcome"] for e in events], ["held", "held", "read"])
        self.assertEqual(events[-1]["how"], "confirmed")
        self.assertEqual(payload["level"], 0.1)

    def test_two_daytime_frames_do_not_confirm_a_fall(self):
        prev = {"level": 1.5, "trusted_level": 1.5, "trusted_length": t.length_of(1.5),
                "trusted_stamp": "03102026044500", "newest_image_stamp": "03102026044500",
                "staff_top_row": 162.0, "reader_version": t.READER_VERSION}
        mirror = made(t.length_of(0.7))
        shots = [("a", datetime(2026, 3, 10, 10, 28), mirror), ("b", datetime(2026, 3, 10, 14, 46), mirror)]
        payload, events, _ = self.run_frames(shots, prev, rain(0.0))
        self.assertEqual([e["outcome"] for e in events], ["held", "held"])
        self.assertEqual(payload["level"], 1.5)

    def test_a_top_that_jumps_is_not_used_until_it_is_seen_twice(self):
        prev = {"level": 1.0, "trusted_level": 1.0, "trusted_length": t.length_of(1.0),
                "trusted_stamp": "11202026044500", "newest_image_stamp": "11202026044500",
                "staff_top_row": 162.0, "reader_version": t.READER_VERSION}
        moved = made(t.length_of(1.0), top=176.0)
        payload, events, closeup = self.run_frames([("a", DAY, moved)], prev, rain(0.0))
        self.assertEqual(events[0]["outcome"], "unreadable")
        self.assertIsNone(closeup)                                             # and no grid is hung from it
        payload, events, closeup = self.run_frames(
            [("a", DAY, moved), ("b", DAY + timedelta(hours=6), made(t.length_of(1.0), top=176.4))], prev, rain(0.0))
        self.assertEqual([e["outcome"] for e in events], ["unreadable", "read"])
        self.assertAlmostEqual(payload["staff_top_row"], 176.4)

    def test_read_from_stays_with_the_photo_the_number_came_from(self):
        """A later photo that only shows no rise moves the cutoff, not the "read from" time."""
        prev = {"level": 1.5, "trusted_level": 1.5, "trusted_length": t.length_of(1.5),
                "trusted_stamp": "11202026044500", "newest_image_stamp": "11202026044500",
                "read_at": "Nov 20, 2026 at 4:45 AM", "staff_top_row": 162.0, "reader_version": t.READER_VERSION}
        payload, events, _ = self.run_frames([("a", DAY, made(250, kind="dip", mirrored=True))], prev, rain(0.0))
        self.assertEqual(events[0]["outcome"], "same")
        self.assertEqual(payload["read_at"], "Nov 20, 2026 at 4:45 AM")
        self.assertEqual(payload["newest_image_stamp"], "11202026104500")
        self.assertEqual(payload["level"], 1.5)

    def test_a_held_photo_is_not_reported_twice(self):
        """Read again next run with nothing changed, the page's JSON comes out identical."""
        prev = {"level": 0.1, "trusted_level": 0.1, "trusted_length": t.length_of(0.1),
                "trusted_stamp": "10232026044500", "newest_image_stamp": "10232026044500",
                "staff_top_row": 175.0, "reader_version": t.READER_VERSION}
        shot = [(LEAF, taken(LEAF), frame(LEAF))]
        first, _, _ = self.run_frames(shot, prev, rain(0.04))
        self.assertEqual(first["unread"]["held_level"], 1.9)
        second, _, _ = self.run_frames(shot, first, rain(0.04))
        self.assertEqual(second, first)

    def test_nothing_is_published_before_a_first_reading(self):
        payload, events, _ = self.run_frames([("a", DAY, made(200))])
        self.assertIsNone(payload)


class Grid(unittest.TestCase):

    def test_grid_is_drawn_with_and_without_a_reading(self):
        for name, length in ((STORM_NIGHT, t.length_of(2.6)), (KAYAK, None)):
            jpeg = t.render_closeup(raw(name), frame(name), "Nov 27, 11:56 AM", length)
            img = Image.open(io.BytesIO(jpeg))
            self.assertEqual(img.height, t.CLOSEUP_HEIGHT)
            self.assertGreater(img.width, 500)

    def test_the_grid_puts_2_6_where_the_water_was(self):
        """The calibration, stated once: 188.7 px of staff showing is 2.6 ft, 25.18 px to the foot."""
        self.assertAlmostEqual(t.level_of(188.7), 2.6)
        self.assertAlmostEqual(t.level_of(188.7 - 25.18), 3.6)
        self.assertAlmostEqual(t.TOP_FT, 10.1, delta=0.05)          # a 10 ft board
        self.assertAlmostEqual(t.FOOT_FT, 0.1, delta=0.1)


if __name__ == "__main__":
    unittest.main()
