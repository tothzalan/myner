"""Demo data for the admin page: one-click scenarios and transaction edits, through the DemoOverlay. MOCK.

Every row a scenario adds is a demo row (id "demo-...") in the overlay, never in the real bank, and
"Clear demo data" takes them all out again. Amounts follow the account's currency, so a HUF account
gets HUF-sized numbers. A scenario goes into Otis's data quietly: he sees it the next time he runs (a
chat, a check) but isn't woken. "Wake Otis" then announces the quiet rows the way a bank sync announces
real ones (transactions.new or salary.detected). Edits from the bank tab still sync and wake right away.
"""

from __future__ import annotations

import re
import statistics
from datetime import date, timedelta
from typing import Any

from myner.bank.overlay import DemoOverlay, apply_to_db
from myner.container import Container
from myner.core import market_data
from myner.core.insights import MOVE_CATEGORIES
from myner.core.product import OnboardingProfileStore
from myner.devclock import enqueue_sync
from myner.models import Transaction, WakeMessage

# Rough size of one euro in other currencies, so demo amounts look plausible next to real ones.
SCALE = {"EUR": 1.0, "USD": 1.1, "GBP": 0.85, "CHF": 0.95, "HUF": 400.0, "CZK": 25.0, "PLN": 4.3, "RON": 5.0}

# In the order to demo them: tested end to end, strongest payoff first.
SCENARIOS = {
    "adobe": "Expensive Adobe subscription: Creative Cloud at its Hungarian price, charged monthly for three months",
    "spotify_rise": "Spotify price rise: three months at 1,790 HUF, then this month's charge is today's 2,190 HUF",
    "bank_fees": "Bank fees: three months of a real Hungarian account package that costs more than most",
    "price_rise": "Price rise: the latest charge of your priciest steady subscription is higher than before",
    "impulse_spree": "Impulse spree: late-night takeaway and shopping over the last few nights",
    "hidden_fee": "Hidden fee: a small card fee you've never paid before shows up today",
    "salary": "Salary arrives: a salary credit today, so the payday flow runs",
}

# Adobe and the bank fees come from the same scraped market data Otis's comparison tools read
# (core/market_data.py: GeoPriced subscriptions, MNB account packages), so a comparison lines up with the
# demo charge. These fallbacks are used only if that data is missing. MOCK.
ADOBE_FALLBACK_HUF = 16910
# Spotify Premium's real Hungarian price today (GeoPriced snapshot: 2,190 Ft) and a realistic earlier price,
# so the hero scene's rise is one a juror recognises rather than a made-up doubling. The earlier price and
# the injected charges are MOCK; the new price is the scraped one.
SPOTIFY_OLD_HUF, SPOTIFY_NEW_HUF = 1790, 2190
AGE_FROM_GROUP = {"18-24": 21, "25-34": 30, "35-44": 40, "45-54": 50, "55+": 60}
# Which package in the user's MNB profile the demo bank charges for: the 20th cheapest, the dearest of the
# top 20 MNB lists. A real package that costs a bit more than most, so a cheaper one is worth showing.
BANK_PACKAGE_RANK = 20
QUIET_SK = "demo-quiet"  # ids of scenario rows in Otis's data that no wake has announced yet


class NoBankData(Exception):
    """Nothing synced yet: connect a bank first."""


def overlay(c: Container) -> DemoOverlay:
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
    if name == "hidden_fee":
        # One new fee, never seen before: "hidden" is that it starts quietly, not that it has always been there.
        return [_txn(account, cur, today, -money(2.99, cur), "Card services", "Card account fee", "bank_fee")]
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
    if name == "adobe":
        fee = -_from_huf(adobe_hungary_huf(c), cur)
        return [
            _txn(account, cur, today - timedelta(days=d), fee, "Adobe", "Adobe Creative Cloud", "subscription")
            for d in (60, 30, 0)
        ]
    if name == "spotify_rise":
        old, new = spotify_prices(c)
        plan = [(90, old), (60, old), (30, old), (0, new)]
        what = "Spotify Premium"
        return [
            _txn(account, cur, today - timedelta(days=d), -_from_huf(huf, cur), "Spotify", what, "subscription")
            for d, huf in plan
        ]
    if name == "bank_fees":
        pkg = bank_package(c, user_id)
        monthly = -_from_huf(round(pkg["annual_fee_huf"] / 12), cur)
        what = f"{pkg['package_name']} account package, monthly fee"
        return [
            _txn(account, cur, today - timedelta(days=d), monthly, pkg["bank"], what, "bank_fee") for d in (60, 30, 0)
        ]
    raise KeyError(name)


