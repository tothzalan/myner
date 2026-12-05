"""Wires adapters for MYNER_ENV. The only place that knows which environment we are in."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache

from pydantic_ai.models import Model

from myner.bank.broker import BankBroker
from myner.bank.fixture import FixtureBank
from myner.config import Settings
from myner.core.agent_db import AgentDbStore
from myner.core.inbox import Inbox, NotificationGate
from myner.core.memory import MemoryDbStore
from myner.llm.router import CircuitBreaker, NamedModel, failover_model
from myner.ports import BlobStore, EventBus, Machines, Scheduler, SecretStore, StateStore, WakeQueue


@dataclass
class Container:
    settings: Settings
    blobs: BlobStore
    state: StateStore
    queue: WakeQueue
    bus: EventBus
    scheduler: Scheduler
    secrets: SecretStore
    machines: Machines
    bank: FixtureBank
    memory_blobs: BlobStore | None = None  # memory.db's own bucket and key; None: the user-data bucket
    models: list[NamedModel] | None = None  # None: built from settings for every wake (tests set fakes)

    @property
    def agent_dbs(self) -> AgentDbStore:
        return AgentDbStore(self.blobs)

    @property
    def memory_dbs(self) -> MemoryDbStore:
        return MemoryDbStore(self.memory_blobs or self.blobs)

    @property
    def broker(self) -> BankBroker:
        return BankBroker(self.bank)

    @property
    def inbox(self) -> Inbox:
        return Inbox(self.state)

    @property
    def gate(self) -> NotificationGate:
        return NotificationGate(self.state, self.inbox, self.settings)

    def agent_model(self) -> Model:
        """The failover model for one wake: fresh clients each time, breaker state shared through the StateStore."""
        models = self.models if self.models is not None else build_models(self.settings, self.secrets)
        return failover_model(models, CircuitBreaker(self.state), self.settings.llm_force_fail)


def build_models(s: Settings, secrets: SecretStore) -> list[NamedModel]:
    """DeepSeek first, then the optional fallback, then Ollama (local dev only). Keys never reach the machine."""
    from openai import AsyncOpenAI
    from pydantic_ai.models.openai import OpenAIChatModel
    from pydantic_ai.providers.deepseek import DeepSeekProvider
    from pydantic_ai.providers.openai import OpenAIProvider

    def client(base_url: str, key: str, timeout: float) -> AsyncOpenAI:
        # FallbackModel owns failover; keep SDK retries low so a dead provider fails fast.
        return AsyncOpenAI(base_url=base_url, api_key=key, timeout=timeout, max_retries=1)

    models: list[NamedModel] = []
    deepseek_key = s.deepseek_api_key or secrets.get(s.deepseek_secret)
    if deepseek_key and not deepseek_key.startswith("placeholder"):
        provider = DeepSeekProvider(openai_client=client(s.deepseek_base_url, deepseek_key, s.llm_timeout_s))
        models.append(NamedModel("deepseek", OpenAIChatModel(s.deepseek_model, provider=provider)))
    if s.fallback_base_url and s.fallback_model and s.fallback_api_key:
        provider = OpenAIProvider(openai_client=client(s.fallback_base_url, s.fallback_api_key, s.llm_timeout_s))
        models.append(NamedModel("fallback", OpenAIChatModel(s.fallback_model, provider=provider)))
    if s.env != "cloud" and s.ollama_base_url and s.ollama_model:
        provider = OpenAIProvider(openai_client=client(s.ollama_base_url, "ollama", s.llm_timeout_s * 3))
        models.append(NamedModel("ollama", OpenAIChatModel(s.ollama_model, provider=provider)))
    return models


def build(settings: Settings) -> Container:
    if settings.env == "memory":
        from myner.adapters import memory as m
        from myner.adapters.sandbox import SubprocessMachines

        blobs, queue = m.MemoryBlobStore(), m.MemoryWakeQueue()
        return Container(
            settings=settings,
            blobs=blobs,
            state=m.MemoryStateStore(),
            queue=queue,
            bus=m.MemoryEventBus(queue),
            scheduler=m.MemoryScheduler(),
            secrets=m.MemorySecretStore(),
            machines=SubprocessMachines(),
            bank=FixtureBank(settings.fixtures_dir, blobs),
            memory_blobs=m.MemoryBlobStore(),
        )

    import boto3

    from myner.adapters import aws as a
    from myner.adapters.sandbox import CodeInterpreterMachines, DockerMachines

    session = boto3.Session(region_name=settings.region)
    blobs = a.S3BlobStore(session, settings.bucket)
    queue = a.SqsWakeQueue(session, settings.wake_queue)
    machines: Machines = (
        DockerMachines(settings.sandbox_image)
        if settings.env == "local"
        else CodeInterpreterMachines(session, settings.code_interpreter_id)
    )
    return Container(
        settings=settings,
        blobs=blobs,
        state=a.DynamoStateStore(session, settings.table),
        queue=queue,
        bus=a.EventBridgeBus(session, settings.event_bus),
        scheduler=a.EventBridgeScheduler(session, queue, settings.scheduler_role, settings.scheduler_group),
        secrets=a.SecretsManagerStore(session),
        machines=machines,
        memory_blobs=a.S3BlobStore(session, settings.memory_bucket),
        # Enable Banking (Person 2) plugs in here as another BankSource; until then the fixture bank.
        bank=FixtureBank(settings.fixtures_dir, blobs),
    )


@cache
def get_container() -> Container:
    """One container per process (memory adapters must be shared by the API and the in-process worker)."""
    return build(Settings.from_env())
