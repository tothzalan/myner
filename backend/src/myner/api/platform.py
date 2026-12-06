"""Routes for the product loop: watchers, proposals, glance, stories, sources, settings."""

from __future__ import annotations

import html
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, field_validator

from myner.api.deps import admin, container
from myner.container import Container
from myner.core import connect as bank_connect
from myner.core import demo, loop
from myner.core import insights as money_insights
from myner.core.product import (
    GlanceStore,
    OnboardingProfile,
    OnboardingProfileIn,
    OnboardingProfileStore,
    SettingsStore,
    Source,
    SourceStore,
    StoryStore,
    UserSettings,
    bank_by_id,
    consent_until,
    expected_payday,
    headline,
    mood,
)
from myner.core.proposals import Conflict, ProposalStore
from myner.core.reminders import ReminderStore
from myner.core.sample_data import connect_sample, seed_sample_data
from myner.devclock import enqueue_sync
from myner.models import WakeMessage, utcnow

router = APIRouter(tags=["platform"])


# ---------- watchers ----------


class WatcherPatch(BaseModel):
    state: Literal["active", "paused"] | None = None
    frequency: Literal["normal", "less"] | None = None


@router.get("/users/{user_id}/watchers")
def list_watchers(user_id: str, c: Container = Depends(container)) -> list[dict]:
    return [w.public() for w in loop.watchers(c).list(user_id)]


@router.get("/users/{user_id}/watchers/{wid}")
def get_watcher(user_id: str, wid: str, c: Container = Depends(container)) -> dict:
    w = loop.watchers(c).get(user_id, wid)
    if w is None:
        raise HTTPException(404, "no such watcher")
    return w.public()


@router.patch("/users/{user_id}/watchers/{wid}")
def patch_watcher(user_id: str, wid: str, body: WatcherPatch, c: Container = Depends(container)) -> dict:
    ws = loop.watchers(c)
    w = ws.get(user_id, wid)
    if w is None:
        raise HTTPException(404, "no such watcher")
    if body.state == "active" and w.state == "preview":
        raise HTTPException(409, "this watcher waits for its Turn on card")
    if body.state:
        w.state = body.state
    if body.frequency:
        w.frequency = body.frequency
    return ws.schedule(user_id, w).public()


@router.delete("/users/{user_id}/watchers/{wid}", status_code=204)
def delete_watcher(user_id: str, wid: str, c: Container = Depends(container)) -> Response:
    loop.watchers(c).delete(user_id, wid)
    for p in ProposalStore(c.state).all(user_id):  # its Turn on card goes too
        if p.watcher_id == wid and p.kind == "watcher" and p.status in ("open", "queued"):
            ProposalStore(c.state).decide(user_id, p.id, "not_now")
    return Response(status_code=204)


RUN_NOW_GAP = timedelta(seconds=60)


@router.post("/users/{user_id}/watchers/{wid}/run", status_code=202)
def run_watcher_now(user_id: str, wid: str, c: Container = Depends(container)) -> dict:
    """The app's "Run now": one extra run of an automation that is on. The schedule stays as it was."""
    w = loop.watchers(c).get(user_id, wid)
    if w is None:
        raise HTTPException(404, "no such watcher")
    if w.state != "active":
        raise HTTPException(409, "turn this automation on first")
    if w.last_run_at and utcnow() - datetime.fromisoformat(w.last_run_at) < RUN_NOW_GAP:
        raise HTTPException(429, "it just ran; try again in a minute")
    msg = WakeMessage(user_id=user_id, kind="watch", reason=wid, payload={"watcher": wid, "event": "manual"})
    c.queue.send(msg)
    return {"wake_id": msg.id}


@router.post("/dev/users/{user_id}/watchers/{wid}/run", status_code=202)
def run_watcher(user_id: str, wid: str, c: Container = Depends(admin)) -> dict:
    if loop.watchers(c).get(user_id, wid) is None:
        raise HTTPException(404, "no such watcher")
    msg = WakeMessage(user_id=user_id, kind="watch", reason=wid, payload={"watcher": wid, "event": "manual"})
    c.queue.send(msg)
    return {"wake_id": msg.id}


# ---------- proposals ----------


class DecisionIn(BaseModel):
    decision: Literal["approve", "not_now", "never"]


@router.get("/users/{user_id}/proposals")
def list_proposals(user_id: str, status: str | None = None, c: Container = Depends(container)) -> list[dict]:
    return [p.public() for p in ProposalStore(c.state).list(user_id, status)]


