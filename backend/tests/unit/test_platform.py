"""The product loop: watchers run without the model, proposals are capped, read models survive outages."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from myner.api import app as api
from myner.core import activity, insights, loop
from myner.core.product import (
    GlanceIn,
    GlanceStore,
    SettingsStore,
    SourceStore,
)
from myner.core.proposals import Conflict, Proposal, ProposalStore
from myner.core.watchers import ContractError, parse_output
from myner.devclock import enqueue_sync, fire, inject_salary
from myner.models import utcnow
from tests.conftest import ScriptedModel, answer, call, with_llm
from tests.unit.test_wake_and_api import drain

COUNT_SCRIPT = '''"""Counts payments and forecasts a fixed safe-to-spend."""
import json, sqlite3
db = sqlite3.connect("readonly/bank.db")
n = db.execute("select count(*) from bank_transactions").fetchone()[0]
last = db.execute("select id from bank_transactions order by booking_date desc, id limit 1").fetchone()[0]
print("working...")
print(json.dumps({"summary": f"{n} payments, nothing odd", "findings": [{"key": f"n-{n}", "title": "new payments",
      "txn": last}], "glance": {"safe_to_spend": 212.0, "low": 180, "high": 240}}))
'''

BROKEN_SCRIPT = '"""Always fails."""\nraise SystemExit(3)\n'


@pytest.fixture
def client(c):
    api.app.dependency_overrides[api.container] = lambda: c
    with TestClient(api.app) as cl:
        yield cl
    api.app.dependency_overrides.clear()


def connect_with_watcher(c, script: str = COUNT_SCRIPT, **watch) -> ScriptedModel:
    """First sync; the bank.connected wake writes a script and registers a watcher (in preview)."""
    llm = with_llm(
        c,
        ScriptedModel(
            steps=[
                call("edit_file", command="create", path="tools/count.py", file_text=script),
                call(
                    "watch",
                    command="create",
                    id="count-check",
                    title="Payment count",
                    promise="Every week I count your payments and tell you when new ones arrive.",
                    script="tools/count.py",
                    schedule="weekly",
                    on_events=["transactions.new", "salary.detected"],
                    because="You asked me to keep an eye on things.",
                    **watch,
                ),
                answer("Set up a watcher."),
                answer("Forecast built."),  # the follow-up forecast wake
            ]
        ),
    )
    enqueue_sync(c, "alice")
    drain(c)
    return llm


def test_parse_output_contract():
    out = parse_output('noise\n{"summary": "ok", "findings": [{"key": "a"}], "glance": {"safe_to_spend": 1}}')
    assert out.summary == "ok" and out.findings == [{"key": "a"}] and out.glance == {"safe_to_spend": 1}
    assert parse_output('{"findings": []}').summary == "Nothing new"
    for bad in ["", "not json", "[1]", '{"findings": [{"title": "no key"}]}', '{"findings": {}}']:
        with pytest.raises(ContractError):
            parse_output(bad)


def test_payday_demo_without_bank_account_returns_actionable_conflict(c, client, monkeypatch):
    missing_fixture = client.post("/dev/users/no-such-fixture/salary", json={"amount": 3000})
    monkeypatch.setattr(c.bank, "accounts", lambda _user: [])
    empty_accounts = client.post("/dev/users/alice/salary", json={"amount": 3000})

    for response in (missing_fixture, empty_accounts):
        assert response.status_code == 409
        assert response.json()["detail"] == "no bank account found; connect a bank or seed sample data first"


def test_watcher_waits_for_keep_it_then_runs_on_schedule_without_the_model(c, client):
    llm = connect_with_watcher(c)
    tool_results = [m.content for m in llm.calls[-2] if m.role == "tool"]  # [-1] is the forecast wake
    assert any('"state": "preview"' in t for t in tool_results), tool_results

    (w,) = client.get("/users/alice/watchers").json()
    assert w["state"] == "preview" and w["next_run_at"] is None and w["last_result"] == "finding"
    (p,) = client.get("/users/alice/proposals?status=open").json()
    assert p["kind"] == "watcher" and p["watcher_id"] == "count-check" and p["action"] == "Turn on"
    # The card shows what turning it on gets you: the script's first result.
    assert p["preview"].endswith("payments, nothing odd")
    assert client.patch("/users/alice/watchers/count-check", json={"state": "active"}).status_code == 409

    decided = client.post(f"/users/alice/proposals/{p['id']}/decision", json={"decision": "approve"}).json()
    assert decided["status"] == "approved"
    w = client.get("/users/alice/watchers/count-check").json()
    assert w["state"] == "active" and w["next_run_at"]
    assert client.post(f"/users/alice/proposals/{p['id']}/decision", json={"decision": "approve"}).status_code == 409

    # Keeping it runs it once straight away (glance shows up now, not tomorrow), without the LLM.
    with_llm(c, ScriptedModel(steps=[]))
    assert [(m.kind, o.status) for m, o in drain(c)] == [("watch", "done")]
    assert len(client.get("/users/alice/watchers/count-check").json()["runs"]) == 2

    # The scheduled run: no LLM steps left, so any model call would fail the wake. Nothing new -> quiet.
    with_llm(c, ScriptedModel(steps=[]))
    fired = fire(c, user="alice")
    assert any("count-check" in f for f in fired)
    outcomes = drain(c)
    assert [o.status for _, o in outcomes] == ["done"]
    w = client.get("/users/alice/watchers/count-check").json()
    assert w["last_result"] == "quiet" and w["runs"][0]["summary"].endswith("nothing odd")
    assert w["next_run_at"] and w["next_run_at"] > utcnow().isoformat()  # the platform booked the next run
    acts = activity.recent(c.state, "alice", 3)
    assert acts[0]["kind"] == "watch" and acts[0]["phase"] == "done" and acts[0]["steps"][0]["label"] == "Payment count"

    g = client.get("/users/alice/glance").json()
    assert g["safe_to_spend"] == 212.0 and g["low"] == 180 and g["mood"] == "glad"


def _first_user(msgs) -> str:
    return next(m.content for m in msgs if m.role == "user")


def test_new_findings_wake_the_agent_once_and_it_proposes(c, client):
    connect_with_watcher(c)
    (p,) = client.get("/users/alice/proposals?status=open").json()
    client.post(f"/users/alice/proposals/{p['id']}/decision", json={"decision": "approve"})

    def agent(msgs):
        why = _first_user(msgs)
        if "kind=finding" not in why or any(m.role == "tool" for m in msgs):
            return answer("ok")
        txn = why.split('"txn": "')[1].split('"')[0]
        return call(
            "propose",
            title="Salary landed early",
            because="It came five days before your usual date.",
            action="Set aside €150",
            effect="I'll remind you on Friday. Nothing changes at your bank.",
            evidence=[txn],
            amount=150,
            confidence="high",
            urgency="soon",
            dedupe_key="salary-early-2026-12",
        )

    llm = with_llm(c, ScriptedModel(steps=[agent] * 10))
    inject_salary(c, "alice", 3240)
    enqueue_sync(c, "alice")
    drain(c)
    opened = client.get("/users/alice/proposals?status=open").json()
    assert [x["title"] for x in opened] == ["Salary landed early"]
    assert opened[0]["evidence"] and opened[0]["status"] == "open"
    # The amount comes with the currency of the payment behind it, so the app never guesses a symbol.
    assert opened[0]["amount"] == 150 and opened[0]["currency"] == c.bank.accounts("alice")[0].currency
    inbox = client.get("/users/alice/inbox").json()
    assert any(i["data"].get("proposal_id") == opened[0]["id"] for i in inbox)  # high + soon -> notified
    finding_wakes = {_first_user(m) for m in llm.calls if "kind=finding" in _first_user(m)}
    assert len(finding_wakes) == 1

    # Same data again: same finding key, so the agent is not woken.
    before = len(llm.calls)
    client.post("/dev/users/alice/watchers/count-check/run")
    drain(c)
    assert len(llm.calls) == before
    assert loop.watchers(c).get("alice", "count-check").last_result == "quiet"


def test_a_failing_script_is_retried_then_marked_broken_and_the_agent_asked_to_fix_it(c, client):
    connect_with_watcher(c)
    (p,) = client.get("/users/alice/proposals?status=open").json()
    client.post(f"/users/alice/proposals/{p['id']}/decision", json={"decision": "approve"})
    drain(c)  # keeping it runs it once
    home = loop.watchers(c)
    # break the script on the machine
    from myner.core.machine import UserMachine

    m = UserMachine("alice", c.machines, c.blobs, lambda: {})
    m.session().write_file("tools/count.py", BROKEN_SCRIPT.encode())
    m.save()
    m.close()

    llm = with_llm(c, ScriptedModel(steps=[answer("I'll fix it.")]))
    client.post("/dev/users/alice/watchers/count-check/run")
    drain(c)
    assert home.get("alice", "count-check").state == "active"
    assert home.get("alice", "count-check").last_result == "error"
    client.post("/dev/users/alice/watchers/count-check/run")
    drain(c)
    w = home.get("alice", "count-check")
    assert w.state == "broken"
    finding_prompt = next(m.content for m in llm.calls[-1] if m.role == "user")
    assert "broken" in finding_prompt and "exit 3" in finding_prompt


def test_open_proposals_are_capped_at_three_and_the_queue_is_promoted():
    from myner.adapters.memory import MemoryStateStore

    store = ProposalStore(MemoryStateStore())

    def make(title, urgency="soon", amount=None):
        return Proposal(title=title, because="b", action="a", effect="e", urgency=urgency, amount=amount)

    for i in range(3):
        store.add("u", make(f"p{i}"))
    q1 = store.add("u", make("small", "whenever", 5))
    assert q1.status == "queued"
    q2 = store.add("u", make("urgent", "now", 50))  # more valuable than any open card: it jumps the queue
    assert q2.status == "open" and len(store.open("u")) == 3
    bumped = [p for p in store.list("u", "queued") if p.title != "small"]
    assert len(bumped) == 1 and bumped[0].title.startswith("p")
    first = next(p for p in store.open("u") if p.title != "urgent")
    store.decide("u", first.id, "not_now")
    titles = [p.title for p in store.open("u")]
    assert bumped[0].title in titles and "small" not in titles  # most valuable queued one is promoted
    with pytest.raises(Conflict):
        store.decide("u", first.id, "approve")
    dup = make("dup")
    dup.dedupe_key = "k"
    store.add("u", dup)
    again = make("dup again")
    again.dedupe_key = "k"
    with pytest.raises(Conflict):
        store.add("u", again)
    # expiry
    late = make("late")
    late.expires_at = (utcnow() - timedelta(minutes=1)).isoformat()
    store._put("u", late.model_copy(update={"status": "open"}))
    assert store.get("u", late.id) and store.list("u", "open")
    assert store.get("u", late.id).status == "expired"


def test_propose_needs_real_receipts_and_is_not_for_chat(c, client):
    connect_with_watcher(c)
    llm = with_llm(
        c,
        ScriptedModel(
            steps=[
                call("propose", title="x", because="y", action="z", effect="e", dedupe_key="k1"),
                call("propose", title="x", because="y", action="z", effect="e", evidence=["nope"], dedupe_key="k2"),
                answer("done"),
            ]
        ),
    )
    client.post("/dev/users/alice/salary", json={"amount": 3000})
    drain(c)
    results = [m.content for m in llm.calls[-1] if m.role == "tool"]
    assert any("needs evidence" in r for r in results) and any("unknown transaction ids" in r for r in results)

    # A button label too long for a phone button goes back to the model instead of being cut off in the app.
    wordy = with_llm(
        c,
        ScriptedModel(
            steps=[
                call(
                    "propose",
                    title="x",
                    because="y",
                    action="Remind me to check it again",
                    effect="e",
                    kind="question",
                    dedupe_key="k4",
                ),
                answer("done"),
            ]
        ),
    )
    client.post("/dev/users/alice/salary", json={"amount": 3000})
    drain(c)
    sent_back = [m.content for m in wordy.calls[-1] if m.role != "user"]
    assert any("18" in r and "action" in r for r in sent_back), sent_back
    assert not any(p["action"].startswith("Remind me to") for p in client.get("/users/alice/proposals").json())

    chat = with_llm(
        c,
        ScriptedModel(
            steps=[
                call("propose", title="x", because="y", action="z", effect="e", kind="question", dedupe_key="k3"),
                answer("ok"),
            ]
        ),
    )
    before = len(client.get("/users/alice/proposals").json())
    client.post("/users/alice/chat", json={"message": "hi"})
    drain(c)
    # Chat isn't offered propose at all (Otis just asks), so a call to it makes no card.
    assert len(client.get("/users/alice/proposals").json()) == before and chat.calls


def test_paused_users_are_left_alone(c, client):
    connect_with_watcher(c)
    (p,) = client.get("/users/alice/proposals?status=open").json()
    client.post(f"/users/alice/proposals/{p['id']}/decision", json={"decision": "approve"})
    drain(c)  # keeping it runs it once
    client.patch("/users/alice/settings", json={"paused": True})
    with_llm(c, ScriptedModel(steps=[]))
    fire(c, user="alice")
    outcomes = drain(c)
    assert [o.detail for _, o in outcomes] == ["paused by the user"]
    assert loop.watchers(c).get("alice", "count-check").next_run_at  # still booked
    g = client.get("/users/alice/glance").json()
    assert g["mood"] == "sleeping" and g["safe_to_spend"] is None and g["paused"] is True


def test_glance_is_range_checked_and_goes_stale(c):
    gs = GlanceStore(c.state)
    with pytest.raises(ValueError):
        gs.save_forecast("alice", GlanceIn(safe_to_spend=500, low=10, high=20), "t")
    gs.save_forecast("alice", GlanceIn(safe_to_spend=100), "t")
    assert gs.forecast("alice")["low"] == 100
    item = c.state.get("user#alice", "glance")
    item["computed_at"] = (utcnow() - timedelta(hours=40)).isoformat()
    c.state.put(item)
    assert gs.forecast("alice") is None


def test_public_base_url_overrides_the_request_url(c, client):
    c.settings.public_base_url = "https://otis.example/"
    start = client.post("/users/alice/sources/connect", json={"bank": "ing"}).json()
    assert start["auth_url"].startswith("https://otis.example/mock-bank/consent?session=")


def test_connect_flow_with_the_mock_bank(c, client):
    with_llm(c, ScriptedModel(steps=[answer("Hello!")]))
    assert client.get("/users/alice/sources").json() == []
    banks = client.get("/banks?country=NL").json()
    assert banks[0]["id"] == "ing" and banks[0]["popular"]
    start = client.post("/users/alice/sources/connect", json={"bank": "ing"}).json()
    # The consent link uses the URL the app reached us at (behind API Gateway: the execute-api URL).
    assert start["auth_url"].startswith("http://testserver/mock-bank/consent?session=")
    sid = start["session_id"]
    assert client.post("/users/alice/sources/callback", json={"session_id": sid}).status_code == 409
    page = client.get(f"/mock-bank/consent?session={sid}")
    assert page.status_code == 200 and "Approve" in page.text and "No payments" in page.text
    r = client.get(f"/mock-bank/approve?session={sid}", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == f"otis://connected?session={sid}"
    src = client.post("/users/alice/sources/callback", json={"session_id": sid}).json()
    assert src["status"] == "active" and src["accounts"] and len(src["accounts"][0]["iban_last4"]) == 4
    drain(c)
    (listed,) = client.get("/users/alice/sources").json()
    assert listed["last_synced_at"]
    assert c.state.get("user#alice", "recap-sched")  # the weekly recap is booked
    assert any(a["reason"] == "bank.connected" for a in activity.recent(c.state, "alice", 5))
    # The scripted agent wrote no story, so the platform's plain first look stands in.
    story = client.get("/users/alice/stories/latest?kind=first_look").json()
    assert story["kind"] == "first_look" and story["cards"][0]["headline"] == "Your next payday"
    # It ends with what Otis now believes, so the user can correct it before he builds on it.
    noticed = {n["label"]: n["value"] for n in story["noticed"]}
    assert noticed["Payday"] == "around the 10th" and noticed["City Flats Ltd"] == "€1,100.00 a month"

    previous = SourceStore(c.state).get("alice", listed["id"])
    assert previous
    SourceStore(c.state).put(
        "alice", previous.model_copy(update={"valid_until": (date.today() - timedelta(days=1)).isoformat()})
    )
    (listed,) = client.get("/users/alice/sources").json()
    assert listed["status"] == "expired"

    start = client.post("/users/alice/sources/connect", json={"bank": "ing"}).json()
    sid = start["session_id"]
    client.get(f"/mock-bank/approve?session={sid}", follow_redirects=False)
    renewed = client.post("/users/alice/sources/callback", json={"session_id": sid}).json()
    assert renewed["id"] == listed["id"]
    assert renewed["connected_at"] == listed["connected_at"]
    assert renewed["last_synced_at"] == listed["last_synced_at"]
    assert renewed["valid_until"] > listed["valid_until"]


def test_first_story_and_recap(c, client):
    connect_with_watcher(c)
    (p,) = client.get("/users/alice/proposals?status=open").json()
    with_llm(
        c,
        ScriptedModel(
            steps=[
                call(
                    "tell_story",
                    kind="recap",
                    title="Your week",
                    cards=[{"headline": "You spent", "number": "€318", "caption": "about €40 less than usual"}],
                    proposal_id=p["id"],
                ),
                answer("Recap written."),
            ]
        ),
    )
    assert client.get("/users/alice/stories/latest?kind=recap").status_code == 404
    client.post("/dev/users/alice/recap")
    drain(c)
    story = client.get("/users/alice/stories/latest?kind=recap").json()
    assert story["cards"][0]["number"] == "€318" and story["proposal_id"] == p["id"] and not story["seen"]
    assert client.post(f"/users/alice/stories/{story['id']}/seen").status_code == 204
    assert client.get("/users/alice/stories/latest?kind=recap").json()["seen"]
    assert any(i["template"] == "summary" for i in client.get("/users/alice/inbox").json())


def test_onboarding_profile_is_saved_once_and_validated(c, client):
    profile = {
        "name": "  Sam  ",
        "age_group": "25-34",
        "current_situation": "Early Career Professional",
        "spending_habits": "I try to budget but often exceed it",
        "financial_goals": ["Build an emergency fund", "Save for a home"],
        "app_values": ["Find ways to save money", "Track subscriptions", "Investment guidance"],
    }
    assert client.get("/users/alice/onboarding-profile").status_code == 404

    saved = client.put("/users/alice/onboarding-profile", json=profile)
    assert saved.status_code == 200
    assert saved.json()["name"] == "Sam"
    completed_at = saved.json()["completed_at"]
    assert client.get("/users/alice/onboarding-profile").json() == saved.json()

    again = client.put("/users/alice/onboarding-profile", json=profile)
    assert again.json()["completed_at"] == completed_at

    invalid = {**profile, "name": " \n "}
    assert client.put("/users/alice/onboarding-profile", json=invalid).status_code == 422
    invalid = {**profile, "financial_goals": ["Save for a home", "Save for a home"]}
    assert client.put("/users/alice/onboarding-profile", json=invalid).status_code == 422
    invalid = {
        **profile,
        "app_values": ["Find ways to save money", "Track subscriptions", "Investment guidance", "More"],
    }
    assert client.put("/users/alice/onboarding-profile", json=invalid).status_code == 422


def test_onboarding_profile_needs_only_the_three_questions_the_app_asks(c, client):
    """The app asks name, goals and what matters; age, situation and habits are optional now."""
    short = {"name": "Dani", "financial_goals": ["Travel more"], "app_values": ["Track subscriptions"]}
    saved = client.put("/users/bob/onboarding-profile", json=short)
    assert saved.status_code == 200
    assert saved.json()["age_group"] is None and saved.json()["app_values"] == ["Track subscriptions"]


def test_finishing_onboarding_wakes_otis_to_remember_the_answers(c, client):
    profile = {
        "name": "Alice",
        "age_group": "25-34",
        "current_situation": "Early Career Professional",
        "spending_habits": "I try to budget but often exceed it",
        "biggest_challenge": ["Saving money"],
        "financial_goals": ["Build an emergency fund"],
        "app_values": ["Find ways to save money"],
    }
    llm = with_llm(
        c,
        ScriptedModel(
            steps=[
                call("memory", command="view", path="/memories"),
                call(
                    "memory",
                    command="create",
                    path="/memories/goals.md",
                    description="What the user wants to reach",
                    file_text="- Build an emergency fund (said in onboarding, 5 Dec 2026)",
                ),
                answer("Saved your goals."),
            ]
        ),
    )
    assert client.put("/users/alice/onboarding-profile", json=profile).status_code == 200
    ran = drain(c)
    assert [(m.kind, o.status) for m, o in ran] == [("onboarding", "done")]
    assert ran[0][0].payload["financial_goals"] == ["Build an emergency fund"]
    # Only the memory tool, the plan and the answers; and the run may write the user's topics.
    assert set(llm.tools[0]) == {"memory"}
    context = next(m.content for m in llm.calls[0] if m.role == "user")
    assert "Onboarding: the user just answered" in context and "Build an emergency fund" in context
    assert [t["path"] for t in client.get("/users/alice/memory").json()["topics"]] == ["/memories/goals.md"]

    # The same answers again: nothing new to remember, so no wake. Changed answers wake Otis again.
    assert client.put("/users/alice/onboarding-profile", json=profile).status_code == 200
    assert drain(c) == []
    changed = {**profile, "financial_goals": ["Save for a home"]}
    with_llm(c, ScriptedModel(steps=[answer("Updated.")]))
    assert client.put("/users/alice/onboarding-profile", json=changed).status_code == 200
    assert [m.kind for m, _ in drain(c)] == ["onboarding"]


def test_onboarding_profile_is_removed_by_dev_reset(client):
    profile = {
        "name": "Sam",
        "age_group": "25-34",
        "current_situation": "Student",
        "spending_habits": "I actively manage my finances",
        "financial_goals": ["Build an emergency fund"],
        "app_values": ["Find ways to save money"],
    }
    assert client.put("/users/alice/onboarding-profile", json=profile).status_code == 200
    assert client.post("/dev/users/alice/reset").status_code == 204
    assert client.get("/users/alice/onboarding-profile").status_code == 404


def test_legacy_onboarding_profile_is_migrated(c, client):
    c.state.put(
        {
            "pk": "user#alice",
            "sk": "onboarding-profile",
            "age_group": "25-34",
            "current_situation": "Student",
            "spending_habits": "I actively manage my finances",
            "biggest_challenge": "Saving money",
            "financial_goals": ["Build an emergency fund"],
            "overspending_triggers": ["Weekends"],
            "purchase_decisions": "I research before buying",
            "app_values": ["Track subscriptions"],
            "completed_at": "2026-12-05T10:00:00+00:00",
        }
    )
    response = client.get("/users/alice/onboarding-profile")
    assert response.status_code == 200
    assert response.json()["name"] is None
    assert "biggest_challenge" not in response.json()
    assert "overspending_triggers" not in response.json()
    assert "purchase_decisions" not in response.json()


def test_never_slows_the_watcher_and_tells_the_agent(c, client):
    connect_with_watcher(c)
    (wp,) = client.get("/users/alice/proposals?status=open").json()
    client.post(f"/users/alice/proposals/{wp['id']}/decision", json={"decision": "approve"})
    p = ProposalStore(c.state).add(
        "alice",
        Proposal(title="Gym up €5", because="b", action="Show terms", effect="e", watcher_id="count-check"),
    )
    llm = with_llm(c, ScriptedModel(steps=[answer("Noted, I won't raise it again.")]))
    client.post(f"/users/alice/proposals/{p.id}/decision", json={"decision": "never"})
    drain(c)
    assert loop.watchers(c).get("alice", "count-check").frequency == "less"
    why = next(m.content for m in llm.calls[-1] if m.role == "user")
    assert "kind=decision" in why and "Gym up" in why


def test_settings_and_reset(c, client):
    assert client.get("/users/alice/settings").json()["frequency"] == "weekly"
    assert client.patch("/users/alice/settings", json={"frequency": "urgent", "tone": "direct"}).json() == {
        "frequency": "urgent",
        "paused": False,
        "lock_screen_amounts": False,
        "tone": "direct",
        "timezone": "UTC",
    }
    connect_with_watcher(c)
    assert client.get("/users/alice/watchers").json()
    assert client.post("/dev/users/alice/reset").status_code == 204
    assert client.get("/users/alice/watchers").json() == []
    assert client.get("/users/alice/proposals").json() == []
    assert client.get("/users/alice/sources").json() == []
    assert SettingsStore(c.state).get("alice").frequency == "weekly"
    assert not [r for r in c.state.query("schedules", "") if r.get("user_id") == "alice"]


def test_price_rise_demo_trigger_raises_the_biggest_monthly_charge(c, client):
    assert client.post("/dev/users/alice/price-rise").status_code == 409  # nothing synced yet
    connect_with_watcher(c)
    with_llm(c, ScriptedModel(steps=[answer("ok")] * 5))
    r = client.post("/dev/users/alice/price-rise").json()
    assert r["counterparty"] == "FitLife Gym" and r["amount"] == -44.0  # a subscription, not the power bill
    drain(c)
    co = c.agent_dbs.checkout("alice")
    try:
        conn = co.connect()
        rows = conn.execute(
            "SELECT amount FROM bank_transactions WHERE counterparty = ? ORDER BY booking_date DESC LIMIT 2",
            (r["counterparty"],),
        ).fetchall()
        conn.close()
    finally:
        c.agent_dbs.release(co)
    assert rows[0][0] == r["amount"] and round(rows[1][0] - rows[0][0], 2) == 5.0


def test_otis_may_not_ask_for_more_data_unless_a_kept_watcher_needs_it(c, client):
    connect_with_watcher(c)
    (p,) = client.get("/users/alice/proposals?status=open").json()
    client.post(f"/users/alice/proposals/{p['id']}/decision", json={"decision": "approve"})
    drain(c)
    ask = dict(
        title="Connect your savings account",
        because="I could see more of your money.",
        action="Connect it",
        effect="I'd read it too. Nothing changes at your bank.",
        kind="question",
        dedupe_key="more-data",
    )

    def agent(msgs):
        if "kind=finding" not in _first_user(msgs) or any(m.role == "tool" for m in msgs):
            return answer("ok")
        return call("propose", **ask)

    llm = with_llm(c, ScriptedModel(steps=[agent] * 10))
    inject_salary(c, "alice", 3240)
    enqueue_sync(c, "alice")
    drain(c)
    results = [m.content for msgs in llm.calls for m in msgs if m.role == "tool"]
    assert any("don't ask for more data" in r for r in results), results
    assert client.get("/users/alice/proposals?status=open").json() == []

    # With a kept watcher that needs it, named and explained, the question is allowed.
    ask.update(watcher_id="count-check", dedupe_key="more-data-2")
    llm = with_llm(c, ScriptedModel(steps=[agent] * 10))
    inject_salary(c, "alice", 3260)
    enqueue_sync(c, "alice")
    drain(c)
    assert [x["title"] for x in client.get("/users/alice/proposals?status=open").json()] == [ask["title"]]


def test_a_valuable_card_jumps_the_queue_but_never_bumps_a_watcher_card():
    from myner.adapters.memory import MemoryStateStore

    store = ProposalStore(MemoryStateStore())

    def make(title, kind="action", urgency="whenever", confidence="medium", amount=None):
        return Proposal(
            title=title,
            because="b",
            action="a",
            effect="e",
            kind=kind,
            urgency=urgency,
            confidence=confidence,
            amount=amount,
            watcher_id=title if kind == "watcher" else None,
        )

    # The first look leaves two watcher cards and a question open, as on real data; then a fee turns up.
    store.add("u", make("Safe to spend", "watcher", confidence="high"))
    store.add("u", make("Subscription check", "watcher", confidence="high"))
    store.add("u", make("What are these moves?", "question", amount=2_940_670))
    fee = store.add("u", make("Card fee every month", urgency="soon", confidence="high", amount=1196))
    assert fee.status == "open"
    assert {p.title for p in store.open("u")} == {"Safe to spend", "Subscription check", "Card fee every month"}
    assert [p.title for p in store.list("u", "queued")] == ["What are these moves?"]
    # A still more urgent card bumps the fee, never one of the watcher cards.
    urgent = store.add("u", make("Overdraft tomorrow", urgency="now", confidence="high", amount=5000))
    assert urgent.status == "open" and store.get("u", fee.id).status == "queued"
    assert {p.title for p in store.open("u")} == {"Safe to spend", "Subscription check", "Overdraft tomorrow"}
    # A weaker card waits.
    assert store.add("u", make("Tiny tip", confidence="low")).status == "queued"
    # Only watcher cards open: nothing to bump, so even an urgent card waits.
    only = ProposalStore(MemoryStateStore())
    for name in ("w1", "w2", "w3"):
        only.add("u", make(name, "watcher"))
    assert only.add("u", make("Urgent", urgency="now", confidence="high", amount=1)).status == "queued"


def test_run_now_runs_an_automation_that_is_on_and_logs_who_started_it(c, client):
    connect_with_watcher(c)
    # Not on yet: Run now is refused until the user turns it on.
    assert client.post("/users/alice/watchers/count-check/run").status_code == 409
    (p,) = client.get("/users/alice/proposals?status=open").json()
    client.post(f"/users/alice/proposals/{p['id']}/decision", json={"decision": "approve"})
    drain(c)  # turning it on runs it once
    # It just ran, so a second tap right away is turned down instead of queuing another run.
    assert client.post("/users/alice/watchers/count-check/run").status_code == 429

    ws = loop.watchers(c)
    w = ws.get("alice", "count-check")
    w.last_run_at = (utcnow() - timedelta(minutes=5)).isoformat()
    ws.put("alice", w)
    planned = w.next_run_at
    assert client.post("/users/alice/watchers/count-check/run").status_code == 202
    drain(c)
    after = client.get("/users/alice/watchers/count-check").json()
    assert after["runs"][0]["trigger"] == "manual"
    assert after["next_run_at"] == planned  # the schedule stays as it was
    assert ws.get("alice", "count-check").last_event_run_at is None  # not counted against "less often"
    assert client.post("/users/alice/watchers/nope/run").status_code == 404


def test_first_look_ends_at_the_story_and_the_forecast_runs_next(c, client):
    """The waiting user gets the story as soon as it's told; the forecast is built in its own wake."""
    long_value = "€1,100 on the 1st of every month, by transfer"
    llm = with_llm(
        c,
        ScriptedModel(
            steps=[
                call(
                    "tell_story",
                    kind="first_look",
                    title="First look",
                    cards=[{"headline": "Your rent " + "is due " * 20, "number": "€1,100", "lines": []}],
                    noticed=[{"label": "Rent", "value": long_value}],
                ),
                answer("Forecast built."),
            ]
        ),
    )
    enqueue_sync(c, "alice")
    outcomes = drain(c)
    assert [(m.reason, o.detail) for m, o in outcomes[1:]] == [
        ("bank.connected", "story"),
        ("first_look.forecast", "answer"),
    ]
    assert len(llm.calls) == 2 and "## Forecast" in llm.calls[1][1].content
    story = client.get("/users/alice/stories/latest?kind=first_look").json()
    # Over-long text is trimmed at a word, not refused.
    assert len(story["cards"][0]["headline"]) <= 90 and story["cards"][0]["headline"].endswith("…")
    (rent,) = story["noticed"]
    assert len(rent["value"]) <= 30 and rent["value"].startswith("€1,100 on the 1st")


def test_data_brief_names_recurring_charges_and_payday(c):
    with_llm(c, ScriptedModel(steps=[answer("ok"), answer("ok")]))
    enqueue_sync(c, "alice")
    drain(c)
    co = c.agent_dbs.checkout("alice")
    try:
        brief = insights.data_brief(co.connect(), today=date.today())
    finally:
        c.agent_dbs.release(co)
    assert "Likely recurring charges in" in brief and "Sum of these per month" in brief
    assert "Likely payday: day " in brief and "Balances:" in brief
