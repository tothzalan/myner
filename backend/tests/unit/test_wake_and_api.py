from __future__ import annotations

from fastapi.testclient import TestClient

from myner.api import app as api
from myner.core.memory import Memory
from myner.core.wake import WakeHandler
from myner.devclock import fire
from myner.llm.types import ProviderError
from myner.models import WakeMessage
from tests.conftest import ScriptedProvider, answer, call, with_llm


def drain(c) -> list:
    """Run every queued wake through the handler, like the worker does."""
    handler, outcomes = WakeHandler(c), []
    while batch := c.queue.receive(max_messages=10, wait_s=0):
        for r in batch:
            outcomes.append((r.message, handler.handle(r.message)))
            c.queue.ack(r.receipt)
    return outcomes


def test_bank_connect_wakes_agent_which_remembers_notifies_and_schedules(c):
    llm = ScriptedProvider(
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
        ]
    )
    with_llm(c, llm)
    c.queue.send(WakeMessage(user_id="alice", kind="bank_sync", reason="connect"))
    outcomes = drain(c)
    assert [(m.kind, o.status) for m, o in outcomes] == [("bank_sync", "done"), ("event", "done")]
    assert outcomes[1][0].reason == "bank.connected"

    first_prompt = llm.calls[0][1].content
    assert "bank.connected" in first_prompt and "HU42" not in first_prompt

    co = c.agent_dbs.checkout("alice")
    conn = co.connect()
    mco = c.memory_dbs.checkout("alice")
    mem = Memory(mco.connect())
    assert mem.get("/memories/about-me.md") is None  # background runs can't write user topics
    assert "10th" in mem.get("/memories/agent-notes/next.md")["content"]
    assert "agent-notes" in llm.calls[1][-1].content or "background" in llm.calls[1][-1].content
    assert conn.execute("SELECT count(*) FROM runs").fetchone()[0] == 1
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
    llm = with_llm(c, ScriptedProvider(steps=[answer("one")])).providers[0]
    msg = WakeMessage(user_id="bob", kind="chat", reason="user message", payload={"message": "hi"})
    handler = WakeHandler(c)
    assert handler.handle(msg).status == "done"
    assert handler.handle(msg).status == "duplicate"
    assert len(llm.calls) == 1


def test_all_providers_down_requeues_with_backoff(c):
    with_llm(
        c, ScriptedProvider("deepseek", [ProviderError("down")]), ScriptedProvider("fallback", [ProviderError("x")])
    )
    msg = WakeMessage(user_id="bob", kind="chat", reason="user message", payload={"message": "hi"})
    assert WakeHandler(c).handle(msg).status == "requeued"
    assert c.queue.pending() == 1
    assert c.state.get(f"wake#{msg.id}", "claim") is None  # released, so the retry can run


def test_api_chat_roundtrip(c):
    with_llm(c, ScriptedProvider(steps=[call("get_transactions", category="takeaway"), answer("About 300 a month.")]))
    api.app.dependency_overrides[api.container] = lambda: c
    try:
        client = TestClient(api.app)
        assert client.get("/health").json() == {"ok": True, "env": "memory"}
        r = client.post("/users/alice/bank/sync")
        assert r.status_code == 202
        c.providers[0].steps.insert(0, answer("connected"))  # the bank.connected wake
        drain(c)
        r = client.post("/users/alice/chat", json={"message": "How much do I spend on takeaway?"})
        assert r.status_code == 202
        drain(c)
        items = client.get("/users/alice/inbox").json()
        assert items[0]["kind"] == "chat_reply" and items[0]["body"] == "About 300 a month."
        fb = client.post(f"/users/alice/inbox/{items[0]['id']}/feedback", json={"action": "opened"})
        assert fb.json()["status"] == "opened"
        assert client.get("/users/alice/chats").json()[-1]["content"] == "About 300 a month."
    finally:
        api.app.dependency_overrides.clear()


def _tomorrow() -> str:
    from datetime import UTC, datetime, timedelta

    return (datetime.now(UTC) + timedelta(days=1)).isoformat()
