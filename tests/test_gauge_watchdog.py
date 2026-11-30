"""
The watchdog (src/gauge_watchdog.py) against a fake bucket and a fake SES:
what it calls a problem, and when a problem is worth an email.

    python -m unittest tests.test_gauge_watchdog
"""

import io
import os
import sys
import json
import unittest
from datetime import datetime, timedelta, timezone

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-2")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src import gauge_watchdog as w  # noqa: E402


class FakeS3:
    def __init__(self):
        self.out = {}

    def get_object(self, Bucket, Key):
        if Key not in self.out:
            raise KeyError(Key)
        return {"Body": io.BytesIO(self.out[Key])}

    def put_object(self, Bucket, Key, Body, **kw):
        self.out[Key] = Body


class FakeSES:
    def __init__(self):
        self.sent = []

    def send_email(self, **kw):
        self.sent.append(kw["Content"]["Simple"]["Subject"]["Data"])


class Watchdog(unittest.TestCase):

    def setUp(self):
        self.saved = (w.s3, w.ses, w.EMAIL_TO, w.EMAIL_FROM)
        w.s3, w.ses = FakeS3(), FakeSES()
        w.EMAIL_TO = w.EMAIL_FROM = "someone@example.com"
        self.now = datetime.now(timezone.utc)

    def tearDown(self):
        w.s3, w.ses, w.EMAIL_TO, w.EMAIL_FROM = self.saved

    def put(self, key, obj):
        w.s3.out[key] = json.dumps(obj).encode()

    def pulse(self, minutes_ago=5, problems=()):
        self.put(w.PULSE_KEY, {"checked_at_iso": (self.now - timedelta(minutes=minutes_ago)).isoformat(),
                               "problems": list(problems), "camera": {"battery_pct": 61, "days_left": 7.7}})

    def page(self, level):
        self.put(w.PAGE_KEY, {"level": level, "confidence": "medium", "read_at": "Nov 30, 2026 at 8:34 AM PT"})

    def test_a_quiet_day_sends_nothing(self):
        self.pulse()
        self.page(1.8)
        for _ in range(3):
            self.assertEqual(w.handler(), {"problems": [], "mail": None})
        self.assertEqual(w.ses.sent, [])

    def test_the_morning_of_2026_11_30(self):
        self.page(1.7)
        self.pulse()
        w.handler()
        # 6:49: the reader has held the 9:24 PM photo for 45 minutes.
        held = "the 9:24 PM photo read 6.3 ft and was not believed; the page has shown 1.7 ft for 0.8 hours since"
        self.pulse(problems=[held])
        self.assertEqual(w.handler()["mail"], "problem")
        self.assertEqual(w.handler()["mail"], None, "the same trouble half an hour on is not news")
        # 7:44: it is published.
        self.page(6.3)
        self.pulse()
        out = w.handler()
        self.assertEqual(out["mail"], "problem")
        self.assertIn("the page went from 1.7 to 6.3 ft", out["subject"])
        # Fixed.
        self.page(1.7)
        self.pulse()
        self.assertIsNone(w.handler()["mail"], "the move back down is the same kind of news")
        out = w.handler()
        self.assertEqual(out["mail"], "clear")
        self.assertIn("all clear, Husum at 1.7 ft", out["subject"])
        self.assertIsNone(w.handler()["mail"])
        self.assertEqual(len(w.ses.sent), 3)

    def test_a_reader_that_has_stopped(self):
        self.page(1.8)
        self.pulse(minutes_ago=20)
        self.assertIsNone(w.handler()["mail"])
        self.pulse(minutes_ago=130)
        out = w.handler()
        self.assertEqual(out["mail"], "problem")
        self.assertIn("has not run for 2.2 hours", out["subject"])
        del w.s3.out[w.PULSE_KEY]
        self.assertIn("no pulse at all", w.handler()["problems"][0])

    def test_a_problem_that_lasts_is_mailed_again_twice_a_day(self):
        self.page(1.8)
        self.pulse(problems=["the camera's battery is at 18%"])
        self.assertEqual(w.handler()["mail"], "problem")
        self.assertIsNone(w.handler()["mail"])
        notes = json.loads(w.s3.out[w.NOTES_KEY])
        notes["mailed_at_iso"] = (self.now - timedelta(hours=13)).isoformat()
        self.put(w.NOTES_KEY, notes)
        out = w.handler()
        self.assertEqual(out["mail"], "reminder")
        self.assertTrue(out["subject"].startswith("GorgeGauge (still)"))

    def test_a_dry_run_sends_and_writes_nothing(self):
        self.page(1.8)
        self.pulse(problems=["no photo for 22 hours (the newest is from Nov 29, 9:24 PM)"])
        out = w.handler({"dryRun": True})
        self.assertEqual(out["mail"], "problem")
        self.assertEqual(w.ses.sent, [])
        self.assertNotIn(w.NOTES_KEY, w.s3.out)

    def test_no_address_no_mail(self):
        w.EMAIL_TO = ""
        self.page(1.8)
        self.pulse(problems=["the camera's battery is at 18%"])
        w.handler()
        self.assertEqual(w.ses.sent, [])

    def test_kinds(self):
        for text, kind in (("the reader has not run for 2.2 hours", "stopped"),
                           ("the reader failed: RuntimeError: boom", "failed"),
                           ("no photo for 37 hours (the newest is from Nov 29, 9:24 PM)", "photos"),
                           ("the camera's battery is at 61% and falling 7 a day: about 8 days left", "battery"),
                           ("USGS has given no flow for 3.2 hours", "flow"),
                           ("the 9:24 PM photo could not be read; the page has shown 1.7 ft for 1.0 hours since", "unread")):
            self.assertEqual(w.kind_of(text), kind)


if __name__ == "__main__":
    unittest.main()
