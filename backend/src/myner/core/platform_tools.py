"""Agent tools for the product loop and shared market comparisons: watch (keep a promise), propose (ask
the user once), tell_story, remind (a dated note the phone delivers by itself), plus bank fee, mobile
tariff and EU/EEA subscription comparisons backed by the global market knowledge base.

The agent decides what to watch, writes the script and words the proposal. These tools check what it
wrote (a watcher script must run and follow the output contract; a proposal must carry its reason and
real receipts) and hand it to the platform, which owns scheduling, caps and channels from then on.
"""

from __future__ import annotations

import re
import shlex
import sqlite3
from datetime import timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from myner.core import market_data
from myner.core.product import SettingsStore, Story, StoryCard, StoryLine, StoryStore
from myner.core.proposals import Conflict, Proposal, ProposalStore, notify_proposal
from myner.core.reminders import Reminder, ReminderStore, parse_local, user_zone
from myner.core.tools import ToolContext, ToolError
from myner.core.watchers import (
    EVENTS,
    MAX_WATCHERS,
    SCRIPT,
    SLUG,
    ContractError,
    Watcher,
    WatcherStore,
    parse_output,
)
from myner.models import utcnow

# ---------- watch ----------


class WatchArgs(BaseModel):
    command: Literal["create", "update", "pause", "resume", "remove", "list"]
    id: str | None = Field(None, description="Slug, e.g. subscription-check (all commands but list)")
    title: str | None = Field(None, description="Short name the user sees, e.g. 'Subscription check'", max_length=40)
    promise: str | None = Field(
        None,
        description="One sentence in your voice saying what you'll do, e.g. 'Once a week I compare your "
        "subscriptions with last month and tell you if a price changes.'",
        max_length=200,
    )
    script: str | None = Field(None, description="Your script on the machine, e.g. tools/subscription_audit.py")
    schedule: Literal["daily", "weekly", "monthly"] | None = Field(None, description="How often it runs")
    on_events: list[str] | None = Field(None, description=f"Also run on these bank events: {', '.join(EVENTS)}")
    because: str | None = Field(
        None,
        description="Why you built it, from their data, shown on its New automation card; one short sentence. "
        "Any count or amount in it must match what the script's summary says",
        max_length=160,
    )
    does: str | None = Field(
        None,
        description="What it does each time, as a short instruction without the timing; the app shows it as "
        "'Then: ...', e.g. 'Compare your subscriptions with last month and tell you if a price changes'",
        max_length=90,
    )
    dashboard: str | None = Field(None, description="Name of a chart you saved with save_dashboard, if any")
    user_asked: bool = Field(
        False, description="Only in chat, when the user explicitly asked for this: start it now, without a preview"
    )


def _dry_run(ctx: ToolContext, script: str) -> Any:
    if not SCRIPT.match(script):
        raise ToolError("script must be tools/<name>.py on your machine")
    m = ctx.machine.session()
    if m.read_file(script) is None:
        raise ToolError(f"{script} does not exist on your machine; write it first with edit_file")
    res = m.run(f"python {shlex.quote(script)}", timeout_s=120)
    if res.exit_code != 0:
        raise ToolError(f"{script} failed (exit {res.exit_code}): {res.stderr[-1500:]}")
    try:
        return parse_output(res.stdout)
    except ContractError as e:
        raise ToolError(f"{script} ran but broke the output contract: {e}. Last output: {res.stdout[-600:]}") from e


