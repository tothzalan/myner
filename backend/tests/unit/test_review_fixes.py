"""Regression tests for bugs found in the backend review (sync window, masking, cache races)."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import date, timedelta

from myner.adapters.memory import MemoryBlobStore
from myner.bank.broker import BankBroker
from myner.core.agent_db import SCHEMA, AgentDbStore
from myner.llm.pseudonymise import Pseudonymiser
from myner.models import Account, Transaction
from myner.ports import ConflictError


class TwoAccounts:
    """acc1 has been synced for months; acc2 is added later with 90 days of history."""

    def __init__(self) -> None:
        self.accounts_ = [Account(id="acc1", name="Main", iban="X1", currency="EUR")]
        self.history: dict[str, list[Transaction]] = {"acc1": [], "acc2": []}
        today = date.today()
        for i in range(90):
            d = today - timedelta(days=i)
            self.history["acc2"].append(
                Transaction(
                    id=f"b{i}",
                    account_id="acc2",
                    booking_date=d,
                    amount=-1.0,
                    currency="EUR",
                    counterparty="Shop",
                    description="x",
                )
            )

    def accounts(self, user_id: str) -> list[Account]:
        return self.accounts_

    def transactions(self, user_id: str, account_id: str, since: date) -> list[Transaction]:
        return [t for t in self.history[account_id] if t.booking_date >= since]


def _txn(tid: str, account: str, day: date) -> Transaction:
    return Transaction(
        id=tid, account_id=account, booking_date=day, amount=-5.0, currency="EUR", counterparty="Shop", description="x"
    )


def test_a_newly_added_account_gets_its_full_history():
    bank, conn = TwoAccounts(), sqlite3.connect(":memory:")
    conn.executescript(SCHEMA)
    bank.history["acc1"] = [_txn("a1", "acc1", date.today())]
    BankBroker(bank).sync("alice", conn)
    bank.accounts_.append(Account(id="acc2", name="Savings", iban="X2", currency="EUR"))
    result = BankBroker(bank).sync("alice", conn)
    assert not result.first_sync
    assert len([t for t in result.new if t.account_id == "acc2"]) == 90


def test_a_future_dated_row_does_not_hide_todays_transactions():
    bank, conn = TwoAccounts(), sqlite3.connect(":memory:")
    conn.executescript(SCHEMA)
    bank.history["acc1"] = [_txn("future", "acc1", date.today() + timedelta(days=20))]
    BankBroker(bank).sync("alice", conn)
    bank.history["acc1"].append(_txn("today", "acc1", date.today()))
    assert [t.id for t in BankBroker(bank).sync("alice", conn).new] == ["today"]


def test_accented_names_are_masked_inside_json():
    import json

    p = Pseudonymiser(names=["Dániel Kovács"])
    masked = p.mask(json.dumps({"stdout": "about me: Dániel Kovács, Budapest"}))
    assert "niel" not in masked and "PERSON_1" in masked
    assert p.mask("Dániel Kovács") == "PERSON_1"


def test_concurrent_checkouts_and_commits_never_lose_committed_data(tmp_path):
    """Two API threads/worker on one cache dir: a reader must never see a half-written cache file."""
    store = AgentDbStore(MemoryBlobStore(), cache_dir=tmp_path / "cache")
    co = store.checkout("alice")
    conn = co.connect()
    with conn:
        conn.executemany("INSERT INTO runs(wake_id) VALUES (?)", [(f"w{i}",) for i in range(30)])
    conn.close()
    store.commit(co)
    store.release(co)

    stop, bad = threading.Event(), []

    def writer() -> None:
        while not stop.is_set():
            co = store.checkout("alice")
            try:
                conn = co.connect()
                n = conn.execute("SELECT count(*) FROM runs").fetchone()[0]
                if n < 30:
                    bad.append(n)
                conn.execute("UPDATE runs SET summary = ? WHERE wake_id = 'w0'", (str(n),))
                conn.commit()
                conn.close()
                store.commit(co)
            except ConflictError:
                pass
            finally:
                store.release(co)

    threads = [threading.Thread(target=writer) for _ in range(4)]
    for t in threads:
        t.start()
    threading.Event().wait(1.5)
    stop.set()
    for t in threads:
        t.join()
    assert bad == []
    co = store.checkout("alice")
    conn = co.connect()
    assert conn.execute("SELECT count(*) FROM runs").fetchone()[0] == 30
    conn.close()
    store.release(co)


# ---- second batch: reconnects, ids, currencies, masked ids, one wake per user ----


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA)
    return conn


class OneAccount:
    def __init__(self, account_id: str, balance: float) -> None:
        self.account = Account(id=account_id, name="Main", iban="HU00 1111", currency="EUR", balance=balance)
        self.txns = [_txn("t1", account_id, date.today())]

    def accounts(self, user_id: str) -> list[Account]:
        return [self.account]

    def transactions(self, user_id: str, account_id: str, since: date) -> list[Transaction]:
        return [t.model_copy(update={"account_id": account_id}) for t in self.txns if t.booking_date >= since]


def test_a_reconnect_does_not_count_the_balance_twice():
    conn = _db()
    BankBroker(OneAccount("old-uid", 1000.0)).sync("alice", conn)
    BankBroker(OneAccount("new-uid", 1000.0)).sync("alice", conn)  # same IBAN, new session uid
    assert conn.execute("SELECT account_id, amount FROM bank_balances").fetchall() == [("new-uid", 1000.0)]
    assert conn.execute("SELECT id FROM bank_accounts").fetchall() == [("new-uid",)]
    assert conn.execute("SELECT DISTINCT account_id FROM bank_transactions").fetchall() == [("new-uid",)]


def test_payments_without_a_bank_reference_keep_distinct_ids():
    from myner.bank.parser import parse_transactions

    def raw(name: str) -> dict:
        return {
            "booking_date": "2026-12-01",
            "credit_debit_indicator": "DBIT",
            "transaction_amount": {"amount": "4.50", "currency": "EUR"},
            "creditor": {"name": name},
        }

    txns = parse_transactions([raw("Costa"), raw("Starbucks"), raw("Costa")], "acc1", account_key="HU001111")
    assert len({t.id for t in txns}) == 3
    again = parse_transactions([raw("Costa"), raw("Starbucks"), raw("Costa")], "new-uid", account_key="HU001111")
    assert {t.id for t in again} == {t.id for t in txns}  # same ids after a reconnect: no duplicates


def test_a_signed_amount_without_an_indicator_keeps_its_sign():
    from myner.bank.parser import parse_transactions

    (t,) = parse_transactions(
        [{"booking_date": "2026-12-01", "transaction_amount": {"amount": "-25.00", "currency": "EUR"}}], "acc1"
    )
    assert t.amount == -25.0


def test_insights_never_add_currencies_or_count_savings_transfers_as_spending():
    from myner.core.insights import compute_insights

    conn = _db()
    today = date.today()
    conn.executemany(
        "INSERT INTO bank_balances VALUES (?,?,?,?)",
        [("eur", 1200.0, "EUR", today.isoformat()), ("huf", 400000.0, "HUF", today.isoformat())],
    )
    rows = [
        ("a", "eur", -50.0, "EUR", "Shop", "groceries"),
        ("b", "eur", -40.0, "EUR", "Shop", "groceries"),
        ("c", "eur", -500.0, "EUR", "Savings pot", "savings"),
        ("d", "huf", -20000.0, "HUF", "Bolt", "transport"),
    ]
    conn.executemany(
        "INSERT INTO bank_transactions(id, account_id, booking_date, amount, currency, counterparty, category) "
        "VALUES (?,?,?,?,?,?,?)",
        [(i, a, (today - timedelta(days=1)).isoformat(), amt, cur, who, cat) for i, a, amt, cur, who, cat in rows],
    )
    out = compute_insights(conn, period="30d", today=today)
    assert out.currency == "EUR" and out.other_currencies == ["HUF"]
    assert out.runway.current_balance == 1200.0
    assert out.breakdown.total_spent == 90.0


def test_short_ids_do_not_rewrite_dates_or_merchants():
    p = Pseudonymiser(names=["Dan"], transaction_ids=["2026"])
    assert p.mask("booked 2026-12-01 at Danube Cafe for Dan") == "booked 2026-12-01 at Danube Cafe for PERSON_1"


def test_shell_commands_keep_the_masked_ids_that_match_bank_db(monkeypatch):
    from types import SimpleNamespace

    from myner.core import tools

    seen = []
    monkeypatch.setitem(
        tools.TOOLS, "shell", tools.Tool("shell", "", tools.ShellArgs, lambda ctx, a: seen.append(a.command) or {})
    )
    p = Pseudonymiser(transaction_ids=["tx-abc"], scope="alice")
    token = p.mask("tx-abc")
    tools.execute(SimpleNamespace(pseudo=p), "shell", json.dumps({"command": f"grep {token} readonly/x"}))
    assert seen == [f"grep {token} readonly/x"]


def test_a_second_wake_for_the_same_user_waits_its_turn(c, monkeypatch):
    import pytest

    from myner.core import wake
    from myner.models import WakeMessage

    monkeypatch.setattr(wake, "LOCK_WAIT_S", 0.2)
    c.state.put({"pk": "user#alice", "sk": "lock", "wake_id": "other", "expires_at": 2**31})
    msg = WakeMessage(user_id="alice", kind="bank_sync", reason="test")
    with pytest.raises(wake.WakeBusy):
        wake.WakeHandler(c).handle(msg)
    assert c.state.get(f"wake#{msg.id}", "claim") is None  # released: the queue redelivers it later
    c.state.delete("user#alice", "lock")
    assert wake.WakeHandler(c).handle(msg).status == "done"
    assert c.state.get("user#alice", "lock") is None


# ---- parallel bank reads ----


class BarrierBank:
    """Every account's transactions wait for all the others: the sync only finishes if they are read at once."""

    def __init__(self, n: int) -> None:
        self.accounts_ = [Account(id=f"acc{i}", name=f"A{i}", iban=f"X{i}", currency="EUR") for i in range(n)]
        self.barrier = threading.Barrier(n, timeout=5)
        self.threads: set[int] = set()

    def accounts(self, user_id: str) -> list[Account]:
        return self.accounts_

    def transactions(self, user_id: str, account_id: str, since: date) -> list[Transaction]:
        self.threads.add(threading.get_ident())
        self.barrier.wait()
        return [_txn(f"{account_id}-t{j}", account_id, date.today() - timedelta(days=j)) for j in range(3)]


