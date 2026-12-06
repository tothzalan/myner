"""The fallback model (e.g. Gemini) is built from the env key locally and from Secrets Manager in the cloud."""

from __future__ import annotations

from myner.adapters.memory import MemorySecretStore
from myner.config import Settings
from myner.container import build_models

GEMINI = {"fallback_base_url": "https://generativelanguage.googleapis.com/v1beta/openai/", "fallback_model": "gemini-x"}


def _names(settings: Settings, secrets: MemorySecretStore) -> list[str]:
    return [m.name for m in build_models(settings, secrets)]


def _settings(**kw) -> Settings:
    return Settings(env="cloud", deepseek_api_key="ds-key", ollama_base_url=None, ollama_model=None, **kw)


def test_the_cloud_reads_the_fallback_key_from_its_secret():
    secrets = MemorySecretStore({"myner/llm/fallback": "gemini-key"})
    assert _names(_settings(**GEMINI), secrets) == ["deepseek", "fallback"]


def test_a_placeholder_or_missing_fallback_secret_means_deepseek_only():
    assert _names(_settings(**GEMINI), MemorySecretStore({"myner/llm/fallback": "placeholder-set"})) == ["deepseek"]
    assert _names(_settings(**GEMINI), MemorySecretStore()) == ["deepseek"]


def test_a_key_in_the_env_wins_and_no_url_means_no_fallback():
    assert _names(_settings(fallback_api_key="env-key", **GEMINI), MemorySecretStore()) == ["deepseek", "fallback"]
    assert _names(_settings(fallback_api_key="env-key"), MemorySecretStore({"myner/llm/fallback": "k"})) == ["deepseek"]
