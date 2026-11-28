"""
The scraper asking a camera for a photo (src/scraper.py, REQUEST_PHOTO).

Nothing here touches the Reveal site or the bucket. A stand-in for the
camera's page is served to a real headless browser from inside the test,
with the same ids the site uses (read off the live page on 2026-11-28), and
every request to anywhere else is refused. What matters most is the dialog:
the Yes that asks for a photo has the same id as the Yes that buys the Xtra
package, and the scraper must only ever press the first.

Skipped where Playwright or its browser is not installed (the reader's CI).
"""

import json
import os
import unittest
from unittest import mock

os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-2")

try:
    from playwright.sync_api import sync_playwright
    from src import scraper
except Exception as e:                                           # pragma: no cover
    raise unittest.SkipTest(f"Playwright is not installed here ({type(e).__name__})")

TRUSS = "016578004123334"
OLD = [f"{TRUSS}-76-4-11282026092448-C-SYFW00348.jpg", f"{TRUSS}-76-4-11282026081238-OD-SYFW00347.jpg"]
NEW = f"{TRUSS}-76-4-11282026131502-OD-SYFW00349.jpg"
OTHER = "016578000423746-61-4-11282026114744-V-SYFW01205.jpg"     # another camera's photo on the same page
PHOTOS = "https://photos.example.test/"

PAGE = """<!doctype html><html><body>
<button data-testid="CameraFeed-request-photo-button" %(disabled)s onclick="openDialog()">request on demand photo from camera</button>
<div id="cards">%(cards)s</div>
<div id="slot"></div>
<script>
  window.yesPressed = 0; window.noPressed = 0;
  function openDialog() {
    var kind = %(dialog)s;
    if (!kind) return;
    document.getElementById('slot').innerHTML =
      '<div role="dialog" data-testid="' + kind + '">' +
      '<p>' + (kind.indexOf('on-demand') > 0 ? 'Would you like to take an on-demand photo?' : 'Add the Xtra service to your account?') + '</p>' +
      '<button data-testid="ConfirmationModal-deny-button" onclick="window.noPressed++; closeDialog()">NO</button>' +
      '<button data-testid="ConfirmationModal-confirm-button" onclick="yes()">YES</button></div>';
  }
  function closeDialog() { document.getElementById('slot').innerHTML = ''; }
  function yes() {
    window.yesPressed++;
    closeDialog();
    if (%(silent)s) return;
    fetch('https://api.example.test/v1/cameras/%(camera)s/photo-request', {method: 'POST'});
  }
</script></body></html>"""


class Site:
    """The stand-in: what the camera's page shows, and what was asked of it."""

    def __init__(self, dialog="CameraFeed-request-on-demand-photo-modal", disabled=False, silent=False,
                 status=200, arrives_after=1, button=True):
        self.dialog, self.disabled, self.silent, self.status = dialog, disabled, silent, status
        self.arrives_after, self.button = arrives_after, button
        self.posts, self.loads_since_post, self.strays = [], 0, []

    def handle(self, route):
        req = route.request
        url = req.url
        if url.startswith("https://account.revealcellcam.com/cameras/feed"):
            names = list(OLD) + [OTHER]
            if self.posts:
                self.loads_since_post += 1
                if self.loads_since_post >= self.arrives_after:
                    names.insert(0, NEW)
            cards = "".join(f'<div data-testid="PhotoRow-photo-card"><img src="{PHOTOS}{n}?X-Amz-Signature=abc"></div>'
                            for n in names)
            html = PAGE % {"cards": cards, "dialog": json.dumps(self.dialog), "camera": TRUSS,
                           "disabled": "disabled" if self.disabled else "", "silent": "true" if self.silent else "false"}
            if not self.button:
                html = html.replace("CameraFeed-request-photo-button", "something-else")
            route.fulfill(status=200, content_type="text/html", body=html)
        elif url.endswith("/photo-request") and req.method == "POST":
            self.posts.append(url)
            route.fulfill(status=self.status, content_type="application/json", body="{}",
                          headers={"access-control-allow-origin": "*"})
        elif url.startswith("https://account.revealcellcam.com/gallery"):
            imgs = "".join(f'<img src="{PHOTOS}{n}?X-Amz-Signature=abc">' for n in [NEW] + OLD + [OTHER])
            route.fulfill(status=200, content_type="text/html", body=f"<!doctype html><html><body>{imgs}</body></html>")
        elif url.startswith(PHOTOS):
            route.fulfill(status=200, content_type="image/jpeg", body=b"")
        else:
            self.strays.append(url)
            route.abort()


