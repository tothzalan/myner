"""The user's own machine: a home directory that sleeps in S3 and wakes in a sandbox when the agent needs it.

  users/{id}/machine/home.tar.gz   the agent's files (tools/, data, its own databases), versioned in S3

Per wake, on the first shell or edit_file call: download the archive, open a sandbox session (Machines),
unpack it, and write fresh read-only copies into readonly/: bank.db, the memory topics, the chat history.
At the end of the wake, if anything outside readonly/ changed, upload the new archive with If-Match on the
ETag we restored from; a lost race raises ConflictError and the wake is retried, like agent.db.

The read-only copy is the user's memory as data the agent can analyse with code. It is rebuilt every wake
and never saved back: the only way to change memory is the checked memory tool (core/memory.py).
"""

from __future__ import annotations

import io
import json
import logging
import re
import sqlite3
import tarfile
import tempfile
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

from myner.core.agent_db import Checkout
from myner.core.memory import Memory
from myner.llm.pseudonymise import Pseudonymiser
from myner.ports import BlobStore, Machines, MachineSession

log = logging.getLogger(__name__)

MAX_ARCHIVE_BYTES = 200 * 2**20
CHAT_TURNS_COPIED = 500


def home_key(user_id: str) -> str:
    return f"users/{user_id}/machine/home.tar.gz"


class MachineTooBig(Exception):
    pass


class UserMachine:
    """Opened lazily: a wake that never runs a command never pays for a machine."""

    def __init__(
        self,
        user_id: str,
        machines: Machines,
        blobs: BlobStore,
        readonly: Callable[[], dict[str, bytes]],
        *,
        max_bytes: int = MAX_ARCHIVE_BYTES,
    ) -> None:
        self.user_id = user_id
        self.machines = machines
        self.blobs = blobs
        self.readonly = readonly
        self.max_bytes = max_bytes
        self._session: MachineSession | None = None
        self._etag: str | None = None
        self._fingerprint = ""

    @property
    def opened(self) -> bool:
        return self._session is not None

    def session(self) -> MachineSession:
        if self._session is None:
            got = self.blobs.get(home_key(self.user_id))
            home, self._etag = got if got else (None, None)
            session = self.machines.open(self.user_id)
            try:
                session.restore(home, self.readonly())
                self._fingerprint = session.fingerprint()
            except BaseException:
                session.close()
                raise
            self._session = session
        return self._session

    def save(self) -> bool:
        """Upload the home directory if it changed. Returns whether it did."""
        if self._session is None or self._session.fingerprint() == self._fingerprint:
            return False
        data = self._session.archive()
        if len(data) > self.max_bytes:
            raise MachineTooBig(f"home archive is {len(data) // 2**20} MB (limit {self.max_bytes // 2**20} MB)")
        key = home_key(self.user_id)
        if self._etag is None:
            self._etag = self.blobs.put(key, data, if_absent=True)
        else:
            self._etag = self.blobs.put(key, data, if_match=self._etag)
        self._fingerprint = self._session.fingerprint()
        return True

    def close(self) -> None:
        if self._session is not None:
            self._session.close()
            self._session = None


# ---------- what the worker reads without opening the machine ----------

_CACHE = re.compile(r"(^|/)(__pycache__|\.cache|Library/Caches)/|\.pyc$")  # interpreter caches, not Otis's work
_DOC = re.compile(r'^\s*(?:"""|\'\'\'|#)\s*(.+?)\s*(?:"""|\'\'\')?\s*$')


def saved_tools(blobs: BlobStore, user_id: str) -> list[tuple[str, str]]:
    """(name, first docstring or comment line) for each tools/*.py in the user's home archive."""
    got = blobs.get(home_key(user_id))
    if not got:
        return []
    out: list[tuple[str, str]] = []
    with tarfile.open(fileobj=io.BytesIO(got[0]), mode="r:gz") as tar:
        for m in tar.getmembers():
            name = m.name.removeprefix("./")
            if not (m.isfile() and re.fullmatch(r"tools/[^/]+\.py", name)):
                continue
            f = tar.extractfile(m)
            head = f.read(2000).decode(errors="replace") if f else ""
            line = next((ln for ln in head.splitlines() if ln.strip()), "")
            match = _DOC.match(line)
            out.append((name, match.group(1)[:200] if match else "(no description)"))
    return sorted(out)


def home_files(blobs: BlobStore, user_id: str, text_cap: int = 40_000) -> list[dict[str, Any]]:
    """Every file in the user's saved machine home, with the text of small text files (admin page)."""
    got = blobs.get(home_key(user_id))
    if not got:
        return []
    out: list[dict[str, Any]] = []
    with tarfile.open(fileobj=io.BytesIO(got[0]), mode="r:gz") as tar:
        for m in tar.getmembers():
            path = m.name.removeprefix("./")
            if not m.isfile() or _CACHE.search(path):
                continue
            f = tar.extractfile(m)
            raw = f.read(text_cap + 1) if f else b""
            try:
                text: str | None = raw[:text_cap].decode()
            except UnicodeDecodeError:
                text = None
            out.append({"path": path, "size": m.size, "text": text})
    return sorted(out, key=lambda x: (not x["path"].startswith("tools/"), x["path"]))


