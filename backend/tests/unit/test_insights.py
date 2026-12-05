"""Tests for the deterministic insights read-model and native Chart v1 / chat / proposal chart hooks."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelResponse, ToolCallPart

from myner.api import app as api
from myner.core import tools
from myner.core.machine import UserMachine, readonly_copy
from myner.core.product import GlanceIn, GlanceStore
from myner.core.tools import ToolContext
from myner.devclock import enqueue_sync
from myner.llm.pseudonymise import Pseudonymiser
from myner.models import WakeMessage
from tests.conftest import ScriptedModel, answer, with_llm
from tests.unit.test_wake_and_api import drain


@pytest.fixture
def client(c):
    api.app.dependency_overrides[api.container] = lambda: c
    with TestClient(api.app) as cl:
        yield cl
    api.app.dependency_overrides.clear()


def test_insights_empty_before_sync_and_paused_state(c, client):
    empty = client.get("/users/alice/insights").json()
    assert empty["has_data"] is False and empty["paused"] is False
    assert empty["runway"]["history"] == [] and empty["breakdown"]["categories"] == []

    client.patch("/users/alice/settings", json={"paused": True})
    paused = client.get("/users/alice/insights?period=30d").json()
    assert paused["paused"] is True and paused["period"] == "30d" and paused["has_data"] is False


def test_insights_reconciles_balance_pace_and_categories_across_periods(c, client):
    with_llm(c, ScriptedModel(steps=[answer("Connected.")]))
    enqueue_sync(c, "alice")
    drain(c)
    GlanceStore(c.state).save_forecast("alice", GlanceIn(safe_to_spend=240.0, low=190.0, high=280.0), "forecast")

    cycle = client.get("/users/alice/insights?period=cycle").json()
    assert cycle["has_data"] is True and cycle["currency"] == "EUR"
    runway = cycle["runway"]
    assert len(runway["history"]) == 14
    assert runway["history"][-1]["balance"] == runway["current_balance"]
    assert runway["safe_to_spend"] == 240.0 and runway["low"] == 190.0 and runway["high"] == 280.0
    if runway["projection"]:
        assert runway["projection"][0]["balance"] == runway["current_balance"]
        for pt in runway["projection"]:
            assert pt["low"] <= pt["balance"] <= pt["high"]

    pace = cycle["pace"]
    assert pace["bucket_kind"] == "daily_cumulative"
    assert len(pace["points"]) >= 7
    actual_pts = [p["actual"] for p in pace["points"] if p["actual"] is not None]
    assert actual_pts and actual_pts[-1] == pace["spent_so_far"]

    bd = cycle["breakdown"]
    assert bd["total_spent"] == round(bd["fixed_total"] + bd["everyday_total"], 2)
    assert bd["total_spent"] > 0
    assert 1 <= len(bd["categories"]) <= 6
    assert abs(sum(s["amount"] for s in bd["categories"]) - bd["total_spent"]) < 0.05
    assert all(s["top_merchants"] for s in bd["categories"])

    # 30d and 90d modes
    d30 = client.get("/users/alice/insights?period=30d").json()
    assert d30["pace"]["bucket_kind"] == "daily_cumulative" and len(d30["pace"]["points"]) == 30

    d90 = client.get("/users/alice/insights?period=90d").json()
    assert d90["pace"]["bucket_kind"] == "weekly" and 1 <= len(d90["pace"]["points"]) <= 12

    # ensure_first_look also saved the fallback subscriptions dashboard
    dashboards = client.get("/users/alice/dashboards").json()
    assert any(d["name"] == "subscriptions" for d in dashboards)
    sub_spec = client.get("/users/alice/dashboards/subscriptions").json()
    assert sub_spec["$schema"] == "https://myner.app/schema/chart/v1.json"
    assert sub_spec["template"] == "bar" and sub_spec["points"]


def test_chart_v1_validation_and_chat_inline_tag(c, client):
    co = c.agent_dbs.checkout("alice")
    with co.connect() as conn:
        c.broker.sync("alice", conn)
    c.agent_dbs.commit(co)
    machine = UserMachine("alice", c.machines, c.blobs, lambda: readonly_copy(co, None))
    ctx = ToolContext(
        user_id="alice",
        wake=WakeMessage(user_id="alice", kind="chat", reason="test"),
        checkout=co,
        settings=c.settings,
        machine=machine,
        scheduler=c.scheduler,
        state=c.state,
        blobs=c.blobs,
        gate=c.gate,
        pseudo=Pseudonymiser(),
    )
    try:
        good_spec = {
            "$schema": "https://myner.app/schema/chart/v1.json",
            "template": "comparison",
            "currency": "HUF",
            "points": [
                {"label": "Your current fee", "value": 36000, "highlight": True},
                {"label": "MNB #1 package", "value": 0, "highlight": False},
            ],
        }
        out, err = tools.execute(ctx, "save_dashboard", json.dumps({"name": "fee-comp", "title": "Fees", "spec": good_spec}))
        assert not err and json.loads(out)["saved"] == "fee-comp"
        assert ctx.saved_dashboards == ["fee-comp"]

        bad_spec = {"$schema": "https://myner.app/schema/chart/v1.json", "template": "pie", "points": []}
        out_bad, err_bad = tools.execute(
            ctx, "save_dashboard", json.dumps({"name": "bad", "title": "Bad", "spec": bad_spec})
        )
        assert err_bad and "template" in json.loads(out_bad)["error"]
    finally:
        machine.close()
        c.agent_dbs.release(co)

    # Chat wake that saves a chart gets [[chart:takeaway]] appended to the reply and chat history.
    chart_spec = {
        "$schema": "https://myner.app/schema/chart/v1.json",
        "template": "bar",
        "currency": "EUR",
        "points": [{"label": "Wolt", "value": 64.5}, {"label": "Foodora", "value": 41.0}],
    }
    with_llm(
        c,
        ScriptedModel(
            steps=[
                ModelResponse(
                    parts=[
                        ToolCallPart(
                            tool_name="save_dashboard",
                            args=json.dumps({"name": "takeaway", "title": "Takeaway spend", "spec": chart_spec}),
                        )
                    ]
                ),
                answer("Here is your takeaway spend by place."),  # an unsourced sum would go back (core/grounding.py)
            ]
        ),
    )
    client.post("/users/alice/chat", json={"message": "How much on takeaway?"})
    drain(c)
    turns = client.get("/users/alice/chats").json()
    reply = next(t["content"] for t in reversed(turns) if t["role"] == "assistant")
    assert "[[chart:takeaway]]" in reply


def _row(day, amount, payee, category="subscriptions"):
    from datetime import date as d

    from myner.core.insights import _TxnRow

    return _TxnRow(d.fromisoformat(day), amount, "HUF", payee, category)


def test_recurring_keeps_the_usual_price_and_sets_extras_and_stopped_charges_apart():
    from datetime import date as d

    from myner.core.insights import _detect_recurring_outflows

    rows = [
        # Google: 2,690 each month, plus a separate 6,900 purchase days after the November charge
        _row("2026-09-12", -2690, "Google"), _row("2026-10-12", -2690, "Google"),
        _row("2026-11-12", -2690, "Google"), _row("2026-11-14", -6900, "Google"),
        # Anthropic: last paid in August, so stopped by December
        _row("2026-06-15", -7500, "Anthropic"), _row("2026-07-15", -7500, "Anthropic"),
        _row("2026-08-15", -7500, "Anthropic"),
        # Spotify: the usual charge itself went up, a price rise
        _row("2026-09-03", -1000, "Spotify"), _row("2026-10-03", -1000, "Spotify"),
        _row("2026-11-03", -2000, "Spotify"),
    ]
    rules = {r.counterparty: r for r in _detect_recurring_outflows(rows)}
    today = d(2026, 12, 5)
    g = rules["Google"]
    assert g.amount == 2690 and [abs(x.amount) for x in g.extras] == [6900] and not g.stopped(today)
    assert rules["Anthropic"].stopped(today)
    assert rules["Spotify"].amount == 2000 and not rules["Spotify"].extras
