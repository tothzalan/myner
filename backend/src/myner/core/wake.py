"""handle_wake(): the one entry point for every wake-up (bank event, schedule, chat, bank sync).

1. claim the wake id (DynamoDB conditional put), so a redelivered message runs once
2. check out the user's agent.db from S3
3. bank_sync: broker pulls the bank into agent.db, publishes bank events (no LLM)
   otherwise: run the agent (Pydantic AI) with the platform tools; its machine opens on first use
4. save the machine's home, commit memory.db and agent.db (If-Match); a lost race raises, and SQS
   redelivers the wake
5. every LLM provider down: requeue with back-off, tell a waiting chat user
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime

from myner.bank.broker import events_for
from myner.container import Container
from myner.core.activity import Activity
from myner.core.agent import run_agent
from myner.core.agent_db import Checkout
from myner.core.machine import MachineTooBig, UserMachine, readonly_copy
from myner.core.memory import Memory, Policy, migrate_legacy
from myner.core.tools import ToolContext
from myner.llm.pseudonymise import Pseudonymiser
from myner.llm.router import AllProvidersDown
from myner.models import InboxItem, WakeMessage, utcnow
from myner.ports import ConflictError

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
LEASE_S = 600
DONE_TTL_S = 7 * 86_400


class WakeBusy(Exception):
    """Another worker holds this wake's lease; leave the message for redelivery."""


@dataclass
class Outcome:
    status: str  # done | duplicate | requeued | gave_up
    detail: str = ""


