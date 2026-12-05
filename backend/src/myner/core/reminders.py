"""Reminders: a dated note the phone delivers by itself.

Some promises need no work at the time: "remind me on the 18th to cancel Netflix". Waking the agent for
those costs a model run, depends on the server being up and goes through the notification budget. A
reminder is instead stored here and listed to the app, which schedules it as a local notification, so it
fires on time even when the phone is offline. The agent keeps `schedule_wakeup` for work it must do
later (re-check data, follow up on a decision) and `watch` for checks on the user's data.

Times are the user's wall-clock time in their timezone (settings.timezone, sent by the app), so
"9:00 on the 18th" means 9:00 where the user is.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field

from myner.core.product import SettingsStore, _pk, _strip
from myner.models import sortable_id, utcnow
from myner.ports import StateStore

MAX_ACTIVE = 20
MAX_PER_CALL = 5
MAX_AHEAD = timedelta(days=366)
MIN_AHEAD = timedelta(minutes=1)
# Once a reminder's time has passed, the phone has shown it; keep it listed a little while for the app.
KEEP_AFTER = timedelta(days=2)


class Reminder(BaseModel):
    id: str = Field(default_factory=sortable_id)
    title: str = Field(max_length=60)
    body: str = Field(max_length=180)
    # When it fires: an aware ISO datetime (UTC offset of the user's zone), plus the zone it was set in.
    fire_at: str
    timezone: str
    because: str = Field("", max_length=160)
    watcher_id: str | None = None
    status: Literal["scheduled", "cancelled"] = "scheduled"
    created_at: str = Field(default_factory=lambda: utcnow().isoformat())
    wake_id: str | None = None

    @property
    def when(self) -> datetime:
        return datetime.fromisoformat(self.fire_at)

    def public(self) -> dict[str, Any]:
        return self.model_dump(exclude={"wake_id"})


def user_zone(state: StateStore, user_id: str) -> ZoneInfo:
    name = SettingsStore(state).get(user_id).timezone
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def parse_local(text: str, zone: ZoneInfo) -> datetime:
    """'YYYY-MM-DD HH:MM' in the user's zone, or a full ISO time with an offset."""
    raw = text.strip().replace("T", " ")
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as e:
        raise ValueError(f"can't read time {text!r}: use 'YYYY-MM-DD HH:MM' in the user's local time") from e
    return dt.replace(tzinfo=zone) if dt.tzinfo is None else dt.astimezone(zone)


class ReminderStore:
    def __init__(self, state: StateStore) -> None:
        self.state = state

    def _put(self, user_id: str, r: Reminder) -> Reminder:
        self.state.put({"pk": _pk(user_id), "sk": f"reminder#{r.id}", **r.model_dump()})
        return r

    def all(self, user_id: str) -> list[Reminder]:
        rows = self.state.query(_pk(user_id), "reminder#", limit=200)
        return [Reminder.model_validate(_strip(r)) for r in rows]

    def upcoming(self, user_id: str, now: datetime | None = None) -> list[Reminder]:
        """Scheduled reminders, soonest first, including ones that fired in the last two days."""
        now = now or utcnow()
        keep = [r for r in self.all(user_id) if r.status == "scheduled" and r.when > now - KEEP_AFTER]
        return sorted(keep, key=lambda r: r.when)

    def active(self, user_id: str, now: datetime | None = None) -> list[Reminder]:
        now = now or utcnow()
        return [r for r in self.upcoming(user_id, now) if r.when > now]

    def get(self, user_id: str, rid: str) -> Reminder | None:
        item = self.state.get(_pk(user_id), f"reminder#{rid}")
        return Reminder.model_validate(_strip(item)) if item else None

    def add(self, user_id: str, items: list[Reminder], now: datetime | None = None) -> list[Reminder]:
        now = now or utcnow()
        if len(items) > MAX_PER_CALL:
            raise ValueError(f"at most {MAX_PER_CALL} reminders at once")
        if len(self.active(user_id, now)) + len(items) > MAX_ACTIVE:
            raise ValueError(f"at most {MAX_ACTIVE} upcoming reminders; cancel some first")
        for r in items:
            if not now + MIN_AHEAD <= r.when <= now + MAX_AHEAD:
                raise ValueError(f"{r.fire_at} must be between 1 minute and a year from now")
        return [self._put(user_id, r) for r in items]

    def cancel(self, user_id: str, rid: str) -> Reminder | None:
        r = self.get(user_id, rid)
        if r is None:
            return None
        return self._put(user_id, r.model_copy(update={"status": "cancelled"}))
