"""Live activity: what a wake is doing right now, for the app's progress view.

Each wake keeps one record in the state store (pk user#<id>, sk act#<created ms>-<wake id>). The worker
rewrites it as the run moves: phase changes and one step per tool call, each with a friendly label.
Labels never include tool arguments or results, only what kind of work is going on. Records expire
after a day.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Literal

from myner.models import WakeMessage, utcnow
from myner.ports import StateStore

Phase = Literal["starting", "thinking", "working", "waiting", "done", "failed"]
StepStatus = Literal["running", "done", "error"]

TTL_S = 86_400

TOOL_LABELS = {
    "notify_user": "Writing you a note",
    "schedule_wakeup": "Planning to check back later",
    "save_dashboard": "Drawing a chart",
    "search_chats": "Looking back at what we talked about",
    "recent_chats": "Looking back at what we talked about",
    "watch": "Setting up something to watch for you",
    "propose": "Writing you a suggestion",
    "tell_story": "Putting together what I found",
    "remind": "Setting a reminder on your phone",
    "compare_bank_account_fees": "Comparing bank account fees",
    "compare_mobile_tariffs": "Checking mobile phone plans",
    "find_cheapest_eu_subscription_country": "Comparing subscription prices",
    "check_numbers": "Checking the numbers",
}

# Well-known merchants a label may name ("Finding your Spotify charges"): public brands, never a person or a
# private payee, so the label still says only what kind of work is going on.
PUBLIC_MERCHANTS = (
    "Spotify",
    "Netflix",
    "HBO Max",
    "Disney+",
    "YouTube",
    "Apple",
    "iCloud",
    "Google",
    "Amazon",
    "Adobe",
    "Microsoft",
    "Telekom",
    "Yettel",
    "Vodafone",
    "MVM",
    "Revolut",
    "Wolt",
    "Bolt",
    "Foodora",
    "Uber",
)


def _merchant(text: str) -> str | None:
    low = text.lower()
    return next((m for m in PUBLIC_MERCHANTS if m.lower() in low), None)


def tool_label(name: str, raw_args: str = "") -> str:
    """A friendly, argument-free label for one tool call."""
    try:
        args = json.loads(raw_args) if raw_args else {}
    except ValueError:
        args = {}
    if not isinstance(args, dict):
        args = {}
    if name == "shell":
        cmd = str(args.get("command", ""))
        if "bank.db" in cmd or "sqlite" in cmd:
            if who := _merchant(cmd):
                return f"Finding your {who} charges"
            if "bank_fee" in cmd:
                return "Finding your bank fees"
            if "subscription" in cmd:
                return "Finding your subscriptions"
            return "Reading your transactions"
        if "tools/" in cmd:
            return "Using one of my helpers"
        return "Crunching the numbers"
    if name == "edit_file":
        path = str(args.get("path", ""))
        if args.get("command") != "view" and path.startswith("tools/"):
            return "Building a helper"
        return "Checking my notes"
    if name == "memory":
        return "Checking what I know about you" if args.get("command") == "view" else "Remembering something about you"
    if name == "find_cheapest_eu_subscription_country":
        subs = args.get("subscriptions") or []
        if isinstance(subs, list) and len(subs) == 1 and (who := _merchant(str(subs[0]))):
            return f"Comparing {who} prices across EU countries"
        if isinstance(subs, list) and subs:
            return f"Comparing prices of {len(subs)} subscriptions across EU countries"
    if name == "compare_bank_account_fees":
        return "Comparing your bank fees with 20 Hungarian account packages"
    return TOOL_LABELS.get(name, "Working on it")


def sort_key(msg: WakeMessage) -> str:
    return f"act#{int(msg.created_at.timestamp() * 1000):013d}-{msg.id}"


@dataclass
class Activity:
    state: StateStore
    msg: WakeMessage
    phase: Phase = "starting"
    detail: str = ""
    steps: list[dict[str, Any]] = field(default_factory=list)
    started_at: str = field(default_factory=lambda: utcnow().isoformat())

    def _save(self) -> None:
        self.state.put(
            {
                "pk": f"user#{self.msg.user_id}",
                "sk": sort_key(self.msg),
                "wake_id": self.msg.id,
                "kind": self.msg.kind,
                "reason": self.msg.reason,
                "message_id": self.msg.payload.get("message_id"),
                "phase": self.phase,
                "detail": self.detail,
                "steps": [dict(s) for s in self.steps],
                "started_at": self.started_at,
                "updated_at": utcnow().isoformat(),
                "expires_at": int(time.time()) + TTL_S,
            }
        )

    def set_phase(self, phase: Phase, detail: str = "") -> None:
        self.phase, self.detail = phase, detail
        self._save()

    def step_started(self, label: str, tool: str = "") -> int:
        self.steps.append({"label": label, "tool": tool, "status": "running", "at": utcnow().isoformat()})
        self.phase, self.detail = "working", ""
        self._save()
        return len(self.steps) - 1

    def step_finished(self, index: int, *, error: bool = False) -> None:
        self.steps[index]["status"] = "error" if error else "done"
        self._save()

    def finish(self, phase: Literal["done", "failed", "waiting"], detail: str = "") -> None:
        for s in self.steps:
            if s["status"] == "running":
                s["status"] = "done" if phase == "done" else "error"
        self.set_phase(phase, detail)


def recent(state: StateStore, user_id: str, limit: int = 5) -> list[dict[str, Any]]:
    rows = state.query(f"user#{user_id}", "act#", limit=limit, newest_first=True)
    return [{k: v for k, v in r.items() if k not in ("pk", "sk", "expires_at")} for r in rows]
