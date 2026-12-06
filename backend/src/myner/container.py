"""Wires adapters for MYNER_ENV. The only place that knows which environment we are in."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache

from pydantic_ai.models import Model

from myner.bank.broker import BankBroker
from myner.bank.enable_banking import EnableBankingClient, EnableBankingConfig, EnableBankingSource
from myner.bank.fixture import FixtureBank
from myner.bank.overlay import DemoOverlay
from myner.bank.sample import SampleOrRealBank, wants_sample
from myner.config import Settings
from myner.core.agent_db import AgentDbStore
from myner.core.inbox import Inbox, NotificationGate
from myner.core.memory import MemoryDbStore
from myner.llm.router import CircuitBreaker, NamedModel, failover_model
from myner.ports import BankSource, BlobStore, EventBus, Machines, Scheduler, SecretStore, StateStore, WakeQueue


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
    bank: BankSource
    memory_blobs: BlobStore | None = None  # memory.db's own bucket and key; None: the user-data bucket
    models: list[NamedModel] | None = None  # None: built from settings for every wake (tests set fakes)

    @property
    def agent_dbs(self) -> AgentDbStore:
        return AgentDbStore(self.blobs)

    @property
    def memory_dbs(self) -> MemoryDbStore:
        return MemoryDbStore(self.memory_blobs or self.blobs)

    @property
    def overlay(self) -> DemoOverlay:
        """The admin page's demo changes over the real bank (or, for a user who chose sample data and
        hasn't connected a bank yet, over the fixture bank)."""
        bank = self.bank
        if isinstance(bank, EnableBankingSource):
            fixture = FixtureBank(self.settings.fixtures_dir, self.blobs)
            bank = SampleOrRealBank(bank, fixture, lambda u: wants_sample(self.state, u))
        return DemoOverlay(bank, self.blobs)

    @property
    def broker(self) -> BankBroker:
        return BankBroker(self.overlay)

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
    if s.fallback_base_url and s.fallback_model:
        fallback_key = s.fallback_api_key or secrets.get(s.fallback_secret)
        if fallback_key and not fallback_key.startswith("placeholder"):
            provider = OpenAIProvider(openai_client=client(s.fallback_base_url, fallback_key, s.llm_timeout_s))
            models.append(NamedModel("fallback", OpenAIChatModel(s.fallback_model, provider=provider)))
    if s.env != "cloud" and s.ollama_base_url and s.ollama_model:
        provider = OpenAIProvider(openai_client=client(s.ollama_base_url, "ollama", s.llm_timeout_s * 3))
        models.append(NamedModel("ollama", OpenAIChatModel(s.ollama_model, provider=provider)))
    return models


def build_bank(settings: Settings, blobs: BlobStore, secrets: SecretStore) -> BankSource:
    """Use Enable Banking when configured; otherwise fall back to the deterministic FixtureBank."""
    if settings.enable_banking_app_id:
        pem = settings.enable_banking_pem
        if not pem and settings.enable_banking_pem_path and settings.enable_banking_pem_path.is_file():
            pem = settings.enable_banking_pem_path.read_text(encoding="utf-8")
        if not pem:
            pem = secrets.get(settings.enable_banking_secret)
        if pem and not pem.startswith("placeholder"):  # the cloud secret before `make set-bank-key`
            cfg = EnableBankingConfig(
                app_id=settings.enable_banking_app_id,
                private_key_pem=pem,
                base_url=settings.enable_banking_base_url,
                country=settings.enable_banking_country,
                bank_name=settings.enable_banking_bank,
                redirect_url=settings.enable_banking_redirect_url,
                consent_days=settings.enable_banking_consent_days,
                rules_path=settings.enable_banking_rules_path,
            )
            return EnableBankingSource(EnableBankingClient(cfg), blobs)
    return FixtureBank(settings.fixtures_dir, blobs)


def build(settings: Settings) -> Container:
    if settings.env == "memory":
        from myner.adapters import memory as m
        from myner.adapters.sandbox import SubprocessMachines

        blobs, queue, secrets = m.MemoryBlobStore(), m.MemoryWakeQueue(), m.MemorySecretStore()
        return Container(
            settings=settings,
            blobs=blobs,
            state=m.MemoryStateStore(),
            queue=queue,
            bus=m.MemoryEventBus(queue),
            scheduler=m.MemoryScheduler(),
            secrets=secrets,
            machines=SubprocessMachines(),
            bank=build_bank(settings, blobs, secrets),
            memory_blobs=m.MemoryBlobStore(),
        )

    import boto3

    from myner.adapters import aws as a
    from myner.adapters.sandbox import CodeInterpreterMachines, DockerMachines

    session = boto3.Session(region_name=settings.region)
    blobs = a.S3BlobStore(session, settings.bucket)
    queue = a.SqsWakeQueue(session, settings.wake_queue)
    secrets = a.SecretsManagerStore(session)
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
        secrets=secrets,
        machines=machines,
        memory_blobs=a.S3BlobStore(session, settings.memory_bucket),
        bank=build_bank(settings, blobs, secrets),
    )


@cache
def get_container() -> Container:
    """One container per process (memory adapters must be shared by the API and the in-process worker)."""
    settings = Settings.from_env()
    if settings.env == "cloud":
        # Lambda's root logger stops at WARNING: keep the wake and API logs in CloudWatch.
        import logging

        logging.getLogger("myner").setLevel(logging.INFO)
    return build(settings)
