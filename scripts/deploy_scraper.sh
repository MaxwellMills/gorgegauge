#!/bin/bash
# Deploys the scraper (src/scraper.py): builds its image, pushes it to ECR,
# and sets the schedules that ask the cameras for a photo.
#
# The scraper is a Fargate task in us-west-2 (cluster tacatacamcluster, task
# definition gorgewhitewater, image tactacam-scraper:latest). The half-hourly
# scrape, schedule HusumUpload, was set up by hand in 2025 and this leaves it
# exactly as it is: it runs whatever :latest is, so pushing the image is the
# whole deploy for it.
#
# What this adds are runs of the same task with REQUEST_PHOTO set, which
# press "Request on demand photo from camera" on the Reveal site before
# scraping (see the note in src/scraper.py). The cameras have no schedule of
# their own, so the hours live here:
#
#   Truss        12:15 and 14:15   its best-lit hours; the 09:23 check-in is its worst
#   Trout Creek  01:15             a photo in the dark all year; in June 04:45 is first light
#
# To change an hour, edit REQUESTS below and run with SCHEDULES_ONLY=1.
#
# Idempotent; run from the repo root with an admin profile and Docker running:
#   AWS_PROFILE=admin bash scripts/deploy_scraper.sh
# The scraper's tests run first, on this machine and again inside the image
# that is about to be pushed; a failure, or a skip, stops the deploy.
#   BUILD_ONLY=1      build and test the image, touch nothing in AWS
#   SCHEDULES_ONLY=1  set the schedules, build nothing
#
# The image it replaces is kept under a dated tag; the last lines printed say
# how to put it back.
set -euo pipefail

REGION="us-west-2"
REPO="tactacam-scraper"
CONTAINER="tactacam-scraper"            # the container's name in the task definition
BASE_SCHEDULE="HusumUpload"             # its cluster, network and role are copied for the new schedules
SCHEDULE_TZ="America/Los_Angeles"
TRUSS="016578004123334"
TROUT="016578000423746"
# name | when | camera
REQUESTS=(
  "gorgegauge-request-truss|cron(15 12,14 ? * * *)|$TRUSS"
  "gorgegauge-request-trout-night|cron(15 1 ? * * *)|$TROUT"
)
if [ -z "${PYTHON:-}" ]; then
  if [ -x venv/bin/python ]; then PYTHON="venv/bin/python"; else PYTHON="python3"; fi
fi
if ! command -v docker >/dev/null 2>&1 && [ -x /Applications/Docker.app/Contents/Resources/bin/docker ]; then
  export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
fi

# The tests drive a real browser at a stand-in for the camera's page. Where
# there is no browser they skip, and a skip proves nothing, so it counts as
# a failure here.
run_tests() {            # $1: what is being tested; the rest: the command
  local what="$1"; shift
  local out
  echo "→ Tests ($what)..."
  if ! out=$("$@" 2>&1); then
    echo "$out" | tail -15
    echo "✗ Tests failed ($what) — not deploying."
    exit 1
  fi
  if echo "$out" | grep -qi "skipped"; then
    echo "$out" | tail -6
    echo "✗ Tests were skipped ($what): no Playwright or no browser — not deploying."
    exit 1
  fi
  echo "$out" | grep -E "^(Ran|OK)" || true
}

if [ -z "${SCHEDULES_ONLY:-}" ]; then
  run_tests "this machine" "$PYTHON" -m unittest tests.test_scraper

  # ── Image: built for Fargate (x86-64), then tested as built ────────────────
  echo "→ Building image..."
  docker build --quiet --platform linux/amd64 -t "$REPO:build" . >/dev/null
  run_tests "inside the image" docker run --rm --platform linux/amd64 \
    -v "$PWD/tests:/app/tests:ro" -e AWS_DEFAULT_REGION="$REGION" \
    "$REPO:build" python -m unittest tests.test_scraper
  if [ -n "${BUILD_ONLY:-}" ]; then
    echo "✅  Built and tested $REPO:build (BUILD_ONLY set, nothing deployed)."
    exit 0
  fi
