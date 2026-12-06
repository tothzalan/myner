"""The UX review's backend pieces: cards that carry the change in numbers, a lock-screen line that says it,
specific activity labels, charts with their real title, and the Automations header summary."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from myner.api import app as api
from myner.core import activity
from myner.core.proposals import Proposal, notification_body, yearly_impact
from tests.unit import test_tools

ctx = test_tools.ctx  # registers the `ctx` fixture (a ToolContext for alice in a chat wake)
run = test_tools.run


@pytest.fixture
def client(c):
    api.app.dependency_overrides[api.container] = lambda: c
    with TestClient(api.app) as cl:
        yield cl
    api.app.dependency_overrides.clear()


def card(**kw) -> Proposal:
    base = {"title": "Spotify raised its price", "because": "b", "action": "See plans", "effect": "e"}
    return Proposal(**{**base, **kw})


def test_a_price_change_carries_was_now_and_its_yearly_cost():
    p = card(was=1790, now=2190, period="month", currency="HUF", payee="Spotify")
    assert p.yearly_impact == 4800
    assert p.public()["was"] == 1790 and p.public()["history"] == []
    assert yearly_impact(None, 2900, "month", alternative=0) == 34800  # a fee against a free package
    assert yearly_impact(None, 2900, "month") is None  # nothing to compare with
    assert card(was=1790, now=2190, period="month", yearly_impact=5000).yearly_impact == 5000  # the agent's own


def test_the_lock_screen_line_states_the_change():
    rise = card(was=1790, now=2190, period="month", currency="HUF", payee="Spotify")
    assert notification_body(rise) == "Spotify charged 2,190 Ft, up from 1,790. That's +4,800 Ft a year."
    fee = card(now=2900, period="month", alternative=0, currency="HUF", title="You pay more in bank fees")
    assert notification_body(fee) == "You pay 2,900 Ft a month, about 34,800 Ft a year more than you need to."
    plain = card(because="Storytel renews Friday.", action="Remind me")
    assert notification_body(plain) == "Storytel renews Friday. Remind me?"


def test_activity_labels_say_what_is_being_looked_at():
    sql = "select * from bank_transactions where counterparty like '%spotify%'"
    q = json.dumps({"command": f'sqlite3 readonly/bank.db "{sql}"'})
    assert activity.tool_label("shell", q) == "Finding your Spotify charges"
    assert activity.tool_label("shell", '{"command": "sqlite3 readonly/bank.db \\"select 1\\""}') == (
        "Reading your transactions"
    )
    assert activity.tool_label("find_cheapest_eu_subscription_country", '{"subscriptions": ["Spotify"]}') == (
        "Comparing Spotify prices across EU countries"
    )
    assert activity.tool_label("check_numbers") == "Checking the numbers"


def test_sample_cards_show_the_change_and_the_fee_card_may_notify(c, client):
    client.post("/dev/users/alice/sample-data")
    cards = client.get("/users/alice/proposals").json()
    fee = next(p for p in cards if "bank fees" in p["title"])
    assert fee["title"] == "You pay more in bank fees than you need to"
    assert fee["confidence"] == "high" and fee["now"] and fee["period"] == "month" and fee["why_now"]
    assert fee["history"] and all(v > 0 for v in fee["history"])


def test_charts_keep_their_title_and_chat_charts_stay_off_your_money(ctx, client):
    spec = {
        "$schema": "https://myner.app/schema/chart/v1.json",
        "template": "bar",
        "points": [{"label": "Week 1", "value": 12000}],
    }
    _, err = run(
        ctx, "save_dashboard", name="food", title="Food by week", caption="Food = groceries + takeaway", spec=spec
    )
    assert not err
    served = client.get("/users/alice/dashboards/food").json()
    assert served["title"] == "Food by week" and served["caption"] == "Food = groceries + takeaway"
    listed = next(d for d in client.get("/users/alice/dashboards").json() if d["name"] == "food")
    assert listed["origin"] == "chat" and listed["caption"] == "Food = groceries + takeaway"


def test_watching_summary_counts_what_otis_watches(c, client):
    client.post("/dev/users/alice/sample-data")
    s = client.get("/users/alice/watching/summary").json()
    assert set(s) == {"payees", "accounts", "found_yearly", "currency"}
    assert s["payees"] >= 3 and s["accounts"] >= 1 and s["found_yearly"] >= 0


def test_propose_fills_the_charge_history_and_payee_from_the_receipts(ctx):
    import dataclasses

    from myner.models import WakeMessage

    bg = dataclasses.replace(ctx, wake=WakeMessage(user_id="alice", kind="event", reason="transactions.new"))
    conn = ctx.checkout.connect()
    try:
        who, ids = conn.execute(
            "SELECT counterparty, group_concat(id) FROM bank_transactions WHERE amount < 0 "
            "GROUP BY counterparty HAVING count(*) >= 3 LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    out, err = run(
        bg,
        "propose",
        title=f"{who} raised its price",
        because="b",
        action="See plans",
        effect="e",
        evidence=ids.split(","),
        was=10,
        now=12,
        period="month",
        why_now="Charged yesterday",
        dedupe_key="k-rise",
    )
    assert not err, out
    from myner.core.proposals import ProposalStore

    p = ProposalStore(ctx.state).get("alice", out["proposal"])
    assert p.payee == who and 1 <= len(p.history) <= 4 and all(v > 0 for v in p.history)
    assert p.yearly_impact == 24 and p.why_now == "Charged yesterday"
