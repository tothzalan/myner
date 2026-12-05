"""Shared data models: wake messages, bank data, inbox items."""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

WakeKind = Literal["event", "schedule", "chat", "bank_sync", "watch", "finding", "decision", "recap", "onboarding"]


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return uuid.uuid4().hex


def sortable_id() -> str:
    """Millisecond timestamp + random suffix: sorts by creation time as a DynamoDB sort key."""
    return f"{int(time.time() * 1000):013d}-{uuid.uuid4().hex[:8]}"


class WakeMessage(BaseModel):
    """The one message shape on the agent-wake queue (scheduler Input, API chat, dev clock)."""

    id: str = Field(default_factory=new_id)
    user_id: str
    kind: WakeKind
    reason: str
    payload: dict[str, Any] = {}
    created_at: datetime = Field(default_factory=utcnow)
    attempt: int = 0


def parse_wake(body: str) -> WakeMessage:
    """Parse an SQS body: either our WakeMessage JSON or an EventBridge envelope routed by a rule."""
    data = json.loads(body)
    if "detail-type" in data and "detail" in data:
        detail = data["detail"] if isinstance(data["detail"], dict) else json.loads(data["detail"])
        return WakeMessage(
            id=data["id"],
            user_id=detail["user_id"],
            kind="event",
            reason=data["detail-type"],
            payload=detail,
            created_at=datetime.fromisoformat(data["time"].replace("Z", "+00:00")),
        )
    return WakeMessage.model_validate(data)


class Account(BaseModel):
    id: str
    name: str
    iban: str
    currency: str = "EUR"
    balance: float | None = None  # booked balance as the bank reports it (PSD2 /balances), if known
    balance_date: date | None = None


class Transaction(BaseModel):
    id: str
    account_id: str
    booking_date: date
    amount: float  # positive = money in, negative = money out
    currency: str = "EUR"
    counterparty: str
    description: str = ""
    category: str | None = None


InboxKind = Literal["notification", "chat_reply"]


class InboxItem(BaseModel):
    id: str = Field(default_factory=sortable_id)
    user_id: str
    kind: InboxKind
    title: str
    body: str
    template: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    wake_id: str | None = None
    status: Literal["new", "opened", "dismissed", "muted"] = "new"
    data: dict[str, Any] = {}
