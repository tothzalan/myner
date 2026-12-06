"""Proposals: the few things that need the user, each with a fact, a reason and one action.

The agent writes them with the `propose` tool; the platform enforces the shape (every card has its
Because and its receipts), the cap (at most three open; more wait as queued and are promoted when one is
answered or expires), and the channel (whether a proposal may become a notification). A user decision
is recorded here; carrying it out is the agent's job, except for watcher proposals, which the platform
settles itself (approve = activate the watcher).
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from myner.core.inbox import NotificationGate
from myner.models import sortable_id, utcnow
from myner.ports import StateStore

Kind = Literal["action", "watcher", "question"]
Status = Literal["open", "queued", "approved", "dismissed", "muted", "expired"]
Decision = Literal["approve", "not_now", "never"]
MAX_OPEN = 3
DEFAULT_EXPIRY = timedelta(days=14)
URGENCY_RANK = {"now": 0, "soon": 1, "whenever": 2}
CONFIDENCE_RANK = {"high": 0, "medium": 1, "low": 2}
DECIDED = {"approve": "approved", "not_now": "dismissed", "never": "muted"}


class Proposal(BaseModel):
    id: str = Field(default_factory=sortable_id)
    kind: Kind = "action"
    title: str
    because: str
    action: str
    effect: str
    evidence: list[str] = Field(default_factory=list)
    amount: float | None = None
    # The amount's currency (from the payments behind it, else the user's main one), so the app never
    # guesses a symbol.
    currency: str | None = None
    # A new automation's first result in one line ("Safe to spend: 412,000 HUF until 10 Dec"), so the card
    # shows what turning it on gets you.
    preview: str | None = None
    # The change in numbers, so a card reads "1,790 Ft -> 2,190 Ft a month, +4,800 Ft a year" in three
    # seconds instead of in prose. `was` is the price before (None when nothing changed, e.g. a fee you have
    # always paid), `now` what is charged now, `period` how often, `yearly_impact` what it costs over a year
    # if nothing changes (computed from was/now/period when the agent leaves it out), `alternative` what the
    # same costs elsewhere per period (the cheapest bank package, say), `why_now` the trigger in a few words
    # ("Charged yesterday"), and `history` the last few charges, oldest first, for a mini chart.
    was: float | None = None
    now: float | None = None
    period: Literal["month", "year", "once"] | None = None
    yearly_impact: float | None = None
    alternative: float | None = None
    why_now: str | None = None
    history: list[float] = Field(default_factory=list)
    # Who charged it ("Spotify"), from the payments behind the card, for the lock-screen line.
    payee: str | None = None
    confidence: Literal["high", "medium", "low"] = "medium"
    urgency: Literal["now", "soon", "whenever"] = "soon"
    status: Status = "open"
    watcher_id: str | None = None
    dashboard: str | None = None
    dedupe_key: str | None = None
    created_at: str = Field(default_factory=lambda: utcnow().isoformat())
    expires_at: str = Field(default_factory=lambda: (utcnow() + DEFAULT_EXPIRY).isoformat())
    decided_at: str | None = None
    decision: Decision | None = None
    wake_id: str | None = None

    def model_post_init(self, __context: Any) -> None:
        if self.yearly_impact is None:
            self.yearly_impact = yearly_impact(self.was, self.now, self.period, self.alternative)

    def public(self) -> dict[str, Any]:
        return self.model_dump(exclude={"dedupe_key", "wake_id"})

    def value(self) -> tuple[int, int, float]:
        """Lower sorts first: more urgent, more confident, more money at stake."""
        return (URGENCY_RANK[self.urgency], CONFIDENCE_RANK[self.confidence], -(self.amount or 0.0))


PER_YEAR = {"month": 12, "year": 1, "once": 1}


def yearly_impact(
    was: float | None, now: float | None, period: str | None, alternative: float | None = None
) -> float | None:
    """What it costs over a year: the rise times the charges a year, or (with no change) what you pay above
    the alternative. None when there is nothing to compare."""
    if now is None or period is None:
        return None
    base = was if was is not None else alternative
    if base is None:
        return None
    return round((abs(now) - abs(base)) * PER_YEAR[period], 2)


def _whole(amount: float, currency: str | None) -> str:
    """'2,190 Ft', '€12' or '12 USD' for a notification line."""
    n = f"{round(abs(amount)):,}"
    cur = (currency or "").upper()
    if cur == "HUF":
        return f"{n} Ft"
    symbol = {"EUR": "€", "USD": "$", "GBP": "£"}.get(cur)
    return f"{symbol}{n}" if symbol else f"{n} {cur}".strip()


def notification_body(p: Proposal) -> str:
    """The lock-screen line: the concrete change when the card has one ("Spotify charged 2,190 Ft, up from
    1,790. That's +4,800 Ft a year."), else the card's reason and action."""
    if p.was is not None and p.now is not None and abs(p.now) != abs(p.was):
        who = p.payee or "It"
        direction = "up" if abs(p.now) > abs(p.was) else "down"
        line = f"{who} charged {_whole(p.now, p.currency)}, {direction} from {round(abs(p.was)):,}."
        if p.yearly_impact:
            sign = "+" if p.yearly_impact > 0 else "-"
            line += f" That's {sign}{_whole(p.yearly_impact, p.currency)} a year."
        return line
    if p.now is not None and p.yearly_impact and p.yearly_impact > 0:
        per = {"month": " a month", "year": " a year"}.get(p.period or "", "")
        more = _whole(p.yearly_impact, p.currency)
        return f"You pay {_whole(p.now, p.currency)}{per}, about {more} a year more than you need to."
    return f"{p.because} {p.action}?"


class Conflict(Exception):
    pass


class ProposalStore:
    def __init__(self, state: StateStore) -> None:
        self.state = state

    @staticmethod
    def _pk(user_id: str) -> str:
        return f"user#{user_id}"

    def get(self, user_id: str, pid: str) -> Proposal | None:
        item = self.state.get(self._pk(user_id), f"prop#{pid}")
        return Proposal.model_validate(_strip(item)) if item else None

    def _put(self, user_id: str, p: Proposal) -> Proposal:
        data = p.model_dump()
        data["expires_on"] = data.pop("expires_at")  # expires_at is the store's TTL field
        self.state.put({"pk": self._pk(user_id), "sk": f"prop#{p.id}", **data})
        return p

    def all(self, user_id: str) -> list[Proposal]:
        rows = self.state.query(self._pk(user_id), "prop#", limit=200)
        return [Proposal.model_validate(_strip(r)) for r in rows]

    def list(self, user_id: str, status: str | None = None) -> list[Proposal]:
        self.expire(user_id)
        items = self.all(user_id)
        if status:
            return sorted([p for p in items if p.status == status], key=Proposal.value)
        cutoff = (utcnow() - timedelta(days=30)).isoformat()
        return sorted([p for p in items if p.created_at >= cutoff], key=lambda p: p.created_at, reverse=True)

    def open(self, user_id: str) -> list[Proposal]:
        return self.list(user_id, "open")

    def add(self, user_id: str, p: Proposal) -> Proposal:
        """Store a new proposal: open if there is room, else queued. Duplicates by dedupe_key are refused."""
        items = self.all(user_id)
        if p.dedupe_key and any(
            q.dedupe_key == p.dedupe_key and q.status in ("open", "queued", "muted") for q in items
        ):
            raise Conflict(f"already proposed with dedupe_key {p.dedupe_key!r}")
        if (
            p.watcher_id
            and p.kind == "watcher"
            and any(
                q.watcher_id == p.watcher_id and q.kind == "watcher" and q.status in ("open", "queued") for q in items
            )
        ):
            raise Conflict("this watcher already has a proposal waiting")
        open_now = [q for q in items if q.status == "open"]
        if len(open_now) < MAX_OPEN:
            p.status = "open"
            return self._put(user_id, p)
        # Full: a more valuable card (a fee found now, say) takes the place of the least valuable open one,
        # which waits in the queue instead. Watcher cards stay put: they are the user's keep-or-skip on
        # what Otis set up, and a first-look story ends on one.
        bumpable = [q for q in open_now if q.kind != "watcher"]
        weakest = max(bumpable, key=Proposal.value, default=None)
        if weakest is not None and p.value() < weakest.value():
            weakest.status = "queued"
            self._put(user_id, weakest)
            p.status = "open"
        else:
            p.status = "queued"
        return self._put(user_id, p)

    def decide(self, user_id: str, pid: str, decision: Decision) -> Proposal:
        p = self.get(user_id, pid)
        if p is None:
            raise KeyError(pid)
        if p.status not in ("open", "queued"):
            raise Conflict(f"already {p.status}")
        p.status, p.decision, p.decided_at = DECIDED[decision], decision, utcnow().isoformat()  # type: ignore[assignment]
        self._put(user_id, p)
        self.promote(user_id)
        return p

    def expire(self, user_id: str, now: datetime | None = None) -> list[Proposal]:
        now_s = (now or utcnow()).isoformat()
        expired = []
        for p in self.all(user_id):
            if p.status in ("open", "queued") and p.expires_at < now_s:
                p.status = "expired"
                expired.append(self._put(user_id, p))
        if expired:
            self.promote(user_id)
        return expired

    def promote(self, user_id: str) -> list[Proposal]:
        """Fill free open slots with the most valuable queued proposals."""
        items = self.all(user_id)
        room = MAX_OPEN - sum(1 for p in items if p.status == "open")
        promoted = []
        for p in sorted([q for q in items if q.status == "queued"], key=Proposal.value)[: max(room, 0)]:
            p.status = "open"
            promoted.append(self._put(user_id, p))
        return promoted


def should_notify(p: Proposal, frequency: str) -> bool:
    """Channel policy: only confident, timely proposals may interrupt; medium waits for the recap."""
    if p.status != "open" or p.confidence != "high":
        return False
    if p.urgency == "now":
        return True
    return p.urgency == "soon" and frequency != "urgent"


def notify_proposal(gate: NotificationGate, user_id: str, p: Proposal, frequency: str) -> bool:
    if not should_notify(p, frequency):
        return False
    template = "alert" if p.urgency == "now" else "insight"
    body = notification_body(p)[:600]
    decision = gate.notify(
        user_id,
        template=template,
        title=p.title[:80],
        body=body,
        dedupe_key=f"proposal-{p.id}",
        wake_id=p.wake_id,
        data={"proposal_id": p.id, "action": p.action},
    )
    return decision.sent


def _strip(item: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in item.items() if k not in ("pk", "sk", "expires_at")}
    if "expires_on" in out:
        out["expires_at"] = out.pop("expires_on")
    return out
