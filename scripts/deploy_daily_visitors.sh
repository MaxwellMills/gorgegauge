#!/bin/bash
# Deploys the daily visitor email: lambda/daily_visitors.mjs on EventBridge
# schedules (America/Denver), sending through SES.
#
# Cloudflare often has no exact count for yesterday at 7:00 and has it a little
# later, so the function is called every 15 minutes from 7:00 to 10:45 and
# sends on the first call that gets an exact count. A last call at 11:00 sends
# whatever there is (labelled as an estimate or as no count) if nothing went
# out. What it has learned and sent lives in the SSM parameter STATE_PARAM.
#
# Idempotent; run from the repo root with an admin profile:
#   AWS_PROFILE=admin EMAIL_TO=you@example.com [EMAIL_FROM=verified@sender] bash scripts/deploy_daily_visitors.sh
#
# After the first deploy, two one-time steps that need a human:
#   1. Click the SES verification link emailed to EMAIL_TO.
#   2. Create a Cloudflare API token (Zone:Read + Analytics:Read on gorgegauge.com,
#      plus Account Analytics:Read on the account, for Web Analytics visits)
#      and store it:  aws ssm put-parameter --region us-east-2 \
#        --name /gorgegauge/cloudflare-api-token --type SecureString --value '<token>'
set -euo pipefail

REGION="us-east-2"
FUNCTION_NAME="gorgegauge-daily-visitors"
ROLE_NAME="gorgegauge-daily-visitors-role"
SCHED_ROLE_NAME="gorgegauge-daily-visitors-scheduler-role"
SCHEDULE_NAME="gorgegauge-daily-visitors-7am"            # first call at 7:00, then every 15 min
SCHEDULE_CRON="cron(0/15 7-10 * * ? *)"
LAST_CALL_NAME="gorgegauge-daily-visitors-last-call"     # sends whatever there is
LAST_CALL_CRON="cron(0 11 * * ? *)"
SCHEDULE_TZ="America/Denver"
ZONE_NAME="gorgegauge.com"
ACCOUNT_TAG="f4b0792a59384110f31c9c7b02b545cd"   # Cloudflare account that owns the zone
SITE_TAG="941393d1f3a44fcbb07e358b862d6de9"      # Web Analytics site tag (dimensions.siteTag), not the beacon token
TOKEN_PARAM="/gorgegauge/cloudflare-api-token"
STATE_PARAM="/gorgegauge/daily-visitors-state"   # exact counts already seen + which day's email went out
EMAIL_TO="${EMAIL_TO:?set EMAIL_TO to the address that should get the daily email}"
EMAIL_FROM="${EMAIL_FROM:-$EMAIL_TO}"   # SES sandbox: sender and recipient must both be verified

ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
echo "=== GorgeGauge: deploy daily visitors email (account $ACCOUNT_ID) ==="

# ── Lambda execution role ─────────────────────────────────────────────────────
echo "→ Lambda role..."
LAMBDA_TRUST='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
ROLE_ARN=$(aws iam create-role --role-name "$ROLE_NAME" \
  --assume-role-policy-document "$LAMBDA_TRUST" --query Role.Arn --output text 2>/dev/null || \
  aws iam get-role --role-name "$ROLE_NAME" --query Role.Arn --output text)
