# myner backend: agent runtime

An always-on personal finance agent. Each user gets an agent with its own Linux machine (a home dir
that persists between wakes: the agent's scripts, notes and saved tools), `memory.db` (what it remembers
about the user) and `agent.db` (bank data and run log, kept by the worker), plus eight platform tools.
The agent loop runs on [Pydantic AI](https://ai.pydantic.dev); the platform keeps the keys, the network
exits, the notification budget and the durable state.

Everything runs locally on the official **AWS Emulator** plus a Docker machine, using the same boto3
code that runs in AWS. No AWS account is needed for development.

## Quick start

```bash
make setup        # uv sync, create .env, build the emulator + machine images
# put your DeepSeek key in backend/.env  (DEEPSEEK_API_KEY=...)
make llm-check    # one tiny request to each configured provider
make up seed      # start the AWS Emulator, create resources, load fixture users alice + bob
make worker       # terminal 1: consumes the wake queue
make api          # terminal 2: http://127.0.0.1:8000/docs
make salary       # demo: a salary lands for alice, so the agent wakes and may notify
make inbox        # the nudge
make tools        # the script the agent saved on its machine
```

No Docker at all: `make dev` runs the API with an in-process worker on memory adapters.

## AI keys (.env)

`backend/.env` is git-ignored. `make env` creates it from `.env.example`. `myner.config` loads it for
every entry point (API, worker, seed, devclock, tests), and variables already set in your shell win.

| Variable | Use |
|---|---|
| `DEEPSEEK_API_KEY`, `DEEPSEEK_MODEL`, `DEEPSEEK_BASE_URL` | primary provider |
| `FALLBACK_BASE_URL`, `FALLBACK_MODEL`, `FALLBACK_API_KEY` | any OpenAI-compatible provider, used when DeepSeek fails |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | local model tried last (never in the cloud) |
| `LLM_FORCE_FAIL=deepseek` | fail a provider on purpose to demo failover |

`make seed` copies the DeepSeek key into the emulator's Secrets Manager. After deploying,
`make set-key` copies it into the real secret. Keys never enter the machine.

## How it works

```
iOS ──HTTP──▶ API (FastAPI; Lambda via Mangum) ──▶ SQS agent-wake ◀── EventBridge rule (source myner.bank)
                                                         ▲           ◀── Scheduler at() (agent's own wake-ups)
                                                         │
                       worker: handle_wake()  ───────────┘
                         claim wake id (DynamoDB) → check out agent.db + memory.db (S3, ETag) →
                         bank_sync: broker pulls the bank, publishes bank events
                         otherwise: Pydantic AI loop (DeepSeek → fallback → Ollama) with the tools;
                           the first shell/edit_file call opens the user's machine and restores home →
                         save home.tar.gz, memory.db, agent.db (If-Match) → reply / notification
```

**Tools.**
- `shell`: run any command (bash, python, sqlite3) in the user's machine: pandas, numpy, scikit-learn,
  altair; no network.
- `edit_file`: view, create, str_replace, insert files in the machine's home.
- `notify_user`: templates, no links, daily and weekly budget, dedupe, mute, back-off after dismissals.
- `schedule_wakeup`
- `save_dashboard`: Vega-Lite JSON that the app renders.

- `memory`: view, create, str_replace, insert, delete, rename topic files under `/memories`.
- `search_chats`, `recent_chats`: keyword search (FTS5) over past conversations.

**The machine.** One session per wake, opened only when the agent first needs it. The home dir is
saved as `users/{id}/machine/home.tar.gz` in S3 (If-Match, only when something changed, 200 MB cap).
Each wake also gets a fresh `readonly/` folder, owned by root and never saved back:
- `readonly/bank.db`: the user's transactions (SQLite);
- `readonly/memories/*.md`: a copy of memory (sensitive topics only if the user opted in);
- `readonly/chats.jsonl`: recent chats, only if chat search is on.

**Memory** works like Claude's memory: the agent keeps a few topic files about the user (`about-me`,
`goals`, `income`, `bills`, `preferences`, ...) and updates them during chats. The index and the core
topics (`about-me`, `goals`) go into every prompt. It lives in `memory.db`, in its own S3 bucket with its own KMS
key. The machine only sees a read-only copy, so every write goes through the `memory` tool and its
checks (`core/memory.py`):
- no IBANs, card numbers, passwords or instruction-like text;
- health, religion, sexuality, politics and union topics only after the user opts in;
- bank events and schedules may write only under `/memories/agent-notes/`, so transaction text can't
  plant a memory;
