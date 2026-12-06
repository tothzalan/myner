"""HTTP API for the iOS app. Chat is asynchronous: POST returns 202, the reply lands in the inbox.

Local: `uvicorn myner.api.app:app`. Cloud: API Gateway HTTP API -> Lambda (`handler`, via Mangum).
No authentication: a hackathon demo (see api/deps.py).
"""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Response
from mangum import Mangum
from pydantic import BaseModel, Field

from myner.api import admin as admin_routes
from myner.api import memory as memory_routes
from myner.api import platform as platform_routes
from myner.api.deps import admin, container
from myner.container import Container, get_container
from myner.core import activity, loop
from myner.core.inbox import Feedback, mark_active
from myner.core.machine import saved_tools
from myner.devclock import NoBankAccount, enqueue_sync, fire, inject_salary
from myner.models import InboxItem, WakeMessage, new_id, utcnow

log = logging.getLogger("myner.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    c = get_container()
    stop = None
    if c.settings.env == "memory":
        from myner.worker import start_background

        stop = start_background(c)
    yield
    if stop:
        stop.set()


app = FastAPI(title="myner", version="0.1.0", lifespan=lifespan)
app.include_router(memory_routes.router)
app.include_router(platform_routes.router)
app.include_router(admin_routes.router)


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    incognito: bool = Field(False, description="Not stored, not searchable later, no memory writes")


class Accepted(BaseModel):
    wake_id: str
    message_id: str | None = None


class FeedbackIn(BaseModel):
    action: Feedback


class Dashboard(BaseModel):
    name: str
    title: str
    updated_at: str
    caption: str | None = None
    # "chat" for a chart made answering a question (it stays with that answer, off "Your money"), else
    # "background" (built by Otis on his own, or by the platform).
    origin: str = "background"


@app.get("/health")
def health(c: Container = Depends(container)) -> dict:
    return {"ok": True, "env": c.settings.env}


@app.post("/users/{user_id}/chat", status_code=202)
def chat(user_id: str, body: ChatIn, c: Container = Depends(container)) -> Accepted:
    mark_active(c.state, user_id)
    message_id = new_id()
    payload = {"message": body.message, "message_id": message_id}
    if body.incognito:
        payload["incognito"] = True
    msg = WakeMessage(user_id=user_id, kind="chat", reason="user message", payload=payload)
    c.queue.send(msg)
    return Accepted(wake_id=msg.id, message_id=message_id)


@app.get("/users/{user_id}/inbox")
def inbox(
    user_id: str, after: str | None = None, limit: int = 50, c: Container = Depends(container)
) -> list[InboxItem]:
    return c.inbox.list(user_id, limit=min(limit, 200), after=after)


@app.post("/users/{user_id}/inbox/{item_id}/feedback")
def feedback(user_id: str, item_id: str, body: FeedbackIn, c: Container = Depends(container)) -> InboxItem:
    try:
        return c.inbox.feedback(user_id, item_id, body.action)
    except KeyError:
        raise HTTPException(404, "no such inbox item") from None


@app.get("/users/{user_id}/activity")
def recent_activity(user_id: str, limit: int = 5, c: Container = Depends(container)) -> list[dict]:
    """What Otis is doing now and just did: newest wake first, with friendly step labels."""
    return activity.recent(c.state, user_id, limit=min(max(limit, 1), 20))


@app.get("/users/{user_id}/dashboards")
def dashboards(user_id: str, c: Container = Depends(container)) -> list[Dashboard]:
    rows = c.state.query(f"user#{user_id}", "dash#", newest_first=False)
    listed = {
        r["name"]: Dashboard(
            name=r["name"],
            title=r["title"],
            updated_at=r["updated_at"],
            caption=r.get("caption"),
            origin=r.get("origin") or "background",
        )
        for r in rows
    }
    for name, chart in loop.regular_payments_dashboards(c, user_id).items():
        listed.setdefault(name, Dashboard(name=name, title=chart["title"], updated_at=utcnow().isoformat()))
    return list(listed.values())


@app.get("/users/{user_id}/dashboards/{name}")
def dashboard(user_id: str, name: str, c: Container = Depends(container)) -> Response:
    current = loop.regular_payments_dashboards(c, user_id).get(name)
    if current is not None:
        return Response(json.dumps(current["spec"]).encode(), media_type="application/json")
    got = c.blobs.get(f"users/{user_id}/dashboards/{name}.json")
    if got is None:
        raise HTTPException(404, "no such dashboard")
    return Response(got[0], media_type="application/json")


@app.post("/users/{user_id}/bank/sync", status_code=202)
def bank_sync(user_id: str, c: Container = Depends(container)) -> Accepted:
    return Accepted(wake_id=enqueue_sync(c, user_id).id)


# ---- dev and demo triggers ----


class SalaryIn(BaseModel):
    amount: float = 3200.0


@app.post("/dev/users/{user_id}/salary", status_code=202)
def dev_salary(user_id: str, body: SalaryIn, c: Container = Depends(admin)) -> Accepted:
    try:
        inject_salary(c, user_id, body.amount)
    except NoBankAccount:
        raise HTTPException(409, "no bank account found; connect a bank or seed sample data first") from None
    return Accepted(wake_id=enqueue_sync(c, user_id).id)


@app.post("/dev/schedules/fire")
def dev_fire(user: str | None = None, c: Container = Depends(admin)) -> dict:
    return {"fired": fire(c, user=user)}


@app.get("/dev/users/{user_id}/runs")
def dev_runs(user_id: str, c: Container = Depends(admin)) -> list:
    co = c.agent_dbs.checkout(user_id)
    try:
        conn = co.connect()
        rows = [dict(r) for r in conn.execute("SELECT * FROM runs ORDER BY started_at DESC")]
        conn.close()
        return json.loads(json.dumps(rows, default=str))
    finally:
        c.agent_dbs.release(co)


@app.get("/dev/users/{user_id}/tools")
def dev_tools(user_id: str, c: Container = Depends(admin)) -> list:
    """The tools the agent saved on its machine (tools/*.py in its home archive)."""
    return [{"name": n, "description": d} for n, d in saved_tools(c.blobs, user_id)]


handler = Mangum(app, lifespan="off")
