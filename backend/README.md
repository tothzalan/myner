# myner backend: agent runtime

An always-on personal finance agent. Each user gets an agent with two SQLite databases (`agent.db`:
workspace and tool shelf; `memory.db`: what it remembers about the user) and its own code sandbox, plus
nine platform tools. The platform keeps the
keys, the network exits, the notification budget and the durable state.

Everything runs locally on the official **AWS Emulator** plus a Docker sandbox, using the same boto3
code that runs in AWS. No AWS account is needed for development.

## Quick start

```bash
make setup        # uv sync, create .env, build the emulator + sandbox images
# put your DeepSeek key in backend/.env  (DEEPSEEK_API_KEY=...)
make llm-check    # one tiny request to each configured provider
make up seed      # start the AWS Emulator, create resources, load fixture users alice + bob
make worker       # terminal 1: consumes the wake queue
make api          # terminal 2: http://127.0.0.1:8000/docs
make salary       # demo: a salary lands for alice, so the agent wakes and may notify
make inbox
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
| `MYNER_API_TOKEN` | shared token the iOS app sends as `X-Myner-Token` |

`make seed` copies the DeepSeek key into the emulator's Secrets Manager. After deploying,
`make set-key` copies it into the real secret. Keys never enter the sandbox.

## How it works

```
iOS ──HTTP──▶ API (FastAPI; Lambda via Mangum) ──▶ SQS agent-wake ◀── EventBridge rule (source myner.bank)
                                                         ▲           ◀── Scheduler at() (agent's own wake-ups)
                                                         │
                       worker: handle_wake()  ───────────┘
                         claim wake id (DynamoDB) → check out agent.db + memory.db (S3, ETag) →
                         bank_sync: broker pulls the bank, publishes bank events
                         otherwise: agent loop (DeepSeek → fallback → Ollama) with the tools →
                         commit memory.db, agent.db (If-Match) → reply / notification to the inbox
```

**Tools.**
- `run_code`: the sandbox, with pandas, numpy, scikit-learn and altair; no network.
- `sql`: the agent's own SQLite; `bank_*` tables are read-only.
- `get_transactions`
- `notify_user`: templates, no links, daily and weekly budget, dedupe, mute, back-off after dismissals.
- `schedule_wakeup`
- `save_dashboard`: Vega-Lite JSON that the app renders.

- `memory`: view, create, str_replace, insert, delete, rename topic files under `/memories`.
- `search_chats`, `recent_chats`: keyword search (FTS5) over past conversations.

**Memory** works like Claude's memory: the agent keeps a few topic files about the user (`about-me`,
`goals`, `income`, `bills`, `preferences`, ...) and updates them during chats. The index and the core
topics (`about-me`, `goals`) go into every prompt. It lives in `memory.db`, which the sandbox and the
`sql` tool can't reach, so every write goes through the `memory` tool and its checks
(`core/memory.py`):
- no IBANs, card numbers, passwords or instruction-like text;
- health, religion, sexuality, politics and union topics only after the user opts in;
- bank events and schedules may write only under `/memories/agent-notes/`, so transaction text can't
  plant a memory;
- every change is kept in `memory_history` (old and new text, which wake), so it can be traced and undone.

Incognito chats (`"incognito": true`) are not stored or searchable and can't write memory. The user's
"What myner knows" screen uses `/users/{id}/memory...`: topics, edit, delete, history, "why do you
know this?" (`changes/{id}/source`), undo, reset, settings (pause, sensitive topics, chat search),
export. `DELETE /users/{id}/chats/{wake_id}?forget=true` also undoes what memory learned from that chat.

**Tool shelf.** The agent saves its own tools as Python in the `tools` table of `agent.db` and runs them
through `run_code`.

**Privacy.** IBANs and the user's name are pseudonymised (`ACCT_1`, `PERSON_1`) before any text reaches
an LLM, and restored on the way back to the user.

## Environments (`MYNER_ENV`)

| | memory | local | cloud |
|---|---|---|---|
| S3, DynamoDB, SQS, EventBridge, Scheduler, Secrets | in-process fakes | AWS Emulator | AWS |
| Sandbox | subprocess (not isolated; tests only) | hardened Docker (`--network none`, read-only, no caps) | AgentCore Code Interpreter |
| Worker | thread in the API | `make worker` (polls SQS) | SQS-triggered Lambda |
| Bank | fixture bank | fixture bank | fixture bank (Enable Banking plugs in as a `BankSource`) |

## Dev tools

| Command | What it does |
|---|---|
| `make fire` | fire every pending scheduled wake-up now (the dev clock) |
| `make chat MSG="..."` | send a chat message as `USER_ID` (default alice); `INCOGNITO=1` for incognito |
| `make memory` | print what `USER_ID`'s agent remembers |
| `make sync` | enqueue a bank sync |
| `GET /dev/users/{id}/agent-db/{tools\|runs}` | inspect the agent's database |

## Tests

- `make test`: unit tests on memory adapters with a scripted fake LLM. No Docker, no keys.
- `make up seed test-int`: integration tests against the emulator and the Docker sandbox. These run
  the exact adapters used in AWS.

## Deploy (real AWS)

```bash
make deploy ALERT_EMAIL=you@example.com   # SAM stack: no VPC/NAT, ~$2/month, budget alerts at $10/$25/$50
make set-key
make nuke                                  # delete the stack
```

The AgentCore Code Interpreter adapter follows the botocore API shapes but has not yet run against real
AWS. Check it once after the first deploy.

## Layout

```
src/myner/
  config.py, models.py, ports.py, container.py   settings, shared models, interfaces, wiring per env
  adapters/  memory.py, aws.py, sandbox.py       in-process fakes, boto3, Docker / Code Interpreter
  llm/       types, openai_compat, router, pseudonymise
  core/      agent.py (loop + prompt), tools.py, inbox.py (gate), agent_db.py, memory.py, wake.py
  bank/      fixture.py, broker.py
  api/       app.py, memory.py (memory routes), deps.py
  worker.py, devclock.py
fixtures/    alice.json, bob.json   generated relative to today; sandbox data only
scripts/     seed.py, start_emulator.sh, emulator_env.sh
docker/      emulator.Dockerfile, sandbox.Dockerfile
template.yaml  SAM
```
