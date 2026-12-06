# myner backend. Every target runs from backend/. Local = AWS Emulator + Docker sandbox; no AWS account needed.
SHELL := /bin/bash
# AI keys live in backend/.env (make env). myner.config loads it; shell variables win over it.

ARCH ?= $(shell uname -m | sed 's/arm64/aarch64/')
USER_ID ?= alice
STACK ?= myner
LOCAL := source scripts/emulator_env.sh &&
# Read one setting (after .env): $(call SETTING,deepseek_api_key)
SETTING = uv run python -c "from myner.config import Settings; print(Settings.from_env().$(1) or '')"

.PHONY: help setup images up down seed connect api worker dev test test-int lint fmt \
        salary sync fire chat memory tools inbox llm-check env deploy set-key nuke eval eval-smoke \
        aws-env aws-check budget set-bank-key seed-cloud cloud-url cloud-chat cloud-fire cloud-logs

help: ## list targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

setup: env images ## install Python deps, create .env, build the emulator + machine images
	uv sync --extra banking

env: ## create backend/.env from .env.example (never overwrites)
	@[ -f .env ] && echo ".env exists" || (cp .env.example .env && echo "created .env: add DEEPSEEK_API_KEY")

llm-check: ## send one tiny request to each LLM provider configured in .env
	MYNER_ENV=memory uv run python -m myner.devclock llm-check

images:
	docker build -f docker/emulator.Dockerfile --build-arg ARCH=$(ARCH) -t myner/aws-emulator:latest docker
	docker build -f docker/sandbox.Dockerfile -t myner-sandbox:py312 docker

up: ## start the AWS Emulator (state is in memory: run `make seed` after every start)
	scripts/start_emulator.sh

down: ## stop the emulator
	docker rm -f myner-aws-emulator

seed: ## create AWS resources on the emulator and load fixture users (alice, bob)
	$(LOCAL) uv run python scripts/seed.py

connect: ## seed, then wake each fixture user's agent with bank.connected (uses DeepSeek)
	$(LOCAL) uv run python scripts/seed.py --connect

api: ## run the API on http://127.0.0.1:8000 against the emulator
	$(LOCAL) uv run --extra banking uvicorn myner.api.app:app --reload --port 8000

worker: ## run the wake worker against the emulator
	$(LOCAL) uv run --extra banking python -m myner.worker

dev: ## no Docker at all: API + in-process worker on memory adapters
	MYNER_ENV=memory uv run --extra banking --extra machine uvicorn myner.api.app:app --reload --port 8000

test: ## unit tests (memory adapters, scripted LLM; no Docker, no keys)
	uv run pytest

eval: ## live scenario evals on DeepSeek, 3 trials each (make eval ARGS="-s adobe_chat -k 5 --tag try1")
	MYNER_ENV=memory uv run --extra machine python -m evals.run $(ARGS)

eval-smoke: ## the 3 demo-critical scenarios once (about 2-4 min, a few cents)
	MYNER_ENV=memory uv run --extra machine python -m evals.run --smoke --trials 1 $(ARGS)

test-int: ## integration tests against the running emulator and a Docker machine (make images first)
	$(LOCAL) uv run pytest -m integration tests/integration

lint:
	uv run ruff check src tests scripts evals && uv run ruff format --check src tests scripts evals

fmt:
	uv run ruff check --fix src tests scripts evals && uv run ruff format src tests scripts evals

salary: ## demo: a salary lands for USER_ID, bank sync runs, agent wakes on salary.detected
	$(LOCAL) uv run python -m myner.devclock salary $(USER_ID)

sync: ## enqueue a bank sync for USER_ID
	$(LOCAL) uv run python -m myner.devclock sync $(USER_ID)

fire: ## fire every pending scheduled wake-up now
	$(LOCAL) uv run python -m myner.devclock fire

chat: ## make chat MSG="How much do I spend on takeaway?"  (INCOGNITO=1: not stored, no memory writes)
	$(LOCAL) uv run python -m myner.devclock chat $(USER_ID) "$(MSG)" $(if $(INCOGNITO),--incognito)

memory: ## print what USER_ID's agent remembers (topics, settings, chat count)
	$(LOCAL) uv run python -m myner.devclock memory $(USER_ID)

tools: ## list the tools USER_ID's agent saved on its machine (tools/*.py in its home)
	$(LOCAL) uv run python -m myner.devclock tools $(USER_ID)

inbox: ## print USER_ID's inbox from the running API
	curl -s http://127.0.0.1:8000/users/$(USER_ID)/inbox | python3 -m json.tool

# ---- real AWS (credentials in backend/.env.aws: cp .env.aws.example .env.aws) ----
# The AWS and SAM CLIs run through uvx: nothing to install globally. `sam build` needs Docker.

AWS_ENV := set -a && source .env.aws && set +a && \
  for v in AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_PROFILE; do [ -n "$${!v:-}" ] || unset $$v; done && \
  unset AWS_ENDPOINT_URL AWS_CA_BUNDLE AWS_SHARED_CREDENTIALS_FILE AWS_CONFIG_FILE && \
  export AWS_DEFAULT_REGION=$${AWS_REGION:-us-east-1} STACK=$${STACK:-myner} &&
CLOUD := source scripts/cloud_env.sh &&
AWS_CLI := uvx -q --from awscli aws
SAM := SAM_CLI_TELEMETRY=0 uvx -q --from aws-sam-cli sam

aws-env: ## create backend/.env.aws from .env.aws.example (never overwrites)
	@[ -f .env.aws ] && echo ".env.aws exists" || (cp .env.aws.example .env.aws && echo "created .env.aws: add AWS credentials")

