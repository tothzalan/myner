"""Run traces for the admin page: everything one agent wake did, as it happens.

Written for every agent wake, next to the user's agent.db in the same bucket.

A trace is one JSON blob per wake (users/<id>/traces/<wake id>.json), rewritten after each step:
  context   the first message the model got (why it woke, memory, data summary)
  events    in order: model turns (text, thinking, the tool calls it asked for) and tool results
  result    how the run ended: final text, turns, provider, tokens

Text is kept twice: "masked" is exactly what went to the LLM provider (IBANs and the user's name as
ACCT_1 / PERSON_1 tokens), "real" is the same with the tokens put back, for the admin page's toggle.
Tool output is cut at OUTPUT_CAP characters. Only the newest KEEP traces per user are kept.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from myner.llm.pseudonymise import Pseudonymiser
from myner.models import WakeMessage, utcnow
from myner.ports import BlobStore

log = logging.getLogger(__name__)

OUTPUT_CAP = 12_000
KEEP = 60


def trace_key(user_id: str, wake_id: str) -> str:
    return f"users/{user_id}/traces/{wake_id}.json"


def _cap(text: str) -> str:
    return text if len(text) <= OUTPUT_CAP else text[:OUTPUT_CAP] + f"\n… ({len(text) - OUTPUT_CAP} more characters)"


class Trace:
    def __init__(self, blobs: BlobStore, msg: WakeMessage, pseudo: Pseudonymiser) -> None:
        self.blobs = blobs
        self.pseudo = pseudo
        self.key = trace_key(msg.user_id, msg.id)
        self._t0 = time.monotonic()
        self.data: dict[str, Any] = {
            "wake_id": msg.id,
            "kind": msg.kind,
            "reason": msg.reason,
            "status": "running",
            "started_at": utcnow().isoformat(),
            "instructions": "",
            "context": None,
            "events": [],
            "result": None,
        }
        self._prune(msg.user_id)

    def _both(self, masked: str) -> dict[str, str]:
        masked = _cap(masked or "")
        return {"masked": masked, "real": self.pseudo.unmask(masked)}

    def _ms(self) -> int:
        return int((time.monotonic() - self._t0) * 1000)

    def _save(self) -> None:
        try:
            self.data["updated_at"] = utcnow().isoformat()
            self.blobs.put(self.key, json.dumps(self.data, default=str).encode())
        except Exception as e:  # a trace must never break a wake
            log.warning("trace not saved: %s", e)

    def _prune(self, user_id: str) -> None:
        try:
            keys = self.blobs.list(f"users/{user_id}/traces/")
            if len(keys) < KEEP:
                return
            dated = []
            for k in keys:
                got = self.blobs.get(k)
                dated.append((json.loads(got[0]).get("started_at", "") if got else "", k))
            for _, k in sorted(dated)[: len(keys) - KEEP + 1]:
                self.blobs.delete(k)
        except Exception as e:
            log.warning("old traces not pruned: %s", e)

    # ---------- what happened ----------

    def start(self, instructions: str, context_masked: str) -> None:
        self.data["instructions"] = instructions
        self.data["context"] = self._both(context_masked)
        self._save()

    def model_turn(self, parts: list[Any], provider: str = "") -> None:
        text, thinking, calls = [], [], []
        for p in parts:
            kind = getattr(p, "part_kind", "")
            if kind == "text":
                text.append(p.content)
            elif kind == "thinking":
                thinking.append(p.content)
            elif kind == "tool-call":
                calls.append(p.tool_name)
        self.data["events"].append(
            {
                "type": "model",
                "at_ms": self._ms(),
                "provider": provider,
                "text": self._both("\n".join(text)),
                "thinking": self._both("\n".join(thinking)) if thinking else None,
                "tool_calls": calls,
            }
        )
        self._save()

    def tool_started(self, name: str, raw_args: str) -> int:
        self.data["events"].append(
            {
                "type": "tool",
                "at_ms": self._ms(),
                "tool": name,
                "args": self._both(raw_args),
                "output": None,
                "status": "running",
            }
        )
        self._save()
        return len(self.data["events"]) - 1

    def tool_finished(self, index: int, output: str, is_error: bool) -> None:
        ev = self.data["events"][index]
        ev["output"] = self._both(output)
        ev["status"] = "error" if is_error else "done"
        ev["ms"] = self._ms() - ev["at_ms"]
        self._save()

    def check(self, verdict: dict[str, list[str]], *, sent_back: bool, kind: str = "numbers") -> None:
        """A check on a chat reply (core/grounding.py). numbers: what it checked, what had no source.
        findings: which comparison savings it looked for (checked) and which the reply left out (unbacked)."""
        event = {"type": "check", "kind": kind, "at_ms": self._ms(), "sent_back": sent_back, **verdict}
        self.data["events"].append(event)
        if kind == "numbers":
            self.data["grounding"] = {**verdict, "sent_back": sent_back}
        self._save()

    def finish(self, *, stopped: str, text: str, turns: int, provider: str, usage: dict[str, int]) -> None:
        self.data["status"] = "done" if stopped in ("answer", "story") else stopped
        self.data["result"] = {
            "stopped": stopped,
            "text": text,  # already unmasked: what the user saw
            "turns": turns,
            "provider": provider,
            "usage": usage,
            "ms": self._ms(),
        }
        self._save()

    def fail(self, why: str) -> None:
        self.data["status"] = "failed"
        self.data["result"] = {"stopped": "error", "text": why, "ms": self._ms()}
        self._save()


def load(blobs: BlobStore, user_id: str, wake_id: str) -> dict[str, Any] | None:
    got = blobs.get(trace_key(user_id, wake_id))
    return json.loads(got[0]) if got else None