def _from_huf(huf: float, currency: str) -> float:
    return round(huf) if currency.upper() == "HUF" else money(huf / SCALE["HUF"], currency)


def adobe_hungary_huf(c: Container) -> float:
    """Adobe Creative Cloud's Hungarian monthly price in the GeoPriced snapshot (what the EU country
    comparison uses as the Hungarian baseline)."""
    try:
        items = market_data.store_for(c.settings).subscriptions()["items"]
        adobe = next(i for i in items if i["slug"] == "adobe-cc")
        hu = next(r for r in adobe["prices"] if r.get("country_code") == "HU")
        return market_data._parse_huf_local(hu.get("local_price")) or ADOBE_FALLBACK_HUF
    except (FileNotFoundError, KeyError, StopIteration):
        return ADOBE_FALLBACK_HUF


def spotify_prices(c: Container) -> tuple[int, int]:
    """(before, now) for the Spotify scene in HUF: now is Spotify Premium's Hungarian price in the GeoPriced
    snapshot, before is the same minus the gap between SPOTIFY_OLD_HUF and SPOTIFY_NEW_HUF."""
    try:
        items = market_data.store_for(c.settings).subscriptions()["items"]
        spotify = next(i for i in items if i["slug"] == "spotify")
        hu = next(r for r in spotify["prices"] if r.get("country_code") == "HU")
        new = market_data._parse_huf_local(hu.get("local_price")) or SPOTIFY_NEW_HUF
    except (FileNotFoundError, KeyError, StopIteration):
        new = SPOTIFY_NEW_HUF
    return round(new) - (SPOTIFY_NEW_HUF - SPOTIFY_OLD_HUF), round(new)


def _bank_short_name(name: str) -> str:
    """'MBH Bank Nyilvánosan Működő Részvénytársaság' -> 'MBH Bank': drop the legal form."""
    short = re.split(r"\s+(?:Nyilvánosan|Zártkörűen|Részvénytársaság|Zrt\.?|Nyrt\.?)\b", name, maxsplit=1)[0]
    return short.strip(" ,") or name


def bank_package(c: Container, user_id: str) -> dict[str, Any]:
    """A real account package from the MNB snapshot, in the profile the bank-fee comparison would pick for
    this user (age from onboarding, salary and card spending from the bank data)."""
    profile = OnboardingProfileStore(c.state).get(user_id)
    age = AGE_FROM_GROUP.get(profile.age_group, 30) if profile else 30
    since = (date.today() - timedelta(days=30)).isoformat()
    moves = tuple(sorted(MOVE_CATEGORIES))
    marks = ",".join("?" * len(moves))
    spend = _query(
        c,
        user_id,
        f"SELECT -coalesce(sum(amount), 0) FROM bank_transactions WHERE amount < 0 AND booking_date >= ? "
        f"AND coalesce(category, '') NOT IN ({marks})",
        (since, *moves),
    )[0][0]
    inflows: dict[str, list[float]] = {}
    for who, amount in _query(c, user_id, "SELECT counterparty, amount FROM bank_transactions WHERE amount > 0"):
        inflows.setdefault(who, []).append(float(amount))
    salary = max((statistics.median(v) for v in inflows.values() if len(v) >= 2), default=0.0)
    slug, _ = market_data._select_mnb_profile_slug(age, int(salary), int(spend))
    profiles = {p["slug"]: p for p in market_data.store_for(c.settings).bank_packages()["profiles"]}
    packages = profiles[slug]["packages"]
    pkg = packages[min(BANK_PACKAGE_RANK, len(packages)) - 1]
    return {**pkg, "bank": _bank_short_name(pkg["bank_name"]), "profile": slug}


