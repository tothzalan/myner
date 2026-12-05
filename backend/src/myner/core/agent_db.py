"""Per-user SQLite files in S3: agent.db (synced bank data and run log) and memory.db (core/memory.py).

Sync protocol (one writer at a time, enforced by S3 conditional writes):
  checkout  download only if the ETag changed since the cached copy; work on a private copy
  commit    VACUUM INTO a clean snapshot, PutObject IfMatch=<etag at checkout> (IfNoneMatch=* when new)
            a lost race raises ConflictError, and the wake is retried from the queue
Bucket versioning keeps every committed version, so a bad run can be rolled back.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from myner.ports import BlobStore

SCHEMA = """
CREATE TABLE IF NOT EXISTS bank_accounts (
  id TEXT PRIMARY KEY, name TEXT, iban TEXT, currency TEXT
);
CREATE TABLE IF NOT EXISTS bank_transactions (
  id TEXT PRIMARY KEY, account_id TEXT, booking_date TEXT, amount REAL, currency TEXT,
  counterparty TEXT, description TEXT, category TEXT, synced_at TEXT
);
CREATE TABLE IF NOT EXISTS bank_balances (
  account_id TEXT PRIMARY KEY, amount REAL, currency TEXT, as_of TEXT
);
CREATE INDEX IF NOT EXISTS bank_transactions_date ON bank_transactions(booking_date);
CREATE TABLE IF NOT EXISTS runs (
  wake_id TEXT PRIMARY KEY, kind TEXT, reason TEXT, started_at TEXT, summary TEXT
);
"""


def key_for(user_id: str, name: str = "agent.db") -> str:
    return f"users/{user_id}/{name}"


def connect(path: Path) -> sqlite3.Connection:
    # Pydantic AI may run a tool on another thread than the wake's; tools run one at a time (sequential).
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


@dataclass
class Checkout:
    user_id: str
    path: Path
    etag: str | None  # None: no agent.db in S3 yet

    def connect(self) -> sqlite3.Connection:
        return connect(self.path)


class SqliteBlobStore:
    """Checks out and commits one per-user SQLite file (`name`) kept in S3."""

    name = "agent.db"
    schema = SCHEMA

    def __init__(self, blobs: BlobStore, cache_dir: Path | None = None) -> None:
        self.blobs = blobs
        self.cache_dir = cache_dir or Path(tempfile.gettempdir()) / "myner-agent-db"
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    # The local cache holds one immutable file per (user, ETag), written with an atomic rename. A cached
    # file is therefore either absent or complete and always matches its ETag: concurrent checkouts and
    # commits (API threads, the in-process worker) can never read a half-written or mismatched copy.
    def _cached(self, user_id: str, etag: str) -> Path:
        tag = hashlib.sha256(etag.encode()).hexdigest()[:16]
        return self.cache_dir / f"{user_id}.{self.name}.{tag}"

    def _store_cache(self, user_id: str, etag: str, data: bytes) -> None:
        final = self._cached(user_id, etag)
        fd, tmp = tempfile.mkstemp(dir=self.cache_dir, prefix=f".{user_id}.{self.name}.")
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, final)
        for old in self.cache_dir.glob(f"{user_id}.{self.name}.*"):
            if old != final:
                old.unlink(missing_ok=True)

    def checkout(self, user_id: str) -> Checkout:
        work = Path(tempfile.mkdtemp(prefix=f"myner-{user_id}-")) / self.name
        remote_etag = self.blobs.etag(key_for(user_id, self.name))
        if remote_etag is not None:
            try:
                shutil.copyfile(self._cached(user_id, remote_etag), work)
            except FileNotFoundError:
                got = self.blobs.get(key_for(user_id, self.name))
                if got is None:  # deleted since the HEAD (a reset): start fresh, like a new user
                    remote_etag = None
                else:
                    data, remote_etag = got
                    work.write_bytes(data)
                    self._store_cache(user_id, remote_etag, data)
        with closing(connect(work)) as conn:
            conn.executescript(self.schema)
        return Checkout(user_id, work, remote_etag)

    def commit(self, co: Checkout) -> str:
        snapshot = co.path.with_name("snapshot.db")
        snapshot.unlink(missing_ok=True)
        with closing(connect(co.path)) as conn:
            conn.execute("VACUUM INTO ?", (str(snapshot),))
        data = snapshot.read_bytes()
        key = key_for(co.user_id, self.name)
        if co.etag is None:
            etag = self.blobs.put(key, data, if_absent=True)
        else:
            etag = self.blobs.put(key, data, if_match=co.etag)
        self._store_cache(co.user_id, etag, data)
        co.etag = etag
        return etag

    def release(self, co: Checkout) -> None:
        shutil.rmtree(co.path.parent, ignore_errors=True)


class AgentDbStore(SqliteBlobStore):
    name = "agent.db"
    schema = SCHEMA
