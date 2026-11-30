#!/bin/bash
# Deploys the Husum gauge reader (src/gauge_reader.py) as a Lambda on an
# EventBridge schedule: every 10 minutes, day and night.
#
# Why not the GitHub workflow alone: GitHub fired the daily 10 AM run between
# 2:22 PM and 7:41 PM (4 to 10 hours late) every day of November 2026, so the
# page showed yesterday's number until mid-afternoon. The scraper (an ECS task
# in us-west-2) uploads new photos at :01 and :31 from 7:00 to 17:30 Pacific;
# this reads each one within about ten minutes. A run with no new photo lists
# the bucket and stops. The workflow stays as a once-a-day fallback and does
# nothing when this has already read everything.
#
# Calibrated cameras only: the Lambda carries no Anthropic key, so a camera
# without a calibration is skipped (it could not be published anyway).
#
# Idempotent; run from the repo root with an admin profile:
#   AWS_PROFILE=admin bash scripts/deploy_gauge_reader.sh
# The reader's tests run first and a failure stops the deploy.
# Build the package without touching AWS:
#   BUILD_ONLY=1 bash scripts/deploy_gauge_reader.sh
set -euo pipefail

REGION="us-east-2"
FUNCTION_NAME="gorgegauge-gauge-reader"
ROLE_NAME="gorgegauge-gauge-reader-role"
SCHED_ROLE_NAME="gorgegauge-gauge-reader-scheduler-role"
SCHEDULE_NAME="gorgegauge-gauge-reader-every-10-min"
SCHEDULE_CRON="cron(4/10 * ? * * *)"     # all night too since 2026-11-30: the 9:24 PM photo used to wait for 6 AM
SCHEDULE_TZ="America/Los_Angeles"
SOURCE_BUCKET="gorgewhitewater"
SOURCE_PREFIX="tactacam/Husum/"
SITE_BUCKET="gorgegauge.com"
PYTHON_VERSION="3.12"
if [ -z "${PYTHON:-}" ]; then
  if [ -x venv/bin/python ]; then PYTHON="venv/bin/python"; else PYTHON="python3"; fi
fi
PIP="${PIP:-$PYTHON -m pip}"

# ── Checks: nothing is built or deployed unless the reader's tests pass ───────
# tests/test_gauge_reader.py reads real frames with known levels (including
# the wet-staff frame that put 1.9 ft on the page on 2026-11-26), raises the
# water synthetically, and runs the plausibility gate. There is no switch to
# skip this.
echo "→ Running tests..."
if ! "$PYTHON" -m unittest discover -s tests 2>&1 | tail -4; then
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
cp src/__init__.py src/gauge_reader.py src/build_index.py "$BUILD/pkg/src/"
cp -R src/wall_ref "$BUILD/pkg/src/"          # the rock-wall reference the reader checks the staff against
(cd "$BUILD/pkg" && zip -q -r -X ../function.zip . -x '*.pyc' -x '*/__pycache__/*')
echo "   package: $(du -h "$BUILD/function.zip" | cut -f1)"
if [ -n "${BUILD_ONLY:-}" ]; then
  cp "$BUILD/function.zip" "${BUILD_ONLY_OUT:-/tmp/gorgegauge-gauge-reader.zip}"
  echo "   BUILD_ONLY — wrote ${BUILD_ONLY_OUT:-/tmp/gorgegauge-gauge-reader.zip}; nothing deployed."
  exit 0
fi

ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
echo "=== GorgeGauge: deploy gauge reader (account $ACCOUNT_ID) ==="

# ── Lambda execution role ─────────────────────────────────────────────────────
echo "→ Lambda role..."
LAMBDA_TRUST='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
ROLE_ARN=$(aws iam create-role --role-name "$ROLE_NAME" \
  --assume-role-policy-document "$LAMBDA_TRUST" --query Role.Arn --output text 2>/dev/null || \
  aws iam get-role --role-name "$ROLE_NAME" --query Role.Arn --output text)
aws iam attach-role-policy --role-name "$ROLE_NAME" \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole 2>/dev/null || true
aws iam put-role-policy --role-name "$ROLE_NAME" --policy-name GaugeReaderAccess \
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
        "arn:aws:s3:::${SITE_BUCKET}/husumGauge.json",
        "arn:aws:s3:::${SITE_BUCKET}/husumGaugeHistory.json",
        "arn:aws:s3:::${SITE_BUCKET}/husumReader.json",
        "arn:aws:s3:::${SITE_BUCKET}/husumByEye.json",
        "arn:aws:s3:::${SITE_BUCKET}/husumIndex.json",
        "arn:aws:s3:::${SITE_BUCKET}/husum-preview.jpg",
        "arn:aws:s3:::${SITE_BUCKET}/gauge/*"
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
    --handler src.gauge_reader.handler --timeout 180 --memory-size 512 --region "$REGION" >/dev/null
  aws lambda wait function-updated --function-name "$FUNCTION_NAME" --region "$REGION"
else
  echo "   waiting 10s for the role to propagate..."; sleep 10
  aws lambda create-function --function-name "$FUNCTION_NAME" \
    --runtime "python${PYTHON_VERSION}" --architectures x86_64 --role "$ROLE_ARN" \
    --handler src.gauge_reader.handler --zip-file "fileb://$BUILD/function.zip" \
    --timeout 180 --memory-size 512 --region "$REGION" >/dev/null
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
aws iam put-role-policy --role-name "$SCHED_ROLE_NAME" --policy-name InvokeGaugeReader \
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
echo "   • run it now:  aws lambda invoke --region $REGION --function-name $FUNCTION_NAME --cli-read-timeout 0 /dev/stdout"
echo "   • logs:        aws logs tail /aws/lambda/$FUNCTION_NAME --region $REGION --since 1h"
echo "   • pause it:    aws scheduler update-schedule ... --state DISABLED   (or delete the schedule $SCHEDULE_NAME)"