def watch(ctx: ToolContext, a: WatchArgs) -> dict[str, Any]:
    store = WatcherStore(ctx.state, ctx.scheduler)
    if a.command == "list":
        return {"watchers": [w.public() for w in store.list(ctx.user_id)]}
    if not a.id or not SLUG.match(a.id):
        raise ToolError("id must be a slug: lowercase letters, digits, dashes (2-48 chars)")
    existing = store.get(ctx.user_id, a.id)

    if a.command == "create":
        if existing:
            raise ToolError(f"watcher {a.id!r} exists; use update")
        missing = [n for n in ("title", "promise", "script") if not getattr(a, n)]
        if missing:
            raise ToolError(f"create needs {', '.join(missing)}")
        events = a.on_events or []
        if bad := [e for e in events if e not in EVENTS]:
            raise ToolError(f"unknown events {bad}; use any of {list(EVENTS)}")
        if not a.schedule and not events:
            raise ToolError("give a schedule, on_events, or both")
        if len(store.list(ctx.user_id)) >= MAX_WATCHERS:
            raise ToolError(f"at most {MAX_WATCHERS} watchers; remove or update one first")
        out = _dry_run(ctx, a.script or "")
        immediate = a.user_asked and ctx.wake.kind == "chat"
        w = Watcher(
            id=a.id,
            title=ctx.pseudo.unmask(a.title or ""),
            promise=ctx.pseudo.unmask(a.promise or ""),
            script=a.script or "",
            schedule=a.schedule,
            on_events=events,
            because=ctx.pseudo.unmask(a.because or ""),
            does=ctx.pseudo.unmask(a.does or ""),
            dashboard=a.dashboard,
            state="active" if immediate else "preview",
        )
        store.new_findings(w, out.findings)  # what it finds today is known; only new findings count later
        store.record_run(ctx.user_id, w, "finding" if out.findings else "quiet", out.summary, trigger="setup")
        store.schedule(ctx.user_id, w)
        result: dict[str, Any] = {"watcher": w.id, "state": w.state, "first_run": out.summary}
        if not immediate:
            try:
                p = ProposalStore(ctx.state).add(
                    ctx.user_id,
                    Proposal(
                        kind="watcher",
                        title=w.title,
                        because=w.because or "I built this from your bank data.",
                        action="Turn on",
                        preview=ctx.pseudo.unmask(out.summary)[:140] or None,
                        effect=w.promise,
                        confidence="high",
                        urgency="whenever",
                        watcher_id=w.id,
                        wake_id=ctx.wake.id,
                    ),
                )
                result["proposal"] = {"id": p.id, "status": p.status}
                result["note"] = "It starts once the user taps Turn on."
            except Conflict as e:
                raise ToolError(str(e)) from e
        return result

    if existing is None:
        raise ToolError(f"no watcher {a.id!r}; use create, or list to see them")
    w = existing
    if a.command == "remove":
        store.delete(ctx.user_id, w.id)
        return {"removed": w.id}
    if a.command == "pause":
        w.state = "paused"
        store.schedule(ctx.user_id, w)
        return {"watcher": w.id, "state": w.state}
    if a.command == "resume":
        if w.state == "preview":
            raise ToolError("this watcher waits for the user's Turn on; you can't start it yourself")
        w.state = "active"
        store.schedule(ctx.user_id, w)
        return {"watcher": w.id, "state": w.state, "next_run_at": w.next_run_at}

    # update
    for name in ("title", "promise", "because", "does"):
        if (v := getattr(a, name)) is not None:
            setattr(w, name, ctx.pseudo.unmask(v))
    if a.schedule is not None:
        w.schedule = a.schedule
    if a.on_events is not None:
        if bad := [e for e in a.on_events if e not in EVENTS]:
            raise ToolError(f"unknown events {bad}")
        w.on_events = a.on_events
    if a.dashboard is not None:
        w.dashboard = a.dashboard or None
    if a.script is not None or w.state == "broken":
        w.script = a.script or w.script
        out = _dry_run(ctx, w.script)
        store.new_findings(w, out.findings)
        store.record_run(ctx.user_id, w, "quiet", out.summary)
        if w.state == "broken":
            w.state, w.fails = "active", 0
    store.schedule(ctx.user_id, w)
    return {"watcher": w.id, "state": w.state, "next_run_at": w.next_run_at}


# ---------- propose ----------