def test_sync_reads_every_accounts_transactions_at_once():
    bank, conn = BarrierBank(4), _db()
    result = BankBroker(bank).sync("alice", conn)
    assert len(bank.threads) == 4
    # Written in account order on the caller's connection, whatever order the reads finished in.
    assert [t.id for t in result.new] == [f"acc{i}-t{j}" for i in range(4) for j in range(3)]
    assert conn.execute("SELECT count(*) FROM bank_transactions").fetchone()[0] == 12


def test_a_failed_account_read_fails_the_sync_and_writes_nothing():
    class Broken(BarrierBank):
        def transactions(self, user_id: str, account_id: str, since: date) -> list[Transaction]:
            if account_id == "acc1":
                raise RuntimeError("bank down")
            return []

    bank, conn = Broken(2), _db()
    try:
        BankBroker(bank).sync("alice", conn)
        raise AssertionError("expected the sync to fail")
    except RuntimeError as e:
        assert "bank down" in str(e)
    assert conn.execute("SELECT count(*) FROM bank_accounts").fetchone()[0] == 0


def test_balances_and_transactions_are_read_together_when_accounts_are_known_upfront():
    class SessionBank(BarrierBank):
        """Like Enable Banking: the accounts are known without a request; their balances need one."""

        def __init__(self, n: int) -> None:
            super().__init__(n)
            self.barrier = threading.Barrier(n + 1, timeout=5)  # n transaction reads + the balance read

        def listed_accounts(self, user_id: str) -> list[Account]:
            return self.accounts_

        def accounts(self, user_id: str) -> list[Account]:
            self.barrier.wait()
            return [a.model_copy(update={"balance": 7.0}) for a in self.accounts_]

    bank, conn = SessionBank(3), _db()
    result = BankBroker(bank).sync("alice", conn)
    assert len(result.new) == 9
    assert conn.execute("SELECT count(*) FROM bank_balances WHERE amount = 7.0").fetchone()[0] == 3
