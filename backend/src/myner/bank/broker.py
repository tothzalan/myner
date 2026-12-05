"""Bank broker: the only writer of bank_* tables. Read-only towards the bank, never moves money.

sync() pulls accounts and transactions from the BankSource into the user's agent.db and returns
what was new. events_for() turns new data into the bank events that wake the agent.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from myner.models import Transaction, utcnow
from myner.ports import BankSource

INITIAL_LOOKBACK_DAYS = 180
OVERLAP_DAYS = 5  # banks back-date bookings; re-read a few days and dedupe on id


@dataclass
class SyncResult:
    first_sync: bool
    accounts: int
    new: list[Transaction] = field(default_factory=list)


class BankBroker:
    def __init__(self, source: BankSource) -> None:
        self.source = source

    def sync(self, user_id: str, conn: sqlite3.Connection) -> SyncResult:
        last = conn.execute("SELECT max(booking_date) FROM bank_transactions").fetchone()[0]
        first = last is None
        since = (
            date.today() - timedelta(days=INITIAL_LOOKBACK_DAYS)
            if first
            else date.fromisoformat(last) - timedelta(days=OVERLAP_DAYS)
        )
        accounts = self.source.accounts(user_id)
        now = utcnow().isoformat()
        new: list[Transaction] = []
        with conn:
            for a in accounts:
                conn.execute(
                    "INSERT INTO bank_accounts(id, name, iban, currency) VALUES (?,?,?,?) "
                    "ON CONFLICT(id) DO UPDATE SET name=excluded.name, iban=excluded.iban, currency=excluded.currency",
                    (a.id, a.name, a.iban, a.currency),
                )
                if a.balance is not None:
                    conn.execute(
                        "INSERT OR REPLACE INTO bank_balances(account_id, amount, currency, as_of) VALUES (?,?,?,?)",
                        (a.id, a.balance, a.currency, (a.balance_date or date.today()).isoformat()),
                    )
                for t in self.source.transactions(user_id, a.id, since):
                    cur = conn.execute(
                        "INSERT OR IGNORE INTO bank_transactions VALUES (?,?,?,?,?,?,?,?,?)",
                        (
                            t.id,
                            t.account_id,
                            t.booking_date.isoformat(),
                            t.amount,
                            t.currency,
                            t.counterparty,
                            t.description,
                            t.category,
                            now,
                        ),
                    )
                    if cur.rowcount:
                        new.append(t)
        return SyncResult(first_sync=first, accounts=len(accounts), new=new)


def _brief(t: Transaction) -> dict[str, Any]:
    return {
        "id": t.id,
        "date": t.booking_date.isoformat(),
        "amount": t.amount,
        "currency": t.currency,
        "counterparty": t.counterparty,
        "category": t.category,
    }


def events_for(user_id: str, result: SyncResult) -> list[tuple[str, dict[str, Any]]]:
    """(detail_type, detail) pairs to publish with source myner.bank. At most one wake per kind per sync."""
    if result.first_sync:
        return [("bank.connected", {"user_id": user_id, "transactions": len(result.new)})]
    events: list[tuple[str, dict[str, Any]]] = []
    salary = [
        t for t in result.new if t.category == "salary" or (t.amount >= 1000 and "salary" in t.description.lower())
    ]
    if salary:
        events.append(("salary.detected", {"user_id": user_id, "transactions": [_brief(t) for t in salary]}))
    rest = [t for t in result.new if t not in salary]
    if rest:
        events.append(
            (
                "transactions.new",
                {"user_id": user_id, "count": len(rest), "transactions": [_brief(t) for t in rest[:20]]},
            )
        )
    return events
