"""The demo-account eval, offline: the anonymised fixture loads whole, and the first-look grader passes the story
we agreed for the demo and fails the mistakes seen on the real data. No LLM, no keys."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest

from evals import graders
from evals.world import DEMO_USER, EVAL_FIXTURES, Outcome, canned_model, run_first_look
from myner.adapters.memory import MemoryBlobStore
from myner.bank.fixture import FixtureBank
from myner.core import insights, tools
from myner.models import WakeMessage

TODAY = date(2026, 12, 6)


def test_demo_fixture_loads_whole_and_stays_positive():
    bank = FixtureBank(EVAL_FIXTURES, MemoryBlobStore(), today=TODAY)
    accounts = bank.accounts(DEMO_USER)
    rows = [t for a in accounts for t in bank.transactions(DEMO_USER, a.id, TODAY - timedelta(days=200))]
    assert len(rows) == 334
    assert all(a.balance > 0 for a in accounts)
    # The facts the eval grades on survived anonymisation exactly (public prices).
    pass_charges = [t.amount for t in rows if t.counterparty == "budapestgo App"]
    assert -9450 in pass_charges and pass_charges.count(-18900) == 4


def outcome(story: dict, proposals=(), facts=None, seconds=20.0) -> Outcome:
    start = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)
    trace = {
        "reason": "bank.connected",
        "started_at": start.isoformat(),
        "updated_at": (start + timedelta(seconds=seconds)).isoformat(),
        "events": [{"type": "tool", "tool": "tell_story", "args": {"real": json.dumps(story)}}],
    }
    return Outcome(
        scenario="demo_account",
        trigger="first_look",
        seconds=seconds,
        wakes=[],
        traces=[trace],
        proposals=list(proposals),
        inbox=[],
        facts=facts or {"recurring": [1, 2, 3], "recurring_total": 27289},
    )


GOOD_STORY = {
    "cards": [
        {
            "headline": "Your regular payments",
            "number": "27,289 HUF",
            "lines": [
                {"label": "budapestgo pass", "value": "18,900 HUF"},
                {"label": "one mobile", "value": "7,990 HUF"},
                {"label": "apple.com", "value": "399 HUF"},
            ],
        },
        {
            "headline": "Your pass doubled in August",
            "number": "9,450 HUF a month",
            "caption": "You had the 9,450 pass before. Still leaving Pest county often? Preply stopped in September.",
        },
    ]
}


def failed(checks, *, required_only: bool = False) -> set[str]:
    return {ch.name for ch in checks if not ch.passed and (ch.required or not required_only)}


def test_first_look_grader_passes_the_agreed_story():
    assert failed(graders.grade_first_look(outcome(GOOD_STORY))) == set()
    # Saying there's no salary here is right, not a payday claim.
    story = json.loads(json.dumps(GOOD_STORY))
    story["noticed"] = [{"label": "Salary", "value": "not in this account"}]
    story["cards"][1]["caption"] += " Money comes in as top-ups rather than a salary. Your salary doesn't land here."
    assert failed(graders.grade_first_look(outcome(story))) == set()


def test_first_look_grader_catches_the_mistakes_seen_on_real_data():
    story = json.loads(json.dumps(GOOD_STORY))
    story["cards"][0]["lines"].append({"label": "Dm 144 Mester", "value": "2,050 HUF"})  # a drugstore
    story["cards"][1].update(number="+120 HUF", caption="Your money comes in on the 15th.")  # a top-up isn't pay
    forecast = {"title": "Safe-to-spend forecast", "watcher_id": "forecast", "because": "", "action": "Turn on"}
    checks = graders.grade_first_look(outcome(story, [forecast], {"recurring_total": 22029}, seconds=84))
    assert {"no_false_regular_payments", "no_payday_claim", "story_matches_reveal", "first_look_in_time"} <= failed(
        checks, required_only=True
    )
    assert {"points_out_pass_switch", "notes_stopped_subscription", "first_look_fast"} <= failed(checks)


# ---------- what the platform shows on a topped-up account (the fixes the eval found) ----------


def test_topped_up_account_has_no_payday_and_no_forecast_run():
    c, o = run_first_look([canned_model()])
    assert o.facts["payday"] is None  # top-ups and friends paying back aren't pay
    assert [w["reason"] for w in o.wakes] == ["manual sync", "bank.connected"]  # no first_look.forecast
    co = c.agent_dbs.checkout(DEMO_USER)
    conn = co.connect()
    try:
        brief = insights.data_brief(conn)
    finally:
        conn.close()
        c.agent_dbs.release(co)
    assert "Likely payday: none" in brief and "was 9450.00" in brief  # the pass switch, from her own history


def test_reveal_lists_regular_payments_not_shops_or_single_tickets():
    _, o = run_first_look([canned_model()])
    names = {r["counterparty"] for r in o.facts["recurring"]}
    assert {"budapestgo App", "one", "apple.com/bill"} <= names
    assert not names & {"mav-Start", "Dm 144 Mester", "Lidl Hu 335 Budapest", "Burger Vision - 2k"}
    assert not any(n.startswith(("Grocery", "Takeaway", "Shop", "Bistro")) for n in names)


def test_first_look_stops_scripts_and_queries_after_the_budget():
    wake = WakeMessage(user_id=DEMO_USER, kind="event", reason="bank.connected")
    ctx = SimpleNamespace(wake=wake, machine_calls=tools.FIRST_LOOK_MACHINE_CALLS)
    with pytest.raises(tools.ToolError, match="Out of time"):
        tools.edit_file(ctx, tools.EditFileArgs(command="create", path="tools/x.py", file_text="print(1)"))
    with pytest.raises(tools.ToolError, match="Out of time"):  # patching the script through shell counts too
        tools.shell(ctx, tools.ShellArgs(command="python patch.py"))


def test_reveal_counts_a_monthly_transfer_with_small_extras_as_regular():
    _, o = run_first_look([canned_model()])
    big = [r for r in o.facts["recurring"] if r["amount"] > 100_000]
    assert len(big) == 1  # the rent-like monthly payment to one person, despite small extras to them