class ProposeArgs(BaseModel):
    kind: Literal["action", "question"] = "action"
    title: str = Field(
        description="What happened, in plain words a stranger would get, e.g. 'Google charged you twice this "
        "month' or 'Storytel renews Friday'. No numbers you also give in amount.",
        max_length=70,
    )
    because: str = Field(
        description="One short sentence on why it matters, from their data and memory; factual, never judging",
        max_length=140,
    )
    action: str = Field(
        description="The yes button: 1-3 words that fit a phone button, e.g. 'Remind me', 'Show steps'",
        max_length=18,
    )
    effect: str = Field(
        description="Exactly what happens on yes, ending with what does not change, e.g. 'I'll send you the "
        "cancel steps on Tue 22 Dec at 18:00. Nothing changes at your bank.'",
        max_length=220,
    )
    evidence: list[str] = Field(default_factory=list, description="bank_transactions.id values behind the numbers")
    amount: float | None = Field(None, description="Money at stake, if any (in the currency of the payments)")
    was: float | None = Field(
        None, description="When a price changed: what it cost before, per period (positive), from your script"
    )
    now: float | None = Field(
        None, description="When a price changed or a fee is found: what it costs now, per period (positive)"
    )
    period: Literal["month", "year", "once"] | None = Field(
        None, description="How often was/now are charged; give it whenever you give now"
    )
    yearly_impact: float | None = Field(
        None,
        description="What it costs over a year if nothing changes; leave it out and the platform computes it "
        "from was/now/period (or now/alternative)",
    )
    alternative: float | None = Field(
        None, description="What the same costs elsewhere per period, e.g. the cheapest bank package from the tool"
    )
    why_now: str | None = Field(
        None, description="The trigger in a few words, e.g. 'Charged yesterday' or 'Renews Friday'", max_length=40
    )
    confidence: Literal["high", "medium", "low"] = "medium"
    urgency: Literal["now", "soon", "whenever"] = Field(
        "soon", description="now: money leaves or falls short within 48 h; soon: this week; whenever"
    )
    watcher_id: str | None = None
    dashboard: str | None = Field(
        None, description="Name of a chart you saved with save_dashboard to show on the approval card, if any"
    )
    dedupe_key: str = Field(description="Stable key, e.g. 'storytel-renewal-2026-12'; the same key is never re-asked")
    expires_in_days: int = Field(14, ge=1, le=30)


_MORE_DATA = re.compile(
    r"\b(connect|link|add|share)\b.{0,40}\b(account|bank|card|source|app|wallet|broker|pension)s?\b", re.I
)


def _asks_for_more_data(text: str) -> bool:
    """A proposal asking the user to hand over another data source (Muse's 'suggestion as a pretext' trap)."""
    return bool(_MORE_DATA.search(text))


def _known_ids(ctx: ToolContext, ids: list[str]) -> set[str]:
    if not ids:
        return set()
    conn = ctx.checkout.connect()
    try:
        marks = ",".join("?" for _ in ids)
        return {r[0] for r in conn.execute(f"SELECT id FROM bank_transactions WHERE id IN ({marks})", ids)}
    finally:
        conn.close()


