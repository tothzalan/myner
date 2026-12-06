"""The product loop around the agent: decisions, recaps, event fan-out to watchers, and dev resets.

Everything here is deterministic platform work. It wakes the agent only where judgement is needed:
carrying out an approved proposal, remembering a "never", writing the weekly recap, reading findings.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, date, datetime, timedelta
from statistics import median
from typing import Any

from myner.container import Container
from myner.core.activity import recent as recent_activity
from myner.core.inbox import Inbox, mark_active
from myner.core.insights import FIXED_CATEGORIES
from myner.core.machine import home_key
from myner.core.product import GlanceStore, SettingsStore, SourceStore
from myner.core.proposals import Decision, Proposal, ProposalStore
from myner.core.watchers import WatcherStore
from myner.models import WakeMessage, sortable_id, utcnow

log = logging.getLogger(__name__)

RECAP_HOUR_UTC = {"weekly": 17, "few": 17, "daily": 7}


def watchers(c: Container) -> WatcherStore:
    return WatcherStore(c.state, c.scheduler)


# ---------- decisions ----------


def decide(c: Container, user_id: str, pid: str, decision: Decision) -> Proposal:
    """Record the user's answer, then do the platform's part. Raises KeyError / proposals.Conflict."""
    props = ProposalStore(c.state)
    p = props.decide(user_id, pid, decision)
    _answered(c, user_id, pid)
    ws = watchers(c)
    if p.kind == "watcher" and p.watcher_id:
        w = ws.get(user_id, p.watcher_id)
        if w is not None:
            if decision == "approve":
                w.state = "active"
                ws.schedule(user_id, w)
                # Run it once now, so its glance and first findings show up right after "Turn on".
                c.queue.send(WakeMessage(user_id=user_id, kind="watch", reason=w.id, payload={"watcher": w.id}))
            else:
                ws.delete(user_id, w.id)
        return p
    if decision == "never" and p.watcher_id:
        w = ws.get(user_id, p.watcher_id)
        if w is not None and w.frequency != "less":
            w.frequency = "less"
            ws.schedule(user_id, w)
    if decision in ("approve", "never"):
        c.queue.send(
            WakeMessage(
                user_id=user_id,
                kind="decision",
                reason=f"{decision}: {p.title}"[:200],
                payload={"decision": decision, "proposal": p.public()},
            )
        )
    return p


# ---------- events -> watchers ----------


def fan_out_event(c: Container, user_id: str, event: str) -> list[str]:
    """Run every active watcher that listens to this bank event."""
    sent = []
    for w in watchers(c).for_event(user_id, event):
        c.queue.send(WakeMessage(user_id=user_id, kind="watch", reason=w.id, payload={"watcher": w.id, "event": event}))
        sent.append(w.id)
    return sent


# ---------- recap ----------


def next_recap_at(frequency: str, now: datetime | None = None) -> datetime | None:
    now = now or utcnow()
    if frequency == "urgent":
        return None
    hour = RECAP_HOUR_UTC[frequency]
    if frequency == "daily":
        at = now.replace(hour=hour, minute=0, second=0, microsecond=0)
        return at if at > now else at + timedelta(days=1)
    if frequency == "few":
        return (now + timedelta(days=3)).replace(hour=hour, minute=0, second=0, microsecond=0)
    days = (6 - now.weekday()) % 7  # Sunday
    at = (now + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return at if at > now else at + timedelta(days=7)


def schedule_recap(c: Container, user_id: str) -> str | None:
    cancel_recap(c, user_id)
    at = next_recap_at(SettingsStore(c.state).get(user_id).frequency)
    if at is None:
        return None
    name = f"recap-{user_id}-{sortable_id()}"[:64]
    msg = WakeMessage(user_id=user_id, kind="recap", reason="weekly recap", payload={"schedule": name})
    c.scheduler.schedule_once(name, at, msg)
    sk = f"{at.astimezone(UTC).isoformat()}#{name}"
    record = {
        "user_id": user_id,
        "name": name,
        "at": at.isoformat(),
        "reason": "recap",
        "message": msg.model_dump_json(),
        "expires_at": int((at + timedelta(days=2)).timestamp()),
    }
    c.state.put({"pk": "schedules", "sk": sk, **record})
    c.state.put({"pk": f"user#{user_id}", "sk": "recap-sched", "name": name, "schedules_sk": sk})
    return at.isoformat()


def cancel_recap(c: Container, user_id: str) -> None:
    item = c.state.get(f"user#{user_id}", "recap-sched")
    if not item:
        return
    c.scheduler.cancel(item["name"])
    c.state.delete("schedules", item["schedules_sk"])
    c.state.delete(f"user#{user_id}", "recap-sched")


def recap_payload(c: Container, user_id: str) -> dict[str, Any]:
    """What happened this week, for the agent to turn into a recap story."""
    since = (utcnow() - timedelta(days=7)).isoformat()
    ws = watchers(c).list(user_id)
    checks = [
        {"watcher": w.title, "runs": [r for r in w.runs if r["at"] >= since]}
        for w in ws
        if w.state in ("active", "broken")
    ]
    props = ProposalStore(c.state).list(user_id)
    return {
        "period_start": (date.today() - timedelta(days=7)).isoformat(),
        "period_end": date.today().isoformat(),
        "watcher_checks": checks,
        "open_proposals": [p.public() for p in props if p.status == "open"],
        "decided_this_week": [
            {"title": p.title, "decision": p.decision} for p in props if p.decided_at and p.decided_at >= since
        ],
        "runs": [
            {"kind": a["kind"], "reason": a["reason"], "detail": a["detail"]}
            for a in recent_activity(c.state, user_id, 20)
        ],
    }


# ---------- dev: start over, price rise ----------


def reset_user(c: Container, user_id: str) -> None:
    """Forget everything about a user except the fixture bank, so onboarding starts fresh."""
    for row in c.state.query("schedules", "", limit=1000):
        if row.get("user_id") == user_id:
            c.scheduler.cancel(row["name"])
            c.state.delete("schedules", row["sk"])
    for row in c.state.query(f"user#{user_id}", "", limit=5000):
        c.state.delete(row["pk"], row["sk"])
    keep = f"users/{user_id}/bank/"  # injected demo transactions stay with the (fixture) bank
    for key in c.blobs.list(f"users/{user_id}/"):
        if not key.startswith(keep) and "injected" not in key:
            c.blobs.delete(key)
    mem_blobs = c.memory_blobs or c.blobs
    for key in mem_blobs.list(f"users/{user_id}/"):
        if "memory" in key:
            mem_blobs.delete(key)
    c.blobs.delete(home_key(user_id))


def sources(c: Container) -> SourceStore:
    return SourceStore(c.state)


# ---------- regular payments chart ----------


def regular_payments_dashboards(c: Container, user_id: str) -> dict[str, dict[str, Any]]:
    """Build per-currency charts from repeated, categorized bills, not merchant repetition alone."""
    co = c.agent_dbs.checkout(user_id)
    try:
        conn = co.connect()
        try:
            rows = conn.execute(
                "SELECT booking_date, amount, currency, counterparty, category "
                "FROM bank_transactions ORDER BY booking_date ASC, id ASC"
            ).fetchall()
        finally:
            conn.close()
    finally:
        c.agent_dbs.release(co)

    currency_counts: dict[str, int] = {}
    bills: dict[tuple[str, str], dict[str, Any]] = {}
    today = date.today()
    for row in rows:
        currency = str(row[2] or "EUR").upper()
        currency_counts[currency] = currency_counts.get(currency, 0) + 1
        if float(row[1]) >= 0:
            continue
        category = str(row[4] or "").strip().lower()
        payee = str(row[3] or "").strip()
        if category not in FIXED_CATEGORIES or not payee:
            continue
        try:
            booked = date.fromisoformat(str(row[0])[:10])
        except ValueError:
            continue
        if booked > today:
            continue
        key = (currency, payee)
        item = bills.setdefault(key, {"months": {}, "last_date": booked})
        month = (booked.year, booked.month)
        item["months"][month] = item["months"].get(month, 0.0) - float(row[1])
        item["last_date"] = max(item["last_date"], booked)

    forecast = GlanceStore(c.state).forecast(user_id)
    primary_currency = str(forecast["currency"]).upper() if forecast and forecast.get("currency") else None
    points_by_currency: dict[str, list[dict[str, Any]]] = {}
    for (bill_currency, payee), item in bills.items():
        months = sorted(item["months"])
        if len(months) < 2:
            continue
        span = (months[-1][0] - months[0][0]) * 12 + months[-1][1] - months[0][1] + 1
        if len(months) / span < 0.75 or (today - item["last_date"]).days > 62:
            continue
        points_by_currency.setdefault(bill_currency, []).append(
            {"label": payee[:60], "value": round(median(item["months"].values()), 2)}
        )

    if not points_by_currency:
        return {}
    if primary_currency not in points_by_currency:
        primary_currency = max(
            points_by_currency,
            key=lambda cur: (currency_counts.get(cur, 0), cur),
        )

    dashboards = {}
    for currency, points in points_by_currency.items():
        points.sort(key=lambda point: (-point["value"], point["label"].casefold()))
        primary = currency == primary_currency
        dashboards["subscriptions" if primary else f"subscriptions-{currency.lower()}"] = {
            "title": "Regular monthly payments" if primary else f"Regular monthly payments ({currency})",
            "spec": {
                "$schema": "https://myner.app/schema/chart/v1.json",
                "template": "bar",
                "currency": currency,
                "subtitle": "Recurring payments in bill categories; everyday purchases excluded",
                "points": points,
            },
        }
    return dashboards


# ---------- first look safety net ----------


def ensure_first_look(c: Container, user_id: str) -> bool:
    """If the agent's first look ended without a story (turn limit, provider outage), write a plain one
    from the bank data so the user is never left waiting on onboarding. Returns whether it wrote one."""
    from myner.core.product import Story, StoryCard, StoryLine, StoryStore, expected_payday

    stories = StoryStore(c.state)
    if stories.latest(user_id, "first_look") is not None:
        return False
    co = c.agent_dbs.checkout(user_id)
    try:
        conn = co.connect()
        payday = expected_payday(conn)
        recurring = conn.execute(
            "SELECT counterparty, round(avg(amount), 2) a, count(*) n FROM bank_transactions WHERE amount < 0 "
            "GROUP BY counterparty HAVING n >= 3 AND max(amount) - min(amount) < 1 ORDER BY a ASC LIMIT 6"
        ).fetchall()
        spent = conn.execute(
            "SELECT -sum(amount) FROM bank_transactions WHERE amount < 0 AND booking_date >= date('now', '-30 day')"
        ).fetchone()[0]
        cur_row = conn.execute(
            "SELECT currency FROM bank_transactions GROUP BY currency ORDER BY count(*) DESC LIMIT 1"
        ).fetchone()
        conn.close()
    finally:
        c.agent_dbs.release(co)
    money = _money_format(cur_row[0] if cur_row else "EUR")
    currency_code = (cur_row[0] if cur_row else "EUR").upper()
    if recurring and c.blobs.get(f"users/{user_id}/dashboards/subscriptions.json") is None:
        dash_key = f"users/{user_id}/dashboards/subscriptions.json"
        dash_spec = {
            "$schema": "https://myner.app/schema/chart/v1.json",
            "template": "bar",
            "currency": currency_code,
            "subtitle": "Detected from your bank history",
            "points": [{"label": str(r[0])[:40], "value": round(-float(r[1]), 2)} for r in recurring[:6]],
        }
        c.blobs.put(dash_key, json.dumps(dash_spec).encode())
        c.state.put(
            {
                "pk": f"user#{user_id}",
                "sk": "dash#subscriptions",
                "name": "subscriptions",
                "title": "Regular monthly payments",
                "key": dash_key,
                "updated_at": utcnow().isoformat(),
            }
        )
    cards = []
    if payday:
        days = (payday - date.today()).days
        cards.append(
            StoryCard(
                headline="Your next payday",
                number=payday.strftime("%-d %b"),
                caption=f"in {days} day{'s' if days != 1 else ''}, judging by your past salaries",
            )
        )
    if recurring:
        total = -sum(r[1] for r in recurring)
        cards.append(
            StoryCard(
                headline=f"You have {len(recurring)} regular payments.",
                number=money(total),
                caption="a month, from the same payees at the same amount",
                lines=[StoryLine(label=str(r[0])[:60], value=money(-r[1])) for r in recurring[:5]],
            )
        )
    if spent:
        cards.append(
            StoryCard(headline="Spent in the last 30 days", number=money(spent, whole=True), caption="everything")
        )
    if not cards:
        cards.append(StoryCard(headline="I'm still reading your history.", caption="I'll tell you what I find."))
    noticed = []
    if payday:
        noticed.append(StoryLine(label="Payday", value=f"around the {_ordinal(payday.day)}"))
    for r in recurring[:3]:
        noticed.append(StoryLine(label=str(r[0])[:60], value=f"{money(-r[1])} a month"))
    open_watchers = [p for p in ProposalStore(c.state).open(user_id) if p.kind == "watcher"]
    stories.add(
        user_id,
        Story(
            kind="first_look",
            title="Quick summary",
            cards=cards,
            proposal_id=open_watchers[0].id if open_watchers else None,
            noticed=noticed,
            plain=True,
        ),
    )
    log.warning("first look for %s: the agent wrote no story; wrote the plain one", user_id)
    return True


def _money_format(currency: str):
    """€1,234.50 for euros; 12,345 HUF style for currencies without a common symbol."""
    symbol = {"EUR": "€", "GBP": "£", "USD": "$"}.get(currency.upper())

    def fmt(amount: float, whole: bool = False) -> str:
        if symbol:
            return f"{symbol}{amount:,.0f}" if whole else f"{symbol}{amount:,.2f}"
        return f"{amount:,.0f} {currency.upper()}"

    return fmt


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _answered(c: Container, user_id: str, pid: str) -> None:
    """Answering a card is a reaction: reset the unanswered count and mark its notification as opened."""
    mark_active(c.state, user_id)
    for item in Inbox(c.state).list(user_id, limit=200):
        if item.status == "new" and item.data.get("proposal_id") == pid:
            Inbox(c.state).feedback(user_id, item.id, "opened")