@router.post("/users/{user_id}/proposals/{pid}/decision")
def decide(user_id: str, pid: str, body: DecisionIn, c: Container = Depends(container)) -> dict:
    try:
        return loop.decide(c, user_id, pid, body.decision).public()
    except KeyError:
        raise HTTPException(404, "no such proposal") from None
    except Conflict as e:
        raise HTTPException(409, str(e)) from None


@router.get("/users/{user_id}/transactions")
def transactions(user_id: str, ids: str = Query(""), c: Container = Depends(container)) -> list[dict]:
    wanted = [i for i in ids.split(",") if i][:50]
    if not wanted:
        return []
    co = c.agent_dbs.checkout(user_id)
    try:
        conn = co.connect()
        marks = ",".join("?" for _ in wanted)
        rows = conn.execute(
            "SELECT id, booking_date, amount, currency, counterparty, description, category "
            f"FROM bank_transactions WHERE id IN ({marks}) ORDER BY booking_date DESC",
            wanted,
        ).fetchall()
        conn.close()
    finally:
        c.agent_dbs.release(co)
    keys = ("id", "booking_date", "amount", "currency", "counterparty", "description", "category")
    return [dict(zip(keys, r, strict=True)) for r in rows]


# ---------- glance ----------


@router.get("/users/{user_id}/glance")
def glance(user_id: str, c: Container = Depends(container)) -> dict[str, Any]:
    settings = SettingsStore(c.state).get(user_id)
    props = ProposalStore(c.state).list(user_id)
    open_ = sorted([p for p in props if p.status == "open"], key=lambda p: p.value())
    day_ago = (utcnow() - timedelta(days=1)).isoformat()
    approved_recently = any(p.decision == "approve" and (p.decided_at or "") >= day_ago for p in props)
    m = mood(paused=settings.paused, open_proposals=len(open_), approved_recently=approved_recently)
    forecast = None if settings.paused else GlanceStore(c.state).forecast(user_id)
    payday = forecast.get("payday") if forecast else None
    if payday is None:
        co = c.agent_dbs.checkout(user_id)
        try:
            conn = co.connect()
            try:
                found = expected_payday(conn)
            except Exception:  # no bank data yet
                found = None
            conn.close()
        finally:
            c.agent_dbs.release(co)
        payday = found.isoformat() if found else None
    days = (date.fromisoformat(payday) - date.today()).days if payday else None
    return {
        "safe_to_spend": forecast["safe_to_spend"] if forecast else None,
        "low": forecast.get("low") if forecast else None,
        "high": forecast.get("high") if forecast else None,
        "currency": forecast.get("currency", "EUR") if forecast else "EUR",
        "payday": payday,
        "days_to_payday": days,
        "computed_at": forecast.get("computed_at") if forecast else None,
        "mood": m,
        "headline": headline(m, len(open_)),
        "open_proposals": len(open_),
        "top_proposal": open_[0].public() if open_ else None,
        "paused": settings.paused,
    }


@router.get("/users/{user_id}/first-look/facts")
def first_look_facts(user_id: str, c: Container = Depends(container)) -> dict[str, Any]:
    """What the platform has counted from the bank data so far (transactions, payday, regular payments),
    for the Connected screen to fill in while Otis writes the first look. ready=false until the sync lands."""
    co = c.agent_dbs.checkout(user_id)
    try:
        conn = co.connect()
        try:
            return money_insights.first_look_facts(conn)
        except sqlite3.DatabaseError:
            return {"ready": False, "transactions": 0, "accounts": 0}
        finally:
            conn.close()
    finally:
        c.agent_dbs.release(co)


@router.get("/users/{user_id}/watching/summary")
def watching_summary(user_id: str, c: Container = Depends(container)) -> dict[str, Any]:
    """The Automations header: how much Otis keeps an eye on (regular payees, accounts) and what his cards
    found so far, a year (the yearly impact of every card not dismissed or muted)."""
    co = c.agent_dbs.checkout(user_id)
    try:
        conn = co.connect()
        try:
            facts = money_insights.first_look_facts(conn)
        except sqlite3.DatabaseError:
            facts = {}
        finally:
            conn.close()
    finally:
        c.agent_dbs.release(co)
    found = [
        p
        for p in ProposalStore(c.state).all(user_id)
        if p.status in ("open", "queued", "approved") and (p.yearly_impact or 0) > 0
    ]
    return {
        "payees": len(facts.get("recurring") or []),
        "accounts": int(facts.get("accounts") or 0),
        "found_yearly": round(sum(p.yearly_impact or 0 for p in found), 2),
        "currency": facts.get("currency") or next((p.currency for p in found if p.currency), None),
    }