def _currency(ctx: ToolContext, ids: list[str]) -> str | None:
    """The currency of the payments behind a card, else the one most of the user's payments are in."""
    conn = ctx.checkout.connect()
    try:
        if ids:
            marks = ",".join("?" for _ in ids)
            sql = (
                f"SELECT currency FROM bank_transactions WHERE id IN ({marks}) GROUP BY currency ORDER BY COUNT(*) DESC"
            )
            row = conn.execute(sql, ids).fetchone()
            if row and row[0]:
                return str(row[0]).upper()
        row = conn.execute(
            "SELECT currency FROM bank_transactions GROUP BY currency ORDER BY COUNT(*) DESC LIMIT 1"
        ).fetchone()
        return str(row[0]).upper() if row and row[0] else None
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _charges(ctx: ToolContext, ids: list[str], title: str = "") -> dict[str, Any]:
    """From the payments behind a card: who it is about and that payee's last four charges (positive, oldest
    first) for the card's mini chart. A card often cites other payees for context, so the payee is the one
    its title names, else the one cited most; charges from anyone else stay out of the chart."""
    if not ids:
        return {}
    conn = ctx.checkout.connect()
    try:
        marks = ",".join("?" for _ in ids)
        rows = conn.execute(
            f"SELECT amount, counterparty FROM bank_transactions WHERE id IN ({marks}) AND amount < 0 "
            "ORDER BY booking_date DESC",
            ids,
        ).fetchall()
    except sqlite3.Error:
        return {}
    finally:
        conn.close()
    counts: dict[str, int] = {}
    for r in rows:
        if r[1]:
            counts[r[1]] = counts.get(r[1], 0) + 1
    named = [p for p in counts if p.lower() in title.lower()]
    payee = named[0] if len(named) == 1 else (max(counts, key=lambda p: counts[p]) if len(counts) == 1 else None)
    mine = [r for r in rows if payee is None or r[1] == payee][:4]
    return {
        "history": [round(abs(float(r[0])), 2) for r in reversed(mine)] if payee or len(counts) <= 1 else [],
        "payee": ctx.pseudo.unmask(payee) if payee else None,
    }


def propose(ctx: ToolContext, a: ProposeArgs) -> dict[str, Any]:
    if ctx.wake.kind == "chat":
        raise ToolError("in chat, just ask the user; propose is for things you find in the background")
    evidence = list(dict.fromkeys(a.evidence))[:40]
    if a.kind == "action" and not evidence:
        raise ToolError("an action needs evidence: the bank_transactions ids behind it")
    unknown = sorted(set(evidence) - _known_ids(ctx, evidence))
    if unknown:
        raise ToolError(f"unknown transaction ids {unknown[:5]}; use bank_transactions.id from readonly/bank.db")
    text = {k: ctx.pseudo.unmask(getattr(a, k)) for k in ("title", "because", "action", "effect")}
    if _asks_for_more_data(text["title"] + " " + text["action"]):
        w = WatcherStore(ctx.state, ctx.scheduler).get(ctx.user_id, a.watcher_id) if a.watcher_id else None
        if w is None or w.state != "active":
            raise ToolError(
                "don't ask for more data (another bank, card or app) unless a watcher the user kept needs it; "
                "pass that watcher_id and say in because why it can't work without it"
            )
    if a.dashboard and ctx.blobs.get(f"users/{ctx.user_id}/dashboards/{a.dashboard}.json") is None:
        raise ToolError(f"no saved dashboard {a.dashboard!r}; call save_dashboard first")
    p = Proposal(
        kind=a.kind,
        evidence=evidence,
        amount=a.amount,
        confidence=a.confidence,
        urgency=a.urgency,
        watcher_id=a.watcher_id,
        dashboard=a.dashboard,
        currency=_currency(ctx, evidence) if a.amount is not None or a.now is not None else None,
        was=a.was,
        now=a.now,
        period=a.period,
        yearly_impact=a.yearly_impact,
        alternative=a.alternative,
        why_now=ctx.pseudo.unmask(a.why_now) if a.why_now else None,
        **_charges(ctx, evidence, a.title),
        dedupe_key=a.dedupe_key,
        expires_at=(utcnow() + timedelta(days=a.expires_in_days)).isoformat(),
        wake_id=ctx.wake.id,
        **text,
    )
    try:
        p = ProposalStore(ctx.state).add(ctx.user_id, p)
    except Conflict as e:
        raise ToolError(str(e)) from e
    frequency = SettingsStore(ctx.state).get(ctx.user_id).frequency
    notified = notify_proposal(ctx.gate, ctx.user_id, p, frequency)
    if notified:
        ctx.notified.append(p.id)
    return {"proposal": p.id, "status": p.status, "notified": notified}


# ---------- tell_story ----------


