from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from pydantic_ai.exceptions import ModelAPIError
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    RetryPromptPart,
    SystemPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from myner.config import BACKEND_DIR, Settings
from myner.container import Container, build
from myner.llm.router import NamedModel


@dataclass
class Msg:
    """A flattened view of what the model was sent, so tests can read prompts and tool results."""

    role: str  # system | user | tool | assistant
    content: str


Step = ModelResponse | Exception | Callable[[list[Msg]], ModelResponse]


def down(message: str = "provider down") -> ModelAPIError:
    """A provider outage (5xx, timeout): the next provider is tried."""
    return ModelAPIError("scripted", message)


def _flatten(messages: list[ModelMessage], info: AgentInfo) -> list[Msg]:
    out = [Msg("system", info.instructions)] if info.instructions else []
    for m in messages:
        for part in m.parts:
            if isinstance(part, SystemPromptPart):
                out.append(Msg("system", part.content))
            elif isinstance(part, UserPromptPart):
                out.append(Msg("user", str(part.content)))
            elif isinstance(part, ToolReturnPart | RetryPromptPart):
                out.append(
                    Msg("tool", part.model_response() if isinstance(part, RetryPromptPart) else str(part.content))
                )
            elif isinstance(part, TextPart):
                out.append(Msg("assistant", part.content))
            elif isinstance(part, ToolCallPart):
                out.append(Msg("assistant", f"call {part.tool_name} {part.args_as_json_str()}"))
    return out


class ScriptedModel:
    """A fake LLM provider: returns the scripted steps in order and records what it was sent."""

    def __init__(self, name: str = "deepseek", steps: list[Step] | None = None) -> None:
        self.name = name
        self.steps = list(steps or [])
        self.calls: list[list[Msg]] = []
        self.tools: list[list[str]] = []

    def __call__(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        flat = _flatten(messages, info)
        self.calls.append(flat)
        self.tools.append([t.name for t in info.function_tools])
        if not self.steps:
            raise down(f"{self.name}: script exhausted")
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step(flat) if callable(step) else step

    def named(self) -> NamedModel:
        return NamedModel(self.name, FunctionModel(self, model_name=f"scripted-{self.name}"))


_ids = iter(range(1, 1_000_000))


def call(name: str, **args) -> ModelResponse:
    return ModelResponse(parts=[ToolCallPart(name, json.dumps(args), tool_call_id=f"call_{next(_ids)}")])


def answer(text: str) -> ModelResponse:
    return ModelResponse(parts=[TextPart(text)])


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(env="memory", fixtures_dir=BACKEND_DIR / "fixtures", notify_daily_budget=2)


@pytest.fixture
def c(settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Container:
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    container = build(settings)
    container.models = []
    return container


def with_llm(c: Container, *models: ScriptedModel) -> ScriptedModel:
    """Use these fake providers, in failover order. Returns the first, to inspect what it was sent."""
    c.models = [m.named() for m in models]
    return models[0]
