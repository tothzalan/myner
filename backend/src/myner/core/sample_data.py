"""Sample data so the app is explorable before any bank is connected. MOCK.

`connect_sample` is what the app uses (from the hidden demo menu): it connects the sample bank the way a
real bank connects, so Otis writes a live first look from it, through the same Connected screen.

`seed_sample_data` syncs the fixture bank into the user's agent.db, then writes a forecast, a mock
source, a first-look story with its subscriptions chart, a couple of open proposals and one active
watcher — all without an LLM — so every screen (Home, Your money, Needs you, Watching, You) has data
to explore. Everything it creates is disclosed sample/mock data, never real banking data, and it is
idempotent: re-running it skips what is already there.
"""

from __future__ import annotations

import logging
import sqlite3
from typing import Any

from myner.bank.sample import mark_sample
from myner.container import Container
from myner.core import insights, loop
from myner.core.machine import UserMachine, readonly_copy
from myner.core.product import (
    GlanceIn,
    GlanceStore,
    Source,
    SourceStore,
    consent_until,
    expected_payday,
)
from myner.core.proposals import Conflict, Proposal, ProposalStore
from myner.core.watchers import Watcher, WatcherStore
from myner.devclock import enqueue_sync

log = logging.getLogger(__name__)

SAMPLE_SOURCE_ID = "src-sample"
SAMPLE_WATCHER_ID = "subscription-check"
FORECAST_BUFFER = 0.1  # share of the free balance held back from safe to spend

_SAMPLE_WATCHER_SCRIPT = '''"""Sample watcher: subscriptions in the bank data. MOCK (seeded, not agent-written)."""
import json
import sqlite3

conn = sqlite3.connect("readonly/bank.db")
rows = conn.execute(
    "SELECT counterparty, amount FROM bank_transactions "
    "WHERE category = 'subscription' AND amount < 0 GROUP BY counterparty ORDER BY min(booking_date)"
).fetchall()
total = -sum(r[1] for r in rows)
print(json.dumps({"summary": f"{len(rows)} subscriptions at {total:.2f} a month", "findings": []}))
'''


def connect_sample(c: Container, user_id: str) -> Source:
    """Connect the sample bank like a real one: save a mock source, start the sync, and let the first sync
    wake Otis (bank.connected) for a live first look. Nothing is pre-written: the story, the watcher and
    the forecast come from his run, with the deterministic first look as the fallback if it fails."""
    mark_sample(c.state, user_id)  # until a real bank is connected, syncs read the fixture bank
    accounts = [
        {"id": a.id, "name": a.name or "Account", "iban": a.iban, "currency": a.currency}
        for a in c.overlay.accounts(user_id)  # the bank a sample user's syncs read
    ]
    store = SourceStore(c.state)
    store.delete(user_id, SAMPLE_SOURCE_ID)  # fresh account list on a repeat connect
    _ensure_source(c, user_id, accounts)
    enqueue_sync(c, user_id)
    loop.schedule_recap(c, user_id)
    return next(s for s in store.list(user_id) if s.id == SAMPLE_SOURCE_ID)


def seed_sample_data(c: Container, user_id: str) -> dict[str, Any]:
    """Seed disclosed mock data and return what changed. Safe to call again (idempotent)."""
    mark_sample(c.state, user_id)  # until a real bank is connected, syncs read the fixture bank
    bank = _sync_bank(c, user_id)
    _write_forecast(c, user_id, bank["currency"], bank["balance"] - bank["bills_due"], bank["payday"])
    source_added = _ensure_source(c, user_id, bank["accounts"])
    watcher_added = _ensure_watcher(c, user_id)
    proposal_ids = _ensure_proposals(c, user_id, bank)
    story_written = loop.ensure_first_look(c, user_id)

    return {
        "seeded": True,
        "mock": True,
        "transactions": bank["new_transactions"],
        "source": SAMPLE_SOURCE_ID if source_added else "already-present",
        "proposals": proposal_ids,
        "watcher": SAMPLE_WATCHER_ID if watcher_added else "already-present",
        "story": "first_look" if story_written else "already-present",
    }


