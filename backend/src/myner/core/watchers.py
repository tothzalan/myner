"""Watchers: promises Otis keeps without needing the model.

The agent creates a watcher with the `watch` tool: a script on its machine (tools/*.py), a promise in
plain words, and a trigger (a cadence and/or bank events). From then on the platform owns it: the worker
runs the script on schedule (wake kind "watch"), reads its JSON output, and reschedules the next run
itself. A run with no new findings is a quiet run: one line in the activity feed and nothing else.
New findings wake the agent (wake kind "finding"), which may turn them into a proposal. The registry
lives in the state store, which the machine cannot reach, so nothing the agent runs can unpause a
watcher or rewrite its run log.

Output contract: the script prints one JSON object as the last line of stdout:
    {"summary": "Nothing new",                       # one line, shown to the user as the last run
     "findings": [{"key": "basic-fit-price-2026-12",  # stable id: a finding is reported once
                   "title": "Basic-Fit went up €5", ...any other fields}],
     "glance": {"safe_to_spend": 212.0, "low": 180, "high": 240, "payday": "2026-12-25"}}  # optional
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from myner.models import WakeMessage, sortable_id, utcnow
from myner.ports import Scheduler, StateStore

Schedule = Literal["daily", "weekly", "monthly"]
State = Literal["preview", "active", "paused", "broken"]
EVENTS = ("salary.detected", "transactions.new", "bank.connected")
INTERVALS = {"daily": timedelta(days=1), "weekly": timedelta(days=7), "monthly": timedelta(days=30)}
RUN_HOUR_UTC = 7
MAX_WATCHERS = 8
MAX_RUNS_KEPT = 10
MAX_SEEN_KEYS = 200
MAX_FAILS = 2
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,47}$")
SCRIPT = re.compile(r"^tools/[A-Za-z0-9_\-]+\.py$")


class Watcher(BaseModel):
    id: str
    title: str
    promise: str
    script: str
    schedule: Schedule | None = None
    on_events: list[str] = Field(default_factory=list)
    state: State = "preview"
    frequency: Literal["normal", "less"] = "normal"
    because: str = ""
    does: str = ""  # the "Then" line of the automation card: what it does, without the timing
    created_at: str = Field(default_factory=lambda: utcnow().isoformat())
    last_run_at: str | None = None
    last_result: Literal["quiet", "finding", "error"] | None = None
    last_summary: str | None = None
    next_run_at: str | None = None
    next_schedule: str | None = None  # scheduler name of the pending run, so it can be cancelled
    last_event_run_at: str | None = None
    runs: list[dict[str, Any]] = Field(default_factory=list)
    seen_keys: list[str] = Field(default_factory=list)
    fails: int = 0
    dashboard: str | None = None

    def public(self) -> dict[str, Any]:
        return self.model_dump(exclude={"next_schedule", "seen_keys", "fails", "last_event_run_at"})


@dataclass
class RunOutput:
    summary: str
    findings: list[dict[str, Any]]
    glance: dict[str, Any] | None


class ContractError(ValueError):
    pass


def parse_output(stdout: str) -> RunOutput:
    """Read the last JSON line a watcher script printed. Raises ContractError with a fixable reason."""
    lines = [ln for ln in stdout.strip().splitlines() if ln.strip()]
    if not lines:
        raise ContractError("the script printed nothing; it must print one JSON object as its last line")
    try:
        data = json.loads(lines[-1])
    except json.JSONDecodeError as e:
        raise ContractError(f"the last line of output is not JSON ({e}); print json.dumps({{...}}) last") from e
    if not isinstance(data, dict):
        raise ContractError("the last line must be a JSON object with summary, findings and optional glance")
    findings = data.get("findings", [])
    if not isinstance(findings, list) or not all(isinstance(f, dict) for f in findings):
        raise ContractError("findings must be a list of objects")
    for f in findings:
        if not str(f.get("key", "")).strip():
            raise ContractError("every finding needs a stable 'key' (so it is reported only once)")
    summary = str(data.get("summary") or ("Nothing new" if not findings else f"{len(findings)} found")).strip()
    glance = data.get("glance")
    if glance is not None and not isinstance(glance, dict):
        raise ContractError("glance must be an object")
    return RunOutput(summary=summary[:140], findings=findings[:20], glance=glance)


def interval(w: Watcher) -> timedelta | None:
    if w.schedule is None:
        return None
    base = INTERVALS[w.schedule]
    return base * 2 if w.frequency == "less" else base


def next_run(w: Watcher, now: datetime | None = None) -> datetime | None:
    step = interval(w)
    if step is None:
        return None
    now = now or utcnow()
    at = (now + step).replace(hour=RUN_HOUR_UTC, minute=0, second=0, microsecond=0)
    return at if at > now + timedelta(minutes=5) else at + timedelta(days=1)


def event_allowed(w: Watcher, now: datetime | None = None) -> bool:
    """Event-triggered runs: any time normally, at most once a week on 'less often'."""
    if w.frequency != "less" or not w.last_event_run_at:
        return True
    last = datetime.fromisoformat(w.last_event_run_at)
    return (now or utcnow()) - last >= timedelta(days=7)


class WatcherStore:
    def __init__(self, state: StateStore, scheduler: Scheduler) -> None:
        self.state = state
        self.scheduler = scheduler

    @staticmethod
    def _pk(user_id: str) -> str:
        return f"user#{user_id}"

    def get(self, user_id: str, wid: str) -> Watcher | None:
        item = self.state.get(self._pk(user_id), f"watch#{wid}")
        return Watcher.model_validate(_strip(item)) if item else None

    def list(self, user_id: str) -> list[Watcher]:
        rows = self.state.query(self._pk(user_id), "watch#", limit=50)
        out = [Watcher.model_validate(_strip(r)) for r in rows]
        return sorted(out, key=lambda w: w.created_at, reverse=True)

    def put(self, user_id: str, w: Watcher) -> Watcher:
        self.state.put({"pk": self._pk(user_id), "sk": f"watch#{w.id}", **w.model_dump()})
        return w

    def delete(self, user_id: str, wid: str) -> None:
        w = self.get(user_id, wid)
        if w:
            self.unschedule(user_id, w)
        self.state.delete(self._pk(user_id), f"watch#{wid}")

    # ---- scheduling (the platform, not the agent, keeps the next run booked) ----

    def schedule(self, user_id: str, w: Watcher, now: datetime | None = None) -> Watcher:
        self.unschedule(user_id, w)
        at = next_run(w, now) if w.state == "active" else None
        if at is None:
            w.next_run_at = None
            return self.put(user_id, w)
        return self.schedule_at(user_id, w, at)

    def schedule_at(self, user_id: str, w: Watcher, at: datetime) -> Watcher:
        self.unschedule(user_id, w)
        name = f"watch-{user_id}-{w.id}-{sortable_id()}"[:64]
        msg = WakeMessage(user_id=user_id, kind="watch", reason=w.id, payload={"watcher": w.id, "schedule": name})
        self.scheduler.schedule_once(name, at, msg)
        sk = f"{at.astimezone(UTC).isoformat()}#{name}"
        self.state.put(
            {
                "pk": "schedules",
                "sk": sk,
                "user_id": user_id,
                "name": name,
                "at": at.isoformat(),
                "reason": f"watcher {w.id}",
                "message": msg.model_dump_json(),
                "expires_at": int((at + timedelta(days=2)).timestamp()),
            }
        )
        w.next_run_at, w.next_schedule = at.isoformat(), f"{name}|{sk}"
        return self.put(user_id, w)

    def unschedule(self, user_id: str, w: Watcher) -> None:
        if not w.next_schedule:
            return
        name, _, sk = w.next_schedule.partition("|")
        self.scheduler.cancel(name)
        if sk:
            self.state.delete("schedules", sk)
        w.next_schedule, w.next_run_at = None, None

    def for_event(self, user_id: str, event: str) -> list[Watcher]:
        return [w for w in self.list(user_id) if w.state == "active" and event in w.on_events and event_allowed(w)]

    def record_run(
        self, user_id: str, w: Watcher, result: str, summary: str, *, event: bool = False, trigger: str = "schedule"
    ) -> Watcher:
        """trigger: what started the run ("schedule", "event" or "manual"), shown in the app's run log."""
        now = utcnow()
        w.last_run_at, w.last_result, w.last_summary = now.isoformat(), result, summary  # type: ignore[assignment]
        run = {"at": now.isoformat(), "result": result, "summary": summary, "trigger": trigger}
        w.runs = [run, *w.runs][:MAX_RUNS_KEPT]
        if event:
            w.last_event_run_at = now.isoformat()
        return w

    def new_findings(self, w: Watcher, findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
        fresh = [f for f in findings if str(f["key"]) not in w.seen_keys]
        w.seen_keys = [*w.seen_keys, *(str(f["key"]) for f in fresh)][-MAX_SEEN_KEYS:]
        return fresh


def _strip(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if k not in ("pk", "sk", "expires_at")}