class AskingForAPhoto(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        try:
            cls.browser = cls.pw.chromium.launch(headless=True)
        except Exception as e:
            cls.pw.stop()
            raise unittest.SkipTest(f"no browser for Playwright here ({type(e).__name__})")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.page = self.browser.new_page()
        self.addCleanup(self.page.close)
        for name, value in (("REQUEST_POLL_S", 0.05), ("REQUEST_WAIT_S", 3), ("REQUEST_COOLDOWN_S", 0)):
            patch = mock.patch.object(scraper, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.uploads = []
        patch = mock.patch.object(scraper, "upload_image_url_to_s3",
                                  lambda url, bucket, key: self.uploads.append(key) or True)
        patch.start()
        self.addCleanup(patch.stop)

    def serve(self, **kw):
        site = Site(**kw)
        self.page.route("**/*", site.handle)
        return site

    def pressed(self, which):
        return self.page.evaluate(f"window.{which}Pressed")

    def test_it_asks_and_brings_the_photo_back(self):
        site = self.serve()
        n = scraper.request_photos(self.page, [TRUSS], dry_run=False)
        self.assertEqual(len(site.posts), 1)
        self.assertTrue(site.posts[0].endswith(f"/cameras/{TRUSS}/photo-request"))
        self.assertEqual(n, 1)
        self.assertEqual(self.uploads, [f"tactacam/Husum/{NEW}"])       # the new one only, and not the other camera's
        self.assertEqual(site.strays, [])

    def test_a_dry_run_answers_no_and_asks_for_nothing(self):
        site = self.serve()
        n = scraper.request_photos(self.page, [TRUSS], dry_run=True)
        self.assertEqual((self.pressed("yes"), self.pressed("no")), (0, 1))
        self.assertEqual(site.posts, [])
        self.assertEqual((n, self.uploads), (0, []))

    def test_the_yes_that_buys_xtra_is_never_pressed(self):
        # Same Yes button, same id, a different dialog around it.
        site = self.serve(dialog="CameraFeed-xtra-add-modal")
        scraper.open_feed(self.page, TRUSS)
        self.assertFalse(self._quick(lambda: scraper.request_photo(self.page, TRUSS)))
        self.assertEqual(self.pressed("yes"), 0)
        self.assertEqual(site.posts, [])
        self.assertTrue(self.page.locator('[data-testid="CameraFeed-xtra-add-modal"]').is_visible())   # left as it was

    def test_no_dialog_at_all_is_not_a_request(self):
        site = self.serve(dialog=None)
        scraper.open_feed(self.page, TRUSS)
        self.assertFalse(self._quick(lambda: scraper.request_photo(self.page, TRUSS)))
        self.assertEqual(site.posts, [])

    def test_a_greyed_out_button_is_left_alone(self):
        site = self.serve(disabled=True)
        scraper.open_feed(self.page, TRUSS)
        self.assertFalse(scraper.request_photo(self.page, TRUSS))
        self.assertEqual(site.posts, [])

    def test_the_site_refusing_is_not_a_request(self):
        site = self.serve(status=429)
        n = scraper.request_photos(self.page, [TRUSS], dry_run=False)
        self.assertEqual(len(site.posts), 1)
        self.assertEqual((n, self.uploads), (0, []))

    def test_a_photo_that_never_comes_does_not_hold_the_scrape_for_long(self):
        self.serve(arrives_after=10 ** 6)
        n = scraper.request_photos(self.page, [TRUSS], dry_run=False)
        self.assertEqual((n, self.uploads), (0, []))

    def test_a_page_that_has_changed_does_not_stop_the_scrape(self):
        site = self.serve(button=False)
        with mock.patch.object(self.page, "wait_for_selector", side_effect=scraper.PlaywrightTimeout("gone")):
            n = scraper.request_photos(self.page, [TRUSS], dry_run=False)       # returns, does not raise
        self.assertEqual((n, site.posts), (0, []))

    def test_an_older_on_demand_photo_scrolling_into_view_is_not_the_answer(self):
        known = set(OLD)
        earlier = f"{TRUSS}-76-4-11282026071228-OD-SYFW00346.jpg"       # this morning's, further down the page
        self.assertFalse(scraper.is_the_answer(earlier, known))
        self.assertTrue(scraper.is_the_answer(NEW, known))
        self.assertFalse(scraper.is_the_answer(OLD[1], known))          # already on the page
        self.assertFalse(scraper.is_the_answer(f"{TRUSS}-76-4-11282026131502-V-SYFW00349.jpg", known))   # its own motion photo
        self.assertEqual(str(scraper.photo_taken(NEW)), "2026-11-28 13:15:02")

    def test_a_gallery_that_never_goes_quiet_is_still_scraped(self):
        # What ended the first live run: the site kept talking to its server
        # after the request, and the wait for silence was fatal.
        self.serve()
        self.page.goto(scraper.GALLERY_URL)
        with mock.patch.object(self.page, "wait_for_load_state", side_effect=scraper.PlaywrightTimeout("never idle")):
            urls = scraper.extract_latest_10_image_urls(self.page)
        self.assertEqual([scraper.photo_name(u) for u in urls], [NEW] + OLD + [OTHER])

    def _quick(self, call):
        """request_photo with the dialog wait cut from ten seconds to one."""
        real = self.page.locator

        def locator(selector, *a, **kw):
            loc = real(selector, *a, **kw)
            if selector == scraper.REQUEST_DIALOG:
                wait = loc.wait_for
                loc.wait_for = lambda **k: wait(**dict(k, timeout=1000))
            return loc

        with mock.patch.object(self.page, "locator", locator):
            return call()


if __name__ == "__main__":
    unittest.main()