@router.get("/users/{user_id}/insights")
def insights(
    user_id: str,
    period: money_insights.Period = Query("cycle"),
    c: Container = Depends(container),
) -> dict[str, Any]:
    """Deterministic overview series for Swift Charts (runway, pace, category breakdown)."""
    settings = SettingsStore(c.state).get(user_id)
    if settings.paused:
        return money_insights.MoneyInsights(period=period, as_of=date.today().isoformat(), paused=True).model_dump()
    forecast = GlanceStore(c.state).forecast(user_id)
    co = c.agent_dbs.checkout(user_id)
    try:
        conn = co.connect()
        try:
            result = money_insights.compute_insights(conn, forecast, period=period, paused=False)
        finally:
            conn.close()
    finally:
        c.agent_dbs.release(co)
    return result.model_dump()


# ---------- stories ----------


@router.get("/users/{user_id}/stories/latest")
def latest_story(user_id: str, kind: str | None = None, c: Container = Depends(container)) -> dict:
    s = StoryStore(c.state).latest(user_id, kind)
    if s is None:
        raise HTTPException(404, "no story yet")
    return s.model_dump()


@router.post("/users/{user_id}/stories/{sid}/seen", status_code=204)
def story_seen(user_id: str, sid: str, c: Container = Depends(container)) -> Response:
    if not StoryStore(c.state).mark_seen(user_id, sid):
        raise HTTPException(404, "no such story")
    return Response(status_code=204)


@router.post("/dev/users/{user_id}/recap", status_code=202)
def run_recap(user_id: str, c: Container = Depends(admin)) -> dict:
    msg = WakeMessage(user_id=user_id, kind="recap", reason="recap (dev trigger)")
    c.queue.send(msg)
    return {"wake_id": msg.id}


# ---------- sources and the mock bank ----------


class ConnectIn(BaseModel):
    bank: str


class CallbackIn(BaseModel):
    session_id: str


@router.get("/banks")
def banks(country: str | None = None, c: Container = Depends(container)) -> list[dict]:
    """Enable Banking's banks for the configured country when it is set up, else the mock catalog."""
    try:
        return bank_connect.banks(c)
    except bank_connect.ConnectError as e:
        raise HTTPException(502, str(e)) from e


@router.get("/users/{user_id}/sources")
def list_sources(user_id: str, c: Container = Depends(container)) -> list[dict]:
    return [s.model_dump() for s in SourceStore(c.state).list(user_id)]


@router.post("/users/{user_id}/sources/connect")
def connect(user_id: str, body: ConnectIn, request: Request, c: Container = Depends(container)) -> dict:
    try:
        if bank_connect.bank_info(c, body.bank) is None:
            raise HTTPException(422, "unknown bank")
        sid = SourceStore(c.state).start_session(user_id, body.bank)
        return {"session_id": sid, **bank_connect.start(c, user_id, body.bank, sid, str(request.base_url))}
    except bank_connect.ConnectError as e:
        raise HTTPException(502, str(e)) from e


@router.get("/enable-banking/return")
def enable_banking_return(
    state: str = "", code: str | None = None, error: str | None = None, c: Container = Depends(container)
) -> RedirectResponse:
    """Where the app sends the bank's redirect (it catches the registered redirect URL and opens this
    instead). Swaps the code for a session, then hands back to the app like the mock bank does."""
    store = SourceStore(c.state)
    sess = store.session(state)
    if not sess:
        return RedirectResponse(f"otis://connected?session={state}&error=expired", status_code=302)
    if error or not code:
        reason = "cancelled" if error in (None, "access_denied", "cancelled") else "failed"
        return RedirectResponse(f"otis://connected?session={state}&error={reason}", status_code=302)
    try:
        bank_connect.finish(c, sess["user_id"], code)
    except bank_connect.ConnectError:
        return RedirectResponse(f"otis://connected?session={state}&error=failed", status_code=302)
    store.approve_session(state)
    return RedirectResponse(f"otis://connected?session={state}", status_code=302)


