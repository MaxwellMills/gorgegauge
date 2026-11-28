import os
import sys
from urllib.parse import urlparse
from datetime import datetime
import mimetypes
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout
import requests
import boto3
from botocore.exceptions import ClientError
import time

# ---- Config via environment variables ----

REVEAL_EMAIL = os.environ.get("REVEAL_EMAIL", "maxwelltmills@gmail.com")
REVEAL_PASSWORD = os.environ.get("REVEAL_PASSWORD", "Rhonda4!!")
S3_BUCKET_NAME = os.environ.get("S3_BUCKET_NAME", "gorgewhitewater")
CATEGORY = os.environ.get("CATEGORY", "Husum")

LOGIN_URL = "https://account.revealcellcam.com/login"
GALLERY_URL = "https://account.revealcellcam.com/gallery"

# ---- Asking a camera for a photo ----
#
# The cameras cannot be told to take a photo at a set hour. The only timed
# photo is the check-in picture, at hours the camera picks for itself (Trout
# Creek 04:45, 10:45 and 16:45; the Truss 09:23). What the Reveal site does
# have is a button on each camera's page, "Request on demand photo from
# camera", and the camera answers within a minute or two. This presses it.
#
#   REQUEST_PHOTO=016578004123334                    one camera, by the number its photos are named with
#   REQUEST_PHOTO=016578004123334,016578000423746    two, a minute apart
#   REQUEST_DRY_RUN=1                                open the dialog, answer No, ask for nothing
#
# A run with REQUEST_PHOTO set asks, waits for the photo to come back, and
# then scrapes as usual, so the photo is in the bucket when the run ends. A
# run without it does exactly what it always did. The hours belong to
# whatever starts the run, not to this file.
#
# Why each camera wants one (see the two readers):
#   Trout Creek   a photo in the dark shows the white strip stopping dead at
#                 the water, and every daytime reading leans on it. In June
#                 04:45 is first light and the camera sends none.
#   Truss         the 09:23 check-in is its worst-lit hour; noon to three is
#                 its best, and two photos of a steady river settle a reading
#                 that one cannot.
#
# Pressing the button opens a dialog, "Would you like to take an on-demand
# photo?", and this answers Yes. THE SAME YES BUTTON, with the same id, is on
# the dialog that offers to add the Xtra package to the account for money. So
# Yes is only ever pressed inside the on-demand dialog, found by its own id.
# Any other dialog is read out to the log and left alone, and nothing here
# stops the scrape that follows: if the site changes, the photos still come.
REQUEST_PHOTO = [c.strip() for c in os.environ.get("REQUEST_PHOTO", "").split(",") if c.strip()]
REQUEST_DRY_RUN = os.environ.get("REQUEST_DRY_RUN", "") not in ("", "0")
REQUEST_WAIT_S = int(os.environ.get("REQUEST_WAIT_S", "240"))   # how long to wait for the photo before scraping anyway
REQUEST_POLL_S = 20                                              # how often to look for it
REQUEST_COOLDOWN_S = 65                                          # the site allows one request a minute

FEED_URL = "https://account.revealcellcam.com/cameras/feed?id={camera}"
REQUEST_BUTTON = '[data-testid="CameraFeed-request-photo-button"]'
REQUEST_DIALOG = '[data-testid="CameraFeed-request-on-demand-photo-modal"]'
DIALOG_YES = '[data-testid="ConfirmationModal-confirm-button"]'
DIALOG_NO = '[data-testid="ConfirmationModal-deny-button"]'
PHOTO_CARD_IMG = '[data-testid="PhotoRow-photo-card"] img'
ON_DEMAND_MARK = "-OD-"                                          # in the name of a photo the camera was asked for

s3 = boto3.client("s3")


def s3_exists(bucket: str, key: str) -> bool:
    try:
        s3.head_object(Bucket=bucket, Key=key)
        return True
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "")
        if code in ("404", "NoSuchKey", "NotFound"):
            return False
        raise


def infer_content_type_from_url(url: str) -> str:
    ct, _ = mimetypes.guess_type(urlparse(url).path)
    return ct or "image/jpeg"


def build_s3_key(category: str, image_url: str) -> str:
    parsed = urlparse(image_url)
    filename = os.path.basename(parsed.path) or "image.jpg"
    return f"tactacam/{category}/{filename}"


