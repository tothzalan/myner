"""The platform tools. Everything else the agent builds itself, in its sandbox and its agent.db.

The worker binds every call to the user being served (ToolContext); the model never passes a user id.
Arguments arrive pseudonymised and are unmasked here; results are masked before they go back.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from myner.config import Settings
from myner.core.agent_db import Checkout
from myner.core.inbox import TEMPLATES, NotificationGate
from myner.core.memory import Memory, MemoryRefused, Policy
from myner.llm.pseudonymise import Pseudonymiser
from myner.models import WakeMessage, sortable_id, utcnow
from myner.ports import BlobStore, ConflictError, Sandbox, Scheduler, StateStore

MAX_ROWS = 200
MAX_PENDING_SCHEDULES = 20
MIN_SCHEDULE_AHEAD = timedelta(minutes=1)
MAX_SCHEDULE_AHEAD = timedelta(days=90)
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")


@dataclass
class ToolContext:
    user_id: str
    wake: WakeMessage
    checkout: Checkout
    settings: Settings
    sandbox: Sandbox
    scheduler: Scheduler
    state: StateStore
    blobs: BlobStore
    gate: NotificationGate
    pseudo: Pseudonymiser
    memory: Memory | None = None  # memory.db, opened for this run
    policy: Policy = field(default_factory=Policy)
    files: dict[str, bytes] = field(default_factory=dict)  # from the last run_code calls, for save_dashboard
    db_dirty: bool = False
    notified: list[str] = field(default_factory=list)


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema


def parse_arguments(raw: str) -> dict[str, Any]:
    value = json.loads(raw or "{}")
    if not isinstance(value, dict):
        raise ValueError("tool arguments must be a JSON object")
    return value


class ToolError(Exception):
    """Returned to the model as an error result, so it can correct itself."""


# ---------- argument models (their JSON Schema is what the model sees) ----------


class RunCodeArgs(BaseModel):
    code: str = Field(description="Python 3.12 source. Globals DB_PATH and OUT_DIR are predefined.")
    timeout_s: int = Field(60, ge=1, le=120)


class SqlArgs(BaseModel):
    query: str = Field(description="One SQLite statement. bank_* tables are read-only.")
    params: list[Any] = Field(default_factory=list, description="Values for ? placeholders")


class GetTransactionsArgs(BaseModel):
    since: date | None = Field(None, description="Inclusive, YYYY-MM-DD")
    until: date | None = Field(None, description="Inclusive, YYYY-MM-DD")
    category: str | None = None
    counterparty_contains: str | None = None
    min_amount: float | None = Field(None, description="Negative = outgoing")
    max_amount: float | None = None
    limit: int = Field(100, ge=1, le=500)


class NotifyArgs(BaseModel):
    template: str = Field(description=f"One of: {', '.join(f'{k} ({v})' for k, v in TEMPLATES.items())}")
    title: str = Field(description="At most 80 characters")
    body: str = Field(description="At most 600 characters, plain text, no links")
    dedupe_key: str = Field(description="Same key within 7 days is dropped, e.g. 'salary-nudge-2026-12'")


class ScheduleArgs(BaseModel):
    at: datetime = Field(description="When to wake, ISO 8601 with timezone, e.g. 2026-12-10T08:00:00+00:00")
    reason: str = Field(description="Short reason; you will see it when you wake", max_length=200)
    note: str = Field("", description="Anything your future self needs, e.g. which saved tool to run", max_length=2000)

    @field_validator("at")
    @classmethod
    def _aware(cls, v: datetime) -> datetime:
        return v if v.tzinfo else v.replace(tzinfo=UTC)


class SaveDashboardArgs(BaseModel):
    name: str = Field(description="Slug: lowercase letters, digits, dashes")
    title: str = Field(max_length=100)
    spec: dict[str, Any] | None = Field(None, description="Vega-Lite JSON spec with inline data")
    from_file: str | None = Field(None, description="Instead of spec: a .json file your run_code wrote to OUT_DIR")


class MemoryArgs(BaseModel):
    command: Literal["view", "create", "str_replace", "insert", "delete", "rename"]
    path: str = Field("/memories", description="e.g. /memories/goals.md; /memories lists every topic")
    description: str | None = Field(
        None, description="create: one line saying what the topic holds (shown in the index)"
    )
    file_text: str | None = Field(None, description="create: the topic's statements, as short Markdown bullets")
    old_str: str | None = Field(None, description="str_replace: exact text to replace; must occur once")
    new_str: str | None = Field(None, description="str_replace: replacement text (empty deletes old_str)")
    insert_line: int | None = Field(None, description="insert: line number to insert after (0 = top)")
    insert_text: str | None = Field(None, description="insert: text to insert")
    new_path: str | None = Field(None, description="rename: the topic's new path")
    view_range: list[int] | None = Field(None, description="view: [first_line, last_line], -1 for the end")


class SearchChatsArgs(BaseModel):
    query: str = Field(description="Keywords, e.g. 'car loan october'; any word may match")
    limit: int = Field(8, ge=1, le=20)


class RecentChatsArgs(BaseModel):
    limit: int = Field(20, ge=1, le=50, description="How many of the latest chat turns")


# ---------- implementations ----------


def run_code(ctx: ToolContext, a: RunCodeArgs) -> dict[str, Any]:
    res = ctx.sandbox.run(ctx.user_id, a.code, ctx.checkout.path, timeout_s=a.timeout_s)
    ctx.db_dirty = ctx.db_dirty or res.db_changed
    ctx.files.update(res.files)
    return {
        "exit_code": res.exit_code,
        "stdout": res.stdout,
        "stderr": res.stderr,
        "duration_s": round(res.duration_s, 2),
        "db_changed": res.db_changed,
        "files": {name: len(data) for name, data in res.files.items()},
    }


_WRITE_ACTIONS = {
    sqlite3.SQLITE_INSERT,
    sqlite3.SQLITE_UPDATE,
    sqlite3.SQLITE_DELETE,
    sqlite3.SQLITE_DROP_TABLE,
    sqlite3.SQLITE_ALTER_TABLE,
    sqlite3.SQLITE_CREATE_INDEX,
    sqlite3.SQLITE_DROP_INDEX,
    sqlite3.SQLITE_CREATE_TRIGGER,
    sqlite3.SQLITE_DROP_TRIGGER,
}


def _authorizer(action: int, arg1: str | None, arg2: str | None, db: str | None, src: str | None) -> int:
    if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH):
        return sqlite3.SQLITE_DENY
    table = arg1 or ""
    if action in (
        sqlite3.SQLITE_CREATE_INDEX,
        sqlite3.SQLITE_DROP_INDEX,
        sqlite3.SQLITE_CREATE_TRIGGER,
        sqlite3.SQLITE_DROP_TRIGGER,
    ):
        table = arg2 or ""
    if action in _WRITE_ACTIONS and table.startswith("bank_"):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def sql(ctx: ToolContext, a: SqlArgs) -> dict[str, Any]:
    conn = ctx.checkout.connect()
    try:
        conn.set_authorizer(_authorizer)
        try:
            cur = conn.execute(a.query, a.params)
        except sqlite3.DatabaseError as e:
            raise ToolError(f"SQLite error: {e}") from e
        rows = cur.fetchmany(MAX_ROWS + 1) if cur.description else []
        cols = [d[0] for d in cur.description] if cur.description else []
        changed = conn.total_changes > 0 or not cur.description
        conn.commit()
        if changed:
            ctx.db_dirty = True
        return {
            "columns": cols,
            "rows": [list(r) for r in rows[:MAX_ROWS]],
            "truncated": len(rows) > MAX_ROWS,
            "rowcount": cur.rowcount,
        }
    finally:
        conn.close()


def get_transactions(ctx: ToolContext, a: GetTransactionsArgs) -> dict[str, Any]:
    where, params = [], []
    for clause, value in (
        ("booking_date >= ?", a.since and a.since.isoformat()),
        ("booking_date <= ?", a.until and a.until.isoformat()),
        ("category = ?", a.category),
        ("counterparty LIKE ?", a.counterparty_contains and f"%{a.counterparty_contains}%"),
        ("amount >= ?", a.min_amount),
        ("amount <= ?", a.max_amount),
    ):
        if value is not None:
            where.append(clause)
            params.append(value)
    q = (
        "SELECT id, account_id, booking_date, amount, currency, counterparty, description, category"
        " FROM bank_transactions"
    )
    if where:
        q += " WHERE " + " AND ".join(where)
    q += " ORDER BY booking_date DESC LIMIT ?"
    conn = ctx.checkout.connect()
    try:
        rows = [dict(r) for r in conn.execute(q, [*params, a.limit])]
    finally:
        conn.close()
    return {"count": len(rows), "transactions": rows}


def notify_user(ctx: ToolContext, a: NotifyArgs) -> dict[str, Any]:
    decision = ctx.gate.notify(
        ctx.user_id,
        template=a.template,
        title=ctx.pseudo.unmask(a.title),
        body=ctx.pseudo.unmask(a.body),
        dedupe_key=a.dedupe_key,
        wake_id=ctx.wake.id,
    )
    if decision.sent and decision.item_id:
        ctx.notified.append(decision.item_id)
    return decision.as_dict()


def schedule_wakeup(ctx: ToolContext, a: ScheduleArgs) -> dict[str, Any]:
    now = utcnow()
    if a.at < now + MIN_SCHEDULE_AHEAD or a.at > now + MAX_SCHEDULE_AHEAD:
        raise ToolError("'at' must be between 1 minute and 90 days from now")
    pending = ctx.state.query(f"user#{ctx.user_id}", "sched#", limit=MAX_PENDING_SCHEDULES + 1)
    if len(pending) >= MAX_PENDING_SCHEDULES:
        raise ToolError(f"at most {MAX_PENDING_SCHEDULES} pending wake-ups (listed in your context)")
    name = f"myner-{ctx.user_id}-{sortable_id()}"[:64]
    msg = WakeMessage(user_id=ctx.user_id, kind="schedule", reason=a.reason, payload={"note": a.note, "schedule": name})
    try:
        ctx.scheduler.schedule_once(name, a.at, msg)
    except ConflictError as e:
        raise ToolError("schedule name clash, try again") from e
    expires = int((a.at + timedelta(days=1)).timestamp())
    record = {
        "name": name,
        "at": a.at.isoformat(),
        "reason": a.reason,
        "message": msg.model_dump_json(),
        "expires_at": expires,
    }
    ctx.state.put({"pk": f"user#{ctx.user_id}", "sk": f"sched#{name}", **record})
    ctx.state.put(
        {"pk": "schedules", "sk": f"{a.at.astimezone(UTC).isoformat()}#{name}", "user_id": ctx.user_id, **record}
    )
    return {"scheduled": name, "at": a.at.isoformat()}


def _has_url(value: Any) -> bool:
    if isinstance(value, dict):
        return "url" in value or any(_has_url(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_url(v) for v in value)
    return False


def save_dashboard(ctx: ToolContext, a: SaveDashboardArgs) -> dict[str, Any]:
    if not SLUG.match(a.name):
        raise ToolError("name must be a slug: lowercase letters, digits, dashes")
    if (a.spec is None) == (a.from_file is None):
        raise ToolError("give exactly one of spec or from_file")
    spec = a.spec
    if a.from_file is not None:
        if a.from_file not in ctx.files:
            raise ToolError(f"no file {a.from_file!r} from run_code; files: {sorted(ctx.files)}")
        try:
            spec = json.loads(ctx.files[a.from_file])
        except json.JSONDecodeError as e:
            raise ToolError(f"{a.from_file} is not JSON: {e}") from e
    assert spec is not None
    if "vega-lite" not in str(spec.get("$schema", "")):
        raise ToolError("spec must be Vega-Lite: set $schema to https://vega.github.io/schema/vega-lite/v5.json")
    if _has_url(spec):
        raise ToolError("data must be inline (data.values); 'url' is not allowed")
    blob = json.dumps(spec).encode()
    if len(blob) > 1_000_000:
        raise ToolError("spec too large (max 1 MB); aggregate the data first")
    spec_text = ctx.pseudo.unmask(blob.decode())
    key = f"users/{ctx.user_id}/dashboards/{a.name}.json"
    ctx.blobs.put(key, spec_text.encode())
    ctx.state.put(
        {
            "pk": f"user#{ctx.user_id}",
            "sk": f"dash#{a.name}",
            "name": a.name,
            "title": a.title,
            "key": key,
            "updated_at": utcnow().isoformat(),
        }
    )
    return {"saved": a.name, "bytes": len(spec_text)}


def _need(value: Any, name: str, command: str) -> Any:
    if value is None:
        raise ToolError(f"{command} needs {name}")
    return value


def memory(ctx: ToolContext, a: MemoryArgs) -> dict[str, Any]:
    mem = ctx.memory
    if mem is None:
        raise ToolError("memory is not available in this run")
    try:
        if a.command == "view":
            return {"result": mem.view(a.path, a.view_range)}
        if a.command == "create":
            out = mem.create(
                a.path,
                _need(a.description, "description", "create"),
                _need(a.file_text, "file_text", "create"),
                ctx.policy,
            )
        elif a.command == "str_replace":
            out = mem.str_replace(a.path, _need(a.old_str, "old_str", "str_replace"), a.new_str or "", ctx.policy)
        elif a.command == "insert":
            out = mem.insert(
                a.path,
                _need(a.insert_line, "insert_line", "insert"),
                _need(a.insert_text, "insert_text", "insert"),
                ctx.policy,
            )
        elif a.command == "delete":
            out = mem.delete(a.path, ctx.policy)
        else:
            out = mem.rename(a.path, _need(a.new_path, "new_path", "rename"), ctx.policy)
    except MemoryRefused as e:
        raise ToolError(str(e)) from e
    return {"result": out}


def _turns(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"at": r["at"], "role": r["role"], "text": r["content"][:600]} for r in rows]


def search_chats(ctx: ToolContext, a: SearchChatsArgs) -> dict[str, Any]:
    if ctx.memory is None:
        raise ToolError("chat history is not available in this run")
    return {"matches": _turns(ctx.memory.search_turns(a.query, a.limit))}


def recent_chats(ctx: ToolContext, a: RecentChatsArgs) -> dict[str, Any]:
    if ctx.memory is None:
        raise ToolError("chat history is not available in this run")
    return {"turns": _turns(ctx.memory.recent_turns(a.limit))}


# ---------- registry ----------


@dataclass
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    fn: Callable[[ToolContext, Any], dict[str, Any]]

    def spec(self) -> ToolSpec:
        schema = self.args.model_json_schema()
        schema.pop("title", None)
        return ToolSpec(self.name, self.description, schema)


TOOLS: dict[str, Tool] = {
    t.name: t
    for t in [
        Tool(
            "run_code",
            "Run Python in your private sandbox (no network). pandas, numpy, altair and "
            "scikit-learn are installed. Your agent.db is at DB_PATH (read-write sqlite3); write files "
            "to OUT_DIR to get them back. Use it for analysis, models, charts and to run your saved tools.",
            RunCodeArgs,
            run_code,
        ),
        Tool(
            "sql",
            "Run one SQLite statement on your agent.db (create your own tables freely; bank_* "
            "tables are read-only). Returns up to 200 rows.",
            SqlArgs,
            sql,
        ),
        Tool(
            "get_transactions",
            "Query the user's synced bank transactions (read-only).",
            GetTransactionsArgs,
            get_transactions,
        ),
        Tool(
            "notify_user",
            "Send the user a notification. Budgeted and filtered: use rarely, only for "
            "something relevant to their goals.",
            NotifyArgs,
            notify_user,
        ),
        Tool(
            "schedule_wakeup",
            "Wake yourself up later (one-shot). For recurring work, schedule the next wake-up each time you run.",
            ScheduleArgs,
            schedule_wakeup,
        ),
        Tool(
            "save_dashboard",
            "Save a Vega-Lite chart the iOS app shows on the user's dashboard (replaces one with the same name).",
            SaveDashboardArgs,
            save_dashboard,
        ),
        Tool(
            "memory",
            "Your long-term memory about the user: topic files under /memories, which you read and keep "
            "current during conversations. Commands: view (a topic, or /memories for the index), create "
            "(path, description, file_text), str_replace (path, old_str, new_str), insert (path, insert_line, "
            "insert_text), delete (path), rename (path, new_path). Every write is checked; a refusal says why.",
            MemoryArgs,
            memory,
        ),
        Tool(
            "search_chats",
            "Search past conversations with the user by keywords (for things said before that are not in memory).",
            SearchChatsArgs,
            search_chats,
        ),
        Tool(
            "recent_chats",
            "The latest turns of your conversations with the user, oldest first.",
            RecentChatsArgs,
            recent_chats,
        ),
    ]
}
CHAT_SEARCH_TOOLS = {"search_chats", "recent_chats"}


def available(*, chat_search: bool = True) -> list[Tool]:
    return [t for t in TOOLS.values() if chat_search or t.name not in CHAT_SEARCH_TOOLS]


def specs(*, chat_search: bool = True) -> list[ToolSpec]:
    return [t.spec() for t in available(chat_search=chat_search)]


def execute(ctx: ToolContext, name: str, raw_args: str) -> tuple[str, bool]:
    """Run one tool call. Returns (masked JSON result, is_error)."""
    tool = TOOLS.get(name)
    if tool is None:
        return json.dumps({"error": f"unknown tool {name!r}; tools: {sorted(TOOLS)}"}), True
    try:
        args = tool.args.model_validate(parse_arguments(ctx.pseudo.unmask(raw_args)))
        result = tool.fn(ctx, args)
        return ctx.pseudo.mask(json.dumps(result, default=str)), False
    except ValidationError as e:
        return json.dumps({"error": "invalid arguments", "details": e.errors(include_url=False)}, default=str), True
    except (ToolError, ValueError) as e:
        return ctx.pseudo.mask(json.dumps({"error": str(e)})), True
