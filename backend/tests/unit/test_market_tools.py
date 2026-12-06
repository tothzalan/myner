"""Unit and WakeHandler agent-loop tests for the 3 market comparison platform tools."""

from __future__ import annotations

import json

import pytest

from myner.core import activity, market_data, tools
from myner.core.machine import UserMachine, readonly_copy
from myner.core.tools import ToolContext
from myner.core.wake import WakeHandler
from myner.llm.pseudonymise import Pseudonymiser
from myner.models import WakeMessage
from tests.conftest import ScriptedModel, answer, call, with_llm


@pytest.fixture
def ctx(c):
    co = c.agent_dbs.checkout("alice")
    with co.connect() as conn:
        c.broker.sync("alice", conn)
    machine = UserMachine("alice", c.machines, c.blobs, lambda: readonly_copy(co, None))
    yield ToolContext(
        user_id="alice",
        wake=WakeMessage(user_id="alice", kind="chat", reason="test"),
        checkout=co,
        settings=c.settings,
        machine=machine,
        scheduler=c.scheduler,
        state=c.state,
        blobs=c.blobs,
        gate=c.gate,
        pseudo=Pseudonymiser(ibans=["HU42117730161111101800000000"]),
    )
    machine.close()
    c.agent_dbs.release(co)


def run(ctx: ToolContext, tool: str, **args):
    out, err = tools.execute(ctx, tool, json.dumps(args, default=str))
    return json.loads(out), err


def test_compare_bank_account_fees_tool(ctx: ToolContext):
    res, err = run(
        ctx,
        "compare_bank_account_fees",
        age=32,
        monthly_net_salary_huf=580_000,
        monthly_card_spending_huf=220_000,
        current_monthly_bank_fee_huf=3_500,
    )
    assert not err, res
    assert res["matched_profile_slug"] == "digitalis-fizetesi-szokasokkal-rendelkezo-ugyfelek-koltsege"
    assert res["cheapest_package"]["annual_fee_huf"] == 0
    assert res["estimated_annual_savings_huf"] == 42_000
    assert res["is_overpaying"] is True

    bad, bad_err = run(
        ctx,
        "compare_bank_account_fees",
        age=0,
        monthly_net_salary_huf=500_000,
        monthly_card_spending_huf=100_000,
    )
    assert bad_err and bad["error"] == "invalid arguments"


@pytest.mark.parametrize(
    ("pref", "expected_profile", "expected_cheapest"),
    [
        ("unlimited_call", "unlimited_talk", 7_843),
        ("unlimited_data", "unlimited_data", 8_490),
        ("both", "unlimited_both", 12_343),
    ],
)
def test_compare_mobile_tariffs_tool(ctx: ToolContext, pref: str, expected_profile: str, expected_cheapest: int):
    res, err = run(ctx, "compare_mobile_tariffs", preference=pref, current_monthly_bill_huf=20_000)
    assert not err, res
    assert res["matched_profile_id"] == expected_profile
    assert res["cheapest_overall"]["avg_monthly_cost_huf"] == expected_cheapest
    assert res["monthly_savings_vs_cheapest_huf"] == 20_000 - expected_cheapest
    assert set(res["cheapest_per_provider"]) == {"One", "Yettel", "Telekom"}


def test_find_cheapest_eu_subscription_country_tool(ctx: ToolContext):
    res, err = run(
        ctx,
        "find_cheapest_eu_subscription_country",
        subscriptions=["Spotify", "YouTube Premium", "Netflix", "NonExistentApp"],
    )
    assert not err, res
    assert res["region"] == "EU/EEA"
    assert res["baseline_country"] == "Hungary"
    assert res["best_country"] == "Romania"
    assert res["best_country_code"] == "RO"
    assert res["unmatched_subscriptions"] == ["NonExistentApp"]
    assert res["baseline_monthly_total_huf"] == 9_080
    assert res["monthly_savings_usd"] == pytest.approx(4.09, abs=0.01)

    none_matched, none_err = run(ctx, "find_cheapest_eu_subscription_country", subscriptions=["TotallyUnknown"])
    assert none_err and "no subscriptions matched" in none_matched["error"]


def test_bundled_fixtures_fallback_works_standalone(ctx: ToolContext):
    bundled_dir = ctx.settings.fixtures_dir / "market"
    ctx.settings.market_data_dir = bundled_dir
    res, err = run(ctx, "compare_mobile_tariffs", preference="both", current_monthly_bill_huf=18_000)
    assert not err and res["cheapest_overall"]["plan_name"] == "Tarifa L"
    assert market_data.resolve_market_data_dir(ctx.settings) == bundled_dir


def test_agent_wake_calls_all_three_market_platform_tools(c):
    llm = with_llm(
        c,
        ScriptedModel(
            steps=[
                call(
                    "compare_bank_account_fees",
                    age=32,
                    monthly_net_salary_huf=580_000,
                    monthly_card_spending_huf=220_000,
                    current_monthly_bank_fee_huf=3_500,
                ),
                call("compare_mobile_tariffs", preference="both", current_monthly_bill_huf=21_000),
                call(
                    "find_cheapest_eu_subscription_country",
                    subscriptions=["Spotify", "YouTube Premium", "Netflix"],
                ),
                answer(
                    "You can save 42,000 Ft/year with a CIB package, 8,657 Ft/month on mobile with Tarifa L, "
                    "and $4.09/month in Romania."
                ),
            ]
        ),
    )
    msg = WakeMessage(
        user_id="bob",
        kind="chat",
        reason="user message",
        payload={"message": "Compare my bank fees, phone bill, and subscriptions."},
    )
    assert WakeHandler(c).handle(msg).status == "done"

    assert {
        "compare_bank_account_fees",
        "compare_mobile_tariffs",
        "find_cheapest_eu_subscription_country",
    } <= set(llm.tools[0])

    tool_outputs = "\n".join(m.content for m in llm.calls[-1] if m.role == "tool")
    assert "CIB_ECO" in tool_outputs
    assert "Tarifa L" in tool_outputs
    assert "Romania" in tool_outputs

    (act,) = activity.recent(c.state, "bob", 1)
    labels = [s["label"] for s in act["steps"]]
    assert labels[:3] == [
        "Comparing your bank fees with 20 Hungarian account packages",
        "Checking mobile phone plans",
        "Comparing prices of 3 subscriptions across EU countries",
    ]
    assert "Checking the numbers" in labels  # the number check on the reply is a visible step
    assert "source_url" in tool_outputs and "scraped_at" in tool_outputs  # so the answer can cite them
