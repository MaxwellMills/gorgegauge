#!/bin/bash
# Deploys the Trout Creek staff reader (src/trout_reader.py) as a Lambda on an
# EventBridge schedule: every 10 minutes through the day, Pacific time.
#
# The scraper (an ECS task in us-west-2) uploads new photos at :01 and :31
# from 7:00 to 17:30 Pacific, the 04:45 night frame among the first of the
# day; this reads each one within about ten minutes and draws the foot grid
# on it. A run with no new photo lists the bucket and stops.
#
# It writes three things to the site bucket and nothing else:
#   troutCreekGauge.json            what site/troutcreek.html shows
#   troutCreekGaugeHistory.json     one entry per published reading
#   gauge/troutcreek-closeup.jpg    the newest photo of the staff with the grid
# (the site deploy excludes *.json and gauge/*, so it never syncs over them).
#
# Idempotent; run from the repo root with an admin profile:
#   AWS_PROFILE=admin bash scripts/deploy_trout_reader.sh
# The reader's tests run first and a failure stops the deploy.
# Build the package without touching AWS:
#   BUILD_ONLY=1 bash scripts/deploy_trout_reader.sh
set -euo pipefail

REGION="us-east-2"
FUNCTION_NAME="gorgegauge-trout-reader"
ROLE_NAME="gorgegauge-trout-reader-role"
SCHED_ROLE_NAME="gorgegauge-trout-reader-scheduler-role"
SCHEDULE_NAME="gorgegauge-trout-reader-every-10-min"
SCHEDULE_CRON="cron(7/10 6-19 ? * * *)"
SCHEDULE_TZ="America/Los_Angeles"
SOURCE_BUCKET="gorgewhitewater"
SOURCE_PREFIX="tactacam/Husum/"        # every camera's photos are filed here; the reader picks its own by IMEI
SITE_BUCKET="gorgegauge.com"
PYTHON_VERSION="3.12"
if [ -z "${PYTHON:-}" ]; then
  if [ -x venv/bin/python ]; then PYTHON="venv/bin/python"; else PYTHON="python3"; fi
fi
PIP="${PIP:-$PYTHON -m pip}"

# ── Checks: nothing is built or deployed unless the reader's tests pass ───────
# tests/test_trout_reader.py reads real frames with known levels (the 2.6 ft
# day, the March flood, the paddler parked in front of the staff) and runs
# the gate. There is no switch to skip this.
echo "→ Running tests..."
if ! "$PYTHON" -m unittest tests.test_trout_reader 2>&1 | tail -4; then
  echo "✗ Tests failed — not deploying."
  exit 1
fi

# ── Package: the reader plus Pillow, requests and pytz built for Lambda ───────
echo "→ Building package..."
BUILD=$(mktemp -d)
trap 'rm -rf "$BUILD"' EXIT
$PIP install --quiet --target "$BUILD/pkg" \
  --platform manylinux2014_x86_64 --implementation cp --python-version "$PYTHON_VERSION" \
  --only-binary=:all: --upgrade pillow requests pytz
mkdir -p "$BUILD/pkg/src"
cp src/__init__.py src/trout_reader.py "$BUILD/pkg/src/"
(cd "$BUILD/pkg" && zip -q -r -X ../function.zip . -x '*.pyc' -x '*/__pycache__/*')
echo "   package: $(du -h "$BUILD/function.zip" | cut -f1)"
if [ -n "${BUILD_ONLY:-}" ]; then
  cp "$BUILD/function.zip" "${BUILD_ONLY_OUT:-/tmp/gorgegauge-trout-reader.zip}"
  echo "   BUILD_ONLY — wrote ${BUILD_ONLY_OUT:-/tmp/gorgegauge-trout-reader.zip}; nothing deployed."
  exit 0
fi

ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
echo "=== GorgeGauge: deploy Trout Creek reader (account $ACCOUNT_ID) ==="

# ── Lambda execution role ─────────────────────────────────────────────────────
echo "→ Lambda role..."
LAMBDA_TRUST='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
ROLE_ARN=$(aws iam create-role --role-name "$ROLE_NAME" \
  --assume-role-policy-document "$LAMBDA_TRUST" --query Role.Arn --output text 2>/dev/null || \
  aws iam get-role --role-name "$ROLE_NAME" --query Role.Arn --output text)
