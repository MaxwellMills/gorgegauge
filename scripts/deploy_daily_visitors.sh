#!/bin/bash
# Deploys the daily visitor email: lambda/daily_visitors.mjs on a 7:00 AM
# (America/Denver) EventBridge schedule, sending through SES.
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
SCHEDULE_NAME="gorgegauge-daily-visitors-7am"
SCHEDULE_CRON="cron(0 7 * * ? *)"
SCHEDULE_TZ="America/Denver"
ZONE_NAME="gorgegauge.com"
ACCOUNT_TAG="f4b0792a59384110f31c9c7b02b545cd"   # Cloudflare account that owns the zone
SITE_TAG="941393d1f3a44fcbb07e358b862d6de9"      # Web Analytics site tag (dimensions.siteTag), not the beacon token
TOKEN_PARAM="/gorgegauge/cloudflare-api-token"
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
ENV="Variables={EMAIL_TO=${EMAIL_TO},EMAIL_FROM=${EMAIL_FROM},ZONE_NAME=${ZONE_NAME},ACCOUNT_TAG=${ACCOUNT_TAG},SITE_TAG=${SITE_TAG},TOKEN_PARAM=${TOKEN_PARAM}}"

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
echo "→ Schedule ($SCHEDULE_CRON $SCHEDULE_TZ)..."
SCHED_TRUST='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"scheduler.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
SCHED_ROLE_ARN=$(aws iam create-role --role-name "$SCHED_ROLE_NAME" \
  --assume-role-policy-document "$SCHED_TRUST" --query Role.Arn --output text 2>/dev/null || \
  aws iam get-role --role-name "$SCHED_ROLE_NAME" --query Role.Arn --output text)
aws iam put-role-policy --role-name "$SCHED_ROLE_NAME" --policy-name InvokeDailyVisitors \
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
echo "   • test:  aws lambda invoke --region $REGION --function-name $FUNCTION_NAME --payload '{\"dryRun\":true}' --cli-binary-format raw-in-base64-out /dev/stdout"