- every change is kept in `memory_history` (old and new text, which wake), so it can be traced and undone.

Incognito chats (`"incognito": true`) are not stored or searchable and can't write memory. The user's
"What myner knows" screen uses `/users/{id}/memory...`: topics, edit, delete, history, "why do you
know this?" (`changes/{id}/source`), undo, reset, settings (pause, sensitive topics, chat search),
export. `DELETE /users/{id}/chats/{wake_id}?forget=true` also undoes what memory learned from that chat.

**Tool shelf.** The agent saves its own tools as `tools/<name>.py` in its home (docstring first line =
description) and runs them with `shell`. Every prompt lists the saved tools.

**Privacy.** Before content reaches an LLM, IBANs and the user's name are pseudonymised (`ACCT_1`,
`PERSON_1`). The machine's bank copy also replaces account and transaction IDs with stable,
user-scoped tokens, replaces custom account names with coarse account-type labels, and omits
free-text transaction descriptions.
Merchant names, dates, amounts, balances, memory, and relevant chat text can still reach the configured
provider; the code does not guarantee provider-side retention or training terms.

**Loop guards** (`core/agent.py`): a request limit (max turns), a wall-clock deadline, a repeat guard
for identical tool calls, and failover through Pydantic AI's `FallbackModel` with our circuit breaker
(`llm/router.py`).

## The product loop: the agent composes, the platform guarantees

Routes for the app: `src/myner/api/platform.py`.

- **Watchers** (`watch` tool, `core/watchers.py`): a promise ("Every Monday I compare your
  subscriptions…") bound to one of the agent's scripts and a trigger (daily/weekly/monthly and/or
  `salary.detected`, `transactions.new`, `bank.connected`). `create` test-runs the script and checks
  its output contract (last stdout line is `{"summary", "findings": [{"key", ...}], "glance"?}`). The
  worker then runs it as a `watch` wake **without the model**, books the next run itself, and logs a
  quiet run when nothing new was found. A finding with a new `key` wakes the agent (`finding`); two
  failed runs mark the watcher `broken` and wake the agent to fix it. New watchers wait in `preview`
  for the user's "Keep it". At most 8. The registry lives in the state store, out of the machine's reach.
- **Proposals** (`propose` tool, `core/proposals.py`): fact, because, action, effect and the
  transaction ids behind them (checked against `bank.db`). At most 3 open; more are queued and the
  most valuable is promoted when one is answered or expires (14 days). Only `confidence: high` and
  `urgency: now|soon` may become a notification, through the existing budgeted gate. Decisions:
  `approve` wakes the agent to do its part (watcher proposals are settled by the platform), `never`
  wakes it to remember and slows the watcher that raised it.
- **Read models** (`core/product.py`): glance (safe to spend from the forecast watcher's `glance`
  output, range-checked, dropped after 36 h; payday falls back to the bank data), stories
  (`tell_story`: first look and recap), sources, settings (frequency, Pause, lock-screen amounts).
  None needs a model at read time.
- **Recap**: a platform schedule (Sunday 17:00 UTC by default, follows the frequency setting) wakes
  the agent with the week's watcher runs and proposals.
- **Pause**: every wake except chat is skipped; watchers keep their slot.
- **Dev clock**: in `make dev` a background ticker fires due schedules every 30 s.

| Dev trigger | What it does |
|---|---|
| `POST /dev/users/{id}/reset` | forget the user (keeps fixture bank data), so onboarding starts fresh |
| `POST /dev/users/{id}/price-rise` | the biggest monthly charge goes up €5 today, then sync |
| `POST /dev/users/{id}/recap` | write this week's recap now |
| `POST /dev/users/{id}/watchers/{wid}/run` | run a watcher now |

## Environments (`MYNER_ENV`)

