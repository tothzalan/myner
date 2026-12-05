"""Reminders: the agent sets dated notes, the app lists them and the phone delivers them; no wake-up."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from myner.core.reminders import Reminder, ReminderStore, parse_local
from myner.models import utcnow
from tests.conftest import ScriptedModel, answer, call, with_llm
from tests.unit.test_platform import client  # noqa: F401  (fixture)
from tests.unit.test_wake_and_api import drain


def _local(days: int, hm: str = "09:00") -> str:
    return (datetime.now(ZoneInfo("Europe/Budapest")) + timedelta(days=days)).strftime(f"%Y-%m-%d {hm}")


def test_local_times_are_read_in_the_users_zone():
    zone = ZoneInfo("Europe/Budapest")
    assert parse_local("2026-12-18 09:00", zone).isoformat() == "2026-12-18T09:00:00+01:00"
    assert parse_local("2026-07-01T09:00", zone).utcoffset() == timedelta(hours=2)  # summer time
    assert parse_local("2026-12-18T08:00:00+00:00", zone).hour == 9
    with pytest.raises(ValueError):
        parse_local("the 18th", zone)


def test_store_limits_and_listing(c):
    store = ReminderStore(c.state)
    now = utcnow()

    def r(delta: timedelta) -> Reminder:
        return Reminder(title="t", body="b", fire_at=(now + delta).isoformat(), timezone="UTC")

    with pytest.raises(ValueError, match="between"):
        store.add("alice", [r(timedelta(seconds=10))])
    with pytest.raises(ValueError, match="at most 5"):
        store.add("alice", [r(timedelta(days=1)) for _ in range(6)])
    later, sooner = store.add("alice", [r(timedelta(days=3)), r(timedelta(days=1))])
    assert [x.id for x in store.upcoming("alice")] == [sooner.id, later.id]
    store.cancel("alice", sooner.id)
    assert [x.id for x in store.upcoming("alice")] == [later.id]
    # A reminder that fired yesterday is still listed (the phone showed it), but not after two days.
    assert store.upcoming("alice", now + timedelta(days=4))[0].id == later.id
    assert store.upcoming("alice", now + timedelta(days=6)) == []


def test_chat_reminder_is_listed_for_the_phone_without_waking_the_agent(c, client):  # noqa: F811
    assert client.patch("/users/alice/settings", json={"timezone": "Mars/Olympus"}).status_code == 422
    client.patch("/users/alice/settings", json={"timezone": "Europe/Budapest"})
    llm = with_llm(
        c,
        ScriptedModel(
            steps=[
                call(
                    "remind",
                    command="create",
                    reminders=[
                        {"at": _local(2), "title": "Cancel Netflix today", "body": "It renews tomorrow."},
                        {"at": _local(3, "18:30"), "title": "Netflix renews today", "body": "Last chance."},
                    ],
                    because="You asked me in chat.",
                ),
                answer("I'll remind you."),
            ]
        ),
    )
    client.post("/users/alice/chat", json={"message": "remind me before Netflix renews"})
    drain(c)
    assert "in the user's timezone (Europe/Budapest)" in llm.calls[0][-1].content
    result = next(m.content for m in llm.calls[-1] if m.role == "tool")
    assert "Europe/Budapest" in result and "you are not woken" in result

    listed = client.get("/users/alice/reminders").json()
    assert [r["title"] for r in listed] == ["Cancel Netflix today", "Netflix renews today"]
    assert listed[0]["fire_at"].endswith("+01:00") and listed[0]["fire_at"][11:16] == "09:00"
    assert listed[0]["because"] == "You asked me in chat." and "wake_id" not in listed[0]
    # Nothing was booked to wake the agent.
    assert not [r for r in c.state.query("schedules", "") if r.get("user_id") == "alice"]

    assert client.delete(f"/users/alice/reminders/{listed[0]['id']}").status_code == 204
    assert [r["title"] for r in client.get("/users/alice/reminders").json()] == ["Netflix renews today"]
    assert client.delete("/users/alice/reminders/nope").status_code == 404


def test_reset_forgets_reminders(c, client):  # noqa: F811
    ReminderStore(c.state).add(
        "alice", [Reminder(title="t", body="b", fire_at=(utcnow() + timedelta(days=1)).isoformat(), timezone="UTC")]
    )
    assert client.get("/users/alice/reminders").json()
    client.post("/dev/users/alice/reset")
    assert client.get("/users/alice/reminders").json() == []
