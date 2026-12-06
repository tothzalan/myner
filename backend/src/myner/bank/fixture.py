"""Fixture bank: realistic, deterministic sandbox data for development. Never real banking data.

A fixture file (fixtures/<user>.json) describes accounts, recurring payments and random spending;
transactions are generated relative to today, so the data never goes stale. Dev endpoints can add
extra transactions (e.g. "salary just arrived"); those live in the blob store so every process sees them.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import random
from datetime import date, timedelta
from pathlib import Path

from myner.models import Account, Transaction
from myner.ports import BlobStore


def _injected_key(user_id: str) -> str:
    return f"users/{user_id}/fixture-injected.json"


def _txn_id(*parts: object) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:16]


class FixtureBank:
    def __init__(self, fixtures_dir: Path, blobs: BlobStore, today: date | None = None) -> None:
        self.dir = fixtures_dir
        self.blobs = blobs
        self._today = today

    @property
    def today(self) -> date:
        return self._today or date.today()

    def users(self) -> list[str]:
        return sorted(p.stem for p in self.dir.glob("*.json"))

    def _spec(self, user_id: str) -> dict:
        path = self.dir / f"{user_id}.json"
        if not path.exists():
            raise KeyError(f"no fixture for user {user_id!r}")
        return json.loads(path.read_text())

    def display_name(self, user_id: str) -> str:
        return self._spec(user_id).get("display_name", "")

    def accounts(self, user_id: str) -> list[Account]:
        """Each account's balance today = its fixture opening_balance plus every transaction so far."""
        txns = [t for t in self._generate(user_id) + self._injected(user_id) if t.booking_date <= self.today]
        out = []
        for a in self._spec(user_id)["accounts"]:
            spec = {k: v for k, v in a.items() if k != "opening_balance"}
            moved = sum(t.amount for t in txns if t.account_id == a["id"])
            balance = round(a.get("opening_balance", 0.0) + moved, 2)
            out.append(Account(**spec, balance=balance, balance_date=self.today))
        return out

    def transactions(self, user_id: str, account_id: str, since: date) -> list[Transaction]:
        txns = [t for t in self._generate(user_id) + self._injected(user_id) if t.account_id == account_id]
        return sorted((t for t in txns if since <= t.booking_date <= self.today), key=lambda t: t.booking_date)

    def inject(self, user_id: str, txn: Transaction) -> None:
        current = self.blobs.get(_injected_key(user_id))
        items = json.loads(current[0]) if current else []
        items.append(txn.model_dump(mode="json"))
        self.blobs.put(_injected_key(user_id), json.dumps(items).encode())

    def _injected(self, user_id: str) -> list[Transaction]:
        current = self.blobs.get(_injected_key(user_id))
        return [Transaction(**t) for t in json.loads(current[0])] if current else []

    def _generate(self, user_id: str) -> list[Transaction]:
        spec = self._spec(user_id)
        rng = random.Random(f"{user_id}-{spec.get('seed', 1)}")
        start = self.today - timedelta(days=30 * spec.get("months", 4))
        default_account = spec["accounts"][0]["id"]
        # A transaction is in its account's currency (a HUF account's payments are in forints).
        currency = {a["id"]: a.get("currency", "EUR") for a in spec["accounts"]}
        out: list[Transaction] = []

        for r in spec.get("recurring", []):
            months = r.get("every_months", 1)
            d = date(start.year, start.month, 1)
            while d <= self.today:
                day = min(r["day"], calendar.monthrange(d.year, d.month)[1])
                when = d.replace(day=day)
                # Optional window in months before this one, so a price change is two entries:
                # the old price until 1 month ago, the new one since this month (0).
                ago = (self.today.year * 12 + self.today.month) - (d.year * 12 + d.month)
                in_window = r.get("until_months_ago", 0) <= ago <= r.get("since_months_ago", 10**6)
                if start <= when <= self.today and in_window and ((d.year * 12 + d.month) % months == 0):
                    out.append(
                        Transaction(
                            id=_txn_id(user_id, when, r["counterparty"], r["amount"]),
                            account_id=r.get("account", default_account),
                            booking_date=when,
                            amount=r["amount"],
                            currency=currency.get(r.get("account", default_account), "EUR"),
                            counterparty=r["counterparty"],
                            description=r.get("description", ""),
                            category=r.get("category"),
                        )
                    )
                d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)

        for s in spec.get("spending", []):
            day = start
            while day <= self.today:
                if rng.random() < s["per_week"] / 7:
                    lo, hi = s["amount"]
                    amount = round(rng.uniform(lo, hi), 2)
                    who = rng.choice(s["counterparties"])
                    out.append(
                        Transaction(
                            id=_txn_id(user_id, day, who, amount, len(out)),
                            account_id=s.get("account", default_account),
                            booking_date=day,
                            amount=amount,
                            currency=currency.get(s.get("account", default_account), "EUR"),
                            counterparty=who,
                            description=s.get("description", "Card payment"),
                            category=s.get("category"),
                        )
                    )
                day += timedelta(days=1)

        # An exact list (the anonymised demo account): each row `days_ago` before today, so it never goes stale.
        for i, t in enumerate(spec.get("transactions", [])):
            when = self.today - timedelta(days=t["days_ago"])
            account = t.get("account", default_account)
            out.append(
                Transaction(
                    id=_txn_id(user_id, when, t["counterparty"], t["amount"], i),
                    account_id=account,
                    booking_date=when,
                    amount=t["amount"],
                    currency=currency.get(account, "EUR"),
                    counterparty=t["counterparty"],
                    description=t.get("description", ""),
                    category=t.get("category"),
                )
            )
        return out
