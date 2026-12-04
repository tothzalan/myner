from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from myner.config import BACKEND_DIR, Settings
from myner.container import Container, build
from myner.llm.types import Completion, Message, ProviderError, ToolCall, ToolSpec

Step = Message | Exception | Callable[[list[Message]], Message]


class ScriptedProvider:
    """A fake LLM: returns the scripted steps in order and records what it was sent."""

    def __init__(self, name: str = "deepseek", steps: list[Step] | None = None) -> None:
        self.name = name
        self.steps = list(steps or [])
        self.calls: list[list[Message]] = []

    def complete(self, messages: list[Message], tools: list[ToolSpec]) -> Completion:
        self.calls.append(list(messages))
        if not self.steps:
            raise ProviderError(f"{self.name}: script exhausted")
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        msg = step(messages) if callable(step) else step
        return Completion(message=msg, provider=self.name, model="scripted")


def call(name: str, **args) -> Message:
    return Message(
        "assistant", tool_calls=[ToolCall(id=f"call_{name}_{len(args)}", name=name, arguments=json.dumps(args))]
    )


def answer(text: str) -> Message:
    return Message("assistant", text)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(env="memory", fixtures_dir=BACKEND_DIR / "fixtures", notify_daily_budget=2)


@pytest.fixture
def c(settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Container:
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    container = build(settings)
    container.providers = []
    return container


def with_llm(c: Container, *providers: ScriptedProvider) -> Container:
    c.providers = list(providers)
    c._router = None
    return c
