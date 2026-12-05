from __future__ import annotations

from datetime import date

import pytest

from myner.bank.broker import events_for
from myner.devclock import inject_salary
from myner.ports import ConflictError


def test_agent_db_roundtrip_and_conflict(c):
    store = c.agent_dbs
    co = store.checkout("alice")
    assert co.etag is None
    with co.connect() as conn:
        conn.execute("INSERT INTO runs(wake_id, kind, summary) VALUES ('w1', 'chat', 'retire early')")
    etag = store.commit(co)
    store.release(co)

    a, b = store.checkout("alice"), store.checkout("alice")
    assert a.etag == b.etag == etag
    assert a.connect().execute("SELECT summary FROM runs").fetchone()[0] == "retire early"
    store.commit(a)
    with pytest.raises(ConflictError):  # b checked out the old version: its write must lose
        store.commit(b)


def test_bank_sync_first_then_incremental(c):
    co = c.agent_dbs.checkout("alice")
    conn = co.connect()
    first = c.broker.sync("alice", conn)
    assert first.first_sync and len(first.new) > 50
    assert events_for("alice", first)[0][0] == "bank.connected"

    again = c.broker.sync("alice", conn)
    assert not again.first_sync and again.new == []
    assert events_for("alice", again) == []

    inject_salary(c, "alice", 3200)
    third = c.broker.sync("alice", conn)
    kinds = [k for k, _ in events_for("alice", third)]
    assert kinds == ["salary.detected"]
    assert conn.execute("SELECT count(*) FROM bank_transactions WHERE booking_date = ?", (date.today().isoformat(),))


def test_fixture_data_is_deterministic(c):
    a = c.bank.transactions("bob", "bob-current", date(2000, 1, 1))
    b = c.bank.transactions("bob", "bob-current", date(2000, 1, 1))
    assert [t.id for t in a] == [t.id for t in b]
    assert {t.category for t in a} >= {"salary", "subscription", "bank_fee", "groceries"}


def test_sync_records_the_bank_balance(c):
    co = c.agent_dbs.checkout("alice")
    conn = co.connect()
    c.broker.sync("alice", conn)
    moved = conn.execute("SELECT sum(amount) FROM bank_transactions").fetchone()[0]
    amount, as_of = conn.execute("SELECT amount, as_of FROM bank_balances WHERE account_id='alice-current'").fetchone()
    assert amount == pytest.approx(850.0 + moved, abs=0.01) and amount > 0
    assert as_of == date.today().isoformat()

    inject_salary(c, "alice", 3200)  # the balance follows new money in
    c.broker.sync("alice", conn)
    after = conn.execute("SELECT amount FROM bank_balances WHERE account_id='alice-current'").fetchone()[0]
    assert after == pytest.approx(amount + 3200, abs=0.01)
