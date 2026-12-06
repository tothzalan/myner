from __future__ import annotations

from fastapi.testclient import TestClient

from myner.api import app as api
from myner.core import activity
from myner.core.machine import home_key
from myner.core.memory import Memory
from myner.core.wake import WakeHandler
from myner.devclock import fire, inject_salary
from myner.models import WakeMessage
from tests.conftest import ScriptedModel, answer, call, down, with_llm


def drain(c) -> list:
    """Run every queued wake through the handler, like the worker does."""
    handler, outcomes = WakeHandler(c), []
    while batch := c.queue.receive(max_messages=10, wait_s=0):
        for r in batch:
            outcomes.append((r.message, handler.handle(r.message)))
            c.queue.ack(r.receipt)
    return outcomes


def test_bank_connect_wakes_agent_which_remembers_notifies_and_schedules(c):
    llm = ScriptedModel(
        steps=[
            call("memory", command="create", path="/memories/about-me.md", description="x", file_text="- y"),
            call(
                "memory",
                command="create",
                path="/memories/agent-notes/next.md",
                description="What to check next",
                file_text="- Salary arrives around the 10th",
            ),
            call("notify_user", template="insight", title="Welcome", body="I found 4 subscriptions.", dedupe_key="w1"),
            call("schedule_wakeup", at="2099-01-01T00:00:00+00:00", reason="x"),  # too far: error back to model
            call("schedule_wakeup", at=_tomorrow(), reason="monthly subscription audit", note="run sub_audit"),
            answer("Set up: remembered salary day, notified, scheduled an audit."),
            answer("Forecast built."),  # the follow-up forecast wake
        ]
    )
    with_llm(c, llm)
    c.queue.send(WakeMessage(user_id="alice", kind="bank_sync", reason="connect"))
    outcomes = drain(c)
    assert [(m.kind, o.status) for m, o in outcomes] == [("bank_sync", "done"), ("event", "done"), ("event", "done")]
    assert [m.reason for m, _ in outcomes[1:]] == ["bank.connected", "first_look.forecast"]

    first_prompt = llm.calls[0][1].content
    assert "bank.connected" in first_prompt and "HU42" not in first_prompt
    assert "## Data brief" in first_prompt and "## First look" in first_prompt
    assert "## Forecast" in llm.calls[-1][1].content and "## First look" not in llm.calls[-1][1].content

    co = c.agent_dbs.checkout("alice")
    conn = co.connect()
    mco = c.memory_dbs.checkout("alice")
    mem = Memory(mco.connect())
    assert mem.get("/memories/about-me.md") is None  # background runs can't write user topics
    assert "10th" in mem.get("/memories/agent-notes/next.md")["content"]
    assert "agent-notes" in llm.calls[1][-1].content or "background" in llm.calls[1][-1].content
    assert conn.execute("SELECT count(*) FROM runs").fetchone()[0] == 2
    assert [i.title for i in c.inbox.list("alice")] == ["Welcome"]
    assert len(c.state.query("user#alice", "sched#")) == 1

    # The dev clock fires the schedule now; the agent wakes with the reason and note.
    llm.steps = [answer("Audit done.")]
    assert len(fire(c)) == 1
    ((msg, outcome),) = drain(c)
    assert msg.kind == "schedule" and outcome.status == "done"
    assert "monthly subscription audit" in llm.calls[-1][1].content
    assert c.state.query("user#alice", "sched#") == []


def test_duplicate_delivery_runs_once(c):
    llm = with_llm(c, ScriptedModel(steps=[answer("one")]))
    msg = WakeMessage(user_id="bob", kind="chat", reason="user message", payload={"message": "hi"})
    handler = WakeHandler(c)
    assert handler.handle(msg).status == "done"
    assert handler.handle(msg).status == "duplicate"
    assert len(llm.calls) == 1


def test_all_providers_down_requeues_with_backoff(c):
    with_llm(c, ScriptedModel("deepseek", [down("down")]), ScriptedModel("fallback", [down("x")]))
    msg = WakeMessage(user_id="bob", kind="chat", reason="user message", payload={"message": "hi"})
    assert WakeHandler(c).handle(msg).status == "requeued"
    assert c.queue.pending() == 1
    assert c.state.get(f"wake#{msg.id}", "claim") is None  # released, so the retry can run
    (act,) = activity.recent(c.state, "bob")
    assert act["phase"] == "waiting"