aws iam attach-role-policy --role-name "$ROLE_NAME" \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole 2>/dev/null || true
aws iam put-role-policy --role-name "$ROLE_NAME" --policy-name TroutReaderAccess \
  --policy-document "$(cat <<POLICY
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "s3:ListBucket",
      "Resource": "arn:aws:s3:::${SOURCE_BUCKET}",
      "Condition": {"StringLike": {"s3:prefix": "${SOURCE_PREFIX}*"}}
    },
    {
      "Effect": "Allow",
      "Action": "s3:GetObject",
      "Resource": "arn:aws:s3:::${SOURCE_BUCKET}/${SOURCE_PREFIX}*"
    },
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject"],
      "Resource": [
        "arn:aws:s3:::${SITE_BUCKET}/troutCreekGauge.json",
        "arn:aws:s3:::${SITE_BUCKET}/troutCreekGaugeHistory.json",
        "arn:aws:s3:::${SITE_BUCKET}/gauge/troutcreek-closeup.jpg"
      ]
    }
  ]
}
POLICY
)"
echo "   role: $ROLE_ARN"

# ── Lambda function ───────────────────────────────────────────────────────────
echo "→ Lambda function..."
if aws lambda get-function --function-name "$FUNCTION_NAME" --region "$REGION" >/dev/null 2>&1; then
  aws lambda update-function-code --function-name "$FUNCTION_NAME" \
    --zip-file "fileb://$BUILD/function.zip" --region "$REGION" >/dev/null
  aws lambda wait function-updated --function-name "$FUNCTION_NAME" --region "$REGION"
  aws lambda update-function-configuration --function-name "$FUNCTION_NAME" \
    --handler src.trout_reader.handler --timeout 120 --memory-size 512 --region "$REGION" >/dev/null
  aws lambda wait function-updated --function-name "$FUNCTION_NAME" --region "$REGION"
else
  echo "   waiting 10s for the role to propagate..."; sleep 10
  aws lambda create-function --function-name "$FUNCTION_NAME" \
    --runtime "python${PYTHON_VERSION}" --architectures x86_64 --role "$ROLE_ARN" \
    --handler src.trout_reader.handler --zip-file "fileb://$BUILD/function.zip" \
    --timeout 120 --memory-size 512 --region "$REGION" >/dev/null
  aws lambda wait function-active --function-name "$FUNCTION_NAME" --region "$REGION"
fi
LAMBDA_ARN=$(aws lambda get-function --function-name "$FUNCTION_NAME" \
  --query Configuration.FunctionArn --output text --region "$REGION")
echo "   lambda: $LAMBDA_ARN"

# ── Scheduler role + schedule ─────────────────────────────────────────────────
echo "→ Schedule ($SCHEDULE_CRON $SCHEDULE_TZ)..."
SCHED_TRUST='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"scheduler.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
SCHED_ROLE_ARN=$(aws iam create-role --role-name "$SCHED_ROLE_NAME" \
  --assume-role-policy-document "$SCHED_TRUST" --query Role.Arn --output text 2>/dev/null || \
  aws iam get-role --role-name "$SCHED_ROLE_NAME" --query Role.Arn --output text)
aws iam put-role-policy --role-name "$SCHED_ROLE_NAME" --policy-name InvokeTroutReader \
  --policy-document "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":\"lambda:InvokeFunction\",\"Resource\":\"${LAMBDA_ARN}\"}]}"

SCHED_ARGS=(--name "$SCHEDULE_NAME" --region "$REGION"
  --schedule-expression "$SCHEDULE_CRON" --schedule-expression-timezone "$SCHEDULE_TZ"
  --flexible-time-window Mode=OFF
  --target "{\"Arn\":\"${LAMBDA_ARN}\",\"RoleArn\":\"${SCHED_ROLE_ARN}\"}")
if aws scheduler get-schedule --name "$SCHEDULE_NAME" --region "$REGION" >/dev/null 2>&1; then
  aws scheduler update-schedule "${SCHED_ARGS[@]}" >/dev/null
else
  sleep 10   # new scheduler role must propagate before it can be referenced
  aws scheduler create-schedule "${SCHED_ARGS[@]}" >/dev/null
fi
echo "   schedule: $SCHEDULE_NAME"

echo ""
echo "✅  Done."
echo "   • check it (writes nothing):  aws lambda invoke --region $REGION --function-name $FUNCTION_NAME --payload '{\"selftest\": true}' --cli-binary-format raw-in-base64-out /dev/stdout"
echo "   • run it now:  aws lambda invoke --region $REGION --function-name $FUNCTION_NAME --cli-read-timeout 0 /dev/stdout"
echo "   • logs:        aws logs tail /aws/lambda/$FUNCTION_NAME --region $REGION --since 1h"
echo "   • pause it:    aws scheduler update-schedule ... --state DISABLED   (or delete the schedule $SCHEDULE_NAME)"
