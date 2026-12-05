"""The demo admin page (GET /admin) and its API (/dev/...).

Always on, locally and in the cloud, with no token (hackathon demo).

It watches what the agent does (live feed, full run traces with what the LLM saw), shows Otis's memory
and machine, and changes the demo: bank data through the DemoOverlay, scenarios, dev triggers.
The page itself also calls the app's own routes (memory, watchers, proposals, settings, chat).
Nothing here returns secrets: LLM providers and the bank are reported by name only.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from myner.api.deps import admin
from myner.bank.enable_banking import EnableBankingSource
from myner.container import Container, build_models
from myner.core import activity, demo, loop
from myner.core import trace as traces
from myner.core.machine import home_files
from myner.core.memory import Memory
from myner.core.product import SettingsStore, SourceStore
from myner.core.proposals import ProposalStore
from myner.core.reminders import ReminderStore
from myner.devclock import enqueue_sync, pending
from myner.ports import ConflictError

router = APIRouter(tags=["admin"])
PAGE = Path(__file__).with_name("admin.html")


@router.get("/admin", response_class=HTMLResponse, include_in_schema=False)
def page() -> HTMLResponse:
    return HTMLResponse(PAGE.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store"})


# ---------- watching ----------


@router.get("/dev/users/{user_id}/admin/overview")
def overview(user_id: str, c: Container = Depends(admin)) -> dict[str, Any]:
    s = c.settings
    try:
        providers = [{"name": m.name, "model": m.model.model_name} for m in build_models(s, c.secrets)]
    except Exception:  # an SDK missing must not break the page
        providers = []
    co = c.memory_dbs.checkout(user_id)
    conn = co.connect()
    try:
        topics = len(Memory(conn).topics())
    finally:
        conn.close()
        c.memory_dbs.release(co)
    files = home_files(c.blobs, user_id, text_cap=0)
    ov = c.overlay
    return {
        "user_id": user_id,
        "env": s.env,
        "bank": "Enable Banking (real)" if isinstance(c.bank, EnableBankingSource) else "Fixture bank (mock)",
        "llm": providers,
        "settings": SettingsStore(c.state).get(user_id).model_dump(),
        "sources": [x.model_dump() for x in SourceStore(c.state).list(user_id)],
        "counts": {
            "memory_topics": topics,
            "tools": sum(1 for f in files if f["path"].startswith("tools/")),
            "watchers": len(loop.watchers(c).list(user_id)),
            "open_proposals": len(ProposalStore(c.state).list(user_id, "open")),
            "reminders": len(ReminderStore(c.state).all(user_id)),
            "pending_wakeups": len(pending(c, user_id)),
            "demo_changes": len(ov.marks(user_id)) if ov else 0,
        },
    }


@router.get("/dev/users/{user_id}/admin/feed")
def feed(user_id: str, limit: int = 30, c: Container = Depends(admin)) -> dict[str, Any]:
    """What the page polls: recent wakes (newest first), what reached the phone, and pending wake-ups."""
    limit = min(max(limit, 1), 100)
    wakes = activity.recent(c.state, user_id, limit=limit)
    traced = {k.rsplit("/", 1)[-1].removesuffix(".json") for k in c.blobs.list(f"users/{user_id}/traces/")}
    for w in wakes:
        w["has_trace"] = w["wake_id"] in traced
    return {
        "wakes": wakes,
        "inbox": [i.model_dump(mode="json") for i in c.inbox.list(user_id, limit=limit)],
        "pending": [
            {"name": r["name"], "at": r["at"], "reason": r.get("reason", "")}
            for r in sorted(pending(c, user_id), key=lambda r: r["at"])
        ],
    }


@router.get("/dev/users/{user_id}/admin/traces/{wake_id}")
def get_trace(user_id: str, wake_id: str, c: Container = Depends(admin)) -> dict[str, Any]:
    t = traces.load(c.blobs, user_id, wake_id)
    if t is None:
        raise HTTPException(404, "no trace for this wake (bank syncs and watcher runs have none)")
    return t


@router.get("/dev/users/{user_id}/admin/machine")
def machine(user_id: str, c: Container = Depends(admin)) -> list[dict[str, Any]]:
    """The files on Otis's machine: the helpers it wrote (tools/*.py) and anything else it saved."""
    return home_files(c.blobs, user_id)


# ---------- bank data (demo overlay) ----------


class TxnIn(BaseModel):
    amount: float
    counterparty: str = Field(min_length=1, max_length=120)
    description: str = Field("", max_length=300)
    category: str | None = Field(None, max_length=40)
    booking_date: date | None = None