def extract_latest_10_image_urls(page) -> list[str]:
    # The page does not always go quiet: for some minutes after a photo has
    # been requested the site keeps asking its server about it, and on
    # 2026-11-28 waiting for silence here timed out and ended the run with
    # the photos on the screen. Quiet is a courtesy; the photos are the point.
    try:
        page.wait_for_load_state("networkidle", timeout=30000)
    except PlaywrightTimeout:
        print("The gallery page did not go quiet in 30 s; scraping what is on it.")

    page.wait_for_selector("img", timeout=30000)

    urls = page.evaluate(
        """
        () => {
          const imgs = Array.from(document.querySelectorAll('img'));
          const raw = [];
          for (const img of imgs) {
            const src = img.currentSrc || img.src;
            if (!src) continue;
            if (src.startsWith('data:')) continue;

            raw.push(src);
          }

          const seen = new Set();
          const out = [];
          for (const u of raw) {
            const key = u.split('?')[0];
            if (seen.has(key)) continue;
            seen.add(key);
            out.push(u);
            if (out.length >= 10) break;
          }
          return out;
        }
        """
    )

    cleaned = []
    seen = set()
    for u in urls:
        if not u:
            continue
        no_qs = u.split("?")[0]
        if no_qs in seen:
            continue
        seen.add(no_qs)
        cleaned.append(u)

    return cleaned[:10]


def upload_image_url_to_s3(image_url: str, bucket: str, key: str) -> bool:
    if s3_exists(bucket, key):
        print(f"SKIP existing: s3://{bucket}/{key}")
        return False

    print(f"UPLOAD new: s3://{bucket}/{key}")

    r = requests.get(image_url, stream=True, timeout=45)
    r.raise_for_status()

    content_type = infer_content_type_from_url(image_url)

    s3.upload_fileobj(
        r.raw,
        bucket,
        key,
        ExtraArgs={
            "ContentType": content_type,
            "CacheControl": "public, max-age=31536000, immutable",
        },
    )
    return True


def photo_name(url: str) -> str:
    return os.path.basename(urlparse(url).path)


def photo_taken(name: str):
    """When the camera says it took the photo: 0165...-76-4-11282026092448-C-SYFW00348.jpg -> 2026-11-28 09:24:48."""
    parts = name.split("-")
    try:
        return datetime.strptime(parts[3], "%m%d%Y%H%M%S")
    except (IndexError, ValueError):
        return None


def is_the_answer(name: str, known: set) -> bool:
    """A photo the camera was asked for, newer than anything its page showed before the asking."""
    if name in known or ON_DEMAND_MARK not in name:
        return False
    taken = photo_taken(name)
    before = [t for t in (photo_taken(k) for k in known) if t]
    return taken is None or not before or taken > max(before)


def open_feed(page, camera: str) -> None:
    """One camera's own page: the request button at the top, its photos below, newest first."""
    page.goto(FEED_URL.format(camera=camera), wait_until="domcontentloaded")
    page.wait_for_selector(REQUEST_BUTTON, state="visible", timeout=30000)
    try:
        page.wait_for_selector(PHOTO_CARD_IMG, timeout=15000)
    except PlaywrightTimeout:
        pass                                    # a camera with no photos yet still has the button


def feed_image_urls(page, camera: str) -> list[str]:
    urls = page.eval_on_selector_all(PHOTO_CARD_IMG, "els => els.map(e => e.currentSrc || e.src)")
    return [u for u in urls if u and photo_name(u).startswith(camera + "-")]


def dialog_text(page) -> str:
    """Whatever dialog is on the screen, for the log."""
    try:
        said = page.locator('[role="dialog"]').all_inner_texts()
    except Exception:
        said = []
    return " / ".join(" ".join(t.split()) for t in said)[:240] or "no dialog"


def request_photo(page, camera: str, dry_run: bool = False) -> bool:
    """
    Press "Request on demand photo from camera" on the page open_feed() opened
    and answer Yes. True if the site took the request; on a dry run, True if
    everything up to the Yes was there (and No was pressed instead).
    """
    button = page.locator(REQUEST_BUTTON)
    if not button.is_enabled():
        print(f"REQUEST {camera}: the button is greyed out. Not asked.")
        return False
    button.click()

    dialog = page.locator(REQUEST_DIALOG)
    try:
        dialog.wait_for(state="visible", timeout=10000)
    except PlaywrightTimeout:
        # No Xtra package, the camera not set to check its settings instantly,
        # or a page that has changed. Whatever it is, it is not ours to answer.
        print(f"REQUEST {camera}: the on-demand dialog did not open. On screen: {dialog_text(page)}. Not asked.")
        return False
    yes = dialog.locator(DIALOG_YES)             # inside the on-demand dialog, never anywhere else
    if yes.count() != 1:
        print(f"REQUEST {camera}: the on-demand dialog has no Yes of its own. On screen: {dialog_text(page)}. Not asked.")
        return False

    if dry_run:
        dialog.locator(DIALOG_NO).click()
        print(f"REQUEST {camera}: dry run. The dialog and its Yes are there; answered No.")
        return True

    def is_request(response) -> bool:
        return (response.request.method == "POST"
                and urlparse(response.url).path.rstrip("/").endswith(f"/cameras/{camera}/photo-request"))

    try:
        with page.expect_response(is_request, timeout=30000) as answer:
            yes.click()
    except PlaywrightTimeout:
        print(f"REQUEST {camera}: answered Yes and the site sent nothing. On screen: {dialog_text(page)}.")
        return False
    status = answer.value.status
    if status >= 400:
        print(f"REQUEST {camera}: the site refused ({status}).")
        return False
    print(f"REQUEST {camera}: asked ({status}).")
    return True


