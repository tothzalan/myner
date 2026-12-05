from myner.config import Settings, load_dotenv


def test_dotenv_loads_keys_without_overriding_real_env(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text(
        "# comment\nDEEPSEEK_API_KEY='sk-test'\nexport FALLBACK_MODEL=qwen\nLLM_FORCE_FAIL=\nDEEPSEEK_MODEL=x\n"
    )
    for k in ("DEEPSEEK_API_KEY", "FALLBACK_MODEL", "LLM_FORCE_FAIL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DEEPSEEK_MODEL", "from-shell")
    load_dotenv(env)
    s = Settings.from_env(dotenv=False)
    assert s.deepseek_api_key == "sk-test" and s.fallback_model == "qwen"
    assert s.deepseek_model == "from-shell" and s.llm_force_fail == set()


def test_no_litellm_in_the_dependency_tree():
    """LiteLLM's PyPI releases were compromised twice in 2026; nothing we install may pull it in."""
    import importlib.util

    assert importlib.util.find_spec("litellm") is None
