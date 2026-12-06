"""Read models the app can always show, and the user's settings: glance, stories, sources.

None of these need a model at read time. The agent writes into them through its tools and watcher
output; the platform validates what it writes and serves it while every LLM provider is down.
"""

from __future__ import annotations

import sqlite3
import uuid
from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, Field, field_validator

from myner.models import sortable_id, utcnow
from myner.ports import StateStore

GLANCE_MAX_AGE = timedelta(hours=36)


def _pk(user_id: str) -> str:
    return f"user#{user_id}"


def _strip(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if k not in ("pk", "sk", "expires_at")}


# ---------- settings ----------


class UserSettings(BaseModel):
    frequency: Literal["urgent", "weekly", "few", "daily"] = "weekly"
    paused: bool = False
    lock_screen_amounts: bool = False
    tone: Literal["warm", "direct"] = "warm"
    # IANA name sent by the app (TimeZone.current), so reminder times are the user's wall-clock times.
    timezone: str = "UTC"


class SettingsStore:
    def __init__(self, state: StateStore) -> None:
        self.state = state

    def get(self, user_id: str) -> UserSettings:
        item = self.state.get(_pk(user_id), "settings")
        return UserSettings.model_validate(_strip(item)) if item else UserSettings()

    def update(self, user_id: str, changes: dict[str, Any]) -> UserSettings:
        merged = UserSettings.model_validate({**self.get(user_id).model_dump(), **changes})
        self.state.put({"pk": _pk(user_id), "sk": "settings", **merged.model_dump()})
        return merged


# ---------- first-run questionnaire ----------


