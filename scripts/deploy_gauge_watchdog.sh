#!/bin/bash
# Deploys the Husum reader's watchdog (src/gauge_watchdog.py): a small Lambda
# every 30 minutes that reads the reader's pulse and the page's number from
# the site bucket and sends one plain email through SES when something is
# off (a photo read and not believed, the reader stopped, the page moved a
# foot, no photo for most of a day, the camera's battery, no flow from USGS).
# See the top of src/gauge_watchdog.py for when it mails and when it does not.
#
# Idempotent; run from the repo root with an admin profile:
#   AWS_PROFILE=admin bash scripts/deploy_gauge_watchdog.sh
# The address defaults to the one the daily visitor email already goes to
# (read from that Lambda's configuration, so it is typed nowhere new); set
# EMAIL_TO / EMAIL_FROM to send elsewhere. Both must be verified in SES.
# To stop the emails: aws scheduler update-schedule ... --state DISABLED, or
# delete the schedule gorgegauge-gauge-watchdog-every-30-min.
set -euo pipefail

REGION="us-east-2"
FUNCTION_NAME="gorgegauge-gauge-watchdog"
ROLE_NAME="gorgegauge-gauge-watchdog-role"
SCHED_ROLE_NAME="gorgegauge-gauge-watchdog-scheduler-role"
SCHEDULE_NAME="gorgegauge-gauge-watchdog-every-30-min"
SCHEDULE_CRON="cron(9/30 * ? * * *)"
SCHEDULE_TZ="America/Los_Angeles"
SITE_BUCKET="gorgegauge.com"
VISITORS_FUNCTION="gorgegauge-daily-visitors"
PY="${PY:-venv/bin/python}"

echo "→ Running tests..."
"$PY" -m unittest tests.test_gauge_watchdog >/dev/null 2>&1 || { echo "✗ Tests failed — not deploying."; exit 1; }

from_visitors() {
  aws lambda get-function-configuration --region "$REGION" --function-name "$VISITORS_FUNCTION" \
    --query "Environment.Variables.$1" --output text 2>/dev/null || true
}
EMAIL_TO="${EMAIL_TO:-$(from_visitors EMAIL_TO)}"
EMAIL_FROM="${EMAIL_FROM:-$(from_visitors EMAIL_FROM)}"
if [ -z "$EMAIL_TO" ] || [ "$EMAIL_TO" = "None" ]; then
  echo "✗ No address: set EMAIL_TO (the daily visitor Lambda has none to borrow)."; exit 1
fi
[ -z "$EMAIL_FROM" ] || [ "$EMAIL_FROM" = "None" ] && EMAIL_FROM="$EMAIL_TO"

ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
echo "=== GorgeGauge: deploy gauge watchdog (account $ACCOUNT_ID) ==="

echo "→ Lambda role..."
LAMBDA_TRUST='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
ROLE_ARN=$(aws iam create-role --role-name "$ROLE_NAME" \
  --assume-role-policy-document "$LAMBDA_TRUST" --query Role.Arn --output text 2>/dev/null || \
  aws iam get-role --role-name "$ROLE_NAME" --query Role.Arn --output text)
aws iam attach-role-policy --role-name "$ROLE_NAME" \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole 2>/dev/null || true
aws iam put-role-policy --role-name "$ROLE_NAME" --policy-name GaugeWatchdogAccess \
  --policy-document "$(cat <<POLICY
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "s3:GetObject",
      "Resource": [
        "arn:aws:s3:::${SITE_BUCKET}/husumReader.json",
        "arn:aws:s3:::${SITE_BUCKET}/husumGauge.json"
      ]
    },
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject"],
      "Resource": "arn:aws:s3:::${SITE_BUCKET}/husumWatchdog.json"
    },
    {
      "Effect": "Allow",
      "Action": ["ses:SendEmail", "ses:SendRawEmail"],
      "Resource": "*"
    }
  ]
}
POLICY
)"

echo "→ Building package..."
BUILD=$(mktemp -d)
mkdir -p "$BUILD/src"
cp src/gauge_watchdog.py "$BUILD/src/"
touch "$BUILD/src/__init__.py"
(cd "$BUILD" && zip -qr watchdog.zip src)

echo "→ Lambda function..."
ENVIRONMENT="Variables={EMAIL_TO=${EMAIL_TO},EMAIL_FROM=${EMAIL_FROM},OUTPUT_BUCKET=${SITE_BUCKET}}"
if aws lambda get-function --function-name "$FUNCTION_NAME" --region "$REGION" >/dev/null 2>&1; then
  aws lambda update-function-code --function-name "$FUNCTION_NAME" --region "$REGION" \
    --zip-file "fileb://$BUILD/watchdog.zip" >/dev/null
  aws lambda wait function-updated --function-name "$FUNCTION_NAME" --region "$REGION"
  aws lambda update-function-configuration --function-name "$FUNCTION_NAME" --region "$REGION" \
    --handler src.gauge_watchdog.handler --runtime python3.12 --timeout 30 --memory-size 128 \
    --environment "$ENVIRONMENT" >/dev/null
else
  sleep 10   # a new role must propagate before Lambda can assume it
  aws lambda create-function --function-name "$FUNCTION_NAME" --region "$REGION" \
    --runtime python3.12 --handler src.gauge_watchdog.handler --role "$ROLE_ARN" \
    --timeout 30 --memory-size 128 --zip-file "fileb://$BUILD/watchdog.zip" \
    --environment "$ENVIRONMENT" >/dev/null
fi
aws lambda wait function-active-v2 --function-name "$FUNCTION_NAME" --region "$REGION" 2>/dev/null || true
LAMBDA_ARN=$(aws lambda get-function --function-name "$FUNCTION_NAME" --region "$REGION" \
  --query Configuration.FunctionArn --output text)

echo "→ Schedule ($SCHEDULE_CRON $SCHEDULE_TZ)..."
SCHED_TRUST='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"scheduler.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
SCHED_ROLE_ARN=$(aws iam create-role --role-name "$SCHED_ROLE_NAME" \
  --assume-role-policy-document "$SCHED_TRUST" --query Role.Arn --output text 2>/dev/null || \
  aws iam get-role --role-name "$SCHED_ROLE_NAME" --query Role.Arn --output text)
aws iam put-role-policy --role-name "$SCHED_ROLE_NAME" --policy-name InvokeGaugeWatchdog \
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
echo "✅  Done. Try it without sending anything:"
echo "   aws lambda invoke --region $REGION --function-name $FUNCTION_NAME --payload '{\"dryRun\":true}' --cli-binary-format raw-in-base64-out /dev/stdout"