def _sync_bank(c: Container, user_id: str) -> dict[str, Any]:
    co = c.agent_dbs.checkout(user_id)
    try:
        conn = co.connect()
        try:
            result = c.broker.sync(user_id, conn)
            currency = _currency(conn)
            balance = round(float(conn.execute("SELECT coalesce(sum(amount), 0) FROM bank_balances").fetchone()[0]), 2)
            try:
                payday = expected_payday(conn)
            except sqlite3.DatabaseError:
                payday = None
            accounts = [dict(r) for r in conn.execute("SELECT id, name, iban FROM bank_accounts ORDER BY id")]
            sub_total = _latest_monthly_total(conn, "category = 'subscription'")
            fee_total = _latest_monthly_total(conn, "category = 'bank_fee'")
            sub_names = [
                r[0]
                for r in conn.execute(
                    "SELECT counterparty FROM bank_transactions WHERE category = 'subscription' AND amount < 0 "
                    "GROUP BY counterparty ORDER BY min(amount)"
                ).fetchall()
            ]
            # Bills still due before payday: what "safe to spend" holds back (the runway's own detection).
            bills_due = sum(b.amount for b in insights.compute_insights(conn).runway.upcoming_bills)
            sub_ids = [
                r[0]
                for r in conn.execute(
                    "SELECT id FROM bank_transactions WHERE category = 'subscription' AND amount < 0 "
                    "ORDER BY booking_date DESC LIMIT 8"
                ).fetchall()
            ]
            fee_ids = [
                r[0]
                for r in conn.execute(
                    "SELECT id FROM bank_transactions WHERE category = 'bank_fee' AND amount < 0 "
                    "ORDER BY booking_date DESC LIMIT 8"
                ).fetchall()
            ]
            rises = _price_rises(conn)
            fee_history = [
                round(-float(r[0]), 2)
                for r in reversed(
                    conn.execute(
                        "SELECT amount FROM bank_transactions WHERE category = 'bank_fee' AND amount < 0 "
                        "ORDER BY booking_date DESC LIMIT 4"
                    ).fetchall()
                )
            ]
        finally:
            conn.close()
    finally:
        c.agent_dbs.commit(co)
        c.agent_dbs.release(co)

    return {
        "price_rises": rises,
        "fee_history": fee_history,
        "fee_alternative": _cheapest_package_month(c, user_id) if currency == "HUF" else None,
        "currency": currency,
        "balance": balance,
        "payday": payday,
        "accounts": accounts,
        "subscription_total": sub_total,
        "fee_total": fee_total,
        "subscription_names": sub_names,
        "bills_due": round(bills_due, 2),
        "subscription_ids": sub_ids,
        "fee_ids": fee_ids,
        "new_transactions": len(result.new),
    }


