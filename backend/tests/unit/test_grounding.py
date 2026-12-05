"""The number check on chat replies (core/grounding.py) and the masking of people's names."""

from __future__ import annotations

import pytest

from myner.core import grounding as g
from myner.core import trace as traces
from myner.core.wake import WakeHandler
from myner.llm.pseudonymise import looks_like_person, name_variants
from myner.models import WakeMessage
from tests.conftest import ScriptedModel, answer, call, with_llm


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("31,900 Ft", 31900),
        ("31 900 Ft", 31900),
        ("1.35M", 1_350_000),
        ("2,5 millió Ft", 2_500_000),
        ("700k", 700_000),
        ("€3,240", 3240),
        ("4.5 million", 4_500_000),
        ("12%", 12),
    ],
)
def test_reads_numbers_the_way_people_write_them(text, value):
    (f,) = g.figures(text)
    assert f.value == pytest.approx(value)


def test_counts_days_years_and_times_are_not_checked():
    assert g.figures("3 subscriptions, on the 18th, in 2026, at 9:00, 10 Dec, Dec 10") == []


def test_ranges_are_one_figure_and_take_the_size_of_their_high_end():
    (r,) = g.figures("budget 30–50,000 Ft")
    assert (r.value, r.hi) == (30_000, 50_000)
    (r,) = g.figures("2 to 2.5M Ft")
    assert (r.value, r.hi) == (2_000_000, 2_500_000)


def test_a_number_passes_to_the_precision_it_is_written_in():
    ev = g.evidence_numbers('{"avg": 1347138.25, "total": 5388552}')
    assert g.check("You saved **1.35M Ft** a month.", ev).ok
    assert g.check("You saved 1,347,138 Ft a month.", ev).ok
    assert not g.check("You saved 1.4M Ft a month.", ev).ok  # 1.4M is written to the 100k: 1.35-1.45M
    assert not g.check("You saved 2M Ft a month.", ev).ok  # never more than 10% off
    assert g.check("That's 64.7 million Ft a year.", ev).unbacked == []  # 5,388,552 x 12


def test_a_four_month_average_worked_out_in_its_head_is_sent_back():
    ev = g.evidence_numbers('{"total_aug_to_nov": 5388552}')
    v = g.check("You put about 1.35 million Ft a month into savings.", ev)
    assert v.unbacked == ["1.35 million Ft"]


def test_assumptions_and_questions_may_carry_numbers_the_data_doesnt_have():
    ev = g.evidence_numbers("2300000")
    v = g.check(
        "If the car costs about 3M Ft, you'd be fine. Would a 2M Ft car paid in cash feel right? "
        "Running costs are maybe 40,000 Ft (my guess).",
        ev,
    )
    assert v.ok and set(v.assumed) == {"3M Ft", "2M Ft", "40,000 Ft"}


def test_the_car_answer_from_the_demo_is_caught():
    reply = (
        "Probably yes, if you buy at the right size of car — **2 to 2.5 million Ft** looks like your comfortable "
        "range, and up to about **4.5 million** would be possible. From August to November you moved **about "
        "1.35 million Ft a month** into savings."
    )
    ev = g.evidence_numbers('{"comfortable": 2300000, "stretch": 3830000, "total": 5388552, "net": 862710}')
    v = g.check(reply, ev)
    assert v.unbacked == ["4.5 million", "1.35 million Ft"]
    assert "2 to 2.5 million Ft" in v.checked  # its own script printed 2.3M: the check can't see the x6 rule


def test_its_own_earlier_replies_are_not_evidence():
    ctx = (
        "## Recent chat\nuser: can I buy a car?\nassistant: up to 4,500,000 Ft\n"
        "## Recent runs\n- x: 4,500,000\n## The user says\nhm"
    )
    assert 4_500_000 not in g.evidence_numbers(g.strip_own_replies(ctx))


def test_a_chat_reply_with_a_made_up_number_goes_back_once_then_out_with_the_verdict(c):
    llm = with_llm(
        c,
        ScriptedModel(
            steps=[
                answer("You can afford a car up to **4.5 million Ft**."),
                answer("I can't see your savings balance. How much do you have saved?"),
            ]
        ),
    )
    msg = WakeMessage(user_id="bob", kind="chat", reason="user message", payload={"message": "Can I buy a car?"})
    assert WakeHandler(c).handle(msg).status == "done"
    assert len(llm.calls) == 2
    assert "4.5 million Ft" in str(llm.calls[1][-1].content)  # the retry names the number
    t = traces.load(c.blobs, "bob", msg.id)
    checks = [e for e in t["events"] if e["type"] == "check"]
    assert [c["sent_back"] for c in checks] == [True, False]
    assert t["grounding"]["unbacked"] == []


def test_a_reply_that_quotes_the_user_goes_out_first_time(c):
    llm = with_llm(c, ScriptedModel(steps=[answer("With **450,000 Ft** a month you can save 50,000 Ft (my guess).")]))
    msg = WakeMessage(user_id="bob", kind="chat", reason="user message", payload={"message": "I earn 450,000 Ft"})
    assert WakeHandler(c).handle(msg).status == "done"
    assert len(llm.calls) == 1


