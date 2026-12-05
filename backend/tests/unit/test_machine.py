"""The user's machine: the home persists through S3, the read-only copy is fresh every wake and never saved."""

from __future__ import annotations

import io
import sqlite3
import tarfile

import pytest

from myner.core.machine import UserMachine, home_key, readonly_copy, saved_tools
from myner.core.memory import Memory, Policy
from myner.ports import ConflictError

USER = Policy(actor="user")


@pytest.fixture
def setup(c):
    co = c.agent_dbs.checkout("alice")
    with co.connect() as conn:
        c.broker.sync("alice", conn)
    mco = c.memory_dbs.checkout("alice")
    mem = Memory(mco.connect())
    mem.create("goals", "What the user is saving for", "- Emergency fund of 6,000 by June 2027", USER)
    mem.create("health", "Health", "- Therapy every Tuesday", USER)  # sensitive: the user wrote it
    with mem.conn:
        mem.add_turn("user", "I want to stop buying takeaway", "w0")
    yield co, mem
    c.agent_dbs.release(co)


def machine(c, co, mem) -> UserMachine:
    return UserMachine("alice", c.machines, c.blobs, lambda: readonly_copy(co, mem))


def members(c) -> list[str]:
    data, _ = c.blobs.get(home_key("alice"))
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        return sorted(m.name.removeprefix("./") for m in tar.getmembers() if m.isfile())


def test_home_persists_between_wakes_and_readonly_is_never_saved(c, setup):
    co, mem = setup
    m = machine(c, co, mem)
    assert not m.save()  # never opened: nothing to save, no machine started
    s = m.session()
    assert s.run("ls readonly readonly/memories", timeout_s=10).stdout.split() == [
        "readonly:", "bank.db", "chats.jsonl", "memories", "readonly/memories:", "goals.md"
    ]  # fmt: skip
    assert b"Emergency fund" in s.read_file("readonly/memories/goals.md")
    assert b"takeaway" in s.read_file("readonly/chats.jsonl")
    write = s.run("echo hacked > readonly/memories/goals.md", timeout_s=10)
    assert write.exit_code != 0  # the copy is read-only
    s.run('mkdir -p tools && printf \'"""Count transactions."""\\nprint(1)\\n\' > tools/count.py', timeout_s=10)
    assert m.save()
    m.close()
    assert members(c) == ["tools/count.py"]  # readonly/ is left out of the archive
    assert saved_tools(c.blobs, "alice") == [("tools/count.py", "Count transactions.")]

    # Next wake: memory changed in between; the home is back, the copy is fresh.
    mem.str_replace("goals", "June 2027", "March 2027", USER)
    m2 = machine(c, co, mem)
    s2 = m2.session()
    assert s2.run("python3 tools/count.py", timeout_s=10).stdout == "1\n"
    assert b"March 2027" in s2.read_file("readonly/memories/goals.md")
    assert not m2.save()  # nothing changed outside readonly/
    m2.close()


def test_sensitive_topics_and_chats_follow_the_users_settings(c, setup):
    co, mem = setup
    files = readonly_copy(co, mem)
    assert "memories/health.md" not in files and "chats.jsonl" in files
    mem.set_setting("include_sensitive", "1")
    mem.set_setting("chat_search", "0")
    files = readonly_copy(co, mem)
    assert "memories/health.md" in files and "chats.jsonl" not in files


def test_readonly_bank_copy_omits_account_and_free_text_identifiers(c, setup):
    co, _ = setup
    with co.connect() as conn:
        account_id, iban = conn.execute("SELECT id, iban FROM bank_accounts LIMIT 1").fetchone()
        txn_id, txn_account, counterparty, description = conn.execute(
            "SELECT id, account_id, counterparty, description FROM bank_transactions LIMIT 1"
        ).fetchone()

    data = readonly_copy(co, None)["bank.db"]
    db = sqlite3.connect(":memory:")
    db.deserialize(data)
    account_columns = {row[1] for row in db.execute("PRAGMA table_info(bank_accounts)")}
    transaction_columns = {row[1] for row in db.execute("PRAGMA table_info(bank_transactions)")}
    assert "iban" not in account_columns
    assert "description" not in transaction_columns and "synced_at" not in transaction_columns

    account = db.execute("SELECT id, name FROM bank_accounts LIMIT 1").fetchone()
    txn = db.execute(
        "SELECT id, account_id, counterparty FROM bank_transactions WHERE counterparty=?", (counterparty,)
    ).fetchone()
    assert account[0].startswith("ACCOUNT_") and account[0] != account_id
    assert account[1] == "Current account"
    assert txn[0].startswith("TXN_") and txn[0] != txn_id
    assert txn[1].startswith("ACCOUNT_") and txn[1] != txn_account
    assert txn[2] == counterparty
    assert (
        account_id.encode() not in data
        and txn_id.encode() not in data
        and iban.encode() not in data
        and description.encode() not in data
    )

    next_data = readonly_copy(co, None)["bank.db"]
    next_db = sqlite3.connect(":memory:")
    next_db.deserialize(next_data)
    assert next_db.execute("SELECT id FROM bank_accounts LIMIT 1").fetchone()[0] == account[0]
    next_txn = next_db.execute("SELECT id FROM bank_transactions WHERE counterparty=?", (counterparty,)).fetchone()[0]
    assert next_txn == txn[0]
    next_db.close()
    db.close()


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Current account", "Current account"),
        ("Savings", "Savings"),
        ("Alice's holiday account", "Account"),
        (None, "Account"),
    ],
)
def test_bank_copy_keeps_only_coarse_account_type(name, expected):
    from myner.core.machine import _safe_account_name

    assert _safe_account_name(name) == expected


def test_a_concurrent_wake_that_saved_first_wins(c, setup):
    co, mem = setup
    first, second = machine(c, co, mem), machine(c, co, mem)
    for m, name in ((first, "a"), (second, "b")):
        m.session().write_file(f"notes/{name}.txt", b"x")
    assert first.save()
    with pytest.raises(ConflictError):
        second.save()
    first.close()
    second.close()