class WakeHandler:
    def __init__(self, c: Container) -> None:
        self.c = c

    # ---- idempotency ----

    def _claim(self, msg: WakeMessage) -> bool:
        now = int(time.time())
        try:
            self.c.state.put(
                {"pk": f"wake#{msg.id}", "sk": "claim", "status": "running", "expires_at": now + LEASE_S},
                if_absent=True,
            )
            return True
        except ConflictError:
            item = self.c.state.get(f"wake#{msg.id}", "claim")
            if item and item.get("status") == "done":
                return False
            raise WakeBusy(msg.id) from None

    def _finish(self, msg: WakeMessage, status: str) -> None:
        self.c.state.put(
            {"pk": f"wake#{msg.id}", "sk": "claim", "status": status, "expires_at": int(time.time()) + DONE_TTL_S}
        )

    def _release(self, msg: WakeMessage) -> None:
        self.c.state.delete(f"wake#{msg.id}", "claim")

    # ---- entry point ----

    def handle(self, msg: WakeMessage) -> Outcome:
        if not self._claim(msg):
            return Outcome("duplicate")
        try:
            outcome = self._bank_sync(msg) if msg.kind == "bank_sync" else self._agent(msg)
        except BaseException:
            self._release(msg)  # let SQS redeliver
            raise
        if outcome.status == "requeued":
            self._release(msg)
        else:
            self._finish(msg, outcome.status)
        return outcome

    def _bank_sync(self, msg: WakeMessage) -> Outcome:
        act = Activity(self.c.state, msg)
        step = act.step_started("Checking your bank")
        co = self.c.agent_dbs.checkout(msg.user_id)
        try:
            with co.connect() as conn:
                result = self.c.broker.sync(msg.user_id, conn)
            conn.close()
            self.c.agent_dbs.commit(co)
        except BaseException:
            act.finish("failed", "Couldn't reach your bank")
            raise
        finally:
            self.c.agent_dbs.release(co)
        act.step_finished(step)
        n = len(result.new)
        act.finish("done", f"{n} new transaction{'s' if n != 1 else ''}" if n else "Nothing new")
        for detail_type, detail in events_for(msg.user_id, result):
            self.c.bus.publish("myner.bank", detail_type, detail)
        return Outcome("done", f"{len(result.new)} new transactions")

    def _pseudonymiser(self, co: Checkout, mem: Memory) -> Pseudonymiser:
        conn = co.connect()
        try:
            ibans = [r[0] for r in conn.execute("SELECT iban FROM bank_accounts") if r[0]]
        finally:
            conn.close()
        names = [n for n in [mem.setting("display_name")] if n]
        return Pseudonymiser(ibans=ibans, names=names)

    @staticmethod
    def _policy(msg: WakeMessage, mem: Memory) -> Policy:
        """Chat runs curate memory; background runs (bank events, schedules) write only their own notes."""
        if msg.kind == "chat" and msg.payload.get("incognito"):
            return Policy(wake_id=msg.id, writable=False, read_only_reason="this is an incognito chat")
        if mem.flag("memory_paused"):
            return Policy(wake_id=msg.id, notes_only=True)
        return Policy(wake_id=msg.id, notes_only=msg.kind != "chat")

    def _agent(self, msg: WakeMessage) -> Outcome:
        act = Activity(self.c.state, msg)
        act.set_phase("starting")
        try:
            outcome = self._agent_run(msg, act)
        except BaseException:
            act.finish("failed", "Something went wrong; I'll try again")
            raise
        if outcome.status == "requeued":
            act.finish("waiting", "My AI helpers are busy. I'll retry shortly")
        elif outcome.status == "gave_up":
            act.finish("failed", "I couldn't reach my AI helpers")
        else:
            act.finish("done")
        return outcome

    def _agent_run(self, msg: WakeMessage, act: Activity) -> Outcome:
        s = self.c.settings
        co = self.c.agent_dbs.checkout(msg.user_id)
        mco = self.c.memory_dbs.checkout(msg.user_id)
        mconn = mco.connect()
        machine: UserMachine | None = None
        try:
            mem = Memory(mconn)
            legacy = co.connect()
            try:
                migrate_legacy(mem, legacy)
            finally:
                legacy.close()
            machine = UserMachine(msg.user_id, self.c.machines, self.c.blobs, lambda: readonly_copy(co, mem))
            ctx = ToolContext(
                user_id=msg.user_id,
                wake=msg,
                checkout=co,
                settings=s,
                machine=machine,
                scheduler=self.c.scheduler,
                state=self.c.state,
                blobs=self.c.blobs,
                gate=self.c.gate,
                pseudo=self._pseudonymiser(co, mem),
                memory=mem,
                policy=self._policy(msg, mem),
            )
            schedule = msg.payload.get("schedule")
            if msg.kind == "schedule" and schedule:
                self._forget_schedule(msg.user_id, schedule)
            pending = self.c.state.query(f"user#{msg.user_id}", "sched#", newest_first=False)
            try:
                result = run_agent(
                    self.c.agent_model(),
                    ctx,
                    max_turns=s.max_turns,
                    deadline_s=s.run_timeout_s,
                    max_repeats=s.max_tool_repeats,
                    pending=pending,
                    activity=act,
                )
            except AllProvidersDown as e:
                return self._requeue(msg, str(e))

            incognito = msg.kind == "chat" and bool(msg.payload.get("incognito"))
            conn = co.connect()
            with conn:
                conn.execute(
                    "INSERT OR REPLACE INTO runs(wake_id, kind, reason, started_at, summary) VALUES (?,?,?,?,?)",
                    (
                        msg.id,
                        msg.kind,
                        msg.reason,
                        utcnow().isoformat(),
                        "(incognito chat)" if incognito else result.text[:2000],
                    ),
                )
            conn.close()
            if msg.kind == "chat" and not incognito:
                with mconn:
                    mem.add_turn("user", msg.payload.get("message", ""), msg.id)
                    mem.add_turn("assistant", result.text, msg.id)
            mconn.close()
            # Any ConflictError below -> handle() releases the claim and SQS redelivers the whole wake.
            try:
                machine.save()
            except MachineTooBig as e:
                log.warning("wake %s: machine not saved: %s", msg.id, e)
            # memory.db before agent.db: a user editing memory in the app is the likelier race.
            if mem.dirty:
                self.c.memory_dbs.commit(mco)
            self.c.agent_dbs.commit(co)
        finally:
            if machine is not None:
                machine.close()
            mconn.close()
            self.c.agent_dbs.release(co)
            self.c.memory_dbs.release(mco)

        if msg.kind == "chat":
            self.c.inbox.add(
                InboxItem(
                    user_id=msg.user_id,
                    kind="chat_reply",
                    title="myner",
                    body=result.text,
                    wake_id=msg.id,
                    data={"in_reply_to": msg.payload.get("message_id")},
                )
            )
        log.info(
            "wake %s %s/%s: %s in %d turns via %s, tools=%s",
            msg.id,
            msg.kind,
            msg.reason,
            result.stopped,
            result.turns,
            result.provider,
            [t["name"] for t in result.tool_calls],
        )
        return Outcome("done", result.stopped)

    def _forget_schedule(self, user_id: str, name: str) -> None:
        item = self.c.state.get(f"user#{user_id}", f"sched#{name}")
        self.c.state.delete(f"user#{user_id}", f"sched#{name}")
        if item:
            at = datetime.fromisoformat(item["at"]).astimezone(UTC).isoformat()
            self.c.state.delete("schedules", f"{at}#{name}")

    def _requeue(self, msg: WakeMessage, why: str) -> Outcome:
        if msg.attempt + 1 >= MAX_ATTEMPTS:
            log.error("wake %s gave up after %d attempts: %s", msg.id, msg.attempt + 1, why)
            if msg.kind == "chat":
                self.c.inbox.add(
                    InboxItem(
                        user_id=msg.user_id,
                        kind="chat_reply",
                        title="myner",
                        wake_id=msg.id,
                        body="Sorry, I couldn't reach my AI providers. Please try again later.",
                    )
                )
            return Outcome("gave_up", why)
        delay = min(900, 30 * 2**msg.attempt)
        self.c.queue.send(msg.model_copy(update={"attempt": msg.attempt + 1}), delay_s=delay)
        log.warning("wake %s requeued in %ss (attempt %d): %s", msg.id, delay, msg.attempt + 1, why)
        return Outcome("requeued", why)
