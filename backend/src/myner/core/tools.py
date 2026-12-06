"""The platform tools. Everything else the agent builds itself, on its own machine (core/machine.py).

The worker binds every call to the user being served (ToolContext); the model never passes a user id.
Arguments arrive pseudonymised and are unmasked here; results are masked before they go back.
"""

from __future__ import annotations

import json
import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from myner.config import Settings
from myner.core.agent_db import Checkout
from myner.core.inbox import TEMPLATES, NotificationGate
from myner.core.machine import UserMachine
from myner.core.memory import Memory, MemoryRefused, Policy
from myner.llm.pseudonymise import Pseudonymiser
from myner.models import WakeMessage, sortable_id, utcnow
from myner.ports import BlobStore, ConflictError, Scheduler, StateStore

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
    machine: UserMachine
    scheduler: Scheduler
    state: StateStore
    blobs: BlobStore
    gate: NotificationGate
    pseudo: Pseudonymiser
    memory: Memory | None = None  # memory.db, opened for this run
    policy: Policy = field(default_factory=Policy)
    notified: list[str] = field(default_factory=list)
    saved_dashboards: list[str] = field(default_factory=list)
    machine_calls: int = 0  # shell and edit_file calls this run (the first look has a budget: the user is waiting)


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


class ShellArgs(BaseModel):
    command: str = Field(description="A bash command, run in your home directory, e.g. 'python tools/audit.py'")
    timeout_s: int = Field(60, ge=1, le=120)


class EditFileArgs(BaseModel):
    command: Literal["view", "create", "str_replace", "insert"]
    path: str = Field(description="Relative to your home directory, e.g. tools/salary_nudge.py; '.' lists it")
    file_text: str | None = Field(None, description="create: the whole file")
    old_str: str | None = Field(None, description="str_replace: exact text to replace; must occur once")
    new_str: str | None = Field(None, description="str_replace: replacement text (empty deletes old_str)")
    insert_line: int | None = Field(None, description="insert: line number to insert after (0 = top)")
    insert_text: str | None = Field(None, description="insert: text to insert")
    view_range: list[int] | None = Field(None, description="view: [first_line, last_line], -1 for the end")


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
    title: str = Field(max_length=100, description="What the chart shows, e.g. 'Food spending by week'")
    caption: str | None = Field(
        None,
        max_length=160,
        description="Period and definition in plain words, e.g. 'Food = groceries + takeaway, 28 Nov to 6 Dec'",
    )
    spec: dict[str, Any] | None = Field(
        None,
        description=(
            "Native Myner Chart v1 JSON ({'$schema': 'https://myner.app/schema/chart/v1.json', "
            "'template': 'bar'|'line'|'comparison'|'forecast', 'currency': 'EUR', 'subtitle': '...', "
            "'reference_value': 120, 'reference_label': 'Usual', "
            "'points': [{'label': 'Netflix', 'value': 13.99, 'highlight': false}]}) "
            "or Vega-Lite v5 JSON spec with inline data.values"
        ),
    )
    from_file: str | None = Field(
        None, description="Instead of spec: a .json file on your machine, e.g. out/chart.json"
    )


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


MAX_VIEW = 20_000


def shell(ctx: ToolContext, a: ShellArgs) -> dict[str, Any]:
    _first_look_budget(ctx)
    res = ctx.machine.session().run(a.command, timeout_s=a.timeout_s)
    return {
        "exit_code": res.exit_code,
        "stdout": res.stdout,
        "stderr": res.stderr,
        "duration_s": round(res.duration_s, 2),
    }


def _home_path(path: str, *, write: bool) -> str:
    p = path.strip().removeprefix("./").rstrip("/") or "."
    parts = p.split("/")
    if p.startswith(("/", "~")) or ".." in parts:
        raise ToolError("use a path relative to your home directory, without '..'")
    if write and parts[0] == "readonly":
        raise ToolError("readonly/ is a fresh copy each wake and can't be changed; use the memory tool for memory")
    return p


def _numbered(text: str, view_range: list[int] | None) -> str:
    lines = text.splitlines()
    first, last = 1, len(lines)
    if view_range:
        if len(view_range) != 2:
            raise ToolError("view_range must be [first_line, last_line]")
        first, last = view_range[0], len(lines) if view_range[1] == -1 else view_range[1]
    out = "\n".join(f"{i:6d}\t{lines[i - 1]}" for i in range(max(first, 1), min(last, len(lines)) + 1))
    if len(out) > MAX_VIEW:
        out = out[:MAX_VIEW] + f"\n...[cut at {MAX_VIEW} characters: use view_range]"
    return out


# The first look's budget on the machine: write and run the audit script, a few fixes or checks, then the story
# must go out. Counted over shell and edit_file together, since a script can be patched through either.
FIRST_LOOK_MACHINE_CALLS = 8


