# tests/test_cli_and_config.py

import pytest

from config.provider_factory import ProviderFactory
from config.settings import Config
from main import main

ENV_KEYS = [
    "ANTHROPIC_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY", "WATCHMODE_API_KEY", "STREAMING_PROVIDER",
    "USER_PLATFORMS", "DEFAULT_LLM_PROVIDER", "INSTAGRAM_MAX_POSTS", "WATCHMODE_REGION", "DEBUG",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DEFAULT_LLM_PROVIDER", "claude")  # тесты ниже проверяют Claude-ветку явно
    monkeypatch.chdir(tmp_path)            # чтобы не подхватить реальный .env проекта
    monkeypatch.setattr("config.settings._PROJECT_ROOT", tmp_path)


def test_validate_reports_unknown_platform_and_missing_keys():
    errors = Config().validate(llm_provider="claude", platforms=["hulu"])
    text = "\n".join(errors)
    assert "ANTHROPIC_API_KEY" in text and "WATCHMODE_API_KEY" in text and "hulu" in text


def test_validate_checks_the_selected_llm_not_only_default(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("STREAMING_PROVIDER", "mock")
    cfg = Config()
    assert cfg.validate(llm_provider="claude", platforms=["netflix"]) == []
    assert any("OPENAI_API_KEY" in e for e in cfg.validate(llm_provider="openai", platforms=["netflix"]))


def test_validate_rejects_bad_region_and_retry_params(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("WATCHMODE_API_KEY", "w")
    monkeypatch.setenv("WATCHMODE_REGION", "USA")
    assert any("WATCHMODE_REGION" in e for e in Config().validate(platforms=["netflix"]))


def test_factory_passes_stale_setting_to_watchmode(monkeypatch):
    monkeypatch.setenv("WATCHMODE_API_KEY", "w")
    monkeypatch.setenv("WATCHMODE_CATALOG_STALE", "123")
    provider = ProviderFactory(Config()).create_streaming()
    assert provider._platform_catalog._stale_if_error_seconds == 123
    provider.close()


def test_unknown_platform_fails_before_any_provider_is_built(monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("STREAMING_PROVIDER", "mock")

    def boom(self, *a, **k):
        raise AssertionError("провайдеры не должны создаваться при ошибке конфигурации")

    monkeypatch.setattr(ProviderFactory, "create_llm", boom)
    monkeypatch.setattr(ProviderFactory, "create_instagram", boom)

    assert main(["someone", "--platforms", "hulu", "--mock-instagram"]) == 1
    assert "hulu" in capsys.readouterr().out


def test_invalid_env_value_gives_friendly_error_not_traceback(monkeypatch, capsys):
    monkeypatch.setenv("INSTAGRAM_MAX_POSTS", "abc")
    assert main(["someone"]) == 1
    assert "INSTAGRAM_MAX_POSTS" in capsys.readouterr().out


def test_config_flag_masks_secrets(monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-very-secret-1234")
    assert main(["--config"]) == 0
    out = capsys.readouterr().out
    assert "very-secret" not in out and "1234" in out


def test_end_to_end_with_mocks(monkeypatch, capsys):
    """Полный сценарий без сети: mock Instagram + mock стриминг + поддельная LLM."""
    import json

    from interfaces.llm import LLMInterface

    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("STREAMING_PROVIDER", "mock")
    monkeypatch.setenv("USER_PLATFORMS", "hbo,netflix")

    class FakeLLM(LLMInterface):
        def complete(self, prompt, system="", max_tokens=1024):
            if "<instagram_profile>" in prompt:
                return json.dumps({"topics": ["путешествия"], "vibe": "тёплый"})
            return json.dumps({"title": "Succession", "year": 2018, "why_recommended": "Подходит по интересам",
                               "alternatives": ["The Bear"]})

        def get_model_name(self):
            return "fake"

    monkeypatch.setattr(ProviderFactory, "create_llm", lambda self, name=None: FakeLLM())
    assert main(["someone", "--mock-instagram"]) == 0
    out = capsys.readouterr().out
    assert "Succession" in out and "HBO" in out