fi

ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
REGISTRY="$ACCOUNT.dkr.ecr.$REGION.amazonaws.com"
echo "=== GorgeGauge: deploy scraper (account $ACCOUNT) ==="

if [ -z "${SCHEDULES_ONLY:-}" ]; then
  # ── Keep the image that is live now, under a tag of its own ────────────────
  KEEP="before-$(date +%Y%m%d-%H%M)"
  MANIFEST=$(aws ecr batch-get-image --repository-name "$REPO" --region "$REGION" \
    --image-ids imageTag=latest --query 'images[0].imageManifest' --output text 2>/dev/null || echo "None")
  if [ "$MANIFEST" != "None" ] && [ -n "$MANIFEST" ]; then
    aws ecr put-image --repository-name "$REPO" --region "$REGION" \
      --image-tag "$KEEP" --image-manifest "$MANIFEST" >/dev/null
    echo "   kept the live image as $REPO:$KEEP"
  else
    KEEP=""
    echo "   no live image to keep"
  fi

  # ── Push ───────────────────────────────────────────────────────────────────
  echo "→ Pushing image..."
  aws ecr get-login-password --region "$REGION" | docker login --username AWS --password-stdin "$REGISTRY" >/dev/null
  docker tag "$REPO:build" "$REGISTRY/$REPO:latest"
  docker push --quiet "$REGISTRY/$REPO:latest" >/dev/null
  echo "   pushed $REGISTRY/$REPO:latest"
fi

# ── Schedules: the half-hourly scrape's own target, with REQUEST_PHOTO set ───
BASE_TARGET=$(aws scheduler get-schedule --name "$BASE_SCHEDULE" --region "$REGION" --query 'Target' --output json)
for entry in "${REQUESTS[@]}"; do
  IFS='|' read -r NAME WHEN CAMERA <<< "$entry"
  TARGET=$(BASE_TARGET="$BASE_TARGET" CONTAINER="$CONTAINER" CAMERA="$CAMERA" "$PYTHON" -c '
import json, os
target = json.loads(os.environ["BASE_TARGET"])
target["Input"] = json.dumps({"containerOverrides": [{
    "name": os.environ["CONTAINER"],
    "environment": [{"name": "REQUEST_PHOTO", "value": os.environ["CAMERA"]}],
}]})
print(json.dumps(target))')
  if aws scheduler get-schedule --name "$NAME" --region "$REGION" >/dev/null 2>&1; then
    VERB="update-schedule"
  else
    VERB="create-schedule"
  fi
  aws scheduler "$VERB" --name "$NAME" --region "$REGION" \
    --schedule-expression "$WHEN" --schedule-expression-timezone "$SCHEDULE_TZ" \
    --flexible-time-window Mode=OFF --state ENABLED \
    --description "Asks camera $CAMERA for a photo, then scrapes (scripts/deploy_scraper.sh)" \
    --target "$TARGET" >/dev/null
  echo "   schedule: $NAME  $WHEN  camera $CAMERA"
done

echo ""
echo "✅  Done."
echo "   • logs:      aws logs tail /ecs/gorgewhitewater --region $REGION --since 1h   (the request's lines start with REQUEST)"
echo "   • pause one: aws scheduler update-schedule ... --state DISABLED   (or delete the schedule; the half-hourly scrape is not touched)"
if [ -n "${KEEP:-}" ]; then
  echo "   • put the old image back:"
  echo "       M=\$(aws ecr batch-get-image --repository-name $REPO --region $REGION --image-ids imageTag=$KEEP --query 'images[0].imageManifest' --output text)"
  echo "       aws ecr put-image --repository-name $REPO --region $REGION --image-tag latest --image-manifest \"\$M\""
fi