def _first_look_budget(ctx: ToolContext) -> None:
    if ctx.wake.kind != "event" or ctx.wake.reason != "bank.connected":
        return
    ctx.machine_calls += 1
    if ctx.machine_calls > FIRST_LOOK_MACHINE_CALLS:
        raise ToolError(
            "Out of time: the user is waiting on the first look. No more scripts or queries in this run. Save the "
            "dashboard and the watcher if you haven't, then tell the story from what your script and the data "
            "brief already show; leave out anything you're unsure of. You can improve the script in a later run."
        )


def edit_file(ctx: ToolContext, a: EditFileArgs) -> dict[str, Any]:
    if a.command != "view":
        _first_look_budget(ctx)
    m = ctx.machine.session()
    p = _home_path(a.path, write=a.command != "view")
    if a.command == "view":
        data = m.read_file(p)
        if data is None:
            res = m.run(f"find {shlex.quote(p)} -maxdepth 2 -not -path '*/.*' | sort | head -200", timeout_s=20)
            if res.exit_code != 0 or not res.stdout.strip():
                raise ToolError(f"{p} does not exist")
            return {"listing": res.stdout}
        return {"content": _numbered(data.decode(errors="replace"), a.view_range)}
    if a.command == "create":
        m.write_file(p, _need(a.file_text, "file_text", "create").encode())
        return {"result": f"wrote {p}"}
    data = m.read_file(p)
    if data is None:
        raise ToolError(f"{p} does not exist; create it first")
    text = data.decode(errors="replace")
    if a.command == "str_replace":
        old = _need(a.old_str, "old_str", "str_replace")
        n = text.count(old)
        if n != 1:
            raise ToolError(
                f"old_str must occur exactly once in {p}; found {n}: add surrounding lines to make it unique"
            )
        text = text.replace(old, a.new_str or "", 1)
    else:
        line = _need(a.insert_line, "insert_line", "insert")
        lines = text.splitlines(keepends=True)
        if not 0 <= line <= len(lines):
            raise ToolError(f"insert_line must be between 0 and {len(lines)}")
        new = _need(a.insert_text, "insert_text", "insert")
        lines.insert(line, new if new.endswith("\n") else new + "\n")
        text = "".join(lines)
    m.write_file(p, text.encode())
    return {"result": f"edited {p}"}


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
        raw = ctx.machine.session().read_file(_home_path(a.from_file, write=False))
        if raw is None:
            raise ToolError(f"no file {a.from_file!r} on your machine")
        try:
            spec = json.loads(raw)
        except json.JSONDecodeError as e:
            raise ToolError(f"{a.from_file} is not JSON: {e}") from e
    assert spec is not None
    schema_url = str(spec.get("$schema", ""))
    is_chart_v1 = "myner.app/schema/chart/v1" in schema_url
    if "vega-lite" not in schema_url and not is_chart_v1:
        raise ToolError(
            "spec must be Vega-Lite (set $schema to https://vega.github.io/schema/vega-lite/v5.json) "
            "or Myner Chart v1 (https://myner.app/schema/chart/v1.json)"
        )
    if _has_url(spec):
        raise ToolError("data must be inline (data.values or points); 'url' is not allowed")
    if is_chart_v1:
        template = spec.get("template")
        if template not in ("bar", "line", "comparison", "forecast"):
            raise ToolError("Myner Chart v1 needs template in ('bar', 'line', 'comparison', 'forecast')")
        pts = spec.get("points")
        if (
            not isinstance(pts, list)
            or not pts
            or not all(isinstance(p, dict) and "label" in p and isinstance(p.get("value"), (int, float)) for p in pts)
        ):
            raise ToolError("Myner Chart v1 needs a non-empty 'points' list of {'label': str, 'value': number}")
    # The app titles a chart from its spec: carry the saved title (and caption) in, so it never reads "Chart".
    spec = {**spec, "title": spec.get("title") or a.title}
    if a.caption and not spec.get("caption"):
        spec["caption"] = a.caption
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
            "caption": a.caption,
            # Charts made answering a chat question stay with that answer; "Your money" lists the others.
            "origin": "chat" if ctx.wake.kind == "chat" else "background",
            "key": key,
            "updated_at": utcnow().isoformat(),
        }
    )
    if a.name not in ctx.saved_dashboards:
        ctx.saved_dashboards.append(a.name)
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
            "shell",
            "Run a bash command on your own Linux machine (no internet). The working directory is your home, "
            "which keeps its files between wakes. readonly/ has fresh copies of bank.db (SQLite), your memory "
            "topics and the chat history. python (pandas, numpy, scikit-learn, altair) and sqlite3 are installed.",
            ShellArgs,
            shell,
        ),
        Tool(
            "edit_file",
            "View, create and edit files on your machine. Commands: view (a file with line numbers, or a "
            "directory listing), create (path, file_text), str_replace (path, old_str, new_str), insert "
            "(path, insert_line, insert_text). Paths are relative to your home directory.",
            EditFileArgs,
            edit_file,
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
            "Wake yourself up later (one-shot) to do work then: re-check data, follow up on a decision. "
            "Not for reminders (use remind) and not for repeated checks (use watch).",
            ScheduleArgs,
            schedule_wakeup,
        ),
        Tool(
            "save_dashboard",
            "Save a native chart (Myner Chart v1 template or Vega-Lite v5) the iOS app renders in Swift Charts "
            "(inline in chat replies, on watchers, on proposals, and under Your Money; replaces same name).",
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
MACHINE_TOOLS = {"shell", "edit_file"}

# The product-loop tools live in platform_tools (it imports ToolContext and ToolError from here).
from myner.core import platform_tools as _pt  # noqa: E402

TOOLS.update(
    {
        t.name: t
        for t in [
            Tool(
                "watch",
                "Keep a promise to the user: run one of your saved scripts on a schedule and/or on bank events, "
                'without you. The script must print one JSON object as its last line: {"summary": "one line '
                'for the user", "findings": [{"key": "stable-id", "title": "...", ...}], "glance": '
                '{"safe_to_spend": 212.0, "low": 180, "high": 240, "payday": "YYYY-MM-DD"} (optional)}. '
                "Quiet runs cost nothing; new findings (by key) wake you to decide what to tell the user. "
                "create test-runs the script first. New watchers wait for the user's 'Turn on' on a New "
                "automation card that shows the summary as the payoff. "
                "Commands: create, update, pause, resume, remove, list.",
                _pt.WatchArgs,
                _pt.watch,
            ),
            Tool(
                "propose",
                "Ask the user one thing, as a card they answer with one tap (not in chat). Give the fact, "
                "because (from their data), the yes-button action, its exact effect, and the transaction ids "
                "behind it. When a price changed or a fee is found, also give was/now/period (and alternative "
                "for a cheaper option) so the card shows the change and the yearly cost in numbers. "
                "The platform shows three at a time and queues the rest, and decides whether it may "
                "notify: never hold a card back because others are waiting.",
                _pt.ProposeArgs,
                _pt.propose,
            ),
            Tool(
                "tell_story",
                "Show the user a short story of 2-4 cards with one number each: the first look after they "
                "connect a bank, or the weekly recap. It may end on one proposal (give its id).",
                _pt.StoryArgs,
                _pt.tell_story,
            ),
            Tool(
                "remind",
                "Set a reminder the user's phone shows at a date and time, even offline, without waking "
                "you: for anything that needs no check at the time ('remind me on the 18th to cancel "
                "Netflix'). Times are the user's local time. Several dates at once are fine. Commands: "
                "create, list, cancel. Only promise the dates it returns.",
                _pt.RemindArgs,
                _pt.remind,
            ),
            Tool(
                "compare_bank_account_fees",
                "Compare Hungarian retail bank account packages (official MNB benchmarks) for the user's age, "
                "monthly net salary (HUF), monthly card purchase spending (HUF), and current monthly bank/card "
                "fees (HUF). Returns the cheapest and top-5 packages plus monthly/annual HUF savings.",
                _pt.CompareBankFeesArgs,
                _pt.compare_bank_account_fees,
            ),
            Tool(
                "compare_mobile_tariffs",
                "Compare Hungarian mobile phone tariffs (official NMHH benchmarks across One, Yettel, Telekom) "
                "for 'unlimited_data', 'unlimited_call', or 'both' against the user's current monthly bill (HUF). "
                "Returns cheapest overall, cheapest unthrottled (no speed cap), per-provider plans, and savings.",
                _pt.CompareMobileTariffsArgs,
                _pt.compare_mobile_tariffs,
            ),
            Tool(
                "find_cheapest_eu_subscription_country",
                "Given a list of the user's digital subscriptions (e.g. ['Spotify', 'YouTube Premium', 'Netflix']), "
                "find the single cheapest EU/EEA country for that bundle and calculate monthly and annual savings "
                "in USD and estimated HUF compared to Hungary baseline prices.",
                _pt.CompareSubscriptionsArgs,
                _pt.find_cheapest_eu_subscription_country,
            ),
        ]
    }
)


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
        # The machine (bank.db, files, scripts) lives in masked space: shell and edit_file get the model's
        # tokens as they are, so ids match readonly/bank.db. Other tools act for the user and get real values.
        raw = raw_args if name in MACHINE_TOOLS else ctx.pseudo.unmask(raw_args)
        args = tool.args.model_validate(parse_arguments(raw))
        result = tool.fn(ctx, args)
        return ctx.pseudo.mask(json.dumps(result, default=str)), False
    except ValidationError as e:
        return json.dumps({"error": "invalid arguments", "details": e.errors(include_url=False)}, default=str), True
    except (ToolError, ValueError) as e:
        return ctx.pseudo.mask(json.dumps({"error": str(e)})), True
