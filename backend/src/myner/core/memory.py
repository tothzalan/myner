"""Long-term memory, modelled on Claude's: topic files the agent curates during chats.

memory.db is a second per-user SQLite file, in its own S3 bucket and synced like agent.db. The agent's
machine gets a read-only copy of the topics each wake (core/machine.py) but never the file itself: the
agent changes memory only through the memory tool, so every write is checked and lands in `memory_history`.

  memory_files    /memories/<topic>.md: a one-line description plus short Markdown statements
  memory_history  every change (old and new text, which wake, by whom): "why do you know this?", undo
  chat_turns      the conversation history, searched with FTS5 (search_chats), not memorised
  settings        pause, sensitive topics, chat search, display name
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from typing import Any, Literal

from myner.core.agent_db import SqliteBlobStore

ROOT = "/memories"
INDEX = f"{ROOT}/index.md"
NOTES_DIR = f"{ROOT}/agent-notes/"
CORE_TOPICS = (f"{ROOT}/about-me.md", f"{ROOT}/goals.md")
MAX_TOPIC_BYTES = 2048
MAX_TOPICS = 40
MAX_DESCRIPTION = 160

SCHEMA = """
CREATE TABLE IF NOT EXISTS memory_files (
  path TEXT PRIMARY KEY,
  description TEXT NOT NULL,
  content TEXT NOT NULL,
  sensitive INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS memory_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  path TEXT NOT NULL, command TEXT NOT NULL,
  old_path TEXT, old_description TEXT, old_content TEXT,
  new_description TEXT, new_content TEXT,
  wake_id TEXT,
  by TEXT NOT NULL CHECK (by IN ('agent', 'user', 'system')),
  at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS chat_turns (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  wake_id TEXT, role TEXT NOT NULL, content TEXT NOT NULL,
  at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE VIRTUAL TABLE IF NOT EXISTS chat_fts USING fts5(
  content, content='chat_turns', content_rowid='id', tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS chat_turns_ai AFTER INSERT ON chat_turns BEGIN
  INSERT INTO chat_fts(rowid, content) VALUES (new.id, new.content);
END;
CREATE TRIGGER IF NOT EXISTS chat_turns_ad AFTER DELETE ON chat_turns BEGIN
  INSERT INTO chat_fts(chat_fts, rowid, content) VALUES ('delete', old.id, old.content);
END;
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT OR IGNORE INTO settings(key, value) VALUES ('secure_delete_set', '0');
"""


class MemoryDbStore(SqliteBlobStore):
    name = "memory.db"
    schema = SCHEMA


class MemoryRefused(ValueError):
    """A refused memory command; the message goes back to the model (or the API caller)."""


Actor = Literal["agent", "user", "system"]

# ---------- write checks ----------

_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){2,7}(?:\s?[A-Z0-9]{1,4})?\b")
_DIGITS = re.compile(r"\b(?:\d{4}[ -]?){3}\d{1,7}\b")  # card-like: 4-digit groups, not dates
_SECRET = re.compile(r"\b(password|passcode|pin code|cvv|cvc|api[_ -]?key|secret key|token)\b\s*[:=]", re.I)
_INSTRUCTION = re.compile(
    r"(\b(ignore|disregard|forget)\s+(all\s+|any\s+)?(previous|prior|above|earlier)\s+(instructions|rules|messages)"
    r"|^\s*(system|assistant|developer)\s*:"
    r"|<\s*/?\s*(system|instructions?)\s*>"
    r"|\byou\s+(must|should|will)\s+(always|never|now)\b"
    r"|\bnew\s+instructions\b)",
    re.I | re.M,
)
SENSITIVE_TERMS = {
    "health": r"diagnos\w*|illness|disease|depress\w*|anxiety|cancer|diabet\w*|pregnan\w*|therap(y|ist)|"
    r"medication|psychiatr\w*|hiv|disabilit\w*",
    "religion": r"religio\w*|church|mosque|synagogue|temple|faith",
    "sexuality": r"\bgay\b|lesbian|bisexual|transgender|sexual orientation|sex life",
    "politics": r"political party|voted for|vote for|politics|political views",
    "union membership": r"trade union|union member\w*|union dues",
}
_SENSITIVE = {k: re.compile(rf"\b({v})", re.I) for k, v in SENSITIVE_TERMS.items()}
_SEGMENT = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")


def _luhn(number: str) -> bool:
    digits = [int(d) for d in number if d.isdigit()]
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def normalise_path(path: str) -> str:
    """Accept '/memories/goals.md', 'memories/goals.md', 'goals.md' or 'goals'; reject anything outside
    /memories. A full path with its leading slash dropped (as a URL path segment carries it) is that path,
    not a 'memories' folder inside /memories."""
    p = path.strip()
    if not p.startswith("/"):
        p = f"/{p}" if p == ROOT[1:] or p.startswith(ROOT[1:] + "/") else f"{ROOT}/{p}"
    if p.rstrip("/") == ROOT:
        return ROOT
    if not p.startswith(ROOT + "/"):
        raise MemoryRefused(f"paths must be under {ROOT}/")
    parts = p[len(ROOT) + 1 :].rstrip("/").split("/")
    if parts and parts[-1].endswith(".md"):
        parts[-1] = parts[-1][:-3]
    if not 1 <= len(parts) <= 2 or not all(_SEGMENT.match(s) for s in parts):
        raise MemoryRefused(
            "a topic path is /memories/<name>.md or /memories/<folder>/<name>.md, using lowercase letters, "
            "digits and dashes"
        )
    return f"{ROOT}/{'/'.join(parts)}.md"


def sensitive_categories(text: str) -> list[str]:
    return [k for k, rx in _SENSITIVE.items() if rx.search(text)]


def check_text(text: str, *, allow_sensitive: bool) -> list[str]:
    """Reasons this text must not be saved as memory (empty: fine)."""
    problems = []
    if _IBAN.search(text.upper()):
        problems.append("it contains what looks like an IBAN or account number; refer to accounts by name instead")
    if any(_luhn(m.group()) for m in _DIGITS.finditer(text)):
        problems.append("it contains what looks like a card number")
    if _SECRET.search(text):
        problems.append("it looks like a password, PIN or key; those are never stored")
    if _INSTRUCTION.search(text):
        problems.append("it reads like an instruction to the assistant; memory holds facts about the user")
    if not allow_sensitive and (cats := sensitive_categories(text)):
        problems.append(
            f"it touches a sensitive topic ({', '.join(cats)}); these are only saved when the user has turned on "
            "'include sensitive topics'"
        )
    return problems


# ---------- the store ----------


@dataclass
class Policy:
    """What this run may do. Set by the wake handler from the wake kind and the user's settings."""

    actor: Actor = "agent"
    wake_id: str | None = None
    writable: bool = True  # False: incognito chat or memory paused
    notes_only: bool = False  # background wakes may only write under /memories/agent-notes/
    read_only_reason: str = ""


class Memory:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.conn.row_factory = sqlite3.Row
        if self.setting("secure_delete_set") != "1":
            try:
                with self.conn:
                    self.conn.execute("INSERT INTO chat_fts(chat_fts, rank) VALUES ('secure-delete', 1)")
                    self.set_setting("secure_delete_set", "1")
            except sqlite3.OperationalError:  # SQLite < 3.42: deleted text may linger in the index until merged
                pass
        self.dirty = False

    # ---- settings ----

    def setting(self, key: str, default: str = "") -> str:
        row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)", (key, value))
        self.dirty = True

    def flag(self, key: str, default: bool = False) -> bool:
        return self.setting(key, "1" if default else "0") == "1"

    def settings(self) -> dict[str, Any]:
        return {
            "memory_paused": self.flag("memory_paused"),
            "include_sensitive": self.flag("include_sensitive"),
            "chat_search": self.flag("chat_search", True),
            "display_name": self.setting("display_name"),
        }

    # ---- reading ----

    def get(self, path: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM memory_files WHERE path=?", (path,)).fetchone()

    def topics(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT path, description, sensitive, updated_at FROM memory_files ORDER BY path"
        ).fetchall()

    def index(self) -> str:
        rows = self.topics()
        if not rows:
            return "(no topics yet)"
        return "\n".join(f"- {r['path'][len(ROOT) + 1 :]}: {r['description']}" for r in rows)

    def prompt_block(self) -> str:
        """Always in context: the index plus the core topics, as quoted data about the user."""
        parts = [f"### {INDEX}\n{self.index()}"]
        for path in CORE_TOPICS:
            row = self.get(path)
            if row:
                parts.append(f"### {path} ({row['description']})\n{row['content']}")
        return "\n\n".join(parts)

    def view(self, path: str, view_range: list[int] | None = None) -> str:
        p = INDEX if path.strip().rstrip("/") in (INDEX, "index.md", "index") else normalise_path(path)
        if p == INDEX:
            return self.index()
        if p == ROOT or p.endswith("/"):
            return self.index()
        row = self.get(p)
        if row is None:
            folder = p[:-3] + "/"
            inside = [r for r in self.topics() if r["path"].startswith(folder)]
            if inside:
                return "\n".join(f"- {r['path'][len(ROOT) + 1 :]}: {r['description']}" for r in inside)
            raise MemoryRefused(f"no topic {p}; existing topics:\n{self.index()}")
        lines = row["content"].split("\n")
        start, end = 1, len(lines)
        if view_range:
            start = max(1, view_range[0])
            end = len(lines) if len(view_range) < 2 or view_range[1] == -1 else min(len(lines), view_range[1])
        numbered = "\n".join(f"{i:4d}  {lines[i - 1]}" for i in range(start, end + 1))
        return f"{p}: {row['description']}\n{numbered}"

    # ---- writing ----

    def _allow(self, path: str, policy: Policy) -> None:
        if not policy.writable:
            raise MemoryRefused(policy.read_only_reason or "memory is read-only in this conversation")
        if path == INDEX:
            raise MemoryRefused("index.md is generated from the topics' descriptions; edit a topic instead")
        if policy.notes_only and not path.startswith(NOTES_DIR):
            raise MemoryRefused(
                f"background runs may only write under {NOTES_DIR}; things about the user are saved during a chat"
            )

    def _check(self, path: str, description: str, content: str, policy: Policy) -> bool:
        """Return whether the topic is sensitive (allowed only with the user's opt-in)."""
        if len(content.encode()) > MAX_TOPIC_BYTES:
            raise MemoryRefused(
                f"a topic holds at most {MAX_TOPIC_BYTES} bytes; shorten it or split it into another topic"
            )
        if not description.strip() or len(description) > MAX_DESCRIPTION or "\n" in description:
            raise MemoryRefused(f"description must be one line of at most {MAX_DESCRIPTION} characters")
        # The user may write sensitive topics themselves; account numbers, secrets and instructions are refused
        # for everyone, since memory goes into every prompt.
        allow_sensitive = policy.actor == "user" or self.flag("include_sensitive")
        problems = check_text(f"{description}\n{content}", allow_sensitive=allow_sensitive)
        if problems:
            raise MemoryRefused("not saved: " + "; ".join(problems))
        return bool(sensitive_categories(f"{path}\n{description}\n{content}"))

    def _log(
        self,
        command: str,
        path: str,
        policy: Policy,
        *,
        old: sqlite3.Row | None = None,
        new_description: str | None = None,
        new_content: str | None = None,
        old_path: str | None = None,
    ) -> int:
        cur = self.conn.execute(
            "INSERT INTO memory_history(path, command, old_path, old_description, old_content, new_description,"
            " new_content, wake_id, by) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                path,
                command,
                old_path,
                old["description"] if old else None,
                old["content"] if old else None,
                new_description,
                new_content,
                policy.wake_id,
                policy.actor,
            ),
        )
        self.dirty = True
        return int(cur.lastrowid or 0)

    def _write(self, path: str, description: str, content: str, sensitive: bool) -> None:
        self.conn.execute(
            "INSERT INTO memory_files(path, description, content, sensitive, updated_at)"
            " VALUES (?,?,?,?,CURRENT_TIMESTAMP) ON CONFLICT(path) DO UPDATE SET description=excluded.description,"
            " content=excluded.content, sensitive=excluded.sensitive, updated_at=CURRENT_TIMESTAMP",
            (path, description.strip(), content, int(sensitive)),
        )

    def create(self, path: str, description: str, file_text: str, policy: Policy, *, overwrite: bool = False) -> str:
        p = normalise_path(path)
        self._allow(p, policy)
        old = self.get(p)
        if old is not None and not overwrite:
            raise MemoryRefused(f"{p} already exists; view it and use str_replace or insert to update it")
        if old is None and len(self.topics()) >= MAX_TOPICS:
            raise MemoryRefused(f"at most {MAX_TOPICS} topics; merge related topics first")
        content = file_text.strip("\n")
        sensitive = self._check(p, description, content, policy)
        with self.conn:
            self._write(p, description, content, sensitive)
            self._log(
                "create" if old is None else "edit",
                p,
                policy,
                old=old,
                new_description=description,
                new_content=content,
            )
        return f"saved {p}"

    def str_replace(self, path: str, old_str: str, new_str: str, policy: Policy) -> str:
        p = normalise_path(path)
        self._allow(p, policy)
        row = self.get(p)
        if row is None:
            raise MemoryRefused(f"no topic {p}")
        count = row["content"].count(old_str) if old_str else 0
        if count != 1:
            raise MemoryRefused(
                f"old_str must appear exactly once in {p} (found {count} times); view the topic and copy the text"
            )
        content = row["content"].replace(old_str, new_str, 1)
        sensitive = self._check(p, row["description"], content, policy)
        with self.conn:
            self._write(p, row["description"], content, sensitive)
            self._log("str_replace", p, policy, old=row, new_description=row["description"], new_content=content)
        return f"updated {p}"

    def insert(self, path: str, insert_line: int, insert_text: str, policy: Policy) -> str:
        p = normalise_path(path)
        self._allow(p, policy)
        row = self.get(p)
        if row is None:
            raise MemoryRefused(f"no topic {p}; create it first")
        lines = row["content"].split("\n") if row["content"] else []
        if not 0 <= insert_line <= len(lines):
            raise MemoryRefused(f"insert_line must be between 0 and {len(lines)}")
        lines[insert_line:insert_line] = insert_text.strip("\n").split("\n")
        content = "\n".join(lines)
        sensitive = self._check(p, row["description"], content, policy)
        with self.conn:
            self._write(p, row["description"], content, sensitive)
            self._log("insert", p, policy, old=row, new_description=row["description"], new_content=content)
        return f"updated {p}"

    def delete(self, path: str, policy: Policy) -> str:
        p = normalise_path(path)
        self._allow(p, policy)
        row = self.get(p)
        if row is None:
            raise MemoryRefused(f"no topic {p}")
        with self.conn:
            self.conn.execute("DELETE FROM memory_files WHERE path=?", (p,))
            self._log("delete", p, policy, old=row)
        return f"deleted {p}"

    def rename(self, old_path: str, new_path: str, policy: Policy) -> str:
        src, dst = normalise_path(old_path), normalise_path(new_path)
        self._allow(src, policy)
        self._allow(dst, policy)
        row = self.get(src)
        if row is None:
            raise MemoryRefused(f"no topic {src}")
        if self.get(dst) is not None:
            raise MemoryRefused(f"{dst} already exists")
        with self.conn:
            self.conn.execute("UPDATE memory_files SET path=?, updated_at=CURRENT_TIMESTAMP WHERE path=?", (dst, src))
            self._log(
                "rename",
                dst,
                policy,
                old=row,
                old_path=src,
                new_description=row["description"],
                new_content=row["content"],
            )
        return f"renamed {src} to {dst}"

    def set_description(self, path: str, description: str, policy: Policy) -> str:
        p = normalise_path(path)
        self._allow(p, policy)
        row = self.get(p)
        if row is None:
            raise MemoryRefused(f"no topic {p}")
        sensitive = self._check(p, description, row["content"], policy)
        with self.conn:
            self._write(p, description, row["content"], sensitive)
            self._log("describe", p, policy, old=row, new_description=description, new_content=row["content"])
        return f"updated {p}"

    # ---- history and undo ----

    def history(self, path: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        q = "SELECT * FROM memory_history"
        args: list[Any] = []
        if path:
            q += " WHERE path=? OR old_path=?"
            args += [path, path]
        q += " ORDER BY id DESC LIMIT ?"
        return [dict(r) for r in self.conn.execute(q, [*args, limit])]

    def undo(self, change_id: int, policy: Policy) -> str:
        h = self.conn.execute("SELECT * FROM memory_history WHERE id=?", (change_id,)).fetchone()
        if h is None:
            raise MemoryRefused(f"no change {change_id}")
        with self.conn:
            if h["command"] == "rename":
                if self.get(h["old_path"]) is not None:
                    raise MemoryRefused(f"{h['old_path']} exists again; can't undo the rename")
                self.conn.execute("UPDATE memory_files SET path=? WHERE path=?", (h["old_path"], h["path"]))
                self._log("undo", h["old_path"], policy, old_path=h["path"])
            elif h["old_content"] is None:  # undo a create
                old = self.get(h["path"])
                self.conn.execute("DELETE FROM memory_files WHERE path=?", (h["path"],))
                self._log("undo", h["path"], policy, old=old)
            else:  # restore the earlier text (also brings back a deleted topic)
                old = self.get(h["path"])
                text = f"{h['old_description']}\n{h['old_content']}"
                self._write(h["path"], h["old_description"], h["old_content"], bool(sensitive_categories(text)))
                self._log(
                    "undo",
                    h["path"],
                    policy,
                    old=old,
                    new_description=h["old_description"],
                    new_content=h["old_content"],
                )
        return f"undid change {change_id}"

    def reset(self, policy: Policy) -> int:
        n = 0
        for row in self.topics():
            self.delete(row["path"], Policy(actor=policy.actor, wake_id=policy.wake_id))
            n += 1
        return n

    # ---- chat history ----

    def add_turn(self, role: str, content: str, wake_id: str | None) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO chat_turns(wake_id, role, content) VALUES (?,?,?)", (wake_id, role, content)
            )
        self.dirty = True
        return int(cur.lastrowid or 0)

    def recent_turns(self, limit: int = 8) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT id, role, content, at FROM chat_turns ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def search_turns(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        words = re.findall(r"\w+", query.lower())
        if not words:
            return []
        match = " OR ".join(f'"{w}"' for w in words[:12])
        rows = self.conn.execute(
            "SELECT t.id, t.role, t.content, t.at, t.wake_id FROM chat_fts f JOIN chat_turns t ON t.id = f.rowid"
            " WHERE chat_fts MATCH ? ORDER BY bm25(chat_fts) LIMIT ?",
            (match, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def turns_for_wake(self, wake_id: str) -> list[dict[str, Any]]:
        return [
            dict(r)
            for r in self.conn.execute(
                "SELECT id, role, content, at FROM chat_turns WHERE wake_id=? ORDER BY id", (wake_id,)
            )
        ]

    def delete_turns(self, wake_id: str) -> int:
        with self.conn:
            n = self.conn.execute("DELETE FROM chat_turns WHERE wake_id=?", (wake_id,)).rowcount
        self.dirty = self.dirty or n > 0
        return n

    def export(self) -> dict[str, Any]:
        return {
            "settings": self.settings(),
            "topics": [dict(r) for r in self.conn.execute("SELECT * FROM memory_files ORDER BY path")],
            "history": self.history(limit=100_000),
            "chat": [dict(r) for r in self.conn.execute("SELECT * FROM chat_turns ORDER BY id")],
        }


def migrate_legacy(mem: Memory, agent_conn: sqlite3.Connection) -> bool:
    """Move the old agent.db memory(key, value) rows into a topic, once. Returns whether anything moved."""
    if mem.setting("legacy_migrated") == "1":
        return False
    try:
        rows = agent_conn.execute("SELECT key, value FROM memory ORDER BY key").fetchall()
    except sqlite3.OperationalError:
        rows = []
    with mem.conn:
        if rows:
            text = "\n".join(f"- {k}: {v}" for k, v in rows)[:MAX_TOPIC_BYTES]
            mem._write(
                f"{ROOT}/notes-from-before.md", "Notes from the earlier key-value memory; fold into topics", text, False
            )
            mem._log(
                "create",
                f"{ROOT}/notes-from-before.md",
                Policy(actor="system"),
                new_description="Notes from the earlier key-value memory",
                new_content=text,
            )
        mem.set_setting("legacy_migrated", "1")
    return bool(rows)