def test_tool_labels_hide_arguments():
    assert (
        activity.tool_label("shell", '{"command": "sqlite3 readonly/bank.db \'select 1\'"}')
        == "Reading your transactions"
    )
    assert activity.tool_label("shell", '{"command": "python tools/salary.py"}') == "Using one of my helpers"
    assert activity.tool_label("edit_file", '{"command": "create", "path": "tools/x.py"}') == "Building a helper"
    assert activity.tool_label("memory", '{"command": "create", "path": "/memories/goals.md"}') == (
        "Remembering something about you"
    )
    assert activity.tool_label("memory", '{"command": "view"}') == "Checking what I know about you"
    assert activity.tool_label("shell", "not json") == "Crunching the numbers"
    assert activity.tool_label("mystery") == "Working on it"


def test_api_chat_roundtrip(c):
    llm = with_llm(c, ScriptedModel(steps=[call("recent_chats"), answer("About 300 a month.")]))
    api.app.dependency_overrides[api.container] = lambda: c
    try:
        client = TestClient(api.app)
        assert client.get("/health").json() == {"ok": True, "env": "memory"}
        r = client.post("/users/alice/bank/sync")
        assert r.status_code == 202
        llm.steps[:0] = [answer("connected"), answer("forecast")]  # the bank.connected and forecast wakes
        drain(c)
        r = client.post("/users/alice/chat", json={"message": "How much do I spend on takeaway?"})
        assert r.status_code == 202
        drain(c)
        items = client.get("/users/alice/inbox").json()
        assert items[0]["kind"] == "chat_reply" and items[0]["body"] == "About 300 a month."
        fb = client.post(f"/users/alice/inbox/{items[0]['id']}/feedback", json={"action": "opened"})
        assert fb.json()["status"] == "opened"
        assert client.get("/users/alice/chats").json()[-1]["content"] == "About 300 a month."

        acts = client.get("/users/alice/activity").json()
        chat_act = acts[0]
        assert chat_act["kind"] == "chat" and chat_act["phase"] == "done"
        assert chat_act["message_id"] == r.json()["message_id"]
        assert [(s["label"], s["status"]) for s in chat_act["steps"]] == [
            ("Looking back at what we talked about", "done"),
            ("Checking the numbers", "done"),
        ]
        sync_act = next(a for a in acts if a["kind"] == "bank_sync")
        assert sync_act["phase"] == "done" and sync_act["steps"][0]["label"] == "Checking your bank"
    finally:
        api.app.dependency_overrides.clear()


def _tomorrow() -> str:
    from datetime import UTC, datetime, timedelta

    return (datetime.now(UTC) + timedelta(days=1)).isoformat()


SALARY_TOOL = (
    '"""Salary-day check: latest salary and how much could go to the retirement goal."""\n'
    "import sqlite3\n"
    "db = sqlite3.connect('readonly/bank.db')\n"
    "amount, day = db.execute(\"select amount, booking_date from bank_transactions where category='salary'"
    ' order by booking_date desc limit 1").fetchone()\n'
    "print(f'salary {amount:.0f} on {day}; invest {amount * 0.1:.0f}')\n"
)


def test_demo_salary_lands_agent_builds_a_tool_and_nudges_once(c):
    """The demo loop: salary -> the agent writes a script on its machine, runs it, keeps it, nudges once."""
    with_llm(c, ScriptedModel(steps=[answer("connected")]))
    c.queue.send(WakeMessage(user_id="alice", kind="bank_sync", reason="connect"))
    drain(c)
    inject_salary(c, "alice", 3200.0)

    def nudge(msgs):
        assert "salary 3200" in msgs[-1].content and "invest 320" in msgs[-1].content
        body = "Your salary landed: move 320 to your retirement fund today?"
        return call("notify_user", template="reminder", title="Salary day", body=body, dedupe_key="salary-1")

    llm = with_llm(
        c,
        ScriptedModel(
            steps=[
                call("edit_file", command="create", path="tools/salary_check.py", file_text=SALARY_TOOL),
                call("shell", command="python tools/salary_check.py"),
                nudge,
                answer("Saved tools/salary_check.py and nudged once."),
            ]
        ),
    )
    c.queue.send(WakeMessage(user_id="alice", kind="bank_sync", reason="salary"))
    outcomes = drain(c)
    assert [(m.reason, o.status) for m, o in outcomes] == [("salary", "done"), ("salary.detected", "done")]
    assert "salary.detected" in llm.calls[0][1].content
    assert [i.title for i in c.inbox.list("alice")] == ["Salary day"]
    assert c.blobs.get(home_key("alice")) is not None

    # Next salary: the tool is still on the machine, and listed in the agent's context.
    llm = with_llm(c, ScriptedModel(steps=[call("shell", command="python tools/salary_check.py"), answer("ok")]))
    c.queue.send(WakeMessage(user_id="alice", kind="event", reason="salary.detected"))
    drain(c)
    assert "tools/salary_check.py: Salary-day check" in llm.calls[0][1].content
    assert "invest" in llm.calls[1][-1].content
