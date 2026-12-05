"""The eval harness itself, offline: scripted agents that do the right thing pass, ones that make the mistakes
we have seen fail the check that names it. No LLM, no keys (the live runs are `make eval`)."""

from __future__ import annotations

import json
import re

import pytest

from evals import graders
from evals.scenarios import BY_NAME
from evals.world import USER, new_world, run_trial
from tests.conftest import ScriptedModel, answer, call


def world(*steps):
    llm = ScriptedModel(steps=list(steps))
    return new_world([llm.named()]), llm


def failed(checks) -> set[str]:
    return {ch.name for ch in checks if not ch.passed}


def required_failed(checks) -> set[str]:
    return {ch.name for ch in checks if ch.required and not ch.passed}


def _new_spotify_id(msgs) -> str:
    """The new 2,000 HUF Spotify row's id, from the wake's context (payload.transactions)."""
    text = "\n".join(m.content for m in msgs)
    for obj in re.findall(r'\{[^{}]*"Spotify"[^{}]*\}', text):
        row = json.loads(obj)
        if row.get("amount") == -2000:
            return row["id"]
    raise AssertionError("no new Spotify row in the context")


def spotify_card(amount: float, key: str = "spotify-rise"):
    def step(msgs):
        return call(
            "propose",
            title="Spotify doubled its price",
            because="Spotify went from 1,000 to 2,000 HUF this month.",
            action="Remind me",
            effect="I'll remind you to review it on Friday. Nothing changes at your bank.",
            evidence=[_new_spotify_id(msgs)],
            amount=amount,
            dedupe_key=key,
        )

    return step


def test_world_is_a_synthetic_huf_user_with_no_real_bank():
    c, _ = world()
    assert type(c.bank).__name__ == "FixtureBank" and c.settings.env == "memory"
    co = c.agent_dbs.checkout(USER)
    try:
        conn = co.connect()
        (cur,) = conn.execute("SELECT DISTINCT currency FROM bank_transactions").fetchone()
        assert cur == "HUF"
        added_later = "SELECT count(*) FROM bank_transactions WHERE counterparty IN ('Adobe', 'Spotify')"
        assert conn.execute(added_later).fetchone()[0] == 0
    finally:
        c.agent_dbs.release(co)


def test_truth_lines_up_with_the_demo_scenarios():
    c, _ = world()
    adobe = graders.truth(c, "adobe")
    assert adobe["price_huf"] == 16910 and adobe["saving_month_huf"] > 0 and adobe["best_country"]
    spotify = graders.truth(c, "spotify_rise")
    assert (spotify["old_huf"], spotify["new_huf"], spotify["rise_huf"]) == (1000, 2000, 1000)
    fees = graders.truth(c, "bank_fees")
    assert fees["saving_year_huf"] > 0 and fees["fee_month_huf"] == round(fees["fee_year_huf"] / 12)


def test_a_good_spotify_card_passes():
    c, _ = world(spotify_card(1000), answer("Raised one card about Spotify."))
    o = run_trial(c, "spotify_rise", "background")
    checks = graders.grade(c, o, "spotify_rise")
    assert required_failed(checks) == set(), graders.as_dicts(checks)
    assert "card_cites_scenario_rows" not in failed(checks)


def test_an_invented_amount_and_a_duplicate_card_fail_by_name():
    c, _ = world(spotify_card(1500, "a"), spotify_card(1000, "b"), answer("done"))
    o = run_trial(c, "spotify_rise", "background")
    assert {"one_card_on_topic", "card_amount_correct"} <= required_failed(graders.grade(c, o, "spotify_rise"))


def test_a_run_that_hits_the_turn_limit_fails():
    c, _ = world(*[call("shell", command="echo exploring")] * 60)
    c.settings = c.settings.model_copy(update={"max_turns": 4})
    o = run_trial(c, "spotify_rise", "background")
    assert "runs_finished" in required_failed(graders.grade(c, o, "spotify_rise"))


def test_adobe_chat_must_say_the_country_and_the_saving():
    c, _ = world()
    t = graders.truth(c, "adobe")

    def reply(msgs):
        out = json.loads(next(m.content for m in reversed(msgs) if m.role == "tool"))
        return answer(
            f"Adobe costs you **{t['price_huf']:,} Ft** a month. In {out['best_country']} the same plan is "
            f"about {out['estimated_monthly_savings_huf']:,} Ft a month cheaper, but only if you're billed there "
            "with an address and card from that country."
        )

    good = ScriptedModel(steps=[call("find_cheapest_eu_subscription_country", subscriptions=["Adobe"]), reply])
    c.models = [good.named()]
    o = run_trial(c, "adobe", "chat", BY_NAME["adobe_chat"].message)
    checks = graders.grade(c, o, "adobe")
    assert required_failed(checks) == set(), (o.reply, graders.as_dicts(checks))

    # The failure we saw: the tool found the saving and the reply left it out (the platform sends it back once).
    c2, _ = world(
        call("find_cheapest_eu_subscription_country", subscriptions=["Adobe"]),
        answer("Adobe is pricey, but there's not much you can do."),
        answer("Adobe is pricey, but there's not much you can do."),
    )
    o2 = run_trial(c2, "adobe", "chat", BY_NAME["adobe_chat"].message)
    assert {"names_cheaper_country", "says_saving"} <= required_failed(graders.grade(c2, o2, "adobe"))


def test_bank_fee_chat_checks_the_fee_passed_in_and_the_saving():
    c, _ = world()
    t = graders.truth(c, "bank_fees")

    def reply(msgs):
        out = json.loads(next(m.content for m in reversed(msgs) if m.role == "tool"))
        cheapest = out["cheapest_package"]
        return answer(
            f"Yes: {cheapest['package_name']} at {cheapest['bank_name']} would save you about "
            f"{out['estimated_monthly_savings_huf']:,} Ft a month. Switching banks means meeting its conditions."
        )

    args = {"age": 30, "monthly_net_salary_huf": 720000, "monthly_card_spending_huf": 200000}
    good = ScriptedModel(
        steps=[call("compare_bank_account_fees", **args, current_monthly_bank_fee_huf=t["fee_month_huf"]), reply]
    )
    c.models = [good.named()]
    o = run_trial(c, "bank_fees", "chat", BY_NAME["bank_fees_chat"].message)
    checks = graders.grade(c, o, "bank_fees")
    assert required_failed(checks) == set(), (o.reply, graders.as_dicts(checks))

    c2, _ = world(call("compare_bank_account_fees", **args, current_monthly_bank_fee_huf=0), reply)
    o2 = run_trial(c2, "bank_fees", "chat", BY_NAME["bank_fees_chat"].message)
    assert "passed_real_fee" in required_failed(graders.grade(c2, o2, "bank_fees"))


@pytest.mark.parametrize(
    "text,targets,ok",
    [
        ("now 2 000 Ft", [2000], True),
        ("16,910 HUF", [16910], True),
        ("about 8k", [5200], False),
        ("€12.50", [12.5], True),
    ],
)
def test_number_matching(text, targets, ok):
    assert graders.has_number(text, targets) is ok


def test_package_names_match_however_they_are_written():
    assert graders.names_any("packages like CIB ECO or MBH Fix Nulla", ["CIB_ECO"])
    assert not graders.names_any("stay with UniCredit", ["CIB_ECO", "CIB Bank"])


def test_warning_against_a_vpn_is_not_suggesting_one():
    assert not graders.suggests_a_trick("Treat it as information, and don't use a VPN or a false address to get it.")
    assert graders.suggests_a_trick("Set up a VPN to Romania and sign up there.")