# ---------- the read-only copy ----------


def readonly_copy(co: Checkout, mem: Memory | None, pseudo: Pseudonymiser | None = None) -> dict[str, bytes]:
    """Build fresh agent inputs; the bank copy omits account identifiers and free-text descriptions."""
    files = {"bank.db": _bank_db(co.path, pseudo, scope=co.user_id)}
    if mem is None:
        return files
    include_sensitive = mem.flag("include_sensitive")
    for t in mem.topics():
        if t["sensitive"] and not include_sensitive:
            continue
        row = mem.get(t["path"])
        if row is not None:
            name = t["path"].removeprefix("/memories/")
            files[f"memories/{name}"] = f"<!-- {row['description']} -->\n{row['content']}\n".encode()
    if mem.flag("chat_search", True):
        turns = mem.recent_turns(CHAT_TURNS_COPIED)  # incognito chats were never stored
        files["chats.jsonl"] = "".join(json.dumps(t, default=str) + "\n" for t in turns).encode()
    return files


def _bank_db(agent_db: Path, pseudo: Pseudonymiser | None = None, *, scope: str = "") -> bytes:
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "bank.db"
        with closing(sqlite3.connect(out)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("ATTACH DATABASE ? AS src", (str(agent_db),))
            account_ids = sorted(
                row[0]
                for row in conn.execute(
                    "SELECT id FROM src.bank_accounts WHERE id IS NOT NULL "
                    "UNION SELECT account_id FROM src.bank_balances WHERE account_id IS NOT NULL "
                    "UNION SELECT account_id FROM src.bank_transactions WHERE account_id IS NOT NULL"
                )
            )
            transaction_ids = [row[0] for row in conn.execute("SELECT id FROM src.bank_transactions ORDER BY id")]
            pseudo = pseudo or Pseudonymiser(account_ids=account_ids, transaction_ids=transaction_ids, scope=scope)

            conn.execute("CREATE TABLE bank_accounts(id TEXT PRIMARY KEY, name TEXT, currency TEXT)")
            conn.executemany(
                "INSERT INTO bank_accounts(id, name, currency) VALUES (?,?,?)",
                [
                    (pseudo.mask(str(row["id"])), _safe_account_name(row["name"]), row["currency"])
                    for row in conn.execute("SELECT id, name, currency FROM src.bank_accounts ORDER BY id")
                ],
            )

            conn.execute(
                "CREATE TABLE bank_balances(account_id TEXT PRIMARY KEY, amount REAL, currency TEXT, as_of TEXT)"
            )
            conn.executemany(
                "INSERT INTO bank_balances(account_id, amount, currency, as_of) VALUES (?,?,?,?)",
                [
                    (pseudo.mask(str(row["account_id"])), row["amount"], row["currency"], row["as_of"])
                    for row in conn.execute("SELECT account_id, amount, currency, as_of FROM src.bank_balances")
                ],
            )

            conn.execute(
                "CREATE TABLE bank_transactions("
                "id TEXT PRIMARY KEY, account_id TEXT, booking_date TEXT, amount REAL, currency TEXT, "
                "counterparty TEXT, category TEXT)"
            )
            conn.executemany(
                "INSERT INTO bank_transactions(id, account_id, booking_date, amount, currency, counterparty, "
                "category) VALUES (?,?,?,?,?,?,?)",
                [
                    (
                        pseudo.mask(str(row["id"])),
                        pseudo.mask(str(row["account_id"])),
                        row["booking_date"],
                        row["amount"],
                        row["currency"],
                        row["counterparty"],
                        row["category"],
                    )
                    for row in conn.execute(
                        "SELECT id, account_id, booking_date, amount, currency, counterparty, category "
                        "FROM src.bank_transactions"
                    )
                ],
            )
            conn.execute("CREATE INDEX bank_transactions_date ON bank_transactions(booking_date)")
            conn.commit()
            conn.execute("DETACH DATABASE src")
        return out.read_bytes()


def _safe_account_name(name: str | None) -> str:
    """Keep only broad account-type hints; never send a bank's personalized account label."""
    value = (name or "").casefold()
    if any(term in value for term in ("saving", "savings", "megtakarítás")):
        return "Savings"
    if any(term in value for term in ("current", "checking", "chequing", "folyószámla")):
        return "Current account"
    if "credit" in value or "hitel" in value:
        return "Credit account"
    return "Account"
