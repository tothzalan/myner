"""Failover across custom providers, with a circuit breaker shared by every worker (in the StateStore).

Order: DeepSeek, then an optional fallback provider, then (local only) Ollama. A provider that fails
3 times within 60 s is skipped for 2 minutes. When every provider fails the router raises
AllProvidersDown and the wake handler requeues the wake with a delay.
LLM_FORCE_FAIL=deepseek (comma-separated names) makes a provider fail on purpose, to demo failover.
"""

from __future__ import annotations

import logging
import time

from myner.llm.types import Completion, LLMProvider, Message, ProviderError, ToolSpec
from myner.ports import StateStore

log = logging.getLogger(__name__)

FAILURES_TO_OPEN = 3
WINDOW_S = 60
OPEN_FOR_S = 120


class AllProvidersDown(Exception):
    pass


class CircuitBreaker:
    def __init__(self, state: StateStore) -> None:
        self.state = state

    def is_open(self, provider: str) -> bool:
        item = self.state.get(f"breaker#{provider}", "open")
        return item is not None  # the item expires when the breaker closes

    def record_failure(self, provider: str) -> None:
        now = int(time.time())
        window = now // WINDOW_S
        n = self.state.increment(f"breaker#{provider}", f"fail#{window}", expires_at=now + 2 * WINDOW_S)
        if n >= FAILURES_TO_OPEN:
            self.state.put({"pk": f"breaker#{provider}", "sk": "open", "expires_at": now + OPEN_FOR_S})
            log.warning("circuit open for %s for %ss", provider, OPEN_FOR_S)

    def record_success(self, provider: str) -> None:
        self.state.delete(f"breaker#{provider}", "open")


class LLMRouter:
    def __init__(self, providers: list[LLMProvider], breaker: CircuitBreaker, force_fail: set[str] | None = None):
        self.providers = providers
        self.breaker = breaker
        self.force_fail = force_fail or set()

    @property
    def names(self) -> list[str]:
        return [p.name for p in self.providers]

    def complete(self, messages: list[Message], tools: list[ToolSpec]) -> Completion:
        if not self.providers:
            raise AllProvidersDown("no LLM provider configured: set DEEPSEEK_API_KEY (see backend/README.md)")
        errors: list[str] = []
        for p in self.providers:
            if self.breaker.is_open(p.name):
                errors.append(f"{p.name}: circuit open")
                continue
            try:
                if p.name in self.force_fail:
                    raise ProviderError(f"{p.name}: forced failure (LLM_FORCE_FAIL)")
                result = p.complete(messages, tools)
            except ProviderError as e:
                log.warning("provider failed: %s", e)
                self.breaker.record_failure(p.name)
                errors.append(str(e))
                continue
            self.breaker.record_success(p.name)
            return result
        raise AllProvidersDown("; ".join(errors))