class TxnPatch(BaseModel):
    amount: float | None = None
    counterparty: str | None = Field(None, min_length=1, max_length=120)
    description: str | None = Field(None, max_length=300)
    category: str | None = Field(None, max_length=40)
    booking_date: date | None = None


class SourceExpiryIn(BaseModel):
    days_until_expiry: int = Field(default=6, ge=-1, le=85)


def _bank_call(fn, *args) -> dict[str, Any]:
    try:
        return fn(*args)
    except demo.NoBankData as e:
        raise HTTPException(409, str(e)) from None
    except KeyError:
        raise HTTPException(404, "no such transaction") from None
    except ConflictError:
        raise HTTPException(409, "Otis was writing the data at the same moment; try again") from None


@router.get("/dev/users/{user_id}/admin/bank")
def bank(user_id: str, limit: int = 300, c: Container = Depends(admin)) -> dict[str, Any]:
    return demo.transactions(c, user_id, min(max(limit, 1), 2000))


@router.post("/dev/users/{user_id}/admin/bank/transactions", status_code=202)
def add_txn(user_id: str, body: TxnIn, c: Container = Depends(admin)) -> dict[str, Any]:
    fields = body.model_dump(exclude_none=True)
    return _bank_call(demo.add_transaction, c, user_id, fields)


@router.patch("/dev/users/{user_id}/admin/bank/transactions/{txn_id}", status_code=202)
def edit_txn(user_id: str, txn_id: str, body: TxnPatch, c: Container = Depends(admin)) -> dict[str, Any]:
    return _bank_call(demo.edit_transaction, c, user_id, txn_id, body.model_dump(exclude_none=True))


@router.post("/dev/users/{user_id}/admin/bank/transactions/{txn_id}/hide", status_code=202)
def hide_txn(user_id: str, txn_id: str, c: Container = Depends(admin)) -> dict[str, Any]:
    return _bank_call(demo.hide_transaction, c, user_id, txn_id)


@router.post("/dev/users/{user_id}/admin/bank/transactions/{txn_id}/restore", status_code=202)
def restore_txn(user_id: str, txn_id: str, c: Container = Depends(admin)) -> dict[str, Any]:
    return _bank_call(demo.restore_transaction, c, user_id, txn_id)


@router.delete("/dev/users/{user_id}/admin/bank/demo", status_code=202)
def clear_demo(user_id: str, c: Container = Depends(admin)) -> dict[str, Any]:
    return _bank_call(demo.clear, c, user_id)


@router.post("/dev/users/{user_id}/admin/sync", status_code=202)
def sync(user_id: str, c: Container = Depends(admin)) -> dict[str, Any]:
    return {"wake_id": enqueue_sync(c, user_id).id}


@router.post("/dev/users/{user_id}/admin/sources/{sid}/expiry")
def set_source_expiry(user_id: str, sid: str, body: SourceExpiryIn, c: Container = Depends(admin)) -> dict[str, Any]:
    store = SourceStore(c.state)
    source = store.get(user_id, sid)
    if source is None:
        raise HTTPException(404, "no such source")
    if not source.mock:
        raise HTTPException(409, "expiry simulation is only available for fixture sources")
    valid_until = (date.today() + timedelta(days=body.days_until_expiry)).isoformat()
    updated = source.model_copy(update={"valid_until": valid_until})
    return store.put(user_id, updated).model_dump()


@router.post("/dev/users/{user_id}/admin/wake", status_code=202)
def wake_otis(user_id: str, c: Container = Depends(admin)) -> dict[str, Any]:
    """Wake Otis about the scenario rows he has quietly: they arrive as new payments, events and all."""
    return _bank_call(demo.wake_otis, c, user_id)


@router.get("/dev/admin/scenarios")
def scenarios(c: Container = Depends(admin)) -> list[dict[str, str]]:
    return [{"name": k, "description": v} for k, v in demo.SCENARIOS.items()]


@router.post("/dev/users/{user_id}/admin/scenarios/{name}", status_code=202)
def run_scenario(user_id: str, name: str, wake: bool = False, c: Container = Depends(admin)) -> dict[str, Any]:
    """Add a scenario's demo rows to Otis's data without waking him (POST .../admin/wake does), unless
    wake=true."""
    if name not in demo.SCENARIOS:
        raise HTTPException(404, "no such scenario")
    return _bank_call(demo.run_scenario, c, user_id, name, wake)
