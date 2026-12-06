"""Bank broker: the only writer of bank_* tables. Read-only towards the bank, never moves money.

sync() pulls accounts and transactions from the BankSource into the user's agent.db and returns
what was new. events_for() turns new data into the bank events that wake the agent.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from myner.models import Account, Transaction, utcnow
from myner.ports import BankSource

log = logging.getLogger(__name__)

INITIAL_LOOKBACK_DAYS = 180
OVERLAP_DAYS = 5  # banks back-date bookings; re-read a few days and dedupe on id
# Accounts whose transactions are read from the bank at once. Only the reads run in threads: every
# write to agent.db stays on the caller's thread and connection.
MAX_PARALLEL = 8


@dataclass
class SyncResult:
    first_sync: bool
    accounts: int
    new: list[Transaction] = field(default_factory=list)


class BankBroker:
    def __init__(self, source: BankSource) -> None:
        self.source = source

    def sync(self, user_id: str, conn: sqlite3.Connection) -> SyncResult:
        first = conn.execute("SELECT 1 FROM bank_transactions LIMIT 1").fetchone() is None
        started = time.monotonic()
        accounts, fetched = self._read(user_id, conn)
        log.info("bank sync %s: %d account(s) read in %.2fs", user_id, len(accounts), time.monotonic() - started)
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
                for t in fetched[a.id]:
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

    def _read(self, user_id: str, conn: sqlite3.Connection) -> tuple[list[Account], dict[str, list[Transaction]]]:
        """Every account (with its balance) and each one's new transactions, read from the bank at once.

        A source that can list its accounts without asking the bank (Enable Banking, from the saved session)
        gets its balance requests and transaction requests all in flight together; any other source lists
        its accounts first. Only reads run in threads: agent.db is touched on this thread alone.
        """
        listed = getattr(self.source, "listed_accounts", None)
        known = listed(user_id) if listed else None
        if not known:
            accounts = self.source.accounts(user_id)
            return accounts, self._transactions(user_id, conn, accounts)
        with ThreadPoolExecutor(max_workers=1) as one:
            balances = one.submit(self.source.accounts, user_id)
            fetched = self._transactions(user_id, conn, known)
            accounts = balances.result()
        # An account the session didn't list (never expected): read it now rather than skip it.
        missing = [a for a in accounts if a.id not in fetched]
        return accounts, {**fetched, **self._transactions(user_id, conn, missing, retire=False)}

    def _transactions(
        self, user_id: str, conn: sqlite3.Connection, accounts: list[Account], *, retire: bool = True
    ) -> dict[str, list[Transaction]]:
        if not accounts:
            return {}
        if retire:  # retire takes the full account list: accounts it isn't given lose their balance
            with conn:
                # Before the windows are read: a reconnected account's history moves to its new id first, so
                # it keeps syncing from its last date instead of reading the full lookback again.
                self._retire_old_accounts(conn, accounts)
        since = {a.id: self._since(conn, a.id) for a in accounts}
        with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL, len(accounts))) as pool:
            reads = pool.map(lambda a: self.source.transactions(user_id, a.id, since[a.id]), accounts)
            return dict(zip([a.id for a in accounts], reads, strict=True))

    @staticmethod
    def _retire_old_accounts(conn: sqlite3.Connection, accounts: list[Account]) -> None:
        """A reconnect gives the same bank account a new id. Move its history to the new id and drop the old
        account and balance, so the balance is never counted twice. Accounts the bank no longer lists lose
        their balance (their transactions stay as history). An empty list (a bank hiccup) changes nothing."""
        if not accounts:
            return
        current = {a.id for a in accounts}
        for a in accounts:
            iban = a.iban.replace(" ", "")
            if not iban:
                continue
            for (old,) in conn.execute(
                "SELECT id FROM bank_accounts WHERE replace(iban, ' ', '') = ? AND id != ?", (iban, a.id)
            ).fetchall():
                if old not in current:
                    conn.execute("UPDATE bank_transactions SET account_id = ? WHERE account_id = ?", (a.id, old))
        marks = ",".join("?" * len(current))
        conn.execute(f"DELETE FROM bank_balances WHERE account_id NOT IN ({marks})", tuple(current))
        conn.execute(f"DELETE FROM bank_accounts WHERE id NOT IN ({marks})", tuple(current))

    @staticmethod
    def _since(conn: sqlite3.Connection, account_id: str) -> date:
        """Per account: a newly added (or reconnected) account gets its full history, not another
        account's last date. Future-dated rows (value dates, demo edits) never push the window past today."""
        today = date.today()
        last = conn.execute(
            "SELECT max(booking_date) FROM bank_transactions WHERE account_id = ?", (account_id,)
        ).fetchone()[0]
        if last is None:
            return today - timedelta(days=INITIAL_LOOKBACK_DAYS)
        return min(date.fromisoformat(last), today) - timedelta(days=OVERLAP_DAYS)


def purge(conn: sqlite3.Connection) -> None:
    """Forget every synced bank row (the user disconnected their bank)."""
    with conn:
        for table in ("bank_transactions", "bank_balances", "bank_accounts"):
            conn.execute(f"DELETE FROM {table}")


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