class StoryArgs(BaseModel):
    kind: Literal["first_look", "recap"]
    title: str = Field(description="e.g. 'First look' or 'Your week · 14 to 20 December'", max_length=60)
    cards: list[StoryCard] = Field(
        description=(
            "2-4 cards, one number each: {headline, number, caption, lines:[{label, value}], evidence}. "
            "Limits: headline at most 90 characters, number 24, caption 160, up to 6 lines with label 60 and "
            "value 30; longer text is cut off, so keep within them. "
            "Every figure on a card must come from your script's output and agree with the others "
            "(counts in the caption add up to the lines)."
        ),
        min_length=1,
        max_length=5,
    )
    proposal_id: str | None = Field(None, description="The one decision this story ends on, if any")
    noticed: list[StoryLine] = Field(
        default_factory=list,
        max_length=6,
        description=(
            "first_look only: 3-5 facts you now believe and will build on, as {label, value}, e.g. "
            "{'label': 'Payday', 'value': 'the 10th'}, {'label': 'Rent', 'value': '€1,100 on the 1st'}. "
            "Label at most 60 characters, value 30 (longer text is cut off). The user can say one is wrong."
        ),
    )


def tell_story(ctx: ToolContext, a: StoryArgs) -> dict[str, Any]:
    cards = []
    for c in a.cards:
        known = _known_ids(ctx, c.evidence)
        data = c.model_dump()
        data["evidence"] = [e for e in c.evidence if e in known]
        for k in ("headline", "number", "caption"):
            if data.get(k):
                data[k] = ctx.pseudo.unmask(data[k])
        for line in data["lines"]:
            line["label"] = ctx.pseudo.unmask(line["label"])
            line["value"] = ctx.pseudo.unmask(line["value"])
        cards.append(StoryCard.model_validate(data))
    if a.proposal_id and ProposalStore(ctx.state).get(ctx.user_id, a.proposal_id) is None:
        raise ToolError(f"no proposal {a.proposal_id!r}")
    noticed = (
        [StoryLine(label=ctx.pseudo.unmask(n.label), value=ctx.pseudo.unmask(n.value)) for n in a.noticed]
        if a.kind == "first_look"
        else []
    )
    story = StoryStore(ctx.state).add(
        ctx.user_id,
        Story(
            kind=a.kind,
            title=ctx.pseudo.unmask(a.title),
            cards=cards,
            proposal_id=a.proposal_id,
            noticed=noticed,
        ),
    )
    notified = False
    if a.kind == "recap" and SettingsStore(ctx.state).get(ctx.user_id).frequency != "urgent":
        week = utcnow().strftime("%G-%V")
        decision = ctx.gate.notify(
            ctx.user_id,
            template="summary",
            title=story.title[:80],
            body="Your week is ready. One look, then you're done.",
            dedupe_key=f"recap-{week}",
            wake_id=ctx.wake.id,
            data={"story_id": story.id},
        )
        notified = decision.sent
    return {"story": story.id, "cards": len(cards), "notified": notified}


# ---------- remind ----------


class ReminderIn(BaseModel):
    at: str = Field(description="The user's local time, 'YYYY-MM-DD HH:MM' (their timezone is in your context)")
    title: str = Field(description="Lock-screen title, e.g. 'Cancel Netflix today'", max_length=60)
    body: str = Field(
        description="One line, e.g. 'Your plan renews tomorrow. Settings › Membership › Cancel.'", max_length=180
    )


class RemindArgs(BaseModel):
    command: Literal["create", "list", "cancel"]
    reminders: list[ReminderIn] = Field(
        default_factory=list, description="create: 1-5 reminders (several dates for one promise is fine)"
    )
    because: str = Field("", description="create: why, in the user's words, e.g. 'you asked on 3 Dec'", max_length=160)
    watcher_id: str | None = Field(None, description="create: the watcher this belongs to, if any")
    id: str | None = Field(None, description="cancel: the reminder id")


def _local(r: Reminder) -> str:
    return r.when.strftime("%a %d %b %Y %H:%M")


