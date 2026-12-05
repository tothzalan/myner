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
| `MYNER_API_TOKEN` | shared token the iOS app sends as `X-Myner-Token` |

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

**Privacy.** IBANs and the user's name are pseudonymised (`ACCT_1`, `PERSON_1`) before any text reaches
an LLM, and restored on the way back to the user.

**Loop guards** (`core/agent.py`): a request limit (max turns), a wall-clock deadline, a repeat guard
for identical tool calls, and failover through Pydantic AI's `FallbackModel` with our circuit breaker
(`llm/router.py`).

## Environments (`MYNER_ENV`)

| | memory | local | cloud |
|---|---|---|---|
| S3, DynamoDB, SQS, EventBridge, Scheduler, Secrets | in-process fakes | AWS Emulator | AWS |
| Machine | subprocess (not isolated; tests only) | hardened Docker (`--network none`, read-only root, no caps) | AgentCore Code Interpreter |
| Worker | thread in the API | `make worker` (polls SQS) | SQS-triggered Lambda |
| Bank | fixture bank | fixture bank | fixture bank (Enable Banking plugs in as a `BankSource`) |

## Dev tools

| Command | What it does |
|---|---|
| `make fire` | fire every pending scheduled wake-up now (the dev clock) |
| `make chat MSG="..."` | send a chat message as `USER_ID` (default alice); `INCOGNITO=1` for incognito |
| `make memory` | print what `USER_ID`'s agent remembers |
| `make tools` | list the tools `USER_ID`'s agent saved on its machine |
| `make sync` | enqueue a bank sync |
| `GET /dev/users/{id}/runs`, `GET /dev/users/{id}/tools` | the run log; the saved tools |

## Tests

- `make test`: unit tests on memory adapters with a scripted fake LLM. No Docker, no keys.
- `make up seed test-int`: integration tests against the emulator and a Docker machine. These run
  the exact adapters used in AWS.

## Deploy (real AWS)

```bash
make deploy ALERT_EMAIL=you@example.com   # SAM stack: no VPC/NAT, ~$2/month, budget alerts at $10/$25/$50
make set-key
make nuke                                  # delete the stack
```

The AgentCore Code Interpreter adapter follows the botocore API shapes but has not yet run against real
AWS. Check it once after the first deploy.

## Mocks and trade-offs (disclosed)

- **Bank**: fixture data (`fixtures/*.json`, generated relative to today); no real bank yet.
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
