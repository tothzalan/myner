"""The per-user agent.db: a SQLite file in S3 that is the agent's memory, workspace and tool shelf.

Sync protocol (one writer at a time, enforced by S3 conditional writes):
  checkout  download only if the ETag changed since the cached copy; work on a private copy
  commit    VACUUM INTO a clean snapshot, PutObject IfMatch=<etag at checkout> (IfNoneMatch=* when new)
            a lost race raises ConflictError, and the wake is retried from the queue
Bucket versioning keeps every committed version, so a bad run can be rolled back.
"""

from __future__ import annotations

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
CREATE INDEX IF NOT EXISTS bank_transactions_date ON bank_transactions(booking_date);
CREATE TABLE IF NOT EXISTS memory (
  key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS tools (
  name TEXT PRIMARY KEY, description TEXT NOT NULL, code TEXT NOT NULL,
  created_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS chat (
  id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT NOT NULL, content TEXT NOT NULL,
  at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS runs (
  wake_id TEXT PRIMARY KEY, kind TEXT, reason TEXT, started_at TEXT, summary TEXT
);
"""


def key_for(user_id: str) -> str:
    return f"users/{user_id}/agent.db"


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


@dataclass
class Checkout:
    user_id: str
    path: Path
    etag: str | None  # None: no agent.db in S3 yet

    def connect(self) -> sqlite3.Connection:
        return connect(self.path)


class AgentDbStore:
    def __init__(self, blobs: BlobStore, cache_dir: Path | None = None) -> None:
        self.blobs = blobs
        self.cache_dir = cache_dir or Path(tempfile.gettempdir()) / "myner-agent-db"
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def _cache(self, user_id: str) -> tuple[Path, Path]:
        return self.cache_dir / f"{user_id}.db", self.cache_dir / f"{user_id}.etag"

    def checkout(self, user_id: str) -> Checkout:
        cached, cached_etag = self._cache(user_id)
        remote_etag = self.blobs.etag(key_for(user_id))
        if remote_etag is not None and not (
            cached.exists() and cached_etag.exists() and cached_etag.read_text() == remote_etag
        ):
            got = self.blobs.get(key_for(user_id))
            if got is not None:
                data, remote_etag = got
                cached.write_bytes(data)
                cached_etag.write_text(remote_etag)
        work = Path(tempfile.mkdtemp(prefix=f"myner-{user_id}-")) / "agent.db"
        if remote_etag is not None:
            shutil.copyfile(cached, work)
        with closing(connect(work)) as conn:
            conn.executescript(SCHEMA)
        return Checkout(user_id, work, remote_etag)

    def commit(self, co: Checkout) -> str:
        snapshot = co.path.with_name("snapshot.db")
        snapshot.unlink(missing_ok=True)
        with closing(connect(co.path)) as conn:
            conn.execute("VACUUM INTO ?", (str(snapshot),))
        data = snapshot.read_bytes()
        key = key_for(co.user_id)
        if co.etag is None:
            etag = self.blobs.put(key, data, if_absent=True)
        else:
            etag = self.blobs.put(key, data, if_match=co.etag)
        cached, cached_etag = self._cache(co.user_id)
        shutil.copyfile(snapshot, cached)
        cached_etag.write_text(etag)
        co.etag = etag
        return etag

    def release(self, co: Checkout) -> None:
        shutil.rmtree(co.path.parent, ignore_errors=True)
