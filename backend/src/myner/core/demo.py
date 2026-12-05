"""Demo data for the admin page: one-click scenarios and transaction edits, through the DemoOverlay. MOCK.

Every row a scenario adds is a demo row (id "demo-...") in the overlay, never in the real bank, and
"Clear demo data" takes them all out again. Amounts follow the account's currency, so a HUF account
gets HUF-sized numbers. Each change queues a bank sync, so Otis sees it the way it sees real data:
new rows arrive as transactions.new or salary.detected and wake the agent.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from myner.bank.overlay import DemoOverlay, apply_to_db
from myner.container import Container
from myner.devclock import enqueue_sync
from myner.models import Transaction

# Rough size of one euro in other currencies, so demo amounts look plausible next to real ones.
SCALE = {"EUR": 1.0, "USD": 1.1, "GBP": 0.85, "CHF": 0.95, "HUF": 400.0, "CZK": 25.0, "PLN": 4.3, "RON": 5.0}

SCENARIOS = {
    "salary": "Salary arrives: a salary credit today, so the payday flow runs",
    "price_rise": "Price rise: the biggest monthly charge goes up today",
    "hidden_fee": "Hidden fee: a small monthly card fee for the last three months",
    "impulse_spree": "Impulse spree: late-night takeaway and shopping over the last few nights",
}


class NoBankData(Exception):
    """Nothing synced yet: connect a bank first."""


def overlay(c: Container) -> DemoOverlay:
    if c.overlay is None:
        raise RuntimeError("demo data needs the admin page on (set MYNER_ADMIN_TOKEN in the cloud)")
    return c.overlay


def money(amount_eur: float, currency: str) -> float:
    scale = SCALE.get(currency.upper(), 1.0)
    value = amount_eur * scale
    return round(value) if scale >= 10 else round(value, 2)


def _query(c: Container, user_id: str, sql: str, args: tuple = ()) -> list[tuple]:
    co = c.agent_dbs.checkout(user_id)
    try:
        conn = co.connect()
        rows = [tuple(r) for r in conn.execute(sql, args).fetchall()]
        conn.close()
        return rows
    finally:
        c.agent_dbs.release(co)


def main_account(c: Container, user_id: str) -> tuple[str, str]:
    """(account id, currency) of the account with the most transactions."""
    rows = _query(
        c,
        user_id,
        "SELECT t.account_id, coalesce(a.currency, t.currency) FROM bank_transactions t "
        "LEFT JOIN bank_accounts a ON a.id = t.account_id GROUP BY t.account_id ORDER BY count(*) DESC LIMIT 1",
    )
    if not rows:
        raise NoBankData("no bank data yet: connect a bank first")
    return rows[0][0], rows[0][1] or "EUR"


def _txn(account: str, currency: str, day: date, amount: float, counterparty: str, description: str, category: str):
    return Transaction(
        id="demo-",
        account_id=account,
        booking_date=day,
        amount=amount,
        currency=currency,
        counterparty=counterparty,
        description=description,
        category=category,
    )


def build_scenario(c: Container, user_id: str, name: str) -> list[Transaction]:
    """The demo rows a scenario adds (not saved yet)."""
    account, cur = main_account(c, user_id)
    today = date.today()
    if name == "salary":
        last = _query(
            c,
            user_id,
            "SELECT amount, counterparty FROM bank_transactions WHERE category = 'salary' AND amount > 0 "
            "ORDER BY booking_date DESC LIMIT 1",
        )
        amount, payer = last[0] if last else (money(3200, cur), "Employer")
        return [_txn(account, cur, today, float(amount), payer, "Salary", "salary")]
    if name == "price_rise":
        rows = _query(
            c,
            user_id,
            "SELECT counterparty, account_id, amount, category, currency, count(*) n FROM bank_transactions "
            "WHERE amount < 0 AND amount > ? GROUP BY counterparty HAVING n >= 3 "
            "AND max(amount) - min(amount) < ? ORDER BY (category = 'subscription') DESC, amount ASC LIMIT 1",
            (-money(200, cur), money(1, cur)),
        )
        if not rows:
            raise NoBankData("no steady monthly charge to raise yet")
        payee, acct, amount, category, currency, _ = rows[0]
        new = round(float(amount) - money(5, currency), 2)
        return [_txn(acct, currency, today, new, payee, f"{payee} monthly", category or "subscription")]
    if name == "hidden_fee":
        fee = -money(2.99, cur)
        return [
            _txn(account, cur, today - timedelta(days=d), fee, "Card services", "Monthly card fee", "bank_fee")
            for d in (60, 30, 0)
        ]
    if name == "impulse_spree":
        spree = [
            (2, 18.5, "Wolt", "Late-night order 23:48", "takeaway"),
            (2, 64.99, "Amazon", "Order 01:12", "shopping"),
            (1, 22.9, "Foodora", "Late-night order 23:15", "takeaway"),
            (1, 89.0, "Zalando", "Order 00:40", "shopping"),
            (0, 15.4, "Wolt", "Late-night order 00:05", "takeaway"),
            (0, 27.3, "Bolt Food", "Late-night order 23:57", "takeaway"),
        ]
        return [
            _txn(account, cur, today - timedelta(days=d), -money(eur, cur), who, what, cat)
            for d, eur, who, what, cat in spree
        ]
    raise KeyError(name)


def run_scenario(c: Container, user_id: str, name: str) -> dict[str, Any]:
    if name not in SCENARIOS:
        raise KeyError(name)
    ov = overlay(c)
    added = [ov.add(user_id, t) for t in build_scenario(c, user_id, name)]
    msg = enqueue_sync(c, user_id)
    return {"scenario": name, "added": [t.model_dump(mode="json") for t in added], "wake_id": msg.id}


def add_transaction(c: Container, user_id: str, fields: dict[str, Any]) -> dict[str, Any]:
    account, cur = main_account(c, user_id)
    txn = Transaction.model_validate(
        {"id": "demo-", "account_id": account, "currency": cur, "booking_date": date.today(), **fields}
    )
    added = overlay(c).add(user_id, txn)
    return {"added": added.model_dump(mode="json"), "wake_id": enqueue_sync(c, user_id).id}


def _current(c: Container, user_id: str, txn_id: str) -> Transaction | None:
    rows = _query(
        c,
        user_id,
        "SELECT id, account_id, booking_date, amount, currency, counterparty, description, category "
        "FROM bank_transactions WHERE id = ?",
        (txn_id,),
    )
    if not rows:
        return None
    keys = ("id", "account_id", "booking_date", "amount", "currency", "counterparty", "description", "category")
    return Transaction.model_validate(dict(zip(keys, rows[0], strict=True)))


def _write(c: Container, user_id: str, upserts: list[Transaction], deletes: list[str]) -> None:
    co = c.agent_dbs.checkout(user_id)
    try:
        conn = co.connect()
        apply_to_db(conn, upserts, deletes)
        conn.close()
        c.agent_dbs.commit(co)
    finally:
        c.agent_dbs.release(co)


def edit_transaction(c: Container, user_id: str, txn_id: str, changes: dict[str, Any]) -> dict[str, Any]:
    current = _current(c, user_id, txn_id)
    if current is None:
        raise KeyError(txn_id)
    edited = overlay(c).edit(user_id, current, changes)
    _write(c, user_id, [edited], [])
    return {"transaction": edited.model_dump(mode="json"), "wake_id": enqueue_sync(c, user_id).id}


def hide_transaction(c: Container, user_id: str, txn_id: str) -> dict[str, Any]:
    current = _current(c, user_id, txn_id)
    if current is None:
        raise KeyError(txn_id)
    overlay(c).hide(user_id, current)
    _write(c, user_id, [], [txn_id])
    return {"hidden": txn_id, "wake_id": enqueue_sync(c, user_id).id}


def restore_transaction(c: Container, user_id: str, txn_id: str) -> dict[str, Any]:
    back, delete = overlay(c).restore(user_id, txn_id)
    _write(c, user_id, [back] if back else [], [txn_id] if delete else [])
    return {"restored": txn_id, "wake_id": enqueue_sync(c, user_id).id}


def clear(c: Container, user_id: str) -> dict[str, Any]:
    """Take every demo change out: delete added rows, put edited and hidden rows back as the bank sent them."""
    ov = overlay(c)
    upserts: list[Transaction] = []
    deletes: list[str] = []
    for txn_id in list(ov.marks(user_id)):
        back, delete = ov.restore(user_id, txn_id)
        if back:
            upserts.append(back)
        if delete:
            deletes.append(txn_id)
    _write(c, user_id, upserts, deletes)
    return {"cleared": len(upserts) + len(deletes), "wake_id": enqueue_sync(c, user_id).id}


def transactions(c: Container, user_id: str, limit: int = 300) -> dict[str, Any]:
    """agent.db's transactions, newest first, each marked real/added/edited, plus hidden and waiting rows."""
    ov = overlay(c)
    data = ov.load(user_id)
    marks = ov.marks(user_id)
    rows = _query(
        c,
        user_id,
        "SELECT id, account_id, booking_date, amount, currency, counterparty, description, category, synced_at "
        "FROM bank_transactions ORDER BY booking_date DESC, synced_at DESC LIMIT ?",
        (limit,),
    )
    keys = ("id", "account_id", "booking_date", "amount", "currency", "counterparty", "description", "category")
    out = []
    for r in rows:
        row = dict(zip((*keys, "synced_at"), r, strict=True))
        row["source"] = marks.get(row["id"], "real")
        if row["id"] in data["edits"]:
            row["original"] = data["edits"][row["id"]]["original"]
        out.append(row)
    synced = {r["id"] for r in out}
    waiting = [{**t, "source": "added", "waiting": True} for t in data["added"] if t["id"] not in synced]
    hidden = [{**t, "source": "hidden"} for t in data["hidden"].values()]
    accounts = _query(
        c,
        user_id,
        "SELECT a.id, a.name, a.currency, b.amount, b.as_of FROM bank_accounts a "
        "LEFT JOIN bank_balances b ON b.account_id = a.id",
    )
    total = _query(c, user_id, "SELECT count(*) FROM bank_transactions")[0][0]
    return {
        "accounts": [dict(zip(("id", "name", "currency", "balance", "as_of"), a, strict=True)) for a in accounts],
        "transactions": waiting + out,
        "hidden": hidden,
        "total": total,
        "demo_changes": len(marks),
    }
