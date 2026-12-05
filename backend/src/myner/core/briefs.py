"""Facts the platform works out before a run, so the model starts from them instead of re-deriving (or
talking itself out of) them. Deterministic, no LLM. The evals showed why: told in the plan to "propose a
price change", DeepSeek still found a reason to stay quiet about a doubled Spotify charge one run in three;
asked how to pay less for Adobe, it skipped the comparison tool one chat in two.
"""

from __future__ import annotations

import re
import sqlite3
import statistics
from typing import Any

from myner.config import Settings
from myner.core import market_data

FEE_CATEGORIES = {"bank_fee", "fees"}
SUBSCRIPTION_CATEGORIES = {"subscription"}
CHANGE = 0.05  # a regular charge moved when it is 5% off its usual amount


def _money(v: float, currency: str) -> str:
    return f"{v:,.0f} {currency}" if abs(v) >= 100 else f"{v:,.2f} {currency}"


def new_rows(conn: sqlite3.Connection, rows: list[dict[str, Any]]) -> str:
    """For each payee among the new outflows: its charges in date order, and what changed. The new rows may
    include earlier months (a sync can bring several), so the latest charge is set against all the others."""
    payees: dict[str, dict[str, Any]] = {}
    for r in rows:
        if (r.get("amount") or 0) < 0 and r.get("counterparty"):
            payees.setdefault(r["counterparty"], r)
    lines: list[str] = []
    for payee, r in payees.items():
        charges = [
            (d, -a)
            for d, a in conn.execute(
                "SELECT booking_date, amount FROM bank_transactions WHERE counterparty = ? AND amount < 0 "
                "ORDER BY booking_date",
                (payee,),
            )
        ]
        cur, cat = r.get("currency") or "", r.get("category") or ""
        if not charges:
            continue
        (last_day, last), earlier = charges[-1], [a for _, a in charges[:-1]]
        history = ", ".join(_money(a, cur) for _, a in charges[-6:])
        regular = cat in SUBSCRIPTION_CATEGORIES | FEE_CATEGORIES or len(charges) >= 3
        if not regular:
            continue
        if len(earlier) >= 2:
            usual = statistics.median(earlier)
            if usual and abs(last - usual) / usual > CHANGE:
                lines.append(
                    f"- PRICE CHANGE {payee}: usually {_money(usual, cur)} ({len(earlier)} earlier charges), "
                    f"{_money(last, cur)} on {last_day}: {_money(last - usual, cur)} a month "
                    f"({'up' if last > usual else 'down'}). Charges: {history}."
                )
                continue
            what = f"- REGULAR {payee}: {_money(last, cur)} each time, {len(charges)} charges ({history})"
        elif len(charges) == 1:
            what = f"- NEW {payee}: first charge {_money(last, cur)} on {last_day}"
        else:
            what = f"- REGULAR {payee}: {history}"
        if cat in SUBSCRIPTION_CATEGORIES:
            what += f"; subscription: find_cheapest_eu_subscription_country with ['{payee}'] may find a saving"
        elif cat in FEE_CATEGORIES:
            what += "; bank fee: compare_bank_account_fees with this monthly fee may find a cheaper package"
        lines.append(what + ".")
    if not lines:
        return ""
    return (
        "## What the platform sees in the new rows (computed from the bank data, not a guess)\n"
        + "\n".join(lines)
        + "\nA PRICE CHANGE is worth one card; a NEW fee or charge too. A REGULAR one is news only if a comparison "
        "finds a saving you haven't raised."
    )


_BANK_WORDS = re.compile(r"\b(bank|account fee|account package|számla|bankszámla|card fee)", re.I)


def comparison_hint(settings: Settings, message: str) -> str:
    """Which comparison tool covers what the user asks about, by name, so a "can I pay less for X" question
    gets the tool's numbers instead of general advice."""
    hints: list[str] = []
    try:
        items = market_data.store_for(settings).subscriptions()["items"]
    except (FileNotFoundError, KeyError):
        items = []
    words = {market_data._norm_token(w) for w in re.findall(r"[\w+]+", message)}
    words |= {market_data._norm_token(a + b) for a, b in zip(message.split(), message.split()[1:], strict=False)}
    named = sorted(
        {
            i["name"]
            for i in items
            for w in words
            if len(w) >= 4
            and (
                w == market_data._norm_token(i["slug"])
                or w == market_data._norm_token(i["name"])
                or market_data._SERVICE_ALIASES.get(w) == i["slug"]
                or market_data._norm_token(i["name"]).startswith(w)
            )
        }
    )
    if named:
        hints.append(
            f"- {', '.join(named)}: find_cheapest_eu_subscription_country has its prices across the EU; run it for "
            "this service before answering about its cost, and say what it finds."
        )
    if _BANK_WORDS.search(message):
        hints.append(
            "- Bank fees: compare_bank_account_fees ranks real Hungarian account packages; run it with the fee "
            "from the data before answering about bank costs."
        )
    return "## Comparisons that cover this question\n" + "\n".join(hints) if hints else ""
