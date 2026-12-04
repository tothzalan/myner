"""Provider-neutral conversation format. The agent loop speaks only this; adapters translate."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Role = Literal["system", "user", "assistant", "tool"]


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # raw JSON text from the model; validated by the tool's pydantic model


@dataclass
class Message:
    role: Role
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0


@dataclass
class Completion:
    message: Message
    provider: str
    model: str
    usage: Usage = field(default_factory=Usage)
    finish_reason: str = ""


class ProviderError(Exception):
    """The provider failed in a way another provider might not (timeout, 5xx, rate limit, auth)."""


class LLMProvider(Protocol):
    name: str

    def complete(self, messages: list[Message], tools: list[ToolSpec]) -> Completion: ...