@router.post("/users/{user_id}/sources/callback")
def callback(user_id: str, body: CallbackIn, c: Container = Depends(container)) -> dict:
    store = SourceStore(c.state)
    sess = store.session(body.session_id)
    if not sess or sess["user_id"] != user_id:
        raise HTTPException(404, "unknown or expired session")
    if not sess.get("approved"):
        raise HTTPException(409, "the bank has not approved this session")
    bank = bank_by_id(sess["bank"]) or {"id": sess["bank"], "name": sess["bank"]}
    eb = bank_connect.enable_banking(c)
    try:
        # A real bank's account list comes from the saved session (no balance calls), so the app
        # leaves its "connecting" screen quickly; the sync reads balances right after.
        listed = eb.listed_accounts(user_id) if eb else c.bank.accounts(user_id)
        accounts = [
            {"id": a.id, "name": a.name, "iban_last4": a.iban.replace(" ", "")[-4:], "currency": a.currency}
            for a in listed
        ]
    except (KeyError, httpx.HTTPError) as e:
        raise HTTPException(502, f"couldn't read the accounts: {e}") from e
    real = bank_connect.is_real(c)
    source_id = f"src-{bank_connect.slug(bank['id'])}"
    previous = store.get(user_id, source_id)
    src = store.put(
        user_id,
        Source(
            id=source_id,
            bank=bank["id"],
            name=bank["name"],
            accounts=accounts,
            valid_until=consent_until(days=c.settings.enable_banking_consent_days if real else None),
            connected_at=previous.connected_at if previous else utcnow().isoformat(),
            last_synced_at=previous.last_synced_at if previous else None,
            mock=not real,
        ),
    )
    store.end_session(body.session_id)
    enqueue_sync(c, user_id)
    loop.schedule_recap(c, user_id)
    return src.model_dump()


@router.delete("/users/{user_id}/sources/{sid}", status_code=204)
def delete_source(user_id: str, sid: str, c: Container = Depends(container)) -> Response:
    """Disconnect. With the last real bank gone, its session is dropped and a sync forgets the bank data."""
    store = SourceStore(c.state)
    store.delete(user_id, sid)
    eb = bank_connect.enable_banking(c)
    if eb is not None and not store.list(user_id):
        eb.forget(user_id)
        enqueue_sync(c, user_id)
    return Response(status_code=204)


_PAGE = """<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{bank} · Mock bank</title><style>
body{{font:16px/1.45 -apple-system,system-ui,sans-serif;margin:0;background:#f4f2ee;color:#1f1c2c}}
.top{{background:{color};color:#fff;padding:22px 20px;font-weight:700;font-size:22px}}
.wrap{{padding:20px;display:flex;flex-direction:column;gap:14px;max-width:460px;margin:0 auto}}
.card{{background:#fff;border-radius:14px;padding:14px 16px}}
.row{{display:flex;gap:10px;padding:6px 0}}
a.btn{{display:block;text-align:center;background:{color};color:#fff;text-decoration:none;padding:14px;
border-radius:12px;font-weight:650}}
a.alt{{background:transparent;color:#625d6e}}
.note{{font-size:12px;color:#625d6e;text-align:center}}</style></head><body>
<div class="top">{bank}</div><div class="wrap">
<div style="font-weight:650;font-size:18px">Otis would like to view your accounts</div>
<div class="card"><div class="row">✓ Balances and transactions</div><div class="row">✓ For 180 days</div>
<div class="row">✕ No payments or transfers</div></div>
<a class="btn" href="/mock-bank/approve?session={session}">Approve</a>
<a class="btn alt" href="otis://connected?session={session}&amp;error=cancelled">Cancel</a>
<div class="note">Mock bank for local development. No real bank is contacted.</div>
</div></body></html>"""


@router.get("/mock-bank/consent", response_class=HTMLResponse)
def consent_page(session: str, c: Container = Depends(container)) -> HTMLResponse:
    sess = SourceStore(c.state).session(session)
    if not sess:
        return HTMLResponse("<h3>This link has expired. Go back to the app and try again.</h3>", status_code=404)
    bank = bank_by_id(sess["bank"]) or {"name": sess["bank"], "color": "#24574A"}
    page = _PAGE.format(bank=html.escape(bank["name"]), color=bank["color"], session=html.escape(session))
    return HTMLResponse(page)


@router.get("/mock-bank/approve")
def approve(session: str, c: Container = Depends(container)) -> RedirectResponse:
    if not SourceStore(c.state).approve_session(session):
        return RedirectResponse(f"otis://connected?session={session}&error=expired", status_code=302)
    return RedirectResponse(f"otis://connected?session={session}", status_code=302)