def remind(ctx: ToolContext, a: RemindArgs) -> dict[str, Any]:
    store = ReminderStore(ctx.state)
    if a.command == "list":
        return {"reminders": [{"id": r.id, "at": _local(r), "title": r.title} for r in store.active(ctx.user_id)]}
    if a.command == "cancel":
        if not a.id or store.cancel(ctx.user_id, a.id) is None:
            raise ToolError(f"no reminder {a.id!r}; use command=list")
        return {"cancelled": a.id}
    if not a.reminders:
        raise ToolError("create needs at least one reminder")
    zone = user_zone(ctx.state, ctx.user_id)
    items = []
    for r in a.reminders:
        when = parse_local(r.at, zone)
        items.append(
            Reminder(
                title=ctx.pseudo.unmask(r.title)[:60],
                body=ctx.pseudo.unmask(r.body)[:180],
                fire_at=when.isoformat(),
                timezone=zone.key,
                because=ctx.pseudo.unmask(a.because)[:160],
                watcher_id=a.watcher_id,
                wake_id=ctx.wake.id,
            )
        )
    try:
        created = store.add(ctx.user_id, items)
    except ValueError as e:
        raise ToolError(str(e)) from e
    return {
        "created": [{"id": r.id, "at": _local(r), "title": r.title} for r in created],
        "timezone": zone.key,
        "delivery": "the user's phone shows these at those times, even offline; you are not woken",
    }


# ---------- market comparisons (MNB bank fees, NMHH phone bills, GeoPriced EU subscriptions) ----------


class CompareBankFeesArgs(BaseModel):
    age: int = Field(ge=1, le=120, description="The user's age in years, e.g. 24, 34, 68")
    monthly_net_salary_huf: int = Field(
        ge=0, description="Monthly net salary arriving to the bank account in HUF, e.g. 580000"
    )
    monthly_card_spending_huf: int = Field(
        ge=0, description="Current monthly purchase spending on their bank/credit card in HUF, e.g. 220000"
    )
    current_monthly_bank_fee_huf: int = Field(
        0, ge=0, description="How much the user currently pays per month in bank/card fees in HUF (0 if unknown)"
    )


def compare_bank_account_fees(ctx: ToolContext, a: CompareBankFeesArgs) -> dict[str, Any]:
    try:
        return market_data.evaluate_bank_fees(
            market_data.store_for(ctx.settings),
            age=a.age,
            monthly_net_salary_huf=a.monthly_net_salary_huf,
            monthly_card_spending_huf=a.monthly_card_spending_huf,
            current_monthly_bank_fee_huf=a.current_monthly_bank_fee_huf,
        )
    except (FileNotFoundError, ValueError) as e:
        raise ToolError(str(e)) from e


class CompareMobileTariffsArgs(BaseModel):
    preference: market_data.MobilePreference = Field(
        description="Desired mobile plan type: 'unlimited_data', 'unlimited_call', or 'both'"
    )
    current_monthly_bill_huf: int = Field(
        ge=0, description="How much the user currently pays per month for their phone bill in HUF"
    )


def compare_mobile_tariffs(ctx: ToolContext, a: CompareMobileTariffsArgs) -> dict[str, Any]:
    try:
        return market_data.evaluate_mobile_tariffs(
            market_data.store_for(ctx.settings),
            preference=a.preference,
            current_monthly_bill_huf=a.current_monthly_bill_huf,
        )
    except (FileNotFoundError, ValueError) as e:
        raise ToolError(str(e)) from e


class CompareSubscriptionsArgs(BaseModel):
    subscriptions: list[str] = Field(
        min_length=1,
        max_length=30,
        description="List of the user's digital subscriptions, e.g. ['Spotify', 'YouTube Premium', 'Netflix']",
    )


def find_cheapest_eu_subscription_country(ctx: ToolContext, a: CompareSubscriptionsArgs) -> dict[str, Any]:
    cleaned = [ctx.pseudo.unmask(s) for s in a.subscriptions]
    try:
        return market_data.evaluate_eu_subscription_savings(
            market_data.store_for(ctx.settings),
            subscriptions=cleaned,
        )
    except (FileNotFoundError, ValueError) as e:
        raise ToolError(str(e)) from e
