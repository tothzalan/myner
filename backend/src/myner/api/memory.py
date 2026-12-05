"""The user's view of memory: the "What myner knows" screen, settings, chat history and export.

Reads check out memory.db and release it. Writes check out, change, and commit with If-Match; if a worker
committed in between, the edit is retried on the fresh copy (a few times, then 409).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from myner.api.deps import container
from myner.container import Container
from myner.core.memory import ROOT, Memory, MemoryRefused, Policy, normalise_path
from myner.ports import ConflictError

router = APIRouter(prefix="/users/{user_id}", tags=["memory"])
USER = Policy(actor="user")
RETRIES = 3


def read[T](c: Container, user_id: str, fn: Callable[[Memory], T]) -> T:
    co = c.memory_dbs.checkout(user_id)
    conn = co.connect()
    try:
        return fn(Memory(conn))
    finally:
        conn.close()
        c.memory_dbs.release(co)


def write[T](c: Container, user_id: str, fn: Callable[[Memory], T]) -> T:
    for _ in range(RETRIES):
        co = c.memory_dbs.checkout(user_id)
        conn = co.connect()
        try:
            mem = Memory(conn)
            try:
                result = fn(mem)
            except MemoryRefused as e:
                raise HTTPException(422, str(e)) from None
            conn.close()
            if mem.dirty:
                c.memory_dbs.commit(co)
            return result
        except ConflictError:
            continue
        finally:
            conn.close()
            c.memory_dbs.release(co)
    raise HTTPException(409, "memory changed while saving; try again")


def _path(topic: str) -> str:
    try:
        return normalise_path(topic)
    except MemoryRefused as e:
        raise HTTPException(422, str(e)) from None


def _topic_or_404(mem: Memory, path: str) -> dict[str, Any]:
    row = mem.get(path)
    if row is None:
        raise HTTPException(404, f"no topic {path}")
    return dict(row)


class Topic(BaseModel):
    path: str
    description: str
    sensitive: bool
    updated_at: str


class TopicDetail(Topic):
    content: str
    history: list[dict[str, Any]]


class MemoryIndex(BaseModel):
    settings: dict[str, Any]
    topics: list[Topic]


class TopicIn(BaseModel):
    description: str = Field(min_length=1, max_length=160)
    content: str = Field(max_length=2048)


class SettingsIn(BaseModel):
    memory_paused: bool | None = None
    include_sensitive: bool | None = None
    chat_search: bool | None = None
    display_name: str | None = Field(None, max_length=100)


def _topic(row: Any) -> Topic:
    return Topic(
        path=row["path"], description=row["description"], sensitive=bool(row["sensitive"]), updated_at=row["updated_at"]
    )


@router.get("/memory")
def memory_index(user_id: str, c: Container = Depends(container)) -> MemoryIndex:
    return read(c, user_id, lambda m: MemoryIndex(settings=m.settings(), topics=[_topic(r) for r in m.topics()]))


@router.get("/memory/topics/{topic:path}")
def get_topic(user_id: str, topic: str, c: Container = Depends(container)) -> TopicDetail:
    path = _path(topic)

    def fn(m: Memory) -> TopicDetail:
        row = _topic_or_404(m, path)
        return TopicDetail(**_topic(row).model_dump(), content=row["content"], history=m.history(path, 20))

    return read(c, user_id, fn)


@router.put("/memory/topics/{topic:path}")
def put_topic(user_id: str, topic: str, body: TopicIn, c: Container = Depends(container)) -> Topic:
    """The user's own edit (or a new topic). Marked as theirs in history; the agent treats it as settled."""
    path = _path(topic)

    def fn(m: Memory) -> Topic:
        m.create(path, body.description, body.content, USER, overwrite=True)
        return _topic(m.get(path))

    return write(c, user_id, fn)


@router.delete("/memory/topics/{topic:path}", status_code=204)
def delete_topic(user_id: str, topic: str, c: Container = Depends(container)) -> None:
    path = _path(topic)

    def fn(m: Memory) -> None:
        _topic_or_404(m, path)
        m.delete(path, USER)

    write(c, user_id, fn)


@router.get("/memory/history")
def history(user_id: str, topic: str | None = None, limit: int = 50, c: Container = Depends(container)) -> list:
    path = _path(topic) if topic else None
    return read(c, user_id, lambda m: m.history(path, min(limit, 500)))


@router.get("/memory/changes/{change_id}/source")
def change_source(user_id: str, change_id: int, c: Container = Depends(container)) -> dict:
    """'Why do you know this?': the change and the chat turns of the run that made it."""

    def fn(m: Memory) -> dict:
        change = next((h for h in m.history(limit=100_000) if h["id"] == change_id), None)
        if change is None:
            raise HTTPException(404, "no such change")
        turns = m.turns_for_wake(change["wake_id"]) if change["wake_id"] else []
        return {"change": change, "chat": turns}

    return read(c, user_id, fn)


@router.post("/memory/changes/{change_id}/undo")
def undo(user_id: str, change_id: int, c: Container = Depends(container)) -> dict:
    return {"result": write(c, user_id, lambda m: m.undo(change_id, USER))}


@router.post("/memory/reset")
def reset(user_id: str, c: Container = Depends(container)) -> dict:
    return {"deleted_topics": write(c, user_id, lambda m: m.reset(USER))}


@router.patch("/memory/settings")
def settings(user_id: str, body: SettingsIn, c: Container = Depends(container)) -> dict:
    def fn(m: Memory) -> dict:
        for key, value in body.model_dump(exclude_none=True).items():
            m.set_setting(key, value if isinstance(value, str) else ("1" if value else "0"))
        return m.settings()

    return write(c, user_id, fn)


@router.get("/memory/export")
def export(user_id: str, c: Container = Depends(container)) -> dict:
    return read(c, user_id, lambda m: {"user_id": user_id, "root": ROOT, **m.export()})


@router.get("/chats")
def chats(user_id: str, limit: int = 50, c: Container = Depends(container)) -> list:
    return read(c, user_id, lambda m: m.recent_turns(min(limit, 500)))


@router.delete("/chats/{wake_id}")
def delete_chat(user_id: str, wake_id: str, forget: bool = False, c: Container = Depends(container)) -> dict:
    """Delete one exchange from chat history; with forget=true also undo what memory learned from it."""

    def fn(m: Memory) -> dict:
        undone = []
        if forget:
            for h in m.history(limit=100_000):  # newest first, so undo replays backwards
                if h["wake_id"] == wake_id and h["by"] == "agent":
                    m.undo(h["id"], USER)
                    undone.append(h["id"])
        return {"deleted_turns": m.delete_turns(wake_id), "undone_changes": undone}

    return write(c, user_id, fn)