class OnboardingProfileFields(BaseModel):
    name: str | None = None
    # Onboarding asks three things (name, goals, what matters); these three are optional so older
    # profiles still load and the bank data, not a survey, says how someone spends.
    age_group: Literal["18-24", "25-34", "35-44", "45-54", "55+"] | None = None
    current_situation: Literal[
        "Student",
        "Early Career Professional",
        "Mid-Career Professional",
        "Senior Professional",
        "Freelancer / Contractor",
        "Business Owner",
        "Between Jobs",
        "Retired",
    ] | None = None
    spending_habits: Literal[
        "I spend almost everything I earn",
        "I don't really track my spending",
        "I try to budget but often exceed it",
        "I track my spending occasionally",
        "I actively manage my finances",
    ] | None = None
    financial_goals: list[
        Literal[
            "Build an emergency fund",
            "Save for a home",
            "Save for a car",
            "Become debt free",
            "Travel more",
            "Invest more",
            "Retire comfortably",
            "Increase my income",
            "Stop living paycheck to paycheck",
        ]
    ] = Field(min_length=1, max_length=9)
    app_values: list[
        Literal[
            "Find ways to save money",
            "Help me avoid impulse purchases",
            "Help me reach goals faster",
            "Track subscriptions",
            "Improve my spending habits",
            "Investment guidance",
            "Future financial projections",
            "Personalized financial coaching",
        ]
    ] = Field(min_length=1, max_length=3)

    @field_validator("financial_goals", "app_values")
    @classmethod
    def unique_options(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            raise ValueError("duplicate choices are not allowed")
        return values


class OnboardingProfileIn(OnboardingProfileFields):
    name: str

    @field_validator("name")
    @classmethod
    def clean_name(cls, name: str) -> str:
        name = name.strip()
        if not name or len(name) > 80 or any(ord(char) < 32 or ord(char) == 127 for char in name):
            raise ValueError("name must be 1–80 characters without control characters")
        return name


class OnboardingProfile(OnboardingProfileFields):
    completed_at: str


class OnboardingProfileStore:
    def __init__(self, state: StateStore) -> None:
        self.state = state

    def get(self, user_id: str) -> OnboardingProfile | None:
        item = self.state.get(_pk(user_id), "onboarding-profile")
        if not item:
            return None
        profile = _strip(item)
        profile.pop("biggest_challenge", None)  # question removed from onboarding
        profile.pop("overspending_triggers", None)
        profile.pop("purchase_decisions", None)
        return OnboardingProfile.model_validate(profile)

    def put(self, user_id: str, profile: OnboardingProfileIn) -> OnboardingProfile:
        existing = self.get(user_id)
        saved = OnboardingProfile(
            **profile.model_dump(),
            completed_at=existing.completed_at if existing else utcnow().isoformat(),
        )
        self.state.put({"pk": _pk(user_id), "sk": "onboarding-profile", **saved.model_dump(mode="json")})
        return saved


# ---------- glance ----------


class GlanceIn(BaseModel):
    """What a forecast watcher may write. Range-checked so a buggy script can't show nonsense."""

    safe_to_spend: float = Field(ge=-100_000, le=1_000_000)
    low: float | None = None
    high: float | None = None
    payday: date | None = None
    currency: str = "EUR"

    @field_validator("currency")
    @classmethod
    def _cur(cls, v: str) -> str:
        if len(v) != 3 or not v.isalpha():
            raise ValueError("currency must be a 3-letter code")
        return v.upper()

    def checked(self) -> GlanceIn:
        low = self.low if self.low is not None else self.safe_to_spend
        high = self.high if self.high is not None else self.safe_to_spend
        if not low <= self.safe_to_spend <= high:
            raise ValueError("glance needs low <= safe_to_spend <= high")
        if self.payday and not date.today() - timedelta(days=1) <= self.payday <= date.today() + timedelta(days=45):
            raise ValueError("payday must be within the next 45 days")
        return self.model_copy(update={"low": low, "high": high})


class GlanceStore:
    def __init__(self, state: StateStore) -> None:
        self.state = state

    def save_forecast(self, user_id: str, g: GlanceIn, source: str) -> None:
        g = g.checked()
        self.state.put(
            {
                "pk": _pk(user_id),
                "sk": "glance",
                **g.model_dump(mode="json"),
                "computed_at": utcnow().isoformat(),
                "source": source,
            }
        )

    def forecast(self, user_id: str) -> dict[str, Any] | None:
        item = self.state.get(_pk(user_id), "glance")
        if not item:
            return None
        if utcnow() - datetime.fromisoformat(item["computed_at"]) > GLANCE_MAX_AGE:
            return None
        return _strip(item)


def expected_payday(conn: sqlite3.Connection, today: date | None = None) -> date | None:
    """Next salary date from the bank data: the last salary's day of month, next month if it has passed."""
    today = today or date.today()
    row = conn.execute(
        "SELECT max(booking_date) FROM bank_transactions WHERE category = 'salary' "
        "OR (amount >= 1000 AND lower(description) LIKE '%salary%')"
    ).fetchone()
    if not row or not row[0]:
        return None
    last = date.fromisoformat(str(row[0])[:10])
    day = last.day
    candidate = _with_day(today, day)
    if candidate <= today:
        candidate = _with_day(_add_month(today), day)
    return candidate


def _add_month(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def _with_day(d: date, day: int) -> date:
    for dd in (day, 30, 29, 28):
        try:
            return d.replace(day=dd)
        except ValueError:
            continue
    return d


def mood(*, paused: bool, open_proposals: int, approved_recently: bool) -> str:
    if paused:
        return "sleeping"
    if open_proposals:
        return "peeking"
    if approved_recently:
        return "glad"
    return "calm"


def headline(m: str, open_proposals: int) -> str:
    if m == "sleeping":
        return "I'm paused. I'm not reading anything until you wake me."
    if open_proposals == 1:
        return "One thing needs you."
    if open_proposals:
        return f"{['', 'One', 'Two', 'Three'][min(open_proposals, 3)]} things need you."
    if m == "glad":
        return "Done. I'll take it from here."
    return "All calm. Nothing needs you."


# ---------- stories ----------


def clip_text(text: str, limit: int) -> str:
    """Shorten to the limit at a word boundary, with an ellipsis. Story text that runs long is trimmed, not
    refused: a refused story costs the waiting user another model turn."""
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    space = cut.rfind(" ")
    if space >= limit // 2:
        cut = cut[:space]
    return cut.rstrip(" ,;:-·") + "…"


def _clipped(limit: int) -> Any:
    return BeforeValidator(lambda v: clip_text(v, limit) if isinstance(v, str) else v)


def _at_most(n: int) -> Any:
    return BeforeValidator(lambda v: v[:n] if isinstance(v, list) else v)


class StoryLine(BaseModel):
    label: Annotated[str, _clipped(60)] = Field(max_length=60)
    value: Annotated[str, _clipped(30)] = Field(max_length=30)


class StoryCard(BaseModel):
    headline: Annotated[str, _clipped(90)] = Field(max_length=90)
    number: Annotated[str | None, _clipped(24)] = Field(None, max_length=24)
    caption: Annotated[str | None, _clipped(160)] = Field(None, max_length=160)
    lines: Annotated[list[StoryLine], _at_most(6)] = Field(default_factory=list, max_length=6)
    evidence: Annotated[list[str], _at_most(40)] = Field(default_factory=list, max_length=40)


class Story(BaseModel):
    id: str = Field(default_factory=sortable_id)
    kind: Literal["first_look", "recap"]
    title: str = Field(max_length=60)
    cards: list[StoryCard] = Field(min_length=1, max_length=5)
    proposal_id: str | None = None
    # First look only: the facts Otis now believes about the user, shown as "Here's what I noticed"
    # so the user can correct a wrong one before Otis builds on it.
    noticed: Annotated[list[StoryLine], _at_most(6)] = Field(default_factory=list, max_length=6)
    # True for the fallback first look counted without the agent (turn limit, outage), so the app can say so.
    plain: bool = False
    created_at: str = Field(default_factory=lambda: utcnow().isoformat())
    seen: bool = False


class StoryStore:
    def __init__(self, state: StateStore) -> None:
        self.state = state

    def add(self, user_id: str, s: Story) -> Story:
        self.state.put({"pk": _pk(user_id), "sk": f"story#{s.id}", **s.model_dump()})
        return s

    def latest(self, user_id: str, kind: str | None = None) -> Story | None:
        for row in self.state.query(_pk(user_id), "story#", limit=50):
            s = Story.model_validate(_strip(row))
            if kind is None or s.kind == kind:
                return s
        return None

    def mark_seen(self, user_id: str, sid: str) -> bool:
        item = self.state.get(_pk(user_id), f"story#{sid}")
        if not item:
            return False
        item["seen"] = True
        self.state.put(item)
        return True


# ---------- sources and the mock bank catalog ----------

# Disclosed mock: a static catalog standing in for Enable Banking's GET /aspsps. Letter tiles, no logos.
BANKS = [
    {"id": "ing", "name": "ING", "short": "ING", "color": "#F26A1B", "popular": True},
    {"id": "rabobank", "name": "Rabobank", "short": "Ra", "color": "#1D3F8F", "popular": True},
    {"id": "abnamro", "name": "ABN AMRO", "short": "AB", "color": "#0B8F6A", "popular": True},
    {"id": "bunq", "name": "bunq", "short": "bq", "color": "#18A0A8", "popular": True},
    {"id": "revolut", "name": "Revolut", "short": "R", "color": "#1F1C2C", "popular": True},
    {"id": "n26", "name": "N26", "short": "N26", "color": "#6D4BD8", "popular": True},
    {"id": "asn", "name": "ASN Bank", "short": "AS", "color": "#24574A", "popular": False},
    {"id": "knab", "name": "Knab", "short": "Kn", "color": "#24574A", "popular": False},
    {"id": "sns", "name": "SNS", "short": "SN", "color": "#24574A", "popular": False},
    {"id": "triodos", "name": "Triodos Bank", "short": "Tr", "color": "#24574A", "popular": False},
]
CONSENT_DAYS = 180


class Source(BaseModel):
    id: str
    kind: Literal["bank"] = "bank"
    bank: str
    name: str
    accounts: list[dict[str, str]] = Field(default_factory=list)
    status: Literal["active", "reconfirm", "expired"] = "active"
    valid_until: str
    connected_at: str = Field(default_factory=lambda: utcnow().isoformat())
    last_synced_at: str | None = None
    # Disclosed mock: True when the data comes from the fixture bank, False for Enable Banking.
    mock: bool = False


class SourceStore:
    def __init__(self, state: StateStore) -> None:
        self.state = state

    def list(self, user_id: str) -> list[Source]:
        return [
            self._with_status(Source.model_validate(_strip(r)))
            for r in self.state.query(_pk(user_id), "src#", limit=50)
        ]

    def get(self, user_id: str, sid: str) -> Source | None:
        item = self.state.get(_pk(user_id), f"src#{sid}")
        return self._with_status(Source.model_validate(_strip(item))) if item else None

    def put(self, user_id: str, s: Source) -> Source:
        self._with_status(s)
        self.state.put({"pk": _pk(user_id), "sk": f"src#{s.id}", **s.model_dump()})
        return s

    @staticmethod
    def _with_status(source: Source) -> Source:
        days_left = (date.fromisoformat(source.valid_until) - date.today()).days
        source.status = "expired" if days_left < 0 else "reconfirm" if days_left <= 7 else "active"
        return source

    def delete(self, user_id: str, sid: str) -> None:
        self.state.delete(_pk(user_id), f"src#{sid}")

    def touch_synced(self, user_id: str) -> None:
        for s in self.list(user_id):
            s.last_synced_at = utcnow().isoformat()
            self.put(user_id, s)

    # connect sessions (mock consent flow)

    def start_session(self, user_id: str, bank: str) -> str:
        # Unguessable: the bank-connect pages are opened by a browser without a token, keyed by this id.
        sid = sortable_id().replace("-", "") + uuid.uuid4().hex
        expires = int((utcnow() + timedelta(minutes=30)).timestamp())
        self.state.put({"pk": "connect", "sk": sid, "user_id": user_id, "bank": bank, "expires_at": expires})
        return sid

    def session(self, sid: str) -> dict[str, Any] | None:
        return self.state.get("connect", sid)

    def approve_session(self, sid: str) -> bool:
        item = self.state.get("connect", sid)
        if not item:
            return False
        item["approved"] = True
        self.state.put(item)
        return True

    def end_session(self, sid: str) -> None:
        self.state.delete("connect", sid)


def bank_by_id(bank: str) -> dict[str, Any] | None:
    return next((b for b in BANKS if b["id"] == bank), None)


def consent_until(today: date | None = None, days: int | None = None) -> str:
    return ((today or date.today()) + timedelta(days=days or CONSENT_DAYS)).isoformat()