aws-check: ## show which AWS account and region .env.aws points at
	@$(AWS_ENV) $(AWS_CLI) sts get-caller-identity --output table && echo "region: $$AWS_DEFAULT_REGION, stack: $$STACK"

build/lambda: $(shell find src fixtures -type f) pyproject.toml uv.lock
	rm -rf build/lambda && mkdir -p build/lambda
	uv export --no-dev --no-hashes --no-emit-project --extra banking -q > build/lambda/requirements.txt
	cp -R src/myner fixtures build/lambda/

deploy: build/lambda ## build and deploy the SAM stack (settings in .env.aws)
	$(AWS_ENV) { [ -n "$$ALERT_EMAIL" ] || echo "no ALERT_EMAIL in .env.aws: no budget alerts"; } && \
	$(SAM) build --use-container --template template.yaml && \
	$(SAM) deploy --stack-name $$STACK --region $$AWS_DEFAULT_REGION --resolve-s3 --capabilities CAPABILITY_IAM \
	  --no-confirm-changeset --no-fail-on-empty-changeset \
	  --parameter-overrides EnableBankingRedirectUrl=$${CLOUD_ENABLE_BANKING_REDIRECT_URL:-https://localhost:8000/callback} \
	    $${CLOUD_ENABLE_BANKING_APP_ID:+EnableBankingAppId=$$CLOUD_ENABLE_BANKING_APP_ID} \
    $${CLOUD_FALLBACK_BASE_URL:+FallbackBaseUrl=$$CLOUD_FALLBACK_BASE_URL} \
    $${CLOUD_FALLBACK_MODEL:+FallbackModel=$$CLOUD_FALLBACK_MODEL} && \
	$(AWS_CLI) cloudformation describe-stacks --stack-name $$STACK --query "Stacks[0].Outputs" --output table && \
	{ [ -z "$$ALERT_EMAIL" ] || $(MAKE) --no-print-directory budget; }

budget: ## 100 USD/month budget, email alerts at 10/25/50 USD to ALERT_EMAIL (idempotent)
	@$(AWS_ENV) [ -n "$$ALERT_EMAIL" ] || { echo "set ALERT_EMAIL in .env.aws"; exit 1; }; \
	acct=$$($(AWS_CLI) sts get-caller-identity --query Account --output text); \
	if $(AWS_CLI) budgets describe-budget --account-id $$acct --budget-name $$STACK-hackathon >/dev/null 2>&1; then \
	  echo "budget $$STACK-hackathon exists"; exit 0; fi; \
	notes=""; for t in 10 25 50; do notes="$$notes{\"Notification\":{\"NotificationType\":\"ACTUAL\",\"ComparisonOperator\":\"GREATER_THAN\",\"Threshold\":$$t,\"ThresholdType\":\"ABSOLUTE_VALUE\"},\"Subscribers\":[{\"SubscriptionType\":\"EMAIL\",\"Address\":\"$$ALERT_EMAIL\"}]},"; done; \
	$(AWS_CLI) budgets create-budget --account-id $$acct \
	  --budget "{\"BudgetName\":\"$$STACK-hackathon\",\"BudgetType\":\"COST\",\"TimeUnit\":\"MONTHLY\",\"BudgetLimit\":{\"Amount\":\"100\",\"Unit\":\"USD\"}}" \
	  --notifications-with-subscribers "[$${notes%,}]" && echo "budget $$STACK-hackathon created"

set-key: ## copy DEEPSEEK_API_KEY (and FALLBACK_API_KEY, if set) from .env into the deployed secrets
	@key="$$($(call SETTING,deepseek_api_key))"; [ -n "$$key" ] || { echo "no DEEPSEEK_API_KEY in .env"; exit 1; }; \
	fb="$$($(call SETTING,fallback_api_key))"; \
	$(AWS_ENV) $(AWS_CLI) secretsmanager put-secret-value --secret-id $$STACK/llm/deepseek --secret-string "$$key" --query Name && \
	if [ -n "$$fb" ]; then $(AWS_CLI) secretsmanager put-secret-value --secret-id $$STACK/llm/fallback --secret-string "$$fb" --query Name; \
	else echo "no FALLBACK_API_KEY in .env: the cloud has no fallback model"; fi

set-bank-key: ## copy the Enable Banking private key (ENABLE_BANKING_PEM_PATH in .env) into the deployed secret
	@pem="$$($(call SETTING,enable_banking_pem_path))"; [ -f "$$pem" ] || { echo "ENABLE_BANKING_PEM_PATH in .env is not a file"; exit 1; }; \
	$(AWS_ENV) $(AWS_CLI) secretsmanager put-secret-value --secret-id $$STACK/bank/enable-banking-pem --secret-string "file://$$pem" --query Name

seed-cloud: ## load fixture users (alice, bob) into the deployed stack
	$(CLOUD) uv run --extra banking python scripts/seed.py

cloud-url: ## print the deployed API URL
	@$(CLOUD) echo $$MYNER_API_URL

cloud-chat: ## make cloud-chat MSG="..." : chat as USER_ID through the deployed stack
	$(CLOUD) uv run --extra banking python -m myner.devclock chat $(USER_ID) "$(MSG)"

cloud-fire: ## fire every pending scheduled wake-up in the deployed stack now
	$(CLOUD) uv run --extra banking python -m myner.devclock fire

cloud-logs: ## tail the worker's logs (FN=ApiFunction for the API)
	$(AWS_ENV) $(SAM) logs --stack-name $$STACK --name $${FN:-WorkerFunction} --tail

nuke: ## delete the whole stack (empties nothing: delete bucket versions first if it fails)
	$(AWS_ENV) $(SAM) delete --stack-name $$STACK --region $$AWS_DEFAULT_REGION --no-prompts
