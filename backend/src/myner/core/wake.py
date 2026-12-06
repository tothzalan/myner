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
import shlex
import sqlite3
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from myner.bank.broker import events_for, purge
from myner.bank.enable_banking import EnableBankingSource
from myner.container import Container
from myner.core import insights, loop
from myner.core.activity import Activity
from myner.core.agent import FORECAST_REASON, run_agent
from myner.core.agent_db import Checkout
from myner.core.machine import MachineTooBig, UserMachine, readonly_copy
from myner.core.memory import Memory, Policy, migrate_legacy
from myner.core.product import GlanceIn, GlanceStore, SettingsStore, SourceStore
from myner.core.tools import ToolContext
from myner.core.trace import Trace
from myner.core.watchers import MAX_FAILS, ContractError, Watcher, WatcherStore, parse_output
from myner.llm.pseudonymise import Pseudonymiser, looks_like_person, name_variants
from myner.llm.router import AllProvidersDown
from myner.models import InboxItem, Transaction, WakeMessage, utcnow
from myner.ports import ConflictError

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
LEASE_S = 600
LOCK_WAIT_S = 30  # how long a wake waits for the same user's running wake before going back to the queue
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

    def _has_payday(self, user_id: str) -> bool:
        co = self.c.agent_dbs.checkout(user_id)
        try:
            conn = co.connect()
            try:
                return bool(insights.first_look_facts(conn).get("payday"))
            finally:
                conn.close()
        except sqlite3.DatabaseError:
            return True  # can't tell: keep the old behaviour
        finally:
            self.c.agent_dbs.release(co)

    def _release(self, msg: WakeMessage) -> None:
        self.c.state.delete(f"wake#{msg.id}", "claim")

    # ---- one wake per user at a time ----
    # Two wakes for one user at once (a chat during a bank sync, two Lambdas) both check out agent.db; the
    # slower one loses the If-Match commit and is re-run from the queue, repeating its notifications,
    # reminders and chat turns. A per-user lease makes them take turns instead.

    def _lock_user(self, msg: WakeMessage) -> bool:
        deadline = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                self.c.state.put(
                    {
                        "pk": f"user#{msg.user_id}",
                        "sk": "lock",
                        "wake_id": msg.id,
                        "expires_at": int(time.time()) + LEASE_S,
                    },
                    if_absent=True,
                )
                return True
            except ConflictError:
                if time.monotonic() >= deadline:
                    return False
                time.sleep(0.5)

    def _unlock_user(self, msg: WakeMessage) -> None:
        item = self.c.state.get(f"user#{msg.user_id}", "lock")
        if item and item.get("wake_id") == msg.id:
            self.c.state.delete(f"user#{msg.user_id}", "lock")

    # ---- entry point ----

    def handle(self, msg: WakeMessage) -> Outcome:
        if not self._claim(msg):
            return Outcome("duplicate")
        if not self._lock_user(msg):
            self._release(msg)
            raise WakeBusy(msg.id)
        try:
            return self._handle_locked(msg)
        finally:
            self._unlock_user(msg)

    def _handle_locked(self, msg: WakeMessage) -> Outcome:
        try:
            if msg.kind != "chat" and SettingsStore(self.c.state).get(msg.user_id).paused:
                outcome = self._skip_paused(msg)
            elif msg.kind == "bank_sync":
                outcome = self._bank_sync(msg)
            elif msg.kind == "watch":
                outcome = self._watch(msg)
            else:
                if msg.kind == "recap":
                    msg = msg.model_copy(update={"payload": {**msg.payload, **loop.recap_payload(self.c, msg.user_id)}})
                outcome = self._agent(msg)
                if msg.kind == "recap":
                    loop.schedule_recap(self.c, msg.user_id)
                if msg.kind == "event" and msg.reason == "bank.connected":
                    # Turn limit or outage: never leave onboarding waiting. A later agent story supersedes it.
                    loop.ensure_first_look(self.c, msg.user_id)
                if (
                    msg.kind == "event"
                    and msg.reason == "bank.connected"
                    and outcome.status != "requeued"
                    and self._has_payday(msg.user_id)
                ):
                    # The story is out; the forecast behind the Home glance is built in its own run. Only where pay
                    # lands: on an account that is only topped up, "safe to spend until payday" would be made up.
                    self.c.queue.send(WakeMessage(user_id=msg.user_id, kind="event", reason=FORECAST_REASON))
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
        # A real bank is read only while the user has it connected. Disconnecting removes the source;
        # this sync then forgets the synced bank data. Local fixture users have no source and keep syncing.
        disconnected = isinstance(self.c.bank, EnableBankingSource) and not SourceStore(self.c.state).list(msg.user_id)
        step = act.step_started("Forgetting your bank data" if disconnected else "Checking your bank")
        co = self.c.agent_dbs.checkout(msg.user_id)
        try:
            with co.connect() as conn:
                if disconnected:
                    purge(conn)
                else:
                    result = self.c.broker.sync(msg.user_id, conn)
                    if msg.payload.get("announce") and not result.first_sync:
                        seen = {t.id for t in result.new}
                        result.new = [*result.new, *_announced(conn, msg.payload["announce"], seen)]
            conn.close()
            self.c.agent_dbs.commit(co)
        except BaseException:
            act.finish("failed", "Couldn't reach your bank")
            raise
        finally:
            self.c.agent_dbs.release(co)
        act.step_finished(step)
        if disconnected:
            act.finish("done", "No bank connected")
            return Outcome("done", "no bank connected: bank data forgotten")
        n = len(result.new)
        act.finish("done", f"{n} new transaction{'s' if n != 1 else ''}" if n else "Nothing new")
        SourceStore(self.c.state).touch_synced(msg.user_id)
        for detail_type, detail in events_for(msg.user_id, result):
            self.c.bus.publish("myner.bank", detail_type, detail)
            loop.fan_out_event(self.c, msg.user_id, detail_type)
        return Outcome("done", f"{len(result.new)} new transactions")

    def _skip_paused(self, msg: WakeMessage) -> Outcome:
        """The user paused Otis: read nothing, say nothing. Watchers keep their place in the schedule."""
        if msg.kind == "watch" and msg.payload.get("schedule"):
            ws = WatcherStore(self.c.state, self.c.scheduler)
            w = ws.get(msg.user_id, msg.payload["watcher"])
            if w is not None and w.state == "active":
                ws.schedule(msg.user_id, w)
        if msg.kind == "recap":
            loop.schedule_recap(self.c, msg.user_id)
        return Outcome("done", "paused by the user")

    # ---- watchers: run the script, no model ----

    def _watch(self, msg: WakeMessage) -> Outcome:
        ws = WatcherStore(self.c.state, self.c.scheduler)
        w = ws.get(msg.user_id, msg.payload.get("watcher", ""))
        scheduled = bool(msg.payload.get("schedule"))
        if w is not None and scheduled and w.next_schedule and w.next_schedule.startswith(msg.payload["schedule"]):
            w.next_schedule = None  # this is that run; a new one is booked below
        if w is None or w.state != "active":
            return Outcome("done", "watcher not active")
        act = Activity(self.c.state, msg)
        act.set_phase("working")
        step = act.step_started(w.title, "watch")
        co = self.c.agent_dbs.checkout(msg.user_id)
        mco = self.c.memory_dbs.checkout(msg.user_id)
        mconn = mco.connect()
        machine = UserMachine(msg.user_id, self.c.machines, self.c.blobs, lambda: readonly_copy(co, Memory(mconn)))
        error = ""
        out = None
        try:
            res = machine.session().run(f"python {shlex.quote(w.script)}", timeout_s=120)
            if res.exit_code != 0:
                error = f"exit {res.exit_code}: {res.stderr[-1500:]}"
            else:
                try:
                    out = parse_output(res.stdout)
                except ContractError as e:
                    error = f"output contract: {e}; output: {res.stdout[-500:]}"
            try:
                machine.save()  # caches the script keeps in its home; losing a race here is harmless
            except (ConflictError, MachineTooBig) as e:
                log.info("watcher %s: home not saved: %s", w.id, e)
        finally:
            machine.close()
            mconn.close()
            self.c.agent_dbs.release(co)
            self.c.memory_dbs.release(mco)

        event = msg.payload.get("event")
        # A "Run now" from the app is run like an event (the schedule stays as it was), but it does not count
        # towards the once-a-week limit on event runs.
        trigger = "manual" if event == "manual" else "event" if event else "schedule"
        counts = bool(event) and trigger != "manual"
        if out is None:
            w.fails += 1
            ws.record_run(msg.user_id, w, "error", "I couldn't run this check", event=counts, trigger=trigger)
            act.step_finished(step, error=True)
            if w.fails >= MAX_FAILS:
                w.state = "broken"
                ws.schedule(msg.user_id, w)
                self.c.queue.send(
                    WakeMessage(
                        user_id=msg.user_id,
                        kind="finding",
                        reason=f"watcher {w.id} is broken",
                        payload={"watcher": _brief(w), "broken": error},
                    )
                )
                act.finish("failed", "One of my checks broke. I'm fixing it")
            else:
                ws.schedule(msg.user_id, w) if not event else ws.put(msg.user_id, w)
                act.finish("failed", "That check didn't work. I'll try again next time")
            return Outcome("done", f"watcher error: {error[:200]}")

        w.fails = 0
        fresh = ws.new_findings(w, out.findings)
        if out.glance is not None:
            try:
                GlanceStore(self.c.state).save_forecast(msg.user_id, GlanceIn.model_validate(out.glance), w.id)
            except ValueError as e:
                log.warning("watcher %s: glance refused: %s", w.id, e)
        ws.record_run(msg.user_id, w, "finding" if fresh else "quiet", out.summary, event=counts, trigger=trigger)
        if event:
            ws.put(msg.user_id, w)
            if w.next_run_at is None and w.schedule:
                ws.schedule(msg.user_id, w)
        else:
            ws.schedule(msg.user_id, w)
        act.step_finished(step)
        if fresh:
            self.c.queue.send(
                WakeMessage(
                    user_id=msg.user_id,
                    kind="finding",
                    reason=f"{w.title}: {len(fresh)} new",
                    payload={"watcher": _brief(w), "findings": fresh[:10]},
                )
            )
            act.finish("done", out.summary)
        else:
            act.finish("done", f"{w.title} · {out.summary}")
        return Outcome("done", f"{len(fresh)} new findings")

    def _pseudonymiser(self, co: Checkout, mem: Memory) -> Pseudonymiser:
        conn = co.connect()
        try:
            ibans = [r[0] for r in conn.execute("SELECT iban FROM bank_accounts") if r[0]]
            account_ids = sorted(
                row[0]
                for row in conn.execute(
                    "SELECT id FROM bank_accounts WHERE id IS NOT NULL "
                    "UNION SELECT account_id FROM bank_balances WHERE account_id IS NOT NULL "
                    "UNION SELECT account_id FROM bank_transactions WHERE account_id IS NOT NULL"
                )
            )
            transaction_ids = [r[0] for r in conn.execute("SELECT id FROM bank_transactions ORDER BY id")]
            # People the user pays or is paid by (not card shops): their names are no merchant data.
            people = [
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT counterparty FROM bank_transactions WHERE counterparty IS NOT NULL "
                    "AND category IN ('income', 'internal', 'topup', 'spend', 'savings', 'investment')"
                )
                if looks_like_person(str(r[0]))
            ]
        finally:
            conn.close()
        names = [n for n in [mem.setting("display_name")] if n]
        names += [v for n in self._owner_names(co.user_id) for v in name_variants(n)]
        names += people
        return Pseudonymiser(
            ibans=ibans,
            names=names,
            account_ids=account_ids,
            transaction_ids=transaction_ids,
            scope=co.user_id,
        )

    def _owner_names(self, user_id: str) -> list[str]:
        """The account holder's legal name, as the bank gives it (never fails a wake)."""
        try:
            name = self.c.bank.display_name(user_id)
        except Exception:  # no session or fixture for this user yet
            return []
        return [name] if name and name.strip() else []

    @staticmethod
    def _policy(msg: WakeMessage, mem: Memory) -> Policy:
        """Chat runs curate memory; background runs (bank events, schedules) write only their own notes."""
        if msg.kind == "chat" and msg.payload.get("incognito"):
            return Policy(wake_id=msg.id, writable=False, read_only_reason="this is an incognito chat")
        if mem.flag("memory_paused"):
            return Policy(wake_id=msg.id, notes_only=True)
        # A decision is the user's own answer ("stop asking about Storytel"), so it may be remembered; so are
        # the user's onboarding answers.
        return Policy(wake_id=msg.id, notes_only=msg.kind not in ("chat", "decision", "onboarding"))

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
            pseudo = self._pseudonymiser(co, mem)
            machine = UserMachine(msg.user_id, self.c.machines, self.c.blobs, lambda: readonly_copy(co, mem, pseudo))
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
                pseudo=pseudo,
                memory=mem,
                policy=self._policy(msg, mem),
            )
            schedule = msg.payload.get("schedule")
            if msg.kind == "schedule" and schedule:
                self._forget_schedule(msg.user_id, schedule)
            pending = self.c.state.query(f"user#{msg.user_id}", "sched#", newest_first=False)
            trace = Trace(self.c.blobs, msg, ctx.pseudo)  # the admin page's run inspector
            try:
                result = run_agent(
                    self.c.agent_model(),
                    ctx,
                    max_turns=(
                        s.max_turns_build if _builds(msg) else s.max_turns_chat if msg.kind == "chat" else s.max_turns
                    ),
                    deadline_s=s.run_timeout_s,
                    max_repeats=s.max_tool_repeats,
                    pending=pending,
                    activity=act,
                    trace=trace,
                )
            except AllProvidersDown as e:
                return self._requeue(msg, str(e))

            incognito = msg.kind == "chat" and bool(msg.payload.get("incognito"))
            reply_text = result.text
            if msg.kind == "chat" and ctx.saved_dashboards:
                tags = [f"[[chart:{slug}]]" for slug in ctx.saved_dashboards if f"[[chart:{slug}]]" not in reply_text]
                if tags:
                    reply_text = reply_text.rstrip() + "\n\n" + "\n\n".join(tags)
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
                    mem.add_turn("assistant", reply_text, msg.id)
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
                    title="Otis",
                    body=reply_text,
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
                        title="Otis",
                        wake_id=msg.id,
                        body="Sorry, I couldn't reach my AI providers. Please try again later.",
                    )
                )
            return Outcome("gave_up", why)
        delay = min(900, 30 * 2**msg.attempt)
        self.c.queue.send(msg.model_copy(update={"attempt": msg.attempt + 1}), delay_s=delay)
        log.warning("wake %s requeued in %ss (attempt %d): %s", msg.id, delay, msg.attempt + 1, why)
        return Outcome("requeued", why)


def _announced(conn: sqlite3.Connection, ids: list[str], already: set[str]) -> list[Transaction]:
    """Demo rows that went into agent.db quietly, read back so this sync can announce them as new."""
    wanted = [i for i in ids if i not in already]
    if not wanted:
        return []
    rows = conn.execute(
        "SELECT id, account_id, booking_date, amount, currency, counterparty, description, category "
        f"FROM bank_transactions WHERE id IN ({','.join('?' * len(wanted))})",
        wanted,
    ).fetchall()
    keys = ("id", "account_id", "booking_date", "amount", "currency", "counterparty", "description", "category")
    return [Transaction.model_validate(dict(zip(keys, r, strict=True))) for r in rows]


def _brief(w: Watcher) -> dict[str, Any]:
    return {"id": w.id, "title": w.title, "promise": w.promise, "script": w.script}


def _builds(msg: WakeMessage) -> bool:
    """Wakes that set things up (first look, recap, fixing a watcher) get a bigger turn budget."""
    return (
        msg.kind == "recap"
        or (msg.kind == "event" and msg.reason in ("bank.connected", FORECAST_REASON, "salary.detected"))
        or (msg.kind == "finding" and "broken" in msg.payload)
    )