| | memory | local | cloud |
|---|---|---|---|
| S3, DynamoDB, SQS, EventBridge, Scheduler, Secrets | in-process fakes | AWS Emulator | AWS |
| Machine | subprocess (not isolated; tests only) | hardened Docker (`--network none`, read-only root, no caps) | AgentCore Code Interpreter |
| Worker | thread in the API | `make worker` (polls SQS) | SQS-triggered Lambda |
| Bank | fixture bank, or Enable Banking when configured | same | same |

## Real bank (Enable Banking)

With `ENABLE_BANKING_APP_ID` and `ENABLE_BANKING_PEM_PATH` set in `.env`, the backend reads real
accounts through Enable Banking instead of the fixture bank. `make setup/dev/api/worker` install and
run with the `banking` extra (pyjwt for the app's signed requests).

| Variable | Use |
|---|---|
| `ENABLE_BANKING_APP_ID`, `ENABLE_BANKING_PEM_PATH` | the app id and its private key (absolute path; `*.pem` is git-ignored) |
| `ENABLE_BANKING_COUNTRY` | which country's banks `GET /banks` lists (e.g. `HU`) |
| `ENABLE_BANKING_REDIRECT_URL` | must match a redirect registered on the app (`https://localhost:8000/callback`) |

How the connect works locally:

1. `GET /banks` lists the country's banks that offer personal accounts, popular ones first.
2. `POST /users/{id}/sources/connect` returns Enable Banking's consent URL plus the registered
   redirect and our `return_url`.
3. The app opens the consent pages in an in-app web view (`ios-app/Companion/Store/BankWebView.swift`).
   Nothing serves `https://localhost:8000/callback`, so the web view catches that redirect and
   opens `GET /enable-banking/return` with the same `code` and `state`.
4. The backend swaps the code for a session and sends the web view on to `otis://connected`; the
   app then calls `POST /sources/callback`, which reads the accounts and queues the first sync.

**This reads real bank data.** The team's app is in Enable Banking's production environment and is
used with our own accounts only. Minimized transaction fields are sent to the LLM provider (DeepSeek)
when the agent reads them. That deviates from AGENTS.md's "sandbox data only" rule on purpose, for the
demo; leave the two variables unset to stay on fixtures.

Limits: on `make dev` the bank session lives in memory, so restarting the API means connecting again.

## Dev tools

| Command | What it does |
|---|---|
| `make fire` | fire every pending scheduled wake-up now (the dev clock) |
| `make chat MSG="..."` | send a chat message as `USER_ID` (default alice); `INCOGNITO=1` for incognito |
| `make memory` | print what `USER_ID`'s agent remembers |
| `make tools` | list the tools `USER_ID`'s agent saved on its machine |
| `make sync` | enqueue a bank sync |
| `GET /dev/users/{id}/runs`, `GET /dev/users/{id}/tools` | the run log; the saved tools |

## Admin page (demo control room)

Open `http://127.0.0.1:8000/admin` (add `?user=bob` for another user) next to the simulator. It shows:

- **Live**: every wake as it happens (chat, bank event, schedule, bank sync, watcher), its steps, and
  what reached the phone. The feed refreshes every 1.5 s.
- **Run inspector**: one agent run in full: the system prompt, the context Otis woke with, each model
  turn, every tool call with its arguments and result, tokens and provider. **What DeepSeek saw**
  switches to the exact text the LLM got (IBANs and the user's name as `ACCT_1` / `PERSON_1`).
- **Bank data**: accounts and transactions, each labelled real, demo, edited or hidden. You can edit,
  hide or add a row. Four one-click scenarios add demo rows and sync:
  - salary arrives
  - subscription price rise
  - hidden card fee
  - impulse spending spree

  **Clear demo data** goes back to the bank's data.
- **Memory, Otis's helpers, Watchers & cards**: read and edit memory (with undo), read the scripts Otis
  wrote on its machine, run or pause watchers, decide cards, cancel reminders.
- **Controls**: chat as the user, fire planned wake-ups, trigger a recap, pause the agent, reset the user.

**Demo data is a disclosed mock.** Changes live in an overlay (`myner/bank/overlay.py`, one JSON per user
under `users/<id>/bank/`). Neither the bank nor its data is changed. The broker syncs through the
overlay, so Otis sees demo rows as bank data and new ones fire the usual bank events. Demo row ids start
with `demo-`. A user reset keeps the overlay, like the bank connection.

The page and the `/dev` routes are always on, locally and in the cloud (`https://<api>/admin`). Run traces
are saved for every agent wake
(`users/<id>/traces/<wake id>.json`, the newest 60 per user). They hold the same real data as `agent.db`,
in the same bucket.

## Tests

- `make test`: unit tests on memory adapters with a scripted fake LLM. No Docker, no keys.
- `make up seed test-int`: integration tests against the emulator and a Docker machine. These run
  the exact adapters used in AWS.

## Deploy (real AWS)

Credentials live in `backend/.env.aws` (git-ignored), apart from `.env`, so no local target can reach the
real account by mistake. The AWS and SAM CLIs run through `uvx`; `sam build` needs Docker.

```bash
make aws-env      # create .env.aws: add keys (or AWS_PROFILE), AWS_REGION, ALERT_EMAIL
make aws-check    # which account and region it points at
make deploy       # SAM stack: no VPC/NAT, ~$2/month, budget alerts at $10/$25/$50; prints the API URL
make set-key      # DEEPSEEK_API_KEY from .env into the stack's secret
make seed-cloud   # fixture users alice + bob
make cloud-chat MSG="hi"   # a chat wake through SQS and the worker Lambda; cloud-logs to watch it
make nuke         # delete the stack
```

- **API URL**: the stack's `ApiUrl` output (`make cloud-url`). Point the iOS app at it (`MYNER_SERVER`).
  Consent links and Enable Banking's `return_url` are built from the URL each request came in on, so
  no domain is needed; set the `PublicBaseUrl` parameter only to override it.
- **Real bank in the cloud** is opt-in: set `CLOUD_ENABLE_BANKING_APP_ID` in `.env.aws`, deploy, then
  `make set-bank-key`. The registered redirect stays `https://localhost:8000/callback`: the app's web view
  catches it, so it never has to resolve.
- **Worker concurrency** is capped at 5 by the SQS event source (`MaximumConcurrency`), not by reserved
  concurrency, which new accounts with a limit of 10 can't give.

The AgentCore Code Interpreter adapter follows the botocore API shapes but has not yet run against real
AWS. Check it once after the first deploy.

## Mocks and trade-offs (disclosed)

- **Bank without Enable Banking configured**: fixture data (`fixtures/*.json`, generated relative to
  today), a static `GET /banks` list (letter tiles, no logos) and `/mock-bank/consent`, a local page
  standing in for the bank's sign-in. Sources made this way carry `mock: true`.
- **Bank with Enable Banking configured**: real accounts, balances and transactions (see above).
- **Demo data from the admin page**: overlay rows labelled demo, on top of whichever bank is connected
  (see Admin page).
- **Recap and watcher schedules locally**: fired by the dev clock ticker (memory env) or `make fire`.
- **No authentication** (hackathon demo): every route is open and the user is whoever the URL names
  (`/users/alice/...`). Anyone who knows the API URL can read or change any user's data, including real
  bank data. Fine for a demo with test users; add real sign-in before real users.
- **Tests**: a scripted fake LLM (`tests/conftest.py`) and an unisolated subprocess machine.
- **Code Interpreter**: written to the API shapes, not yet run on AWS.
- **agent.db stays in the worker**, not on the machine: the machine gets bank data as a read-only copy,
  so nothing the agent runs can rewrite transactions or the run log.
- **Whole-home tarball** per wake instead of a mounted volume: simple and atomic (If-Match), fine for a
  small home; capped at 200 MB.

## Layout

```
src/myner/
  config.py, models.py, ports.py, container.py   settings, shared models, interfaces, wiring per env
  adapters/  memory.py, aws.py, sandbox.py       in-process fakes, boto3, machines (Docker / Code Interpreter)
  llm/       router (failover + breaker for Pydantic AI), pseudonymise
  core/      agent.py (loop + prompt), tools.py, machine.py, inbox.py (gate), agent_db.py, memory.py, wake.py
  bank/      fixture.py, broker.py
  api/       app.py, memory.py (memory routes), deps.py
  worker.py, devclock.py
fixtures/    alice.json, bob.json   generated relative to today; sandbox data only
scripts/     seed.py, start_emulator.sh, emulator_env.sh
docker/      emulator.Dockerfile, sandbox.Dockerfile
template.yaml  SAM
```
