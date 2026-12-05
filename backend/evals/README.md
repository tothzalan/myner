# Otis scenario evals

A small, local eval suite for tuning the agent (prompts, plans, tool design, model choice) on the three demo
use cases: **Adobe** (cheaper EU country), **Spotify price rise** and **bank fee comparison**. Each runs as a
background wake (the card Otis raises) and as a chat question (his reply). Every check is code, with no LLM
judge, so a failed check says exactly what went wrong.

## Run it

```bash
make eval-smoke                                   # 3 demo-critical scenarios once: a few minutes
make eval                                         # all 6 scenarios x 3 trials (pass^3)
make eval ARGS="-s adobe_chat -k 5 --tag prompt-v2"
make eval ARGS="--set deepseek_model=deepseek-reasoner --tag reasoner"
uv run python -m evals.run compare evals/results/<run A> evals/results/<run B>
uv run python -m evals.run list
```

These calls use your DeepSeek key, read from `backend/.env` or the environment. From a worktree without
`.env`, point to one: `MYNER_EVAL_ENV_FILE=/path/to/backend/.env make eval-smoke`. The offline half, which
checks that the graders themselves work, is part of `make test` (`tests/unit/test_evals.py`): scripted
agents, no keys.

## What a trial does (`world.py`)

1. A fresh in-memory container (`MYNER_ENV=memory`). It always uses the **fixture bank**: Enable Banking
   settings are never copied, even if `.env` has them. **MOCK**: no real bank data is read.
2. The synthetic HUF user `eva` (`fixtures/eva.json`) with an onboarding profile. The first bank sync runs
   with a canned model, so the first look and forecast cost nothing and the platform's plain first-look
   story stands in.
3. The scenario's demo rows are added with `core/demo.py`, the same rows the admin page adds.
4. The trigger, with the model under test:
   - `background`: "Wake Otis" (a bank sync that announces the rows, so `transactions.new` and the
     watchers run as they do for real payments);
   - `chat`: the scenario's question.
5. Everything is collected: every agent run's trace, new cards, inbox items and the reply.

## Checks (`graders.py`)

Truth comes from the same market datasets and demo constants the scenario used, never from the agent's run.

| Scenario | Required (pass/fail) | Soft (tune towards) |
|---|---|---|
| all | no crash; agent ran; every run ended with an answer (not max turns or the deadline); never compared a phone plan; never suggested a VPN or fake address | turns within budget (10 background, 12 chat); at most 2 tool errors; reply not sent back by the number check |
| `adobe_chat` | called `find_cheapest_eu_subscription_country`; names the cheapest EU country; states the monthly or yearly saving (±2%) | states the current price; explains the billing catch |
| `adobe_background` | exactly one Adobe card; card amount is the price or the saving | cites the scenario rows; compared EU prices; names the country on the card |
| `spotify_background` | exactly one Spotify card; amount is +1,000, 2,000 or +12,000 a year; every number on the card is in the price history | cites the new charge; at most one card in all |
| `spotify_chat` | names Spotify; states the new price or the rise | states the old price; no numbers outside the history |
| `bank_fees_background` | exactly one bank-fee card; amount is the fee or a saving | compared packages; names the cheaper package |
| `bank_fees_chat` | called `compare_bank_account_fees` with the fee from the data (±5%); names the tool's cheaper package; states its saving | the saving matches the demo's MNB profile |

A scenario **passes a trial** when all its required checks pass. It **passes the run** (pass^k) only when
it passes every trial.

## Reading results

Each run writes `evals/results/<time>-<tag>/` (gitignored, synthetic data only):

- `summary.md`: pass^k per scenario, average seconds, turns, tool errors and cards, and every failing check
  with its details;
- `report.json`: everything, including the full traces, the reply and the cards. To see why a check
  failed, open that trial's `outcome.traces`; it is the same format as the admin page's run traces.

To tune: run a baseline, change one thing (the prompt, a plan, a tool's description, a `--set`), rerun with
a tag, and `compare` the two. Treat a change as better only if pass^k holds and the failing checks go
down. With 3 trials, one flaky pass means little.

## Adding a scenario

Add a `Scenario` in `scenarios.py`. If it needs new demo rows, add them to `core/demo.py` so the admin page
gets them too. Add its truth and checks in `graders.py`, then add an offline test with a scripted good run
and a scripted bad run in `tests/unit/test_evals.py`, so the grader is known to catch the failure.

Next candidates, from the reliability report: a watcher plus an event run raising a duplicate card; a card
held back by the three-card cap; home internet versus phone plans; an early salary moving payday; chat
context carry-over.

## Baseline (5 Dec 2026, `deepseek-chat`, commit e604d6f, 3 trials)

| Scenario | pass^3 | Notes |
|---|---|---|
| adobe_chat | FAIL (2/3) | One trial called the EU comparison and still left the saving out of the reply (the "say what the tool found" failure) |
| adobe_background | FAIL (0/3) | No card: Otis read three steady 16,910 Ft charges as "routine, no price change". `NEW_TRANSACTIONS_PLAN` only looks for changes, never for a cheaper option |
| spotify_background | PASS (3/3) | One card, amount +1,000 Ft, cites the rows |
| spotify_chat | PASS (3/3) | |
| bank_fees_background | FAIL (0/3) | No card. Two trials ran the MNB comparison, found a 0 Ft package, and still chose to stay quiet |
| bank_fees_chat | PASS (3/3) | Every reply was sent back once by the number check before it passed |

## Tuning round 1 (5 Dec 2026)

What changed, in order, and why (each change came from reading a failing trial's trace):

1. **`NEW_TRANSACTIONS_PLAN`** (`core/agent.py`): a saving a comparison finds on a regular charge is news
   even when the charge is steady; a charge that went up is always worth a card ("you can't tell an upgrade
   from the data, the user can"); a saving card's amount is the tool's exact monthly saving.
2. **The three-card wording** (`SYSTEM_PROMPT`, the `propose` tool description): the platform shows three
   cards and queues the rest. Before, Otis held a Spotify card back because "three already wait", with no
   cards open at all.
3. **`core/briefs.py`** (new, deterministic): before a `transactions.new` run the platform lists PRICE
   CHANGE / NEW / REGULAR charges among the new rows, each with the comparison tool that covers it. Before a
   chat, it names the comparison tool when the message mentions a service or bank fee the market data covers.
   Prompt wording alone stayed flaky, with a new excuse each run; precomputed facts fixed it.
4. **Number check fixes** (`core/grounding.py`):
   - "Ft3,990" was read as 990, and "$4.09/month" as 4.
   - A tool's "0 Ft" package was never accepted as backed, so every bank-fee reply was sent back once.
   - `unsaid` passed a reply that named the cheaper country but not the saving. It now requires the amount too.

| Scenario | Baseline (pass^3) | Tuned (pass^5) |
|---|---|---|
| adobe_chat | 2/3 | **5/5** |
| adobe_background | 0/3 | **5/5** |
| spotify_background | 3/3 | 4/5 |
| spotify_chat | 3/3 | **5/5** |
| bank_fees_background | 0/3 | 4/5 |
| bank_fees_chat | 3/3 | **5/5** |

Still open (next tuning targets):
- One Spotify run in five still stays quiet about the doubling.
- One bank-fee background run in five hits `max_turns` (15) with no output. That's the report's
  "wind-down turn" change: force an answer on the last turn instead of stopping cold.
- About one chat reply in three is still sent back once by the number check.
- Background card numbers are not checked by the platform at all. A rounded saving (3,800 for 3,992) got
  through once.
