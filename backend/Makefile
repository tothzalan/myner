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
        salary sync fire chat memory tools inbox llm-check env deploy set-key nuke eval eval-smoke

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

# ---- real AWS (needs credentials and the SAM CLI) ----

build/lambda: $(shell find src fixtures -type f) pyproject.toml uv.lock
	rm -rf build/lambda && mkdir -p build/lambda
	uv export --no-dev --no-hashes --no-emit-project -q > build/lambda/requirements.txt
	cp -R src/myner fixtures build/lambda/

deploy: build/lambda ## build and deploy the SAM stack (make deploy ALERT_EMAIL=you@example.com)
	sam build --use-container --template template.yaml
	sam deploy --stack-name $(STACK) --resolve-s3 --capabilities CAPABILITY_IAM \
	  --parameter-overrides AlertEmail=$(ALERT_EMAIL)

set-key: ## copy DEEPSEEK_API_KEY from .env into the deployed secret
	aws secretsmanager put-secret-value --secret-id $(STACK)/llm/deepseek --secret-string "$$($(call SETTING,deepseek_api_key))"

nuke: ## delete the whole stack (empties nothing: delete bucket versions first if it fails)
	sam delete --stack-name $(STACK)
