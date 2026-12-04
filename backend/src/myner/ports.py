"""Ports: the interfaces that differ between memory, local (AWS Emulator) and cloud.

The core (agent loop, tools, gate, broker, API) depends only on these Protocols.
myner.container wires the right adapters for MYNER_ENV.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Protocol

from myner.models import Account, Transaction, WakeMessage


class ConflictError(Exception):
    """A conditional write lost a race (stale ETag, item already exists)."""


class BlobStore(Protocol):
    def get(self, key: str) -> tuple[bytes, str] | None: ...
    def etag(self, key: str) -> str | None: ...
    def put(self, key: str, data: bytes, *, if_match: str | None = None, if_absent: bool = False) -> str: ...
    def list(self, prefix: str) -> list[str]: ...


class StateStore(Protocol):
    """Single-table key/value store (DynamoDB shape: pk + sk, optional expires_at epoch seconds)."""

    def get(self, pk: str, sk: str) -> dict[str, Any] | None: ...
    def put(self, item: dict[str, Any], *, if_absent: bool = False) -> None: ...
    def query(self, pk: str, sk_prefix: str = "", *, limit: int = 100, newest_first: bool = True) -> list[dict]: ...
    def delete(self, pk: str, sk: str) -> None: ...
    def increment(self, pk: str, sk: str, *, by: int = 1, expires_at: int | None = None) -> int: ...


@dataclass
class Received:
    message: WakeMessage
    receipt: str


class WakeQueue(Protocol):
    def send(self, message: WakeMessage, *, delay_s: int = 0) -> None: ...
    def receive(self, *, max_messages: int = 1, wait_s: int = 10) -> list[Received]: ...
    def ack(self, receipt: str) -> None: ...


class EventBus(Protocol):
    def publish(self, source: str, detail_type: str, detail: dict[str, Any]) -> None: ...


class Scheduler(Protocol):
    def schedule_once(self, name: str, at: datetime, message: WakeMessage) -> None: ...
    def cancel(self, name: str) -> None: ...


@dataclass
class SandboxResult:
    stdout: str
    stderr: str
    exit_code: int
    duration_s: float
    db_changed: bool = False
    files: dict[str, bytes] = field(default_factory=dict)


class Sandbox(Protocol):
    def run(self, user_id: str, code: str, db_path: Path, *, timeout_s: int) -> SandboxResult:
        """Run Python against a copy of the user's agent.db; write the changed db back to db_path.

        The code starts with two globals defined: DB_PATH (the db, read-write) and OUT_DIR (files
        written there come back in SandboxResult.files). Implementations give the code no network
        and no credentials.
        """
        ...


class BankSource(Protocol):
    def accounts(self, user_id: str) -> list[Account]: ...
    def transactions(self, user_id: str, account_id: str, since: date) -> list[Transaction]: ...


class SecretStore(Protocol):
    def get(self, name: str) -> str | None: ...