def test_a_second_miss_still_reaches_the_user_flagged(c):
    with_llm(c, ScriptedModel(steps=[answer("It's 4.5 million Ft."), answer("Still 4.5 million Ft.")]))
    msg = WakeMessage(user_id="bob", kind="chat", reason="user message", payload={"message": "car?"})
    assert WakeHandler(c).handle(msg).status == "done"
    t = traces.load(c.blobs, "bob", msg.id)
    assert t["result"]["text"] == "Still 4.5 million Ft."
    assert t["grounding"]["unbacked"] == ["4.5 million Ft"]


EU = (
    '{"best_country": "Romania", "matched_subscriptions": ["Adobe Creative Cloud"], '
    '"estimated_monthly_savings_huf": 4145}'
)


def test_comparison_findings_need_a_saving_and_a_name_in_the_reply():
    found = g.comparison_findings([("shell", "{}"), ("find_cheapest_eu_subscription_country", EU)])
    assert [f.names for f in found] == [["Romania"]]
    assert g.unsaid("Adobe is about 4,100 Ft a month cheaper billed from **romania**.", found) == []
    assert g.unsaid("Adobe is cheaper billed from **romania**.", found) == found  # where, but not how much
    assert g.unsaid("Adobe is your biggest subscription.", found) == found
    none = '{"best_country": "Romania", "estimated_monthly_savings_huf": 0}'
    assert g.comparison_findings([("find_cheapest_eu_subscription_country", none)]) == []
    bank = (
        '{"is_overpaying": true, "estimated_monthly_savings_huf": 1176, "cheapest_package": {"bank_name": '
        '"CIB Bank Zrt.", "package_name": "CIB ECO"}, "top_alternatives": [{"bank_name": "CIB Bank Zrt.", '
        '"package_name": "CIB ECO"}, {"bank_name": "MBH Bank Nyrt.", "package_name": "MBH Fix Nulla"}]}'
    )
    (f,) = g.comparison_findings([("compare_bank_account_fees", bank)])
    assert g.unsaid("MBH Fix Nulla costs nothing, so you'd save 1,176 Ft a month.", [f]) == []
    assert g.unsaid("You pay a bit much.", [f]) == [f]


def test_a_reply_that_drops_a_comparison_saving_goes_back_once(c):
    llm = with_llm(
        c,
        ScriptedModel(
            steps=[
                call("find_cheapest_eu_subscription_country", subscriptions=["Adobe"]),
                answer("Adobe is your biggest subscription. Do you use all of it?"),
                answer("Adobe costs less if you're billed in Romania, but only with an address and card there."),
            ]
        ),
    )
    msg = WakeMessage(user_id="bob", kind="chat", reason="user message", payload={"message": "Can I save?"})
    assert WakeHandler(c).handle(msg).status == "done"
    assert "Romania" in str(llm.calls[2][-1].content)  # the note that sent it back names the finding
    t = traces.load(c.blobs, "bob", msg.id)
    found = [e for e in t["events"] if e["type"] == "check" and e["kind"] == "findings"]
    assert [e["sent_back"] for e in found] == [True, False]
    assert "Romania" in t["result"]["text"]


def test_people_are_masked_but_shops_are_not():
    assert looks_like_person("Kovács Anna") and looks_like_person("Anna Kovács-Tóth")
    for shop in ("Bolt Food", "Apple Services", "Lidl Budapest", "Netflix", "OTP Bank", "Wolt"):
        assert not looks_like_person(shop), shop
    assert name_variants("Valcsev Dániel") == ["Valcsev Dániel", "Dániel Valcsev"]


def test_a_zero_fee_a_tool_returned_is_backed():
    evidence = g.evidence_numbers('{"annual_fee_huf": 0, "monthly_equivalent_huf": 0}')
    assert g.check("CIB ECO costs 0 Ft a month.", evidence).ok
    assert not g.check("CIB ECO costs 0 Ft a month.", g.evidence_numbers('{"fee": 1176}')).ok


@pytest.mark.parametrize(
    "text,value", [("Ft3,990", 3990), ("about Ft4,500 less", 4500), ("HUF1,176", 1176), ("$4.09/month", 4.09)]
)
def test_a_currency_written_against_the_number_keeps_the_whole_number(text, value):
    assert [f.value for f in g.figures(text)] == [value]


def test_a_comparison_counts_as_said_only_with_its_saving():
    out = '{"best_country": "Romania", "estimated_monthly_savings_huf": 3992, "estimated_annual_savings_huf": 47910}'
    found = g.comparison_findings([("find_cheapest_eu_subscription_country", out)])
    assert g.unsaid("Billed from Romania it is about 12,900 Ft a month.", found) == found  # its price, not the saving
    assert g.unsaid("Billed from Romania it is about 4,000 Ft a month less.", found) == []
    assert g.unsaid("In Romania you'd save Ft47,910 a year.", found) == []
