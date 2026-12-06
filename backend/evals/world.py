"""The eval world: a fresh in-memory container per trial, a synthetic HUF user, one demo scenario, one trigger.

A trial is: build the container (memory adapters, fixture bank only) -> save an onboarding profile -> first
bank sync with a canned model (the first look and forecast wakes cost no LLM calls; the platform's
deterministic first-look story stands in) -> add the scenario's demo rows (core/demo.py, the same rows the
admin page adds) -> trigger Otis (a bank sync that announces the rows, or a chat message) with the model
under test -> collect what came out: every agent run's trace, new cards, notifications and the chat reply.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from myner.config import BACKEND_DIR, Settings, load_dotenv
from myner.container import Container, build
from myner.core import demo, trace
from myner.core import insights as money_insights
from myner.core.market_data import resolve_market_data_dir
from myner.core.product import OnboardingProfileIn, OnboardingProfileStore
from myner.core.proposals import ProposalStore
from myner.core.wake import WakeHandler
from myner.llm.router import NamedModel
from myner.models import WakeMessage

EVAL_FIXTURES = Path(__file__).resolve().parent / "fixtures"
USER = "eva"  # synthetic: evals/fixtures/eva.json. MOCK.
PROFILE = OnboardingProfileIn(
    name="Eva",
    age_group="25-34",
    current_situation="Early Career Professional",
    spending_habits="I track my spending occasionally",
    financial_goals=["Build an emergency fund"],
    app_values=["Find ways to save money", "Track subscriptions"],
)
# The demo account: anonymised from a real Revolut export, shared with consent (evals/anonymise.py,
# evals/fixtures/demo.json). MOCK. The goal agreed for the demo: keep track of subscriptions and regular payments.
DEMO_USER = "demo"
DEMO_PROFILE = OnboardingProfileIn(
    name="Demo",
    financial_goals=["Build an emergency fund"],
    app_values=["Track subscriptions", "Find ways to save money"],
)
# Settings a run may override (`--set key=value`): anything that changes how the agent runs, never where
# the bank data comes from.
TUNABLE = {
    "deepseek_model",
    "deepseek_base_url",
    "max_turns",
    "max_turns_chat",
    "max_turns_build",
    "llm_timeout_s",
    "notify_daily_budget",
}


def settings(overrides: dict[str, str] | None = None, *, live: bool = True) -> Settings:
    """Memory adapters and the fixture bank, always. LLM settings come from the environment (or
    MYNER_EVAL_ENV_FILE / backend/.env) when live. Enable Banking settings are never copied, so an eval can't
    reach a real bank even if .env has them."""
    llm: dict[str, Any] = {}
    if live:
        env_file = os.environ.get("MYNER_EVAL_ENV_FILE")
        if env_file:
            load_dotenv(Path(env_file).expanduser())
        env = Settings.from_env()
        llm = {
            k: getattr(env, k)
            for k in (
                "deepseek_base_url",
                "deepseek_model",
                "deepseek_api_key",
                "fallback_base_url",
                "fallback_model",
                "fallback_api_key",
                "llm_timeout_s",
                "max_turns",
                "max_turns_chat",
                "max_turns_build",
            )
        }
    s = Settings(
        env="memory",
        fixtures_dir=EVAL_FIXTURES,
        market_data_dir=resolve_market_data_dir(Settings(fixtures_dir=BACKEND_DIR / "fixtures")),
        notify_daily_budget=3,
        **llm,
    )
    for key, value in (overrides or {}).items():
        if key not in TUNABLE:
            raise ValueError(f"--set {key}: not tunable here (allowed: {', '.join(sorted(TUNABLE))})")
        field_type = type(getattr(s, key))
        s = s.model_copy(update={key: field_type(value) if field_type is not type(None) else value})
    return s


def canned_model() -> NamedModel:
    """Answers "ok" to everything: the setup wakes (first look, forecast) cost nothing and change nothing."""

    def reply(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[TextPart("ok")])

    return NamedModel("setup", FunctionModel(reply, model_name="canned-setup"))


def drain(c: Container, limit: int = 50) -> list[tuple[WakeMessage, Any]]:
    """Run every queued wake through the handler, like the worker does (scheduled wake-ups don't fire)."""
    handler, done = WakeHandler(c), []
    while (batch := c.queue.receive(max_messages=10, wait_s=0)) and len(done) < limit:
        for r in batch:
            done.append((r.message, handler.handle(r.message)))
            c.queue.ack(r.receipt)
    return done


@dataclass
class Outcome:
    """Everything one trial produced, for the graders (and the report, to debug a failed check)."""

    scenario: str
    trigger: str
    seconds: float
    wakes: list[dict[str, Any]]  # (kind, reason, outcome) of every wake the trigger caused
    traces: list[dict[str, Any]]  # one per agent run, in order (core/trace.py format)
    proposals: list[dict[str, Any]]  # cards created by this trial
    inbox: list[dict[str, Any]]
    reply: str = ""  # the chat answer, if the trigger was a chat
    scenario_rows: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""
    # first_look only: what the app's live reveal showed (GET /first-look/facts), to compare the story with.
    facts: dict[str, Any] = field(default_factory=dict)

    def tool_events(self) -> list[dict[str, Any]]:
        return [e for t in self.traces for e in t.get("events", []) if e.get("type") == "tool"]

    def tools_called(self) -> list[str]:
        return [e["tool"] for e in self.tool_events()]


def new_world(models: list[NamedModel] | None, overrides: dict[str, str] | None = None) -> Container:
    """A connected eval user, ready for a scenario. models=None: the real providers from settings."""
    c = build(settings(overrides, live=models is None))
    OnboardingProfileStore(c.state).put(USER, PROFILE)
    c.models = [canned_model()]
    c.queue.send(WakeMessage(user_id=USER, kind="bank_sync", reason="manual sync"))
    drain(c)
    c.models = models
    return c


def _traces(c: Container) -> dict[str, dict[str, Any]]:
    out = {}
    for key in c.blobs.list(f"users/{USER}/traces/"):
        wake_id = key.rsplit("/", 1)[-1].removesuffix(".json")
        if t := trace.load(c.blobs, USER, wake_id):
            out[wake_id] = t
    return out


def run_trial(c: Container, scenario: str, trigger: str, message: str = "") -> Outcome:
    """Add the scenario's rows quietly, then wake Otis the way the demo does (or ask him in chat)."""
    traces_before = set(_traces(c))
    cards_before = {p.id for p in ProposalStore(c.state).all(USER)}
    inbox_before = {n.id for n in c.inbox.list(USER)}
    added = demo.run_scenario(c, USER, scenario)["added"]
    t0 = time.monotonic()
    error = ""
    try:
        if trigger == "background":
            demo.wake_otis(c, USER)
        else:
            c.queue.send(WakeMessage(user_id=USER, kind="chat", reason="user message", payload={"message": message}))
        wakes = drain(c)
    except Exception as e:  # an eval reports a crash as a failed trial, it doesn't stop the suite
        wakes, error = [], f"{type(e).__name__}: {e}"
    seconds = time.monotonic() - t0
    after = _traces(c)
    traces = sorted((t for w, t in after.items() if w not in traces_before), key=lambda t: t.get("started_at", ""))
    reply = ""
    if trigger == "chat":
        chats = [t for t in traces if t.get("kind") == "chat"]
        reply = (chats[-1].get("result") or {}).get("text", "") if chats else ""
    return Outcome(
        scenario=scenario,
        trigger=trigger,
        seconds=round(seconds, 1),
        wakes=[{"kind": m.kind, "reason": m.reason, "status": o.status, "detail": o.detail} for m, o in wakes],
        traces=traces,
        proposals=[p.model_dump(mode="json") for p in ProposalStore(c.state).all(USER) if p.id not in cards_before],
        inbox=[n.model_dump(mode="json") for n in c.inbox.list(USER) if n.id not in inbox_before],
        reply=reply,
        scenario_rows=added,
        error=error,
    )


def _user_traces(c: Container, user: str) -> list[dict[str, Any]]:
    out = []
    for key in c.blobs.list(f"users/{user}/traces/"):
        if t := trace.load(c.blobs, user, key.rsplit("/", 1)[-1].removesuffix(".json")):
            out.append(t)
    return sorted(out, key=lambda t: t.get("started_at", ""))


def run_first_look(
    models: list[NamedModel] | None, overrides: dict[str, str] | None = None
) -> tuple[Container, Outcome]:
    """Sign-up on the demo account, live: the profile is saved, the bank's first sync lands, and the model under
    test writes the first look (then the forecast run), exactly as after a real bank connect."""
    c = build(settings(overrides, live=models is None))
    OnboardingProfileStore(c.state).put(DEMO_USER, DEMO_PROFILE)
    c.models = models
    c.queue.send(WakeMessage(user_id=DEMO_USER, kind="bank_sync", reason="manual sync"))
    t0, error = time.monotonic(), ""
    try:
        wakes = drain(c)
    except Exception as e:  # reported as a failed trial
        wakes, error = [], f"{type(e).__name__}: {e}"
    seconds = time.monotonic() - t0
    co = c.agent_dbs.checkout(DEMO_USER)
    try:
        conn = co.connect()
        try:
            facts = money_insights.first_look_facts(conn)
        finally:
            conn.close()
    finally:
        c.agent_dbs.release(co)
    return c, Outcome(
        scenario="demo_account",
        trigger="first_look",
        seconds=round(seconds, 1),
        wakes=[{"kind": m.kind, "reason": m.reason, "status": o.status, "detail": o.detail} for m, o in wakes],
        traces=_user_traces(c, DEMO_USER),
        proposals=[p.model_dump(mode="json") for p in ProposalStore(c.state).all(DEMO_USER)],
        inbox=[n.model_dump(mode="json") for n in c.inbox.list(DEMO_USER)],
        error=error,
        facts=facts,
    )
