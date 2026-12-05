"""LLM failover: Pydantic AI's FallbackModel over our models, each behind a circuit breaker shared by every worker.

Order: DeepSeek, then an optional fallback provider, then (local only) Ollama. A provider that fails
3 times within 60 s is skipped for 2 minutes (breaker state lives in the StateStore, so every Lambda
sees it). When every provider fails, run_agent raises AllProvidersDown and the wake handler requeues
the wake with a delay. LLM_FORCE_FAIL=deepseek (comma-separated names) makes a provider fail on purpose,
to demo failover.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelAuthenticationError,
    ModelNotFoundError,
    ModelRequestRejectedError,
)
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models import Model, ModelRequestParameters
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.models.wrapper import WrapperModel
from pydantic_ai.settings import ModelSettings

from myner.ports import StateStore

log = logging.getLogger(__name__)

FAILURES_TO_OPEN = 3
WINDOW_S = 60
OPEN_FOR_S = 120


class AllProvidersDown(Exception):
    pass


class ProviderDown(Exception):
    """One provider failed in a way another might not (down, timeout, rate limit, bad key): try the next."""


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


def is_provider_failure(e: BaseException) -> bool:
    """Outages, timeouts, rate limits and bad keys fail over; a request the provider rejects as invalid does not."""
    if isinstance(e, ModelAuthenticationError | ModelNotFoundError):
        return True
    return isinstance(e, ModelAPIError) and not isinstance(e, ModelRequestRejectedError)


@dataclass
class NamedModel:
    name: str  # deepseek | fallback | ollama, the breaker key
    model: Model


class BreakerModel(WrapperModel):
    """Skips the provider while its breaker is open, and records every success and failure."""

    def __init__(self, named: NamedModel, breaker: CircuitBreaker, force_fail: set[str]) -> None:
        super().__init__(named.model)
        self.breaker_key = named.name
        self.breaker = breaker
        self.force_fail = force_fail

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        if self.breaker.is_open(self.breaker_key):
            raise ProviderDown(f"{self.breaker_key}: circuit open")
        try:
            if self.breaker_key in self.force_fail:
                raise ProviderDown(f"{self.breaker_key}: forced failure (LLM_FORCE_FAIL)")
            response = await super().request(messages, model_settings, model_request_parameters)
        except ProviderDown:
            self.breaker.record_failure(self.breaker_key)
            raise
        except Exception as e:
            if not is_provider_failure(e):
                raise
            log.warning("provider %s failed: %s", self.breaker_key, e)
            self.breaker.record_failure(self.breaker_key)
            raise ProviderDown(f"{self.breaker_key}: {type(e).__name__}: {e}") from e
        self.breaker.record_success(self.breaker_key)
        response.metadata = {**(response.metadata or {}), "myner_provider": self.breaker_key}
        return response


def failover_model(models: list[NamedModel], breaker: CircuitBreaker, force_fail: set[str] | None = None) -> Model:
    if not models:
        raise AllProvidersDown("no LLM provider configured: set DEEPSEEK_API_KEY (see backend/README.md)")
    wrapped = [BreakerModel(m, breaker, force_fail or set()) for m in models]
    return FallbackModel(*wrapped, fallback_on=(ProviderDown,))


def provider_of(response: ModelResponse) -> str:
    meta: dict[str, Any] = response.metadata or {}
    return str(meta.get("myner_provider") or response.model_name or "")
