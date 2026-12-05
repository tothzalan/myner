"""Wires adapters for MYNER_ENV. The only place that knows which environment we are in."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cache

from myner.bank.broker import BankBroker
from myner.bank.fixture import FixtureBank
from myner.config import Settings
from myner.core.agent_db import AgentDbStore
from myner.core.inbox import Inbox, NotificationGate
from myner.core.memory import MemoryDbStore
from myner.llm.openai_compat import OpenAICompatProvider
from myner.llm.router import CircuitBreaker, LLMRouter
from myner.llm.types import LLMProvider
from myner.ports import BlobStore, EventBus, Sandbox, Scheduler, SecretStore, StateStore, WakeQueue


@dataclass
class Container:
    settings: Settings
    blobs: BlobStore
    state: StateStore
    queue: WakeQueue
    bus: EventBus
    scheduler: Scheduler
    secrets: SecretStore
    sandbox: Sandbox
    bank: FixtureBank
    providers: list[LLMProvider] | None = None  # None: built from settings on first use
    _router: LLMRouter | None = field(default=None, repr=False)

    @property
    def agent_dbs(self) -> AgentDbStore:
        return AgentDbStore(self.blobs)

    @property
    def memory_dbs(self) -> MemoryDbStore:
        return MemoryDbStore(self.blobs)

    @property
    def broker(self) -> BankBroker:
        return BankBroker(self.bank)

    @property
    def inbox(self) -> Inbox:
        return Inbox(self.state)

    @property
    def gate(self) -> NotificationGate:
        return NotificationGate(self.state, self.inbox, self.settings)

    @property
    def router(self) -> LLMRouter:
        if self._router is None:
            providers = self.providers if self.providers is not None else build_providers(self.settings, self.secrets)
            self._router = LLMRouter(providers, CircuitBreaker(self.state), self.settings.llm_force_fail)
        return self._router


def build_providers(s: Settings, secrets: SecretStore) -> list[LLMProvider]:
    """DeepSeek first, then the optional fallback, then Ollama (local dev only). Keys never reach the sandbox."""
    providers: list[LLMProvider] = []
    deepseek_key = s.deepseek_api_key or secrets.get(s.deepseek_secret)
    if deepseek_key and not deepseek_key.startswith("placeholder"):
        providers.append(
            OpenAICompatProvider(
                "deepseek", s.deepseek_base_url, s.deepseek_model, deepseek_key, timeout_s=s.llm_timeout_s
            )
        )
    if s.fallback_base_url and s.fallback_model and s.fallback_api_key:
        providers.append(
            OpenAICompatProvider(
                "fallback", s.fallback_base_url, s.fallback_model, s.fallback_api_key, timeout_s=s.llm_timeout_s
            )
        )
    if s.env != "cloud" and s.ollama_base_url and s.ollama_model:
        providers.append(
            OpenAICompatProvider("ollama", s.ollama_base_url, s.ollama_model, "ollama", timeout_s=s.llm_timeout_s * 3)
        )
    return providers


def build(settings: Settings) -> Container:
    if settings.env == "memory":
        from myner.adapters import memory as m
        from myner.adapters.sandbox import SubprocessSandbox

        blobs, queue = m.MemoryBlobStore(), m.MemoryWakeQueue()
        return Container(
            settings=settings,
            blobs=blobs,
            state=m.MemoryStateStore(),
            queue=queue,
            bus=m.MemoryEventBus(queue),
            scheduler=m.MemoryScheduler(),
            secrets=m.MemorySecretStore(),
            sandbox=SubprocessSandbox(),
            bank=FixtureBank(settings.fixtures_dir, blobs),
        )

    import boto3

    from myner.adapters import aws as a
    from myner.adapters.sandbox import CodeInterpreterSandbox, DockerSandbox

    session = boto3.Session(region_name=settings.region)
    blobs = a.S3BlobStore(session, settings.bucket)
    queue = a.SqsWakeQueue(session, settings.wake_queue)
    sandbox: Sandbox = (
        DockerSandbox(settings.sandbox_image)
        if settings.env == "local"
        else CodeInterpreterSandbox(session, settings.code_interpreter_id)
    )
    return Container(
        settings=settings,
        blobs=blobs,
        state=a.DynamoStateStore(session, settings.table),
        queue=queue,
        bus=a.EventBridgeBus(session, settings.event_bus),
        scheduler=a.EventBridgeScheduler(session, queue, settings.scheduler_role, settings.scheduler_group),
        secrets=a.SecretsManagerStore(session),
        sandbox=sandbox,
        # Enable Banking (Person 2) plugs in here as another BankSource; until then the fixture bank.
        bank=FixtureBank(settings.fixtures_dir, blobs),
    )


@cache
def get_container() -> Container:
    """One container per process (memory adapters must be shared by the API and the in-process worker)."""
    return build(Settings.from_env())
