"""Dev clock: fire scheduled wake-ups now instead of waiting for them, and other demo triggers.

  python -m myner.devclock list                 pending wake-ups, all users
  python -m myner.devclock fire [--user alice]  fire every pending wake-up now (or only due ones: --due)
  python -m myner.devclock sync alice           enqueue a bank sync for a user
  python -m myner.devclock salary alice 3200    inject a salary transaction, then sync (demo trigger)
  python -m myner.devclock chat alice "How much do I spend on takeaway?"
  python -m myner.devclock llm-check            one tiny request to each configured LLM provider

A fired schedule keeps its message id, so if EventBridge Scheduler also fires it later the wake
handler sees a duplicate and skips it.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, date, datetime

from myner.container import Container, get_container
from myner.core.memory import Memory
from myner.models import Transaction, WakeMessage


class NoBankAccount(Exception):
    """The payday demo trigger needs a connected or fixture bank account."""


def pending(c: Container, user: str | None = None) -> list[dict]:
    rows = c.state.query("schedules", "", limit=1000, newest_first=False)
    return [r for r in rows if user is None or r["user_id"] == user]


def fire(c: Container, *, user: str | None = None, due_only: bool = False) -> list[str]:
    now = datetime.now(UTC)
    fired = []
    for r in pending(c, user):
        if due_only and datetime.fromisoformat(r["at"]) > now:
            continue
        c.queue.send(WakeMessage.model_validate_json(r["message"]))
        c.scheduler.cancel(r["name"])
        c.state.delete("schedules", r["sk"])
        fired.append(r["name"])
    return fired


def enqueue_sync(c: Container, user: str) -> WakeMessage:
    msg = WakeMessage(user_id=user, kind="bank_sync", reason="manual sync")
    c.queue.send(msg)
    return msg


def inject_salary(c: Container, user: str, amount: float) -> Transaction:
    """Demo trigger: a salary credit today, as a demo row in the overlay (the real bank is untouched)."""
    try:
        accounts = c.bank.accounts(user)
    except KeyError as exc:
        raise NoBankAccount from exc
    if not accounts:
        raise NoBankAccount
    account = accounts[0]
    txn = Transaction(
        id="demo-",
        account_id=account.id,
        booking_date=date.today(),
        amount=amount,
        currency=account.currency,
        counterparty="Employer",
        description="Salary",
        category="salary",
    )
    return c.overlay.add(user, txn)


def llm_check(c: Container) -> int:
    from pydantic_ai import Agent

    from myner.container import build_models

    models = build_models(c.settings, c.secrets)
    if not models:
        print("no LLM provider configured: put DEEPSEEK_API_KEY in backend/.env (cp .env.example .env)")
        return 1
    failed = 0
    for m in models:
        try:
            out = Agent(m.model).run_sync("Reply with the single word: ok")
            print(f"{m.name:9} ok    model={m.model.model_name} reply={str(out.output).strip()[:40]!r}")
        except Exception as e:  # report every provider, keep going
            failed += 1
            print(f"{m.name:9} FAIL  {type(e).__name__}: {str(e)[:160]}")
    return failed


def main() -> None:
    p = argparse.ArgumentParser(prog="devclock")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list").add_argument("--user")
    f = sub.add_parser("fire")
    f.add_argument("--user")
    f.add_argument("--due", action="store_true")
    sub.add_parser("sync").add_argument("user")
    s = sub.add_parser("salary")
    s.add_argument("user")
    s.add_argument("amount", type=float, nargs="?", default=3200.0)
    ch = sub.add_parser("chat")
    ch.add_argument("user")
    ch.add_argument("message")
    ch.add_argument("--incognito", action="store_true")
    sub.add_parser("memory").add_argument("user")
    sub.add_parser("tools").add_argument("user")
    sub.add_parser("llm-check")
    a = p.parse_args()
    c = get_container()

    if a.cmd == "llm-check":
        raise SystemExit(llm_check(c))
    if a.cmd == "list":
        for r in pending(c, a.user):
            print(f"{r['at']}  {r['user_id']:8} {r['reason']}")
    elif a.cmd == "fire":
        print(json.dumps(fire(c, user=a.user, due_only=a.due)))
    elif a.cmd == "sync":
        print(enqueue_sync(c, a.user).id)
    elif a.cmd == "salary":
        print(inject_salary(c, a.user, a.amount).model_dump_json())
        print(enqueue_sync(c, a.user).id)
    elif a.cmd == "chat":
        payload = {"message": a.message, **({"incognito": True} if a.incognito else {})}
        msg = WakeMessage(user_id=a.user, kind="chat", reason="user message", payload=payload)
        c.queue.send(msg)
        print(msg.id)
    elif a.cmd == "tools":
        from myner.core.machine import saved_tools

        tools = saved_tools(c.blobs, a.user)
        for name, description in tools:
            print(f"{name}  {description}")
        print(f"{len(tools)} tools on {a.user}'s machine")
    elif a.cmd == "memory":
        from myner.api.memory import read

        def show(m: Memory) -> None:
            print(f"settings: {json.dumps(m.settings())}\n")
            for t in m.topics():
                row = m.get(t["path"])
                print(f"{t['path']}  ({t['description']}; {t['updated_at']})\n{row['content']}\n")
            print(f"{len(m.recent_turns(10_000))} chat turns")

        read(c, a.user, show)


if __name__ == "__main__":
    main()
