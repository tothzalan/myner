# Source me: AWS credentials from .env.aws plus the deployed stack's resource names, so the Python entry
# points (seed, devclock) run with MYNER_ENV=cloud against the real stack. Used by the Makefile's cloud targets.
set -a
# shellcheck disable=SC1091
source .env.aws
set +a
for v in AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_PROFILE; do
  [ -n "${!v:-}" ] || unset "$v"
done
unset AWS_ENDPOINT_URL AWS_CA_BUNDLE AWS_SHARED_CREDENTIALS_FILE AWS_CONFIG_FILE
export AWS_DEFAULT_REGION="${AWS_REGION:-us-east-1}" STACK="${STACK:-myner}"
_out() {
  uvx -q --from awscli aws cloudformation describe-stacks --stack-name "$STACK" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}
export MYNER_ENV=cloud
export MYNER_BUCKET="$(_out Bucket)" MYNER_MEMORY_BUCKET="$(_out MemoryBucket)" MYNER_TABLE="$(_out Table)"
export MYNER_WAKE_QUEUE="$(_out WakeQueueName)" MYNER_EVENT_BUS="$(_out EventBusName)"
export MYNER_SCHEDULER_ROLE="$(_out SchedulerRoleArn)" DEEPSEEK_SECRET="$(_out DeepSeekSecret)"
export ENABLE_BANKING_SECRET="$(_out EnableBankingSecret)" MYNER_API_URL="$(_out ApiUrl)"
export FALLBACK_SECRET="$(_out FallbackSecret)"
export FALLBACK_BASE_URL="${CLOUD_FALLBACK_BASE_URL:-}" FALLBACK_MODEL="${CLOUD_FALLBACK_MODEL:-}"
# The cloud bank is whatever the stack was deployed with, not the local .env's Enable Banking app.
export ENABLE_BANKING_APP_ID="${CLOUD_ENABLE_BANKING_APP_ID:-}" ENABLE_BANKING_PEM_PATH="" ENABLE_BANKING_PEM=""
export DEEPSEEK_API_KEY="" FALLBACK_API_KEY=""  # read from the stack's secrets, as the Lambdas do