def run_scenario(c: Container, user_id: str, name: str, wake: bool = False) -> dict[str, Any]:
    """Add the scenario's demo rows straight into Otis's data, without a bank sync. He sees them the next
    time he runs (a chat, a check) but isn't woken; the next sync finds them already there, so they never
    arrive as news by themselves. wake=True announces them right away, as wake_otis does later."""
    if name not in SCENARIOS:
        raise KeyError(name)
    ov = overlay(c)
    if name == "price_rise":
        added = [_raise_price(c, user_id)]
    else:
        added = [ov.add(user_id, t) for t in build_scenario(c, user_id, name)]
    _write(c, user_id, added, [])
    _set_quiet(c, user_id, [*_quiet(c, user_id), *(t.id for t in added)])
    wake_id = wake_otis(c, user_id)["wake_id"] if wake else None
    return {"scenario": name, "added": [t.model_dump(mode="json") for t in added], "wake_id": wake_id}


def _raise_price(c: Container, user_id: str) -> Transaction:
    """The price rise edits the latest charge of the priciest steady subscription (as a demo edit, undone by
    "Clear demo data"), so the history reads 'same price every month, then higher', not a second charge."""
    _, cur = main_account(c, user_id)
    rows = _query(
        c,
        user_id,
        "SELECT counterparty, count(*) n FROM bank_transactions WHERE amount < 0 AND amount > ? "
        "AND id NOT LIKE 'demo-%' GROUP BY counterparty HAVING n >= 3 AND max(amount) - min(amount) < ? "
        "ORDER BY (max(category) = 'subscription') DESC, min(amount) ASC LIMIT 1",
        (-money(200, cur), money(1, cur)),
    )
    if not rows:
        raise NoBankData("no steady monthly charge to raise yet")
    (latest,) = _query(
        c,
        user_id,
        "SELECT id FROM bank_transactions WHERE counterparty = ? ORDER BY booking_date DESC LIMIT 1",
        (rows[0][0],),
    )
    current = _current(c, user_id, latest[0])
    assert current is not None
    higher = round(current.amount - money(5, current.currency), 2)
    return overlay(c).edit(user_id, current, {"amount": higher})


def _quiet(c: Container, user_id: str) -> list[str]:
    item = c.state.get(f"user#{user_id}", QUIET_SK)
    return list(item["ids"]) if item else []


def _set_quiet(c: Container, user_id: str, ids: list[str]) -> None:
    if ids:
        c.state.put({"pk": f"user#{user_id}", "sk": QUIET_SK, "ids": ids})
    else:
        c.state.delete(f"user#{user_id}", QUIET_SK)


def unannounced(c: Container, user_id: str) -> list[str]:
    """Scenario rows in Otis's data that he hasn't been woken about (removed rows drop out)."""
    ids = _quiet(c, user_id)
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    have = {r[0] for r in _query(c, user_id, f"SELECT id FROM bank_transactions WHERE id IN ({marks})", tuple(ids))}
    return [i for i in ids if i in have]


def wake_otis(c: Container, user_id: str) -> dict[str, Any]:
    """Wake Otis about the quiet scenario rows: a bank sync that also announces them as new, so the
    events and checks run exactly as they would for real new payments."""
    ids = unannounced(c, user_id)
    msg = WakeMessage(user_id=user_id, kind="bank_sync", reason="manual sync", payload={"announce": ids})
    c.queue.send(msg)
    _set_quiet(c, user_id, [])
    return {"announced": len(ids), "wake_id": msg.id}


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
    _set_quiet(c, user_id, [])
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
    quiet = set(unannounced(c, user_id))
    for row in out:
        if row["id"] in quiet:
            row["quiet"] = True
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
        "unannounced": len(quiet),
    }