def _price_rises(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Regular charges whose price went up, as the platform counts them (first_look_facts), each with the
    ids and amounts of its last four charges."""
    out = []
    for r in insights.first_look_facts(conn).get("recurring") or []:
        if not r.get("previous") or r["amount"] <= r["previous"]:
            continue
        rows = conn.execute(
            "SELECT id, amount FROM bank_transactions WHERE counterparty = ? AND amount < 0 "
            "ORDER BY booking_date DESC LIMIT 4",
            (r["counterparty"],),
        ).fetchall()
        out.append(
            {
                **r,
                "ids": [row[0] for row in rows],
                "history": [round(-float(row[1]), 2) for row in reversed(rows)],
            }
        )
    return out


def _cheapest_package_month(c: Container, user_id: str) -> float | None:
    """The cheapest account package's monthly cost in the MNB profile the fee comparison would pick."""
    try:
        from myner.core import demo, market_data

        pkg = demo.bank_package(c, user_id)
        profiles = {p["slug"]: p for p in market_data.store_for(c.settings).bank_packages()["profiles"]}
        return round(profiles[pkg["profile"]]["packages"][0]["annual_fee_huf"] / 12)
    except Exception:
        log.warning("sample data: no bank package comparison for %s", user_id, exc_info=True)
        return None


def _latest_monthly_total(conn: sqlite3.Connection, where: str) -> float:
    """The sum of the most recent charge per counterparty (a monthly-ish total), positive."""
    rows = conn.execute(
        f"SELECT t.amount FROM bank_transactions t "
        f"JOIN (SELECT counterparty, max(booking_date) d FROM bank_transactions "
        f"WHERE {where} AND amount < 0 GROUP BY counterparty) m "
        f"ON t.counterparty = m.counterparty AND t.booking_date = m.d"
    ).fetchall()
    return round(-sum(float(r[0]) for r in rows), 2)


def _currency(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT currency FROM bank_balances LIMIT 1").fetchone()
    if row and row[0]:
        return str(row[0]).upper()
    row = conn.execute(
        "SELECT currency FROM bank_transactions GROUP BY currency ORDER BY count(*) DESC LIMIT 1"
    ).fetchone()
    if row and row[0]:
        return str(row[0]).upper()
    return "EUR"


def _write_forecast(c: Container, user_id: str, currency: str, free: float, payday: Any) -> None:
    """Safe to spend = the balance minus the bills still due before payday, minus a small buffer (never below
    zero). Without the buffer, a week with no bills before payday showed safe to spend equal to today's
    balance, which reads as the balance relabelled (the forecast prompt keeps the same buffer)."""
    safe = round(max(0.0, free * (1 - FORECAST_BUFFER)), 2)
    GlanceStore(c.state).save_forecast(
        user_id,
        GlanceIn(
            safe_to_spend=safe,
            low=round(safe - 200.0, 2),
            high=round(safe + 200.0, 2),
            payday=payday,
            currency=currency,
        ),
        source="sample-data",
    )


def _ensure_source(c: Container, user_id: str, accounts: list[dict[str, Any]]) -> bool:
    store = SourceStore(c.state)
    if any(s.id == SAMPLE_SOURCE_ID for s in store.list(user_id)):
        return False
    store.put(
        user_id,
        Source(
            id=SAMPLE_SOURCE_ID,
            bank="sample",
            name="Sample Bank",
            accounts=[
                {
                    "id": a["id"],
                    "name": a["name"] or "Account",
                    "iban_last4": (a["iban"] or "").replace(" ", "")[-4:],
                    **({"currency": a["currency"]} if a.get("currency") else {}),
                }
                for a in accounts
            ],
            valid_until=consent_until(days=180),
            mock=True,
        ),
    )
    return True


def _ensure_watcher(c: Container, user_id: str) -> bool:
    ws = WatcherStore(c.state, c.scheduler)
    if ws.get(user_id, SAMPLE_WATCHER_ID) is not None:
        return False
    w = Watcher(
        id=SAMPLE_WATCHER_ID,
        title="Subscription check",
        promise="Once a week I compare your subscriptions with last month and tell you if a price changes.",
        does="Compare your subscriptions with last month and tell you if a price changes",
        script="tools/subscription_check.py",
        schedule="weekly",
        because="You have a few subscriptions at steady prices; I watch for any change.",
        state="active",
    )
    _write_watcher_script(c, user_id)
    w = ws.record_run(user_id, w, "quiet", "Subscriptions look steady")
    ws.schedule(user_id, w)
    return True


def _write_watcher_script(c: Container, user_id: str) -> None:
    co = c.agent_dbs.checkout(user_id)
    machine: UserMachine | None = None
    try:
        machine = UserMachine(user_id, c.machines, c.blobs, lambda: readonly_copy(co, None))
        machine.session().write_file("tools/subscription_check.py", _SAMPLE_WATCHER_SCRIPT.encode())
        machine.save()
    except Exception:
        # The watcher still shows; it just can't run its script until one is written.
        log.warning("sample data: could not write the watcher script for %s", user_id, exc_info=True)
    finally:
        if machine is not None:
            machine.close()
        c.agent_dbs.release(co)


def _ensure_proposals(c: Container, user_id: str, bank: dict[str, Any]) -> list[str]:
    store = ProposalStore(c.state)
    created: list[str] = []
    for p in _sample_proposals(bank):
        try:
            store.add(user_id, p)
            created.append(p.id)
        except Conflict:
            pass
    return created


def _sample_proposals(bank: dict[str, Any]) -> list[Proposal]:
    out: list[Proposal] = []
    sub_total = bank["subscription_total"]
    names = bank["subscription_names"]
    cur = bank["currency"]
    for rise in bank.get("price_rises", [])[:1]:
        who, was, now = rise["counterparty"], float(rise["previous"]), float(rise["amount"])
        out.append(
            Proposal(
                kind="action",
                title=f"{who} raised its price",
                because=f"{who} charged {_money(now, cur)} this month instead of the usual {_money(was, cur)}.",
                action="See cheaper plans",
                effect=f"I'll compare {who}'s plans and prices. Nothing changes until you say so.",
                evidence=rise["ids"],
                amount=now - was,
                currency=cur,
                was=was,
                now=now,
                period="month",
                why_now="New this month",
                history=rise["history"],
                payee=who,
                confidence="high",
                urgency="soon",
                dedupe_key=f"sample-price-rise-{who.lower()}",
            )
        )
    if sub_total > 0:
        out.append(
            Proposal(
                kind="action",
                title=f"{len(names)} subscriptions renew every month",
                because=f"{_listed(names)} together cost about {_money(sub_total, cur)} a month.",
                action="Check them",
                effect="I'll show what each one costs and flag any you could pause.",
                evidence=bank["subscription_ids"],
                amount=sub_total,
                confidence="high",
                urgency="soon",
                dedupe_key="sample-subscriptions-audit",
            )
        )
    fee_total = bank["fee_total"]
    if fee_total > 0:
        out.append(
            Proposal(
                kind="action",
                title="You pay more in bank fees than you need to",
                because=f"Your bank charged its account fee again this month, about {_money(fee_total, cur)}.",
                action="Show the 3 cheapest",
                effect="I'll compare your bank's fees with cheaper accounts. I only compare: I can't move your "
                "account.",
                evidence=bank["fee_ids"],
                amount=fee_total,
                currency=cur,
                now=fee_total,
                period="month",
                alternative=bank.get("fee_alternative"),
                why_now="Charged again this month",
                history=bank.get("fee_history", []),
                # High: backed by the MNB package comparison, so it may notify (medium only waits for the recap).
                confidence="high",
                urgency="whenever",
                dedupe_key="sample-bank-fee-check",
            )
        )
    return out


def _listed(names: list[str]) -> str:
    """ "Netflix, Spotify and Adobe"."""
    if len(names) <= 1:
        return "".join(names) or "Your subscriptions"
    return ", ".join(names[:-1]) + " and " + names[-1]


def _money(amount: float, currency: str) -> str:
    """Whole units: "€89", "4 990 Ft"."""
    whole = round(amount)
    if currency == "HUF":
        return f"{whole:,} Ft".replace(",", "\u00a0")
    symbol = {"EUR": "€", "USD": "$", "GBP": "£"}.get(currency)
    return f"{symbol}{whole:,}" if symbol else f"{whole:,} {currency}"