aws iam attach-role-policy --role-name "$ROLE_NAME" \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole 2>/dev/null || true
aws iam put-role-policy --role-name "$ROLE_NAME" --policy-name DailyVisitorsAccess \
  --policy-document "$(cat <<POLICY
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "ssm:GetParameter",
      "Resource": "arn:aws:ssm:${REGION}:${ACCOUNT_ID}:parameter${TOKEN_PARAM}"
    },
    {
      "Effect": "Allow",
      "Action": ["ssm:GetParameter", "ssm:PutParameter"],
      "Resource": "arn:aws:ssm:${REGION}:${ACCOUNT_ID}:parameter${STATE_PARAM}"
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
echo "   role: $ROLE_ARN"

# ── Lambda function ───────────────────────────────────────────────────────────
echo "→ Lambda function..."
BUILD=$(mktemp -d)
cp lambda/daily_visitors.mjs "$BUILD/index.mjs"
(cd "$BUILD" && zip -q function.zip index.mjs)
ENV="Variables={EMAIL_TO=${EMAIL_TO},EMAIL_FROM=${EMAIL_FROM},ZONE_NAME=${ZONE_NAME},ACCOUNT_TAG=${ACCOUNT_TAG},SITE_TAG=${SITE_TAG},TOKEN_PARAM=${TOKEN_PARAM},STATE_PARAM=${STATE_PARAM}}"

if aws lambda get-function --function-name "$FUNCTION_NAME" --region "$REGION" >/dev/null 2>&1; then
  aws lambda update-function-code --function-name "$FUNCTION_NAME" \
    --zip-file "fileb://$BUILD/function.zip" --region "$REGION" >/dev/null
  aws lambda wait function-updated --function-name "$FUNCTION_NAME" --region "$REGION"
  aws lambda update-function-configuration --function-name "$FUNCTION_NAME" \
    --environment "$ENV" --timeout 300 --region "$REGION" >/dev/null
  aws lambda wait function-updated --function-name "$FUNCTION_NAME" --region "$REGION"
else
  echo "   waiting 10s for the role to propagate..."; sleep 10
  aws lambda create-function --function-name "$FUNCTION_NAME" \
    --runtime nodejs24.x --architectures x86_64 --role "$ROLE_ARN" \
    --handler index.handler --zip-file "fileb://$BUILD/function.zip" \
    --timeout 300 --memory-size 128 --environment "$ENV" --region "$REGION" >/dev/null
  aws lambda wait function-active --function-name "$FUNCTION_NAME" --region "$REGION"
fi
rm -rf "$BUILD"
LAMBDA_ARN=$(aws lambda get-function --function-name "$FUNCTION_NAME" \
  --query Configuration.FunctionArn --output text --region "$REGION")
echo "   lambda: $LAMBDA_ARN"

# ── Scheduler role + schedule ─────────────────────────────────────────────────
echo "→ Schedules ($SCHEDULE_TZ)..."
SCHED_TRUST='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"scheduler.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
if aws iam get-role --role-name "$SCHED_ROLE_NAME" >/dev/null 2>&1; then NEW_SCHED_ROLE=0; else NEW_SCHED_ROLE=1; fi
SCHED_ROLE_ARN=$(aws iam create-role --role-name "$SCHED_ROLE_NAME" \
  --assume-role-policy-document "$SCHED_TRUST" --query Role.Arn --output text 2>/dev/null || \
  aws iam get-role --role-name "$SCHED_ROLE_NAME" --query Role.Arn --output text)
aws iam put-role-policy --role-name "$SCHED_ROLE_NAME" --policy-name InvokeDailyVisitors \
  --policy-document "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":\"lambda:InvokeFunction\",\"Resource\":\"${LAMBDA_ARN}\"}]}"
if [ "$NEW_SCHED_ROLE" = 1 ]; then sleep 10; fi   # a new scheduler role must propagate before it can be referenced

# put_schedule NAME CRON INPUT_JSON
put_schedule() {
  local target
  target=$(python3 -c 'import json,sys; print(json.dumps({"Arn": sys.argv[1], "RoleArn": sys.argv[2], "Input": sys.argv[3]}))' \
    "$LAMBDA_ARN" "$SCHED_ROLE_ARN" "$3")
  local args=(--name "$1" --region "$REGION"
    --schedule-expression "$2" --schedule-expression-timezone "$SCHEDULE_TZ"
    --flexible-time-window Mode=OFF --target "$target")
  if aws scheduler get-schedule --name "$1" --region "$REGION" >/dev/null 2>&1; then
    aws scheduler update-schedule "${args[@]}" >/dev/null
  else
    aws scheduler create-schedule "${args[@]}" >/dev/null
  fi
  echo "   schedule: $1  $2"
}
put_schedule "$SCHEDULE_NAME"  "$SCHEDULE_CRON"  '{}'
put_schedule "$LAST_CALL_NAME" "$LAST_CALL_CRON" '{"lastChance": true}'

# ── SES sender/recipient identities ──────────────────────────────────────────
for ADDR in $(printf '%s\n%s\n' "$EMAIL_FROM" "$EMAIL_TO" | sort -u); do
  echo "→ SES identity for $ADDR..."
  STATUS=$(aws sesv2 get-email-identity --email-identity "$ADDR" --region "$REGION" \
    --query VerifiedForSendingStatus --output text 2>/dev/null || echo "MISSING")
  if [ "$STATUS" = "MISSING" ]; then
    aws sesv2 create-email-identity --email-identity "$ADDR" --region "$REGION" >/dev/null
    echo "   verification email sent to $ADDR — click the link in it"
  else
    echo "   verified for sending: $STATUS"
  fi
done

echo ""
echo "✅  Done. Remaining one-time steps:"
echo "   • verify $EMAIL_FROM and $EMAIL_TO in SES (links in those inboxes) if not yet verified"
echo "   • store the Cloudflare token:  aws ssm put-parameter --region $REGION --name $TOKEN_PARAM --type SecureString --value '<token>'"
echo "   • test (sends nothing):  aws lambda invoke --region $REGION --function-name $FUNCTION_NAME --cli-read-timeout 0 --payload '{\"dryRun\":true}' --cli-binary-format raw-in-base64-out /dev/stdout"
echo "   • send now regardless:   same command with --payload '{\"resend\":true}'"