def wait_for_photo(page, camera: str, known: set, until: float) -> list[str]:
    """
    Reload the camera's page until the photo it was asked for is there, or
    the time runs out. Returns every photo that was not there before: the
    camera may send one of its own in the meantime, and that is wanted too.
    """
    fresh = []
    while time.time() < until:
        time.sleep(REQUEST_POLL_S)
        try:
            open_feed(page, camera)
        except PlaywrightTimeout:
            continue
        fresh = [u for u in feed_image_urls(page, camera) if photo_name(u) not in known]
        if any(is_the_answer(photo_name(u), known) for u in fresh):
            break
    return fresh


def request_photos(page, cameras=None, dry_run=None) -> int:
    """
    Ask each camera for a photo and bring back what comes. Returns how many
    new photos went to the bucket. Never raises: the scrape that follows is
    the older and more important job.
    """
    cameras = REQUEST_PHOTO if cameras is None else cameras
    dry_run = REQUEST_DRY_RUN if dry_run is None else dry_run
    asked = []
    for camera in cameras:
        try:
            if asked:
                time.sleep(REQUEST_COOLDOWN_S)
            open_feed(page, camera)
            known = {photo_name(u) for u in feed_image_urls(page, camera)}
            if request_photo(page, camera, dry_run) and not dry_run:
                asked.append((camera, known, time.time() + REQUEST_WAIT_S))
        except Exception as e:
            print(f"REQUEST {camera}: failed ({type(e).__name__}: {str(e)[:200]}). The scrape goes on.")

    uploaded = 0
    for camera, known, until in asked:
        try:
            fresh = wait_for_photo(page, camera, known, until)
            if not any(is_the_answer(photo_name(u), known) for u in fresh):
                print(f"REQUEST {camera}: no photo back in {REQUEST_WAIT_S} s. The next scrape will bring it if it comes.")
            for u in fresh:
                if upload_image_url_to_s3(u, S3_BUCKET_NAME, build_s3_key(CATEGORY, u)):
                    uploaded += 1
        except Exception as e:
            print(f"REQUEST {camera}: could not collect the photo ({type(e).__name__}: {str(e)[:200]}).")
    if cameras:
        print(f"REQUEST done: asked {len(asked)} of {len(cameras)}, {uploaded} new photo(s) to the bucket"
              + (" (dry run)" if dry_run else ""))
    return uploaded


def run_scrape():
    if not REVEAL_EMAIL or not REVEAL_PASSWORD:
        print("Missing REVEAL_EMAIL or REVEAL_PASSWORD env vars.")
        sys.exit(2)

    print(f"Starting job. Bucket={S3_BUCKET_NAME}, Category={CATEGORY}")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        print("Opening login page...")
        page.goto(LOGIN_URL, wait_until="domcontentloaded")
        time.sleep(2)

        email_input = (
            page.query_selector('input[type="email"]')
            or page.query_selector('input[name*="email"]')
            or page.query_selector('input[autocomplete*="email"]')
            or page.query_selector('input[type="text"]')
        )
        if not email_input:
            print("ERROR: email field not found.")
            browser.close()
            sys.exit(1)
        email_input.fill(REVEAL_EMAIL)

        password_input = (
            page.query_selector('input[type="password"]')
            or page.query_selector('input[name*="password"]')
            or page.query_selector('input[autocomplete*="current-password"]')
        )
        if not password_input:
            print("ERROR: password field not found.")
            browser.close()
            sys.exit(1)
        password_input.fill(REVEAL_PASSWORD)

        print("Submitting login...")
        password_input.press("Enter")
        time.sleep(5)

        if REQUEST_PHOTO:
            request_photos(page)

        print("Opening gallery page...")
        page.goto(GALLERY_URL, wait_until="domcontentloaded")
        time.sleep(3)

        print("Scraping latest 10 image URLs...")
        urls = extract_latest_10_image_urls(page)
        print(f"Found {len(urls)} candidate images.")

        if not urls:
            print("No images found.")
            browser.close()
            return

        uploaded = 0
        skipped = 0
        failed = 0

        for u in urls:
            try:
                key = build_s3_key(CATEGORY, u)
                did = upload_image_url_to_s3(u, S3_BUCKET_NAME, key)
                if did:
                    uploaded += 1
                else:
                    skipped += 1
            except Exception as e:
                failed += 1
                print(f"FAIL url={u} err={e}")

        print(f"Done. checked={len(urls)} uploaded={uploaded} skipped={skipped} failed={failed}")
        browser.close()


if __name__ == "__main__":
    try:
        run_scrape()
    except Exception as e:
        print("Fatal error:", e)
        sys.exit(1)