# ---------- settings ----------


class SettingsPatch(BaseModel):
    frequency: Literal["urgent", "weekly", "few", "daily"] | None = None
    paused: bool | None = None
    lock_screen_amounts: bool | None = None
    tone: Literal["warm", "direct"] | None = None
    timezone: str | None = None

    @field_validator("timezone")
    @classmethod
    def _zone(cls, v: str | None) -> str | None:
        if v is None:
            return v
        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as e:
            raise ValueError(f"unknown timezone {v!r}") from e
        return v


@router.get("/users/{user_id}/settings")
def get_settings(user_id: str, c: Container = Depends(container)) -> UserSettings:
    return SettingsStore(c.state).get(user_id)


@router.get("/users/{user_id}/onboarding-profile")
def get_onboarding_profile(user_id: str, c: Container = Depends(container)) -> OnboardingProfile:
    profile = OnboardingProfileStore(c.state).get(user_id)
    if profile is None:
        raise HTTPException(404, "onboarding questionnaire not completed")
    return profile


@router.put("/users/{user_id}/onboarding-profile")
def put_onboarding_profile(
    user_id: str, body: OnboardingProfileIn, c: Container = Depends(container)
) -> OnboardingProfile:
    store = OnboardingProfileStore(c.state)
    before = store.get(user_id)
    saved = store.put(user_id, body)
    if before is None or OnboardingProfileIn.model_validate(before.model_dump()) != body:
        # New or changed answers: Otis writes them into memory now, before the bank is even connected,
        # so the first look and every later run already know the user's goals and habits.
        answers = body.model_dump(mode="json")
        c.queue.send(WakeMessage(user_id=user_id, kind="onboarding", reason="onboarding completed", payload=answers))
    return saved


@router.patch("/users/{user_id}/settings")
def patch_settings(user_id: str, body: SettingsPatch, c: Container = Depends(container)) -> UserSettings:
    before = SettingsStore(c.state).get(user_id)
    after = SettingsStore(c.state).update(user_id, body.model_dump(exclude_none=True))
    if after.frequency != before.frequency and SourceStore(c.state).list(user_id):
        loop.schedule_recap(c, user_id)
    return after


# ---------- reminders ----------


@router.get("/users/{user_id}/reminders")
def list_reminders(user_id: str, c: Container = Depends(container)) -> list[dict]:
    """Scheduled reminders, soonest first. The app schedules each as a local notification."""
    return [r.public() for r in ReminderStore(c.state).upcoming(user_id)]


@router.delete("/users/{user_id}/reminders/{rid}", status_code=204)
def cancel_reminder(user_id: str, rid: str, c: Container = Depends(container)) -> Response:
    if ReminderStore(c.state).cancel(user_id, rid) is None:
        raise HTTPException(404, "no such reminder")
    return Response(status_code=204)


# ---------- dev ----------


@router.post("/dev/users/{user_id}/reset", status_code=204)
def reset(user_id: str, c: Container = Depends(admin)) -> Response:
    loop.reset_user(c, user_id)
    return Response(status_code=204)


@router.post("/dev/users/{user_id}/sample-data")
def sample_data(user_id: str, c: Container = Depends(admin)) -> dict:
    """Seed disclosed mock data (fixture bank, forecast, proposals, watcher, first-look story) so the
    app is explorable before a real bank is connected. No LLM, no credentials, idempotent."""
    return seed_sample_data(c, user_id)


@router.post("/dev/users/{user_id}/sample-data/connect")
def sample_data_connect(user_id: str, c: Container = Depends(admin)) -> Source:
    """Connect the sample bank the way a real one connects: the source is saved, the sync starts and the
    first sync wakes Otis for a live first look. The demo fallback for the live bank connect. MOCK."""
    try:
        return connect_sample(c, user_id)
    except KeyError as e:
        raise HTTPException(409, f"no sample profile: {e}") from e


@router.post("/dev/users/{user_id}/price-rise", status_code=202)
def price_rise(user_id: str, c: Container = Depends(admin)) -> dict:
    try:
        r = demo.run_scenario(c, user_id, "price_rise")
    except demo.NoBankData:
        raise HTTPException(409, "no monthly charge found to raise; connect a bank first") from None
    txn = r["added"][0]
    return {"wake_id": r["wake_id"], "counterparty": txn["counterparty"], "amount": txn["amount"]}
