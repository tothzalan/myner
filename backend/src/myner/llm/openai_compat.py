"""Adapter for any OpenAI-compatible chat completions API: DeepSeek, a fallback provider, local Ollama."""

from __future__ import annotations

import json
from typing import Any

import openai

from myner.llm.types import Completion, Message, ProviderError, ToolCall, ToolSpec, Usage


def to_openai(messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        if m.role == "tool":
            out.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content})
        elif m.role == "assistant" and m.tool_calls:
            out.append(
                {
                    "role": "assistant",
                    "content": m.content or None,
                    "tool_calls": [
                        {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments}}
                        for c in m.tool_calls
                    ],
                }
            )
        else:
            out.append({"role": m.role, "content": m.content})
    return out


def tools_to_openai(tools: list[ToolSpec]) -> list[dict[str, Any]]:
    return [
        {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
        for t in tools
    ]


class OpenAICompatProvider:
    def __init__(self, name: str, base_url: str, model: str, api_key: str, *, timeout_s: float = 60.0) -> None:
        self.name = name
        self.model = model
        # The router owns failover; keep SDK retries low so a dead provider fails fast.
        self.client = openai.OpenAI(base_url=base_url, api_key=api_key, timeout=timeout_s, max_retries=1)

    def complete(self, messages: list[Message], tools: list[ToolSpec]) -> Completion:
        kwargs: dict[str, Any] = {"model": self.model, "messages": to_openai(messages), "temperature": 0.3}
        if tools:
            kwargs["tools"] = tools_to_openai(tools)
        try:
            resp = self.client.chat.completions.create(**kwargs)
        except (
            openai.APIConnectionError,
            openai.APITimeoutError,
            openai.RateLimitError,
            openai.InternalServerError,
            openai.AuthenticationError,
            openai.PermissionDeniedError,
            openai.NotFoundError,
        ) as e:
            raise ProviderError(f"{self.name}: {type(e).__name__}: {e}") from e
        except openai.APIStatusError as e:
            if e.status_code >= 500:
                raise ProviderError(f"{self.name}: HTTP {e.status_code}") from e
            raise
        choice = resp.choices[0]
        msg = choice.message
        calls = [
            ToolCall(id=c.id, name=c.function.name, arguments=c.function.arguments or "{}")
            for c in (msg.tool_calls or [])
            if c.type == "function"
        ]
        usage = Usage()
        if resp.usage:
            details = getattr(resp.usage, "prompt_tokens_details", None)
            cached = getattr(resp.usage, "prompt_cache_hit_tokens", None) or (
                getattr(details, "cached_tokens", 0) if details else 0
            )
            usage = Usage(resp.usage.prompt_tokens, resp.usage.completion_tokens, cached or 0)
        return Completion(
            message=Message(role="assistant", content=msg.content or "", tool_calls=calls),
            provider=self.name,
            model=resp.model or self.model,
            usage=usage,
            finish_reason=choice.finish_reason or "",
        )


def parse_arguments(raw: str) -> dict[str, Any]:
    value = json.loads(raw or "{}")
    if not isinstance(value, dict):
        raise ValueError("tool arguments must be a JSON object")
    return value
