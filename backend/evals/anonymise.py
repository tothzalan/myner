"""Turn a real bank export (shared with the account holder's consent) into the committed demo-account fixture.

    uv run python -m evals.anonymise evals/fixtures/private/<export>.json

The export is `GET /dev/users/{id}/admin/bank?limit=2000` saved under evals/fixtures/private/ (git-ignored:
real data never leaves this machine). The fixture keeps what the first look has to find and drops what
identifies anyone:

- People (transfers to and from them), top-ups, savings, investments, income and internal moves get generic or
  made-up names: nobody, the account holder included, is named.
- Shops seen fewer than three times are renamed ("Bistro 7"): noise for the first look, and they map where
  someone goes.
- Every description is replaced by a generic one, so notes typed on a transfer are gone.
- Income, transfers and spending at renamed places are scaled by a per-payee factor (3-10%); public prices
  (subscriptions, bills, transport, and businesses that keep their name, like a cinema) stay exact, since the
  demo's findings are about them.
- Dates are kept relative to the export day (`days_ago`), so the fixture never goes stale and the cadence
  (payday, monthly charges, a price step, a stopped subscription) survives.
"""

from __future__ import annotations

import json
import random
import re
import sys
from datetime import date
from pathlib import Path

OUT = Path(__file__).resolve().parent / "fixtures" / "demo.json"
SEED = 26

# Prices anyone can look up: kept exact, they are what the first look is graded on.
EXACT = {"subscription", "utilities", "transport"}
# Money that says something about the person (pay, savings, who they send money to): renamed and scaled.
PRIVATE = {"income", "topup", "savings", "investment", "internal", "exchange", "refund"}
# Who these are with says who the person is (their employer, their other bank, their own name).
IDENTIFYING = {"income", "topup", "savings", "investment", "internal"}
LABEL = {
    "income": "Employer Kft",
    "topup": "Top-up from bank card",
    "savings": "Savings vault",
    "investment": "Investment account",
    "internal": "Own account",
    "exchange": "Currency exchange",
    "refund": "Refund",
}
DESCRIPTION = {
    "income": "Salary",
    "topup": "Top-up",
    "savings": "To savings",
    "investment": "Investment",
    "internal": "Transfer",
    "exchange": "Exchange",
    "refund": "Refund",
    "subscription": "Card payment",
    "utilities": "Direct debit",
}
FIRST = ["Anna", "Bence", "Csilla", "Dávid", "Eszter", "Gergő", "Hanna", "Levente", "Nóra", "Péter", "Réka", "Zsolt"]
LAST = ["Kovács", "Nagy", "Tóth", "Szabó", "Horváth", "Varga", "Kiss", "Molnár", "Németh", "Farkas", "Balogh"]
# Two to four plain words (Title Case or ALL CAPS, "&" allowed): a person's name, or a small place. Over-matching
# is harmless (a cafe becomes "Bistro 3"); missing a person is not, so the rule is loose.
WORD = r"[A-ZÁÉÍÓÖŐÚÜŰ][A-Za-záéíóöőúüűÁÉÍÓÖŐÚÜŰ']+"
PERSON = re.compile(rf"^{WORD}(?:\s+(?:&\s+)?{WORD}){{1,3}}$")
SHOPPING = {"spend", "groceries", "takeaway", "shopping"}


