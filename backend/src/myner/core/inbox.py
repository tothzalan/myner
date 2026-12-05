"""The user's inbox (what the iOS app polls) and the notification gate in front of it.

The gate is the agent's only way to reach the user unprompted, so it is strict:
fixed templates, length limits, no links, per-user daily/weekly budgets, dedupe, mute,
and back-off after repeated dismissals. Chat replies bypass the budget: the user asked.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Literal

from myner.config import Settings
from myner.models import InboxItem
from myner.ports import ConflictError, StateStore

TEMPLATES = {
    "insight": "Something the agent noticed that matters for the user's goals",
    "reminder": "A nudge the user asked for or agreed to (e.g. invest on salary day)",
    "alert": "Time-sensitive: unusual charge, fee, low balance",
    "summary": "Periodic summary the user opted into",
    "question": "The agent needs the user's input to continue",
}
MAX_TITLE = 80
MAX_BODY = 600
URL_RE = re.compile(r"(https?://|www\.|\b[a-z0-9-]+\.(com|net|org|io|app|ly|me|co|hu|de|eu)\b)", re.I)
DISMISS_BACKOFF = 3  # dismissals of one template within 14 days mute it for the agent
DAY = 86_400

Feedback = Literal["opened", "dismissed", "muted"]


def _pk(user_id: str) -> str:
    return f"user#{user_id}"


class Inbox:
    def __init__(self, state: StateStore) -> None:
        self.state = state

    def add(self, item: InboxItem) -> InboxItem:
        self.state.put({"pk": _pk(item.user_id), "sk": f"inbox#{item.id}", **item.model_dump(mode="json")})
        return item

    def list(self, user_id: str, *, limit: int = 50, after: str | None = None) -> list[InboxItem]:
        rows = self.state.query(_pk(user_id), "inbox#", limit=limit)
        items = [InboxItem.model_validate({k: v for k, v in r.items() if k not in ("pk", "sk")}) for r in rows]
        return [i for i in items if after is None or i.id > after]

    def feedback(self, user_id: str, item_id: str, action: Feedback) -> InboxItem:
        row = self.state.get(_pk(user_id), f"inbox#{item_id}")
        if row is None:
            raise KeyError(item_id)
        row["status"] = action
        self.state.put(row)
        template = row.get("template")
        if template:
            now = int(time.time())
            if action == "dismissed":
                self.state.increment(_pk(user_id), f"dismiss#{template}#{now // (14 * DAY)}", expires_at=now + 28 * DAY)
            elif action == "muted":
                self.state.put({"pk": _pk(user_id), "sk": f"mute#{template}"})
        return InboxItem.model_validate({k: v for k, v in row.items() if k not in ("pk", "sk")})


@dataclass
class GateDecision:
    sent: bool
    reason: str
    item_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"sent": self.sent, "reason": self.reason, "item_id": self.item_id}


class NotificationGate:
    def __init__(self, state: StateStore, inbox: Inbox, settings: Settings) -> None:
        self.state = state
        self.inbox = inbox
        self.settings = settings

    def notify(
        self,
        user_id: str,
        *,
        template: str,
        title: str,
        body: str,
        dedupe_key: str,
        wake_id: str | None = None,
        data: dict | None = None,
    ) -> GateDecision:
        if template not in TEMPLATES:
            return GateDecision(False, f"unknown template; use one of {sorted(TEMPLATES)}")
        title, body = title.strip(), body.strip()
        if not title or not body:
            return GateDecision(False, "title and body are required")
        if len(title) > MAX_TITLE or len(body) > MAX_BODY:
            return GateDecision(False, f"too long: title <= {MAX_TITLE} chars, body <= {MAX_BODY} chars")
        if URL_RE.search(title) or URL_RE.search(body):
            return GateDecision(False, "links are not allowed in notifications")

        pk, now = _pk(user_id), int(time.time())
        if self.state.get(pk, f"mute#{template}"):
            return GateDecision(False, f"the user muted '{template}' notifications")
        dismissals = self.state.get(pk, f"dismiss#{template}#{now // (14 * DAY)}")
        if dismissals and dismissals.get("n", 0) >= DISMISS_BACKOFF:
            return GateDecision(False, f"the user dismissed recent '{template}' notifications; backing off")
        dedupe_sk = f"dedupe#{dedupe_key[:120]}"
        if self.state.get(pk, dedupe_sk):
            return GateDecision(False, "duplicate: already sent with this dedupe_key recently")

        day_n = self.state.increment(pk, f"budget#d#{now // DAY}", expires_at=now + 2 * DAY)
        week_n = self.state.increment(pk, f"budget#w#{now // (7 * DAY)}", expires_at=now + 14 * DAY)
        if day_n > self.settings.notify_daily_budget or week_n > self.settings.notify_weekly_budget:
            self.state.increment(pk, f"budget#d#{now // DAY}", by=-1)
            self.state.increment(pk, f"budget#w#{now // (7 * DAY)}", by=-1)
            return GateDecision(
                False,
                f"notification budget used up ({self.settings.notify_daily_budget}/day, "
                f"{self.settings.notify_weekly_budget}/week); save it to memory and mention it later",
            )
        try:
            self.state.put(
                {"pk": pk, "sk": dedupe_sk, "expires_at": now + self.settings.notify_dedupe_days * DAY},
                if_absent=True,
            )
        except ConflictError:
            return GateDecision(False, "duplicate: already sent with this dedupe_key recently")
        item = self.inbox.add(
            InboxItem(
                user_id=user_id,
                kind="notification",
                title=title,
                body=body,
                template=template,
                wake_id=wake_id,
                data=data or {},
            )
        )
        return GateDecision(True, "delivered to the user's inbox", item.id)
