"""Конфигурация LLM-провайдера из переменных окружения и файла `.env` (секреты НЕ хранятся в YAML и в git).

Принципы:
  * `.env` читается ОДИН раз явным вызовом `load_llm_env_config()`, при импорте ничего не происходит;
  * реальные переменные окружения важнее содержимого `.env`;
  * все ошибки собираются и показываются одним сообщением (`ConfigError`);
  * ключи не попадают в `repr()`, а значит и в логи;
  * `.env` ищется только по указанному пути (recurse=False): чужой файл выше по дереву не подхватывается.

Что где лежит: секреты, провайдер, список моделей, лимиты и паузы - здесь (`.env`);
поведение задачи (температура, max_tokens, json_mode, grounding, few-shot) - в YAML (`llm:`).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from environs import Env, EnvValidationError
from marshmallow.validate import Range

from .config import ConfigError as BaseConfigError

DEFAULT_ENV_FILE = ".env"
KNOWN_PROVIDERS = ("openrouter",)
DEFAULT_BASE_URLS = {"openrouter": "https://openrouter.ai/api/v1"}


class ConfigError(BaseConfigError):
    """Конфигурация неверна. В тексте перечислены все проблемные переменные сразу."""

    def __init__(self, problems: dict[str, list[str]]) -> None:
        self.problems = problems
        lines = ["Ошибка конфигурации. Проверьте переменные окружения (файл .env):"]
        for name, messages in problems.items():
            lines.append(f"  - {name}: {'; '.join(messages)}")
        super().__init__("\n".join(lines))


@dataclass(frozen=True, slots=True)
class LLMEnvConfig:
    """Транспорт и политика провайдера. Конкретный провайдер выбирается адаптером по `provider`."""

    provider: str
    api_keys: tuple[str, ...] = field(repr=False)     # repr=False: секрет не утечёт в лог
    models: tuple[str, ...]                           # приоритетные модели (пробуются первыми, но только если бесплатные)
    models_blocklist: tuple[str, ...]
    base_url: str
    timeout_seconds: float
    deadline_seconds: float
    max_models_tried: int
    max_rpm: int
    min_context: int
    catalog_ttl_seconds: int
    rate_pause_seconds: float
    key_quarantine_seconds: float
    model_quarantine_seconds: float
    reasoning_max_tokens: int                         # потолок ответа для моделей с обязательным «размышлением»

    def summary(self) -> str:
        """Безопасное описание для лога: без ключей."""
        return (f"provider={self.provider}; keys={len(self.api_keys)}; pinned_models={len(self.models)}; "
                f"min_context={self.min_context}; max_rpm={self.max_rpm}; deadline={self.deadline_seconds}s")


def parse_csv(raw: str) -> tuple[str, ...]:
    """'a, b ,,a' -> ('a', 'b'): убираем пробелы, кавычки, пустые значения и повторы."""
    seen: dict[str, None] = {}
    for item in raw.split(","):
        value = item.strip().strip("'\"").strip()
        if value:
            seen.setdefault(value, None)
    return tuple(seen)


def parse_keys(raw: str) -> tuple[str, ...]:
    """Разбирает список ключей в формате JSON-массива или CSV, сохраняя порядок и удаляя повторы."""
    value = raw.strip()
    if value.startswith("[") and value.endswith("]"):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, list):
            return tuple(dict.fromkeys(item.strip() for item in parsed if isinstance(item, str) and item.strip()))
    return parse_csv(value)


def _open_env(env_path: str | Path | None) -> Env:
    env = Env(eager=False)                            # ошибки копятся, _seal покажет их все сразу
    env.read_env(str(env_path or DEFAULT_ENV_FILE), recurse=False)
    return env


def _seal(env: Env) -> None:
    try:
        env.seal()
    except EnvValidationError as exc:
        raise ConfigError({n: [("переменная не задана" if m == "Environment variable not set." else m) for m in ms]
                           for n, ms in exc.error_messages.items()}) from None


def load_llm_env_config(env_path: str | Path | None = None, *, require_keys: bool = True) -> LLMEnvConfig:
    """Загружает настройки LLM. `require_keys=False` нужен скрипту, которому ключ не требуется (каталог моделей публичный)."""
    env = _open_env(env_path)
    provider = env.str("LLM_PROVIDER", "openrouter").strip().lower()
    # OPENROUTER_API_KEYS сохраняется как legacy-алиас для старых конфигураций.
    raw_keys = env.str("LLM_API_KEYS", "")
    raw_compat_keys = env.str("OPENROUTER_API_KEYS", "")
    raw_single = env.str("LLM_API_KEY", "")
    raw_models, raw_block = env.str("LLM_MODELS", ""), env.str("LLM_MODELS_BLOCKLIST", "")
    base_url = env.str("LLM_BASE_URL", "")
    timeout = env.float("LLM_TIMEOUT_SECONDS", 30.0, validate=Range(min=1, max=120))
    deadline = env.float("LLM_DEADLINE_SECONDS", 90.0, validate=Range(min=1, max=600))
    max_models = env.int("LLM_MAX_MODELS_TRIED", 4, validate=Range(min=1, max=20))
    max_rpm = env.int("LLM_MAX_RPM", 15, validate=Range(min=1, max=600))
    min_context = env.int("LLM_MIN_CONTEXT", 8000, validate=Range(min=1000, max=2_000_000))
    catalog_ttl = env.int("LLM_CATALOG_TTL_SECONDS", 3600, validate=Range(min=60, max=86_400))
    rate_pause = env.float("LLM_RATE_PAUSE_SECONDS", 60.0, validate=Range(min=1, max=3600))
    key_q = env.float("LLM_KEY_QUARANTINE_SECONDS", 3600.0, validate=Range(min=1, max=86_400))
    model_q = env.float("LLM_MODEL_QUARANTINE_SECONDS", 600.0, validate=Range(min=1, max=86_400))
    reasoning_tokens = env.int("LLM_REASONING_MAX_TOKENS", 2000, validate=Range(min=16, max=32_000))
    _seal(env)

    keys = parse_keys(raw_keys) or parse_keys(raw_compat_keys) or parse_keys(raw_single)
    problems: dict[str, list[str]] = {}
    if provider not in KNOWN_PROVIDERS:
        problems["LLM_PROVIDER"] = [f"допустимо: {', '.join(KNOWN_PROVIDERS)}"]
    if require_keys and not keys:
        problems["LLM_API_KEYS"] = [
            "не задан ни один ключ (LLM_API_KEYS=key1,key2, OPENROUTER_API_KEYS=key1,key2 или LLM_API_KEY=key)"
        ]
    if deadline < timeout:
        problems["LLM_DEADLINE_SECONDS"] = ["должен быть не меньше LLM_TIMEOUT_SECONDS"]
    if base_url and not re.match(r"^https?://", base_url):
        problems["LLM_BASE_URL"] = ["должен начинаться с http:// или https://"]
    if problems:
        raise ConfigError(problems)

    return LLMEnvConfig(
        provider=provider, api_keys=keys, models=parse_csv(raw_models), models_blocklist=parse_csv(raw_block),
        base_url=(base_url or DEFAULT_BASE_URLS.get(provider, "")).rstrip("/"), timeout_seconds=timeout, deadline_seconds=deadline,
        max_models_tried=max_models, max_rpm=max_rpm, min_context=min_context, catalog_ttl_seconds=catalog_ttl,
        rate_pause_seconds=rate_pause, key_quarantine_seconds=key_q, model_quarantine_seconds=model_q,
        reasoning_max_tokens=reasoning_tokens)
