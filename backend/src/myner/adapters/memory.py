"""In-process adapters for MYNER_ENV=memory: unit tests and demos with no Docker and no credentials.

They mimic the AWS semantics the core relies on: conditional writes raise ConflictError, the queue
hides received messages until acked or redelivered, and an event published to the bus with
source "myner.bank" lands on the wake queue (like the EventBridge rule).
"""

from __future__ import annotations

import hashlib
import threading
import time
import uuid
from collections import deque
from datetime import datetime
from typing import Any

from myner.models import WakeMessage, new_id, utcnow
from myner.ports import ConflictError, Received


class MemoryBlobStore:
    def __init__(self) -> None:
        self._data: dict[str, tuple[bytes, str]] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> tuple[bytes, str] | None:
        return self._data.get(key)

    def etag(self, key: str) -> str | None:
        item = self._data.get(key)
        return item[1] if item else None

    def put(self, key: str, data: bytes, *, if_match: str | None = None, if_absent: bool = False) -> str:
        with self._lock:
            current = self._data.get(key)
            if if_absent and current is not None:
                raise ConflictError(key)
            if if_match is not None and (current is None or current[1] != if_match):
                raise ConflictError(key)
            etag = '"' + hashlib.md5(data + uuid.uuid4().bytes).hexdigest() + '"'
            self._data[key] = (data, etag)
            return etag

    def list(self, prefix: str) -> list[str]:
        return sorted(k for k in self._data if k.startswith(prefix))

    def delete(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)


class MemoryStateStore:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], dict[str, Any]] = {}
        self._lock = threading.Lock()

    def _live(self, item: dict | None) -> dict | None:
        if item is None:
            return None
        exp = item.get("expires_at")
        return None if exp is not None and exp <= time.time() else item

    def get(self, pk: str, sk: str) -> dict[str, Any] | None:
        item = self._live(self._items.get((pk, sk)))
        return dict(item) if item else None

    def put(self, item: dict[str, Any], *, if_absent: bool = False) -> None:
        with self._lock:
            key = (item["pk"], item["sk"])
            if if_absent and self._live(self._items.get(key)) is not None:
                raise ConflictError(f"{key}")
            self._items[key] = dict(item)

    def query(self, pk: str, sk_prefix: str = "", *, limit: int = 100, newest_first: bool = True) -> list[dict]:
        rows = [
            dict(v)
            for (p, s), v in self._items.items()
            if p == pk and s.startswith(sk_prefix) and self._live(v) is not None
        ]
        rows.sort(key=lambda r: r["sk"], reverse=newest_first)
        return rows[:limit]

    def delete(self, pk: str, sk: str) -> None:
        self._items.pop((pk, sk), None)

    def increment(self, pk: str, sk: str, *, by: int = 1, expires_at: int | None = None) -> int:
        with self._lock:
            item = self._live(self._items.get((pk, sk))) or {"pk": pk, "sk": sk, "n": 0}
            item["n"] = int(item.get("n", 0)) + by
            if expires_at is not None:
                item["expires_at"] = expires_at
            self._items[(pk, sk)] = item
            return item["n"]


class MemoryWakeQueue:
    def __init__(self, visibility_s: float = 30.0) -> None:
        self._ready: deque[tuple[float, WakeMessage]] = deque()
        self._inflight: dict[str, tuple[float, WakeMessage]] = {}
        self._cv = threading.Condition()
        self.visibility_s = visibility_s

    def send(self, message: WakeMessage, *, delay_s: int = 0) -> None:
        with self._cv:
            self._ready.append((time.time() + delay_s, message))
            self._cv.notify_all()

    def _requeue_expired(self) -> None:
        now = time.time()
        for receipt, (deadline, msg) in list(self._inflight.items()):
            if deadline <= now:
                del self._inflight[receipt]
                self._ready.append((now, msg))

    def receive(self, *, max_messages: int = 1, wait_s: int = 10) -> list[Received]:
        end = time.time() + wait_s
        with self._cv:
            while True:
                self._requeue_expired()
                now = time.time()
                out: list[Received] = []
                for item in list(self._ready):
                    if len(out) >= max_messages:
                        break
                    if item[0] <= now:
                        self._ready.remove(item)
                        receipt = new_id()
                        self._inflight[receipt] = (now + self.visibility_s, item[1])
                        out.append(Received(item[1], receipt))
                if out or now >= end:
                    return out
                self._cv.wait(timeout=min(0.2, end - now))

    def ack(self, receipt: str) -> None:
        with self._cv:
            self._inflight.pop(receipt, None)

    def pending(self) -> int:
        return len(self._ready) + len(self._inflight)


class MemoryEventBus:
    """Routes source=myner.bank to the wake queue, as the wake-on-bank-events rule does."""

    def __init__(self, queue: MemoryWakeQueue) -> None:
        self.queue = queue
        self.published: list[dict[str, Any]] = []

    def publish(self, source: str, detail_type: str, detail: dict[str, Any]) -> None:
        self.published.append({"source": source, "detail-type": detail_type, "detail": detail})
        if source == "myner.bank":
            self.queue.send(WakeMessage(user_id=detail["user_id"], kind="event", reason=detail_type, payload=detail))


class MemoryScheduler:
    """Holds one-shot schedules; nothing fires on its own. The dev clock (myner.devclock) fires them."""

    def __init__(self) -> None:
        self.schedules: dict[str, tuple[datetime, WakeMessage]] = {}

    def schedule_once(self, name: str, at: datetime, message: WakeMessage) -> None:
        if name in self.schedules:
            raise ConflictError(name)
        self.schedules[name] = (at, message)

    def cancel(self, name: str) -> None:
        self.schedules.pop(name, None)

    def due(self, now: datetime | None = None) -> list[tuple[str, WakeMessage]]:
        now = now or utcnow()
        return [(n, m) for n, (at, m) in self.schedules.items() if at <= now]


class MemorySecretStore:
    def __init__(self, values: dict[str, str] | None = None) -> None:
        self.values = dict(values or {})

    def get(self, name: str) -> str | None:
        return self.values.get(name)
