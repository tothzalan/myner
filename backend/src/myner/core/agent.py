"""The agent loop: model -> tool calls -> results -> model, until it answers or hits a limit.

No framework: ~80 lines we can read, debug and demo. Limits: max turns, wall-clock deadline,
and a guard against calling the same tool with the same arguments over and over.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

from myner.core import tools as toolbox
from myner.core.tools import ToolContext
from myner.llm.router import LLMRouter
from myner.llm.types import Message, Usage

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are myner, an always-on personal finance agent working for one user.
You run in the background: you are woken by bank events, by wake-ups you scheduled, and by chat messages.
You only ever read banking data. You never move money and never ask for credentials.

You have your own computer:
- agent.db, a SQLite database that is yours. Tables bank_accounts and bank_transactions are synced from
  the bank (read-only). memory(key, value) is your long-term memory about the user: goals, income
  pattern, preferences, what you have told them. tools(name, description, code) is your tool shelf.
  chat(role, content) is the conversation history. Create any other tables you need.
- run_code: a Python sandbox with pandas, numpy, scikit-learn and altair; no network. Your db is at DB_PATH.

Build your own tools. When you work out a useful analysis (subscription audit, salary detection, fee
finder, spending forecast), save its Python source in the tools table and reuse it next time:
  exec(sqlite3.connect(DB_PATH).execute("select code from tools where name=?", (name,)).fetchone()[0])
For recurring work, schedule your next wake-up with a note saying which tool to run.

Reaching the user: chat replies are your final answer. Unprompted, use notify_user, which is budgeted
(about one a day): only notify when it clearly serves the user's goals; otherwise write it to memory and
mention it later. Never include links. Amounts are in the account currency.
Identifiers like ACCT_1 or PERSON_1 are pseudonyms for private data; use them as they are.
Keep memory current: after learning something durable about the user, upsert it into memory.
Finish every run with a one-paragraph plain-text answer (for chat) or a short summary of what you did."""


@dataclass
class RunResult:
    text: str
    turns: int
    stopped: str  # "answer" | "max_turns" | "deadline"
    provider: str = ""
    tool_calls: list[dict] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)


def build_context(ctx: ToolContext, pending: list[dict]) -> str:
    """The first user message of a run: why we woke, plus a compact view of memory and state."""
    w = ctx.wake
    conn = ctx.checkout.connect()
    try:
        memory = conn.execute("SELECT key, value FROM memory ORDER BY key").fetchall()
        saved = conn.execute("SELECT name, description FROM tools ORDER BY name").fetchall()
        stats = conn.execute("SELECT count(*), min(booking_date), max(booking_date) FROM bank_transactions").fetchone()
        runs = conn.execute("SELECT started_at, reason, summary FROM runs ORDER BY started_at DESC LIMIT 5").fetchall()
        chat = conn.execute("SELECT role, content FROM chat ORDER BY id DESC LIMIT 8").fetchall()
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    except sqlite3.DatabaseError as e:
        return f"(could not read agent.db: {e})"
    finally:
        conn.close()

    def block(title: str, lines: list[str], empty: str) -> str:
        return f"## {title}\n" + ("\n".join(lines) if lines else empty)

    parts = [
        f"Now: {datetime.now(UTC).isoformat(timespec='minutes')}",
        f"## Why you woke\nkind={w.kind} reason={w.reason}\npayload={json.dumps(w.payload, default=str)[:3000]}",
        block("Memory", [f"- {k}: {v}" for k, v in memory], "(empty: you know nothing about this user yet)"),
        block("Your saved tools", [f"- {n}: {d}" for n, d in saved], "(none yet)"),
        block("Pending wake-ups", [f"- {p['at']}: {p['reason']}" for p in pending], "(none)"),
        f"## Data\n{stats[0]} transactions from {stats[1]} to {stats[2]}. Tables: {', '.join(tables)}",
        block("Recent runs", [f"- {s} [{r}]: {(m or '')[:200]}" for s, r, m in runs], "(first run)"),
    ]
    if w.kind == "chat":
        history = [f"{role}: {content[:500]}" for role, content in reversed(chat)]
        parts.append(block("Recent chat", history, "(none)"))
        parts.append(f"## The user says\n{w.payload.get('message', '')}")
    return ctx.pseudo.mask("\n\n".join(parts))


def run_agent(
    router: LLMRouter,
    ctx: ToolContext,
    *,
    max_turns: int,
    deadline_s: float,
    max_repeats: int,
    pending: list[dict] | None = None,
) -> RunResult:
    messages = [Message("system", SYSTEM_PROMPT), Message("user", build_context(ctx, pending or []))]
    specs = toolbox.specs()
    end = time.monotonic() + deadline_s
    seen: dict[tuple[str, str], int] = {}
    result = RunResult(text="", turns=0, stopped="max_turns")

    for turn in range(1, max_turns + 1):
        result.turns = turn
        if time.monotonic() > end:
            result.stopped = "deadline"
            break
        completion = router.complete(messages, specs)  # AllProvidersDown propagates to the wake handler
        result.provider = completion.provider
        result.usage.input_tokens += completion.usage.input_tokens
        result.usage.output_tokens += completion.usage.output_tokens
        result.usage.cached_tokens += completion.usage.cached_tokens
        msg = completion.message
        messages.append(msg)
        if not msg.tool_calls:
            result.text = msg.content
            result.stopped = "answer"
            break
        for call in msg.tool_calls:
            key = (call.name, call.arguments)
            seen[key] = seen.get(key, 0) + 1
            if seen[key] > max_repeats:
                output, is_error = json.dumps({"error": "same call repeated too often; change approach"}), True
            else:
                started = time.monotonic()
                output, is_error = toolbox.execute(ctx, call.name, call.arguments)
                log.info("tool %s %s in %.2fs", call.name, "error" if is_error else "ok", time.monotonic() - started)
            result.tool_calls.append({"name": call.name, "error": is_error})
            messages.append(Message("tool", output, tool_call_id=call.id))
    if result.stopped != "answer":
        result.text = result.text or f"(run stopped: {result.stopped})"
    result.text = ctx.pseudo.unmask(result.text)
    return result
