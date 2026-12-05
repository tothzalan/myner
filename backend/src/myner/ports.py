"""Ports: the interfaces that differ between memory, local (AWS Emulator) and cloud.

The core (agent loop, tools, gate, broker, API) depends only on these Protocols.
myner.container wires the right adapters for MYNER_ENV.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol

from myner.models import Account, Transaction, WakeMessage


class ConflictError(Exception):
    """A conditional write lost a race (stale ETag, item already exists)."""


class BlobStore(Protocol):
    def get(self, key: str) -> tuple[bytes, str] | None: ...
    def etag(self, key: str) -> str | None: ...
    def put(self, key: str, data: bytes, *, if_match: str | None = None, if_absent: bool = False) -> str: ...
    def list(self, prefix: str) -> list[str]: ...
    def delete(self, key: str) -> None: ...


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
class CommandResult:
    exit_code: int  # 124: timed out
    stdout: str
    stderr: str
    duration_s: float


class MachineSession(Protocol):
    """One user's machine, open for one wake. No network, no credentials.

    The working directory is the user's home; every path is relative to it. `readonly/` inside it holds
    copies written by restore() that the agent can't change and that archive() leaves out.
    """

    def restore(self, home: bytes | None, readonly: dict[str, bytes]) -> None:
        """Unpack the home archive (tar.gz, or None for a new user) and write the read-only copies."""
        ...

    def run(self, command: str, *, timeout_s: int) -> CommandResult: ...
    def read_file(self, path: str) -> bytes | None: ...  # None: missing or not a regular file
    def write_file(self, path: str, data: bytes) -> None: ...
    def fingerprint(self) -> str: ...  # changes when any file in home (outside readonly/) changes
    def archive(self) -> bytes: ...  # tar.gz of home without readonly/
    def close(self) -> None: ...


class Machines(Protocol):
    def open(self, user_id: str) -> MachineSession: ...


class BankSource(Protocol):
    def accounts(self, user_id: str) -> list[Account]: ...
    def transactions(self, user_id: str, account_id: str, since: date) -> list[Transaction]: ...


class SecretStore(Protocol):
    def get(self, name: str) -> str | None: ...