def anonymise(export: dict, exported_on: date) -> dict:
    rng = random.Random(SEED)
    names: dict[str, str] = {}
    factors: dict[str, float] = {}
    people = iter(rng.sample([f"{f} {last}" for f in FIRST for last in LAST], len(FIRST) * len(LAST)))
    counter = iter(range(1, 10_000))
    prefix = {"groceries": "Grocery", "takeaway": "Takeaway", "shopping": "Shop"}
    shop = lambda category: f"{prefix.get(category, 'Bistro')} {next(counter)}"  # noqa: E731

    # A payee that ever shows up as income, savings or a transfer is private everywhere it appears.
    private_cat = {}
    for t in export["transactions"]:
        if (t.get("category") or "") in IDENTIFYING:
            private_cat.setdefault(t.get("counterparty") or "", t["category"])

    # Shops seen once or twice are noise for the first look but map where someone goes: renamed too.
    seen: dict[str, int] = {}
    for t in export["transactions"]:
        seen[t.get("counterparty") or ""] = seen.get(t.get("counterparty") or "", 0) + 1

    def name_for(cp: str, category: str) -> str:
        if cp not in names:
            if cp in private_cat and private_cat[cp] == "income" and PERSON.match(cp):
                # Money from a person (paying back a share) is not a salary: each sender stays a separate person.
                names[cp] = next(people)
            elif cp in private_cat:
                names[cp] = LABEL[private_cat[cp]]
            elif category in SHOPPING and seen.get(cp, 0) < 3:
                names[cp] = shop(category)
            elif PERSON.match(cp):
                # Two plain words, seen often: a person (rent, a share of something) far more often than a small
                # place. A made-up person keeps a monthly transfer looking like one, not like a restaurant.
                # A merchant category (groceries, takeaway, shopping) says it's a shop, so it stays one.
                names[cp] = shop(category) if category in prefix else next(people)
            else:
                names[cp] = cp  # a business: its public card descriptor
        return names[cp]

    def scaled(cp: str, category: str, amount: float) -> float:
        # Public prices stay exact: subscriptions, bills, transport, and any business that keeps its name.
        if category in EXACT or (category not in PRIVATE and names.get(cp) == cp):
            return amount
        if cp not in factors:
            spread = 0.10 if category in PRIVATE else 0.05
            factors[cp] = 1 + rng.choice([-1, 1]) * rng.uniform(0.03, spread)
        value = amount * factors[cp]
        return round(value, -2) if category in PRIVATE else round(value)

    accounts = [
        {
            "id": f"demo-{i + 1}",
            "name": "Current account" if i == 0 else f"Account {i + 1}",
            "currency": a.get("currency", "HUF"),
            "iban": f"HU00{i + 1:024d}",
            "opening_balance": 0,
        }
        for i, a in enumerate(export["accounts"])
    ]
    account_ids = {a["id"]: accounts[i]["id"] for i, a in enumerate(export["accounts"])}
    rows = []
    for t in sorted(export["transactions"], key=lambda t: (t["booking_date"], t["id"])):
        category = t.get("category") or "spend"
        cp = t.get("counterparty") or ""
        rows.append(
            {
                "days_ago": (exported_on - date.fromisoformat(t["booking_date"][:10])).days,
                "account": account_ids.get(t["account_id"], accounts[0]["id"]),
                "counterparty": name_for(cp, category),
                "amount": scaled(cp, category, float(t["amount"])),
                "description": DESCRIPTION.get(category, "Card payment"),
                "category": category,
            }
        )
    # Opening balances that keep every account above zero, rounded so they don't echo a real balance.
    for a in accounts:
        running, low = 0.0, 0.0
        for r in sorted((r for r in rows if r["account"] == a["id"]), key=lambda r: -r["days_ago"]):
            running += r["amount"]
            low = min(low, running)
        a["opening_balance"] = round(-low + 150_000, -4)
    return {
        "user_id": "demo",
        "display_name": "Demo Account",
        "_note": "MOCK. Anonymised from a real Revolut export shared with consent (evals/anonymise.py). "
        "People, income and notes replaced, amounts scaled except public prices; dates are days before today.",
        "months": max(1, max(r["days_ago"] for r in rows) // 30 + 1),
        "accounts": accounts,
        "transactions": rows,
    }


def main(argv: list[str]) -> None:
    src = Path(argv[0])
    export = json.loads(src.read_text())
    exported_on = date.fromisoformat(argv[1]) if len(argv) > 1 else date.fromtimestamp(src.stat().st_mtime)
    fixture = anonymise(export, exported_on)
    OUT.write_text(json.dumps(fixture, ensure_ascii=False, indent=1) + "\n")
    kept = sorted({r["counterparty"] for r in fixture["transactions"] if r["category"] in EXACT})
    print(f"wrote {OUT.name}: {len(fixture['transactions'])} transactions; public prices kept for {len(kept)} payees")


if __name__ == "__main__":
    main(sys.argv[1:])
