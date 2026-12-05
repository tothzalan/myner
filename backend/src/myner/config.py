"""Settings, read once from environment variables.

MYNER_ENV picks the adapters (see myner.container):
  memory  in-process fakes; unit tests and quick hacking, no Docker, no credentials
  local   AWS Emulator for AWS services + a Docker machine per wake + fixture bank (the default dev setup)
  cloud   real AWS: same AWS adapters, a Code Interpreter session per wake
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

Env = Literal["memory", "local", "cloud"]
BACKEND_DIR = Path(__file__).resolve().parents[2]


def load_dotenv(path: Path = BACKEND_DIR / ".env") -> None:
    """Load backend/.env into os.environ (KEY=VALUE lines). Real environment variables win."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.removeprefix("export ").strip(), value.strip().strip("'\"")
        if key and value and key not in os.environ:
            os.environ[key] = value


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value not in (None, "") else default


class Settings(BaseModel):
    env: Env = "memory"
    region: str = "us-east-1"

    bucket: str = "myner-user-data"
    memory_bucket: str = "myner-memory"  # memory.db only: its own bucket, IAM grants and KMS key
    table: str = "myner-state"
    wake_queue: str = "agent-wake"
    event_bus: str = "myner-events"
    scheduler_role: str = "myner-scheduler"
    scheduler_group: str = "default"

    # LLM
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-chat"
    deepseek_api_key: str | None = None
    deepseek_secret: str = "myner/llm/deepseek"
    fallback_base_url: str | None = None
    fallback_model: str | None = None
    fallback_api_key: str | None = None
    ollama_base_url: str | None = None
    ollama_model: str | None = None
    llm_force_fail: set[str] = set()
    llm_timeout_s: float = 60.0

    # Agent limits
    max_turns: int = 15
    max_turns_build: int = 40  # first look, recap, fixing a broken watcher
    max_tool_repeats: int = 3
    run_timeout_s: float = 300.0

    # The user's machine
    sandbox_image: str = "myner-sandbox:py312"
    sandbox_timeout_s: int = 60
    code_interpreter_id: str = "aws.codeinterpreter.v1"

    # Notification gate
    notify_daily_budget: int = 1
    notify_weekly_budget: int = 5
    notify_dedupe_days: int = 7

    # Bank & Global Market Knowledge Base
    fixtures_dir: Path = BACKEND_DIR / "fixtures"
    market_data_dir: Path | None = None
    enable_banking_app_id: str | None = None
    enable_banking_pem: str | None = None
    enable_banking_pem_path: Path | None = None
    enable_banking_secret: str = "myner/bank/enable-banking-pem"
    enable_banking_base_url: str = "https://api.enablebanking.com"
    enable_banking_bank: str | None = None
    enable_banking_country: str = "HU"
    enable_banking_redirect_url: str = "https://localhost:8000/callback"
    enable_banking_consent_days: int = 85
    enable_banking_rules_path: Path | None = None

    # API
    api_token: str | None = None  # when set, every request needs header X-Myner-Token
    # Admin page (/admin) and the /dev routes. Locally they are always on. In the cloud they are on only
    # when this is set, and then every admin request must send it as X-Myner-Token.
    admin_token: str | None = None
    public_base_url: str = "http://127.0.0.1:8000"  # where the app can reach the API (mock bank consent links)

    @property
    def admin_enabled(self) -> bool:
        """The admin page, demo overlay and run traces: always locally, in the cloud only with an admin token."""
        return self.env != "cloud" or bool(self.admin_token)

    @classmethod
    def from_env(cls, *, dotenv: bool = True) -> Settings:
        if dotenv:
            load_dotenv()
        force = _env("LLM_FORCE_FAIL", "") or ""
        pem_path = _env("ENABLE_BANKING_PEM_PATH")
        rules_path = _env("ENABLE_BANKING_RULES_PATH")
        market_dir = _env("MYNER_MARKET_DATA_DIR")
        return cls(
            env=_env("MYNER_ENV", "memory"),  # type: ignore[arg-type]
            region=_env("AWS_REGION", "us-east-1"),
            bucket=_env("MYNER_BUCKET", "myner-user-data"),
            memory_bucket=_env("MYNER_MEMORY_BUCKET", "myner-memory"),
            table=_env("MYNER_TABLE", "myner-state"),
            wake_queue=_env("MYNER_WAKE_QUEUE", "agent-wake"),
            event_bus=_env("MYNER_EVENT_BUS", "myner-events"),
            scheduler_role=_env("MYNER_SCHEDULER_ROLE", "myner-scheduler"),
            deepseek_base_url=_env("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
            deepseek_model=_env("DEEPSEEK_MODEL", "deepseek-chat"),
            deepseek_api_key=_env("DEEPSEEK_API_KEY"),
            deepseek_secret=_env("DEEPSEEK_SECRET", "myner/llm/deepseek"),
            fallback_base_url=_env("FALLBACK_BASE_URL"),
            fallback_model=_env("FALLBACK_MODEL"),
            fallback_api_key=_env("FALLBACK_API_KEY"),
            ollama_base_url=_env("OLLAMA_BASE_URL"),
            ollama_model=_env("OLLAMA_MODEL"),
            llm_force_fail={p.strip() for p in force.split(",") if p.strip()},
            sandbox_image=_env("MYNER_SANDBOX_IMAGE", "myner-sandbox:py312"),
            fixtures_dir=Path(_env("MYNER_FIXTURES_DIR", str(BACKEND_DIR / "fixtures"))),
            market_data_dir=Path(market_dir) if market_dir else None,
            enable_banking_app_id=_env("ENABLE_BANKING_APP_ID"),
            enable_banking_pem=_env("ENABLE_BANKING_PEM"),
            enable_banking_pem_path=Path(pem_path) if pem_path else None,
            enable_banking_secret=(
                _env("ENABLE_BANKING_SECRET", "myner/bank/enable-banking-pem") or "myner/bank/enable-banking-pem"
            ),
            enable_banking_base_url=(
                _env("ENABLE_BANKING_BASE_URL", "https://api.enablebanking.com") or "https://api.enablebanking.com"
            ),
            enable_banking_bank=_env("ENABLE_BANKING_BANK"),
            enable_banking_country=_env("ENABLE_BANKING_COUNTRY", "HU") or "HU",
            enable_banking_redirect_url=(
                _env("ENABLE_BANKING_REDIRECT_URL", "https://localhost:8000/callback")
                or "https://localhost:8000/callback"
            ),
            enable_banking_consent_days=int(_env("ENABLE_BANKING_CONSENT_DAYS", "85") or "85"),
            enable_banking_rules_path=Path(rules_path) if rules_path else None,
            api_token=_env("MYNER_API_TOKEN"),
            admin_token=_env("MYNER_ADMIN_TOKEN") or None,
            public_base_url=_env("MYNER_PUBLIC_BASE_URL", "http://127.0.0.1:8000"),
        )
