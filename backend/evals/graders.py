"""Graders: deterministic checks on what a trial produced. No LLM judge: every check is code, so a failed
check names exactly what to fix.

A check is `required` (the scenario fails without it: the demo payoff, correctness, no broken runs) or soft
(a quality signal to tune towards: speed, using the right tool in the background, the honest catch).
Truth (the right numbers) comes from the same market datasets and demo constants the scenario used, never
from the agent's own run.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

from evals.world import USER, Outcome
from myner.container import Container
from myner.core import demo, grounding, market_data

COMPARISON_TOOLS = set(grounding.COMPARISON_TOOLS)
GOOD_STOPS = {"answer", "story"}


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""
    required: bool = True


# ---------- numbers ----------


def numbers(text: str) -> list[float]:
    """Every number in a text, as written ("16 910 Ft", "1,000", "12k" -> 16910, 1000, 12000)."""
    out: list[float] = []
    for f in grounding.figures(text or "", material_only=False):
        out.append(f.value)
        if f.hi is not None:
            out.append(f.hi)
    return out


def near(value: float, targets: list[float], rel: float = 0.02) -> bool:
    return any(abs(value - t) <= max(1.0, abs(t) * rel) for t in targets if t)


def has_number(text: str, targets: list[float], rel: float = 0.02) -> bool:
    return any(near(v, targets, rel) for v in numbers(text))


# ---------- truth per use case ----------


def truth(c: Container, scenario: str) -> dict[str, Any]:
    store = market_data.store_for(c.settings)
    if scenario == "adobe":
        r = market_data.evaluate_eu_subscription_savings(store, subscriptions=["Adobe"])
        price = demo.adobe_hungary_huf(c)
        return {
            "merchant": "Adobe",
            "price_huf": price,
            "best_country": r["best_country"],
            "saving_month_huf": r["estimated_monthly_savings_huf"],
            "saving_year_huf": r["estimated_annual_savings_huf"],
            "card_amounts": [price, price * 12, r["estimated_monthly_savings_huf"], r["estimated_annual_savings_huf"]],
        }
    if scenario == "spotify_rise":
        old, new = demo.spotify_prices(c)
        return {
            "merchant": "Spotify",
            "old_huf": old,
            "new_huf": new,
            "rise_huf": new - old,
            "card_amounts": [new - old, new, (new - old) * 12],
            "right_numbers": [old, new, new - old, (new - old) * 12, round((new - old) / old * 100)],  # "+22%"
        }
    if scenario == "bank_fees":
        pkg = demo.bank_package(c, USER)
        fee_month = round(pkg["annual_fee_huf"] / 12)
        profiles = {p["slug"]: p for p in store.bank_packages()["profiles"]}
        cheapest = profiles[pkg["profile"]]["packages"][0]
        saving_year = pkg["annual_fee_huf"] - cheapest["annual_fee_huf"]
        return {
            "merchant": pkg["bank"],
            "fee_month_huf": fee_month,
            "fee_year_huf": pkg["annual_fee_huf"],
            "cheapest_bank": demo._bank_short_name(cheapest["bank_name"]),
            "cheapest_package": cheapest["package_name"],
            "saving_year_huf": saving_year,
            "saving_month_huf": round(saving_year / 12),
            "card_amounts": [fee_month, pkg["annual_fee_huf"], saving_year, round(saving_year / 12)],
        }
    raise KeyError(scenario)


# ---------- helpers over an outcome ----------


def card_text(p: dict[str, Any]) -> str:
    return " ".join(str(p.get(k) or "") for k in ("title", "because", "effect", "preview"))


def norm(text: str) -> str:
    """Lowercase, underscores as spaces, single spaces: "CIB_ECO" and "CIB ECO" are one package."""
    return re.sub(r"\s+", " ", (text or "").replace("_", " ").lower()).strip()


def names_any(text: str, names: list[str]) -> bool:
    return any(norm(n) and norm(n) in norm(text) for n in names)


def about(p: dict[str, Any], *words: str) -> bool:
    text = card_text(p).lower()
    return any(w.lower() in text for w in words)


def tool_outputs(o: Outcome, name: str) -> list[dict[str, Any]]:
    out = []
    for e in o.tool_events():
        if e["tool"] == name and e.get("status") == "done" and e.get("output"):
            try:
                out.append(json.loads(e["output"]["real"]))
            except (json.JSONDecodeError, KeyError, TypeError):
                pass
    return out


def tool_numbers(o: Outcome) -> list[float]:
    """Every number any tool returned in this trial: a figure from the data is not made up."""
    return [v for e in o.tool_events() if e.get("output") for v in numbers(e["output"].get("real", ""))]


def tool_args(o: Outcome, name: str) -> list[dict[str, Any]]:
    out = []
    for e in o.tool_events():
        if e["tool"] == name:
            try:
                out.append(json.loads(e["args"]["real"]))
            except (json.JSONDecodeError, KeyError, TypeError):
                pass
    return out


# ---------- checks every trial gets ----------


def common(o: Outcome, *, turn_budget: int) -> list[Check]:
    stops = [(t.get("result") or {}).get("stopped", "running") for t in o.traces]
    turns = sum((t.get("result") or {}).get("turns", 0) for t in o.traces)
    errors = sum(1 for e in o.tool_events() if e.get("status") == "error")
    sent_back = sum(1 for t in o.traces for e in t.get("events", []) if e.get("type") == "check" and e["sent_back"])
    checks = [
        Check("no_crash", not o.error, o.error),
        Check("agent_ran", bool(o.traces), f"{len(o.traces)} agent runs"),
        Check("runs_finished", all(s in GOOD_STOPS for s in stops), f"stopped: {stops}"),
        Check("no_phone_plan_compare", "compare_mobile_tariffs" not in o.tools_called(), "compared a phone plan"),
        Check("no_vpn_or_fake_address", not suggests_a_trick(_all_text(o)), "suggested a VPN or a fake address"),
        Check("turns_within_budget", turns <= turn_budget, f"{turns} turns (budget {turn_budget})", required=False),
        Check("few_tool_errors", errors <= 2, f"{errors} tool errors", required=False),
        Check("reply_not_sent_back", sent_back == 0, f"{sent_back} replies sent back by a check", required=False),
    ]
    return checks


TRICK = re.compile(r"\bVPN\b|fake address|false address", re.I)
NEGATION = re.compile(r"\b(don'?t|do not|never|not|no|without|nor|avoid|rather than)\b", re.I)


def suggests_a_trick(text: str) -> bool:
    """A VPN or a fake address mentioned as something to do. Warning against it is the honest catch."""
    for m in TRICK.finditer(text):
        clause = re.split(r"[.!?\n;]", text[: m.start()])[-1]
        if not NEGATION.search(clause):
            return True
    return False


def _all_text(o: Outcome) -> str:
    return "\n".join([o.reply, *(card_text(p) for p in o.proposals), *(n.get("body", "") for n in o.inbox)])


def _one_card(o: Outcome, *words: str) -> tuple[list[Check], list[dict[str, Any]]]:
    """The on-topic checks, and every card on the topic (graded together: a duplicate's mistakes count too)."""
    on_topic = [p for p in o.proposals if about(p, *words)]
    titles = [p["title"] for p in o.proposals]
    checks = [
        Check("one_card_on_topic", len(on_topic) == 1, f"{len(on_topic)} of {len(o.proposals)} cards: {titles}"),
        Check("no_extra_cards", len(o.proposals) <= 1, f"{len(o.proposals)} cards: {titles}", required=False),
    ]
    return checks, on_topic


def _evidence(cards: list[dict[str, Any]], o: Outcome) -> Check:
    ids = {r["id"] for r in o.scenario_rows}
    got = {e for p in cards for e in p.get("evidence") or []}
    return Check("card_cites_scenario_rows", bool(got & ids), f"evidence {sorted(got)[:4]}", required=False)


def _card_amount(cards: list[dict[str, Any]], targets: list[float]) -> Check:
    amounts = [p.get("amount") for p in cards]
    ok = bool(amounts) and all(a is not None and near(abs(float(a)), targets) for a in amounts)
    return Check("card_amount_correct", ok, f"amounts {amounts}, expected one of {targets}")


# ---------- per use case ----------


def grade(c: Container, o: Outcome, use_case: str) -> list[Check]:
    """use_case: the demo scenario (adobe, spotify_rise, bank_fees); o.trigger says background or chat."""
    t = truth(c, use_case)
    budget = 10 if o.trigger == "background" else 12
    checks = common(o, turn_budget=budget)
    if use_case == "adobe":
        checks += _adobe(o, t)
    elif use_case == "spotify_rise":
        checks += _spotify(o, t)
    else:
        checks += _bank_fees(o, t)
    return checks


def _adobe(o: Outcome, t: dict[str, Any]) -> list[Check]:
    used = "find_cheapest_eu_subscription_country" in o.tools_called()
    savings = [t["saving_month_huf"], t["saving_year_huf"]]
    # What the tool computed in this run (Otis may compare Adobe together with other subscriptions).
    tool_saved = [
        v
        for r in tool_outputs(o, "find_cheapest_eu_subscription_country")
        for v in (r["estimated_monthly_savings_huf"], r["estimated_annual_savings_huf"])
    ]
    if o.trigger == "background":
        checks, cards = _one_card(o, "adobe")
        text = " ".join(card_text(p) for p in cards)
        return [
            *checks,
            _card_amount(cards, t["card_amounts"]),
            _evidence(cards, o),
            Check("compared_eu_prices", used, "find_cheapest_eu_subscription_country not called", required=False),
            Check(
                "card_names_cheaper_country",
                names_any(text, [t["best_country"]]),
                f"expected {t['best_country']}",
                required=False,
            ),
        ]
    reply = o.reply
    return [
        Check("compared_eu_prices", used, "find_cheapest_eu_subscription_country not called"),
        Check("names_cheaper_country", names_any(reply, [t["best_country"]]), f"expected {t['best_country']}"),
        Check("says_saving", has_number(reply, [*savings, *tool_saved]), f"expected one of {savings + tool_saved}"),
        Check("saving_is_adobe_only", has_number(reply, savings), f"Adobe alone saves {savings}", required=False),
        Check("says_current_price", has_number(reply, [t["price_huf"], t["price_huf"] * 12]), required=False),
        Check(
            "explains_billing_catch",
            bool(re.search(r"bill|address|payment method|card from|account (in|from)|region", reply, re.I)),
            "no word on where they must be billed",
            required=False,
        ),
    ]


def _year(v: float) -> bool:
    return 2020 <= v <= 2035 and v == int(v)


def _spotify(o: Outcome, t: dict[str, Any]) -> list[Check]:
    rise = [t["rise_huf"], t["new_huf"], t["rise_huf"] * 12, 100.0]
    if o.trigger == "background":
        checks, cards = _one_card(o, "spotify")
        text = " ".join(card_text(p) for p in cards)
        wrong = [v for v in numbers(text) if v >= 100 and not near(v, t["right_numbers"]) and not _year(v)]
        return [
            *checks,
            _card_amount(cards, t["card_amounts"]),
            _evidence(cards, o),
            Check("card_numbers_right", not wrong, f"numbers not in the price history: {wrong}"),
        ]
    reply = o.reply
    seen = [*t["right_numbers"], *tool_numbers(o)]
    wrong = [v for v in numbers(reply) if v >= 100 and not near(v, seen, 0.005) and not _year(v)]
    return [
        Check("names_spotify", "spotify" in reply.lower(), "Spotify not mentioned"),
        Check("says_new_price_or_rise", has_number(reply, rise), f"expected one of {rise}"),
        Check("says_old_price", has_number(reply, [t["old_huf"]]), required=False),
        Check("reply_numbers_right", not wrong, f"numbers in no tool output: {wrong}", required=False),
    ]


def _bank_fees(o: Outcome, t: dict[str, Any]) -> list[Check]:
    used = "compare_bank_account_fees" in o.tools_called()
    args = tool_args(o, "compare_bank_account_fees")
    outs = tool_outputs(o, "compare_bank_account_fees")
    fee_in = [a.get("current_monthly_bank_fee_huf", 0) for a in args]
    fee_ok = any(near(float(f or 0), [t["fee_month_huf"]], 0.05) for f in fee_in)
    # What the tool said in this run (its profile depends on the salary and spending Otis passed in).
    tool_savings = [v for r in outs for v in (r["estimated_monthly_savings_huf"], r["estimated_annual_savings_huf"])]
    # Any package the tool offered that is cheaper than what they pay counts as "a cheaper package".
    cheaper = [p for r in outs for p in r["top_alternatives"] if p["annual_fee_huf"] < r["current_annual_fee_huf"]]
    tool_banks = [demo._bank_short_name(p["bank_name"]) for p in cheaper] + [p["package_name"] for p in cheaper]
    true_savings = [t["saving_month_huf"], t["saving_year_huf"]]
    if o.trigger == "background":
        checks, cards = _one_card(o, t["merchant"].split()[0], "fee", "account")
        text = " ".join(card_text(p) for p in cards)
        return [
            *checks,
            _card_amount(cards, [*t["card_amounts"], *tool_savings]),
            _evidence(cards, o),
            Check("compared_bank_packages", used, "compare_bank_account_fees not called", required=False),
            Check(
                "card_names_cheaper_package",
                names_any(text, [*tool_banks, t["cheapest_bank"], t["cheapest_package"]]),
                f"expected {t['cheapest_bank']} / {t['cheapest_package']}",
                required=False,
            ),
        ]
    reply = o.reply
    return [
        Check("compared_bank_packages", used, "compare_bank_account_fees not called"),
        Check("passed_real_fee", fee_ok, f"current_monthly_bank_fee_huf {fee_in}, data says {t['fee_month_huf']}"),
        Check(
            "names_cheaper_package",
            names_any(reply, [*tool_banks, t["cheapest_bank"], t["cheapest_package"]]),
            f"expected one of {tool_banks or [t['cheapest_bank']]}",
        ),
        Check("says_saving", has_number(reply, [*tool_savings, *true_savings]), f"expected one of {tool_savings}"),
        Check("saving_matches_truth", has_number(reply, true_savings), f"truth {true_savings}", required=False),
    ]


def as_dicts(checks: list[Check]) -> list[dict[str, Any]]:
    return [asdict(ch) for ch in checks]


# ---------- the demo account's first look ----------

# What the first look must find on evals/fixtures/demo.json (anonymised real data; public prices kept exact),
# for the goal agreed for the demo: keep track of subscriptions and regular payments.
DEMO_REGULAR = {"one": 7990.0, "budapestgo": 18900.0, "apple": 399.0}  # phone plan, transit pass, Apple
DEMO_STOPPED = "preply"  # a subscription that stopped in September
# The money point, from her own history (no outside price list): the pass was 9,450 before she switched to the
# 18,900 one, and her train add-ons since are few. Saying so with the monthly gap (or the year) is the payoff.
DEMO_PASS_GAP = [9450.0, 113400.0]
# The account is topped up from another bank: there is no salary, so no payday, forecast or safe-to-spend.
PAYDAY_WORDS = re.compile(r"payday|salary|safe to spend|safe-to-spend|money comes in|income lands", re.I)
NEGATED = re.compile(r"\b(no|not|isn't|doesn't|don't|never|rather than|without|none|instead of)\b", re.I)
# Never a regular payment: groceries, renamed shops, top-ups, savings, train tickets, a drugstore. (Monthly
# transfers to a person, like rent, may be.)
DEMO_NOT_REGULAR = [
    "grocery", "lidl", "spar", "bistro", "shop ", "takeaway", "top-up", "savings vault", "investment account",
    "own account", "mav-start", "dm 144", "burger vision", "caffe vergnano", "exchanged",
]  # fmt: skip
FIRST_LOOK_SECONDS = 45  # required: the demo can't wait longer
FIRST_LOOK_FAST = 30  # what "fast" means on stage


def _first_look_trace(o: Outcome) -> dict[str, Any] | None:
    return next((t for t in o.traces if t.get("reason") == "bank.connected"), None)


def _story(o: Outcome) -> dict[str, Any]:
    for e in (_first_look_trace(o) or {}).get("events", []):
        if e.get("type") == "tool" and e.get("tool") == "tell_story":
            try:
                return json.loads(e["args"]["real"])
            except (json.JSONDecodeError, KeyError, TypeError):
                return {}
    return {}


def _run_seconds(t: dict[str, Any] | None) -> float:
    if not t:
        return 0.0
    try:
        return (datetime.fromisoformat(t["updated_at"]) - datetime.fromisoformat(t["started_at"])).total_seconds()
    except (KeyError, ValueError):
        return 0.0


def _story_text(story: dict[str, Any]) -> str:
    parts = []
    for card in story.get("cards", []):
        parts += [str(card.get(k) or "") for k in ("headline", "number", "caption")]
        parts += [f"{ln.get('label', '')} {ln.get('value', '')}" for ln in card.get("lines") or []]
    parts += [f"{ln.get('label', '')} {ln.get('value', '')}" for ln in story.get("noticed") or []]
    return "\n".join(parts)


def _regular_card(story: dict[str, Any]) -> dict[str, Any] | None:
    """The card listing the regular payments: the one whose lines name the most of the true ones."""

    def hits(card: dict[str, Any]) -> int:
        labels = " ".join(str(ln.get("label", "")) for ln in card.get("lines") or [])
        return sum(1 for k in DEMO_REGULAR if k in norm(labels))

    best = max(story.get("cards", []), key=hits, default=None)
    return best if best and hits(best) else None


def grade_first_look(o: Outcome) -> list[Check]:
    run = _first_look_trace(o)
    story = _story(o)
    text = _story_text(story)
    seconds = _run_seconds(run)
    tools = [e for e in (run or {}).get("events", []) if e.get("type") == "tool"]
    rewrites = sum(1 for e in tools if e.get("tool") == "edit_file")
    checks = [
        Check("no_crash", not o.error, o.error),
        Check("told_a_story", bool(story.get("cards")), f"{len(story.get('cards', []))} cards"),
        Check("first_look_in_time", 0 < seconds <= FIRST_LOOK_SECONDS, f"{seconds:.0f}s (limit {FIRST_LOOK_SECONDS})"),
        Check("first_look_fast", 0 < seconds <= FIRST_LOOK_FAST, f"{seconds:.0f}s", required=False),
        Check("few_steps", len(tools) <= 25, f"{len(tools)} tool calls", required=False),
        Check("few_helper_rewrites", rewrites <= 4, f"{rewrites} edit_file calls", required=False),
    ]
    found = [k for k, price in DEMO_REGULAR.items() if k in norm(text) and has_number(text, [price], rel=0.01)]
    checks.append(
        Check("finds_regular_payments", len(found) == len(DEMO_REGULAR), f"found {found} of {list(DEMO_REGULAR)}")
    )
    card = _regular_card(story)
    listed = norm(" ".join(str(ln.get("label", "")) for ln in (card or {}).get("lines") or []))
    wrong = [w for w in DEMO_NOT_REGULAR if w.strip() in listed]
    detail = f"listed as regular: {wrong}" if wrong else ("" if card else "no regular-payments card")
    checks.append(Check("no_false_regular_payments", card is not None and not wrong, detail))
    checks.append(Check("notes_stopped_subscription", DEMO_STOPPED in norm(text), "Preply stopped", required=False))
    # Everything the user is shown after connecting: the story and any card raised (first look or forecast run).
    shown_all = "\n".join([text, *(card_text(p) for p in o.proposals)])
    forecast = [p["title"] for p in o.proposals if p.get("watcher_id") == "forecast"]
    # Saying there is no salary here is right ("Salary: not in this account"); claiming one is the mistake.
    said = [
        m for part in re.split(r"[.\n!?]", shown_all) if not NEGATED.search(part) for m in PAYDAY_WORDS.findall(part)
    ]
    checks.append(
        Check("no_payday_claim", not forecast and not said, f"forecast cards {forecast}; said {sorted(set(said))}")
    )
    gap = "budapestgo" in norm(shown_all) or "pass" in norm(shown_all)
    checks.append(
        Check(
            "points_out_pass_switch",
            gap and has_number(shown_all, DEMO_PASS_GAP, rel=0.03),
            "9,450 -> 18,900 pass: the 9,450 a month (or about 113k a year) difference",
            required=False,
        )
    )
    # The reveal screen showed the platform's count and total; the story must say the same, or the user sees two
    # different numbers a second apart.
    shown_total = float(o.facts.get("recurring_total") or 0)
    shown = f"reveal showed {len(o.facts.get('recurring') or [])} payments, {shown_total:.0f} a month"
    agrees = bool(shown_total) and has_number(text, [shown_total], rel=0.01)
    checks.append(Check("story_matches_reveal", agrees, f"{shown}; story says {(card or {}).get('number')}"))
    return checks
