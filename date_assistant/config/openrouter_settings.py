# config/openrouter_settings.py
"""
Настройки OpenRouter в одном месте.

Один и тот же dataclass используют и Config (разбор .env), и провайдер:
список полей не дублируется, а значения по умолчанию заданы один раз.
Модуль не импортирует ничего тяжёлого, поэтому его безопасно импортировать из config/.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
JSON_MODES = frozenset({"auto", "off"})
REASONING_EFFORTS = frozenset({"", "minimal", "low", "medium", "high"})
# Файл памяти между запусками CLI: карантины моделей и общая пауза. Лежит в .cache/ (в .gitignore).
DEFAULT_STATE_FILE = str(Path(__file__).resolve().parent.parent / ".cache" / "openrouter_state.json")


def _state_file(raw: str) -> str:
    """Пустое значение, off или none отключают сохранение состояния между запусками."""
    value = raw.strip()
    return "" if value.lower() in {"", "off", "none", "0", "false"} else value


def parse_csv(raw: str | None) -> tuple[str, ...]:
    """'a, b,,a' → ('a', 'b'): без пробелов, пустых элементов и дублей, порядок сохранён."""
    if not raw:
        return ()
    return tuple(dict.fromkeys(part.strip() for part in raw.split(",") if part.strip()))


@dataclass(frozen=True)
class OpenRouterSettings:
    api_keys: tuple[str, ...] = ()
    base_url: str = DEFAULT_BASE_URL
    timeout: float = 30.0  # таймаут одного HTTP-запроса
    deadline_seconds: float = 90.0  # общий бюджет времени на один вызов complete()
    min_context: int = 8000
    max_models_tried: int = 5
    models: tuple[str, ...] = ()  # закреплённые: пробуются первыми, но только если прошли фильтр
    models_blocklist: tuple[str, ...] = ()
    json_mode: str = "auto"  # auto: response_format=json_object, если модель заявила поддержку
    # Токены «рассуждения» входят в max_tokens: при малом лимите рассуждающая модель отдаёт пустой или
    # обрезанный ответ. Поэтому лимит поднимается минимум до этого значения.
    min_completion_tokens: int = 4096
    # Усилие рассуждения для моделей, заявивших поддержку `reasoning` (low ≈ 20% лимита). Пусто = не отправлять.
    reasoning_effort: str = "low"
    catalog_ttl_seconds: int = 3600
    quota_cache_seconds: int = 30
    daily_request_limit: int = 0  # 0 = опираться на GET /key
    key_quarantine_seconds: float = 3600.0
    model_quarantine_seconds: float = 600.0
    incompatible_quarantine_seconds: float = 86400.0  # HTTP 400: запрос не подходит модели
    upstream_quarantine_seconds: float = 60.0
    max_limited_attempts: int = 2  # столько upstream-429 терпим, затем общая пауза
    max_transport_failures: int = 2  # столько сетевых сбоев подряд, затем остановка
    rate_pause_seconds: float = 60.0
    account_pause_seconds: float = 900.0
    state_file: str = ""  # "" = не сохранять состояние между запусками

    # Совместимость с остальным кодом (validate(), show()): единый вид секций провайдеров.
    @property
    def api_key(self) -> str:
        return self.api_keys[0] if self.api_keys else ""

    @property
    def model(self) -> str:
        return ", ".join(self.models) if self.models else "авто (бесплатные :free из каталога)"

    @classmethod
    def from_env(cls, env: Any) -> OpenRouterSettings:
        """env — экземпляр environs.Env."""
        d = cls()  # значения по умолчанию берём из самого dataclass: единый источник
        return cls(
            api_keys=parse_csv(env("OPENROUTER_API_KEYS", "")) or parse_csv(env("OPENROUTER_API_KEY", "")),
            base_url=env("OPENROUTER_BASE_URL", d.base_url).strip().rstrip("/"),
            timeout=env.float("OPENROUTER_TIMEOUT", d.timeout),
            deadline_seconds=env.float("OPENROUTER_DEADLINE", d.deadline_seconds),
            min_context=env.int("OPENROUTER_MIN_CONTEXT", d.min_context),
            max_models_tried=env.int("OPENROUTER_MAX_MODELS_TRIED", d.max_models_tried),
            models=parse_csv(env("OPENROUTER_MODELS", "")),
            models_blocklist=parse_csv(env("OPENROUTER_MODELS_BLOCKLIST", "")),
            json_mode=env("OPENROUTER_JSON_MODE", d.json_mode).strip().lower(),
            min_completion_tokens=env.int("OPENROUTER_MIN_COMPLETION_TOKENS", d.min_completion_tokens),
            reasoning_effort=env("OPENROUTER_REASONING_EFFORT", d.reasoning_effort).strip().lower(),
            catalog_ttl_seconds=env.int("OPENROUTER_CATALOG_TTL", d.catalog_ttl_seconds),
            quota_cache_seconds=env.int("OPENROUTER_QUOTA_CACHE", d.quota_cache_seconds),
            daily_request_limit=env.int("OPENROUTER_DAILY_REQUEST_LIMIT", d.daily_request_limit),
            key_quarantine_seconds=env.float("OPENROUTER_KEY_QUARANTINE", d.key_quarantine_seconds),
            model_quarantine_seconds=env.float("OPENROUTER_MODEL_QUARANTINE", d.model_quarantine_seconds),
            incompatible_quarantine_seconds=env.float(
                "OPENROUTER_INCOMPATIBLE_QUARANTINE", d.incompatible_quarantine_seconds
            ),
            upstream_quarantine_seconds=env.float("OPENROUTER_UPSTREAM_QUARANTINE", d.upstream_quarantine_seconds),
            max_limited_attempts=env.int("OPENROUTER_MAX_LIMITED_MODELS", d.max_limited_attempts),
            max_transport_failures=env.int("OPENROUTER_MAX_TRANSPORT_FAILURES", d.max_transport_failures),
            rate_pause_seconds=env.float("OPENROUTER_RATE_PAUSE", d.rate_pause_seconds),
            account_pause_seconds=env.float("OPENROUTER_ACCOUNT_PAUSE", d.account_pause_seconds),
            state_file=_state_file(env("OPENROUTER_STATE_FILE", DEFAULT_STATE_FILE)),
        )

    def problems(self) -> list[str]:
        """Человекочитаемые ошибки конфигурации (пустой список = всё хорошо)."""
        errors: list[str] = []
        if not self.api_keys:
            errors.append("OPENROUTER_API_KEYS (или OPENROUTER_API_KEY) не задан в .env")
        errors.extend(
            f"OPENROUTER_API_KEYS: ключ №{number} содержит не-ASCII символы — это заглушка, а не ключ"
            for number, key in enumerate(self.api_keys, 1)
            if not key.isascii()
        )
        if self.reasoning_effort not in REASONING_EFFORTS:
            errors.append(
                "OPENROUTER_REASONING_EFFORT должен быть одним из: пусто, "
                + ", ".join(sorted(REASONING_EFFORTS - {""}))
            )
        if not self.base_url.startswith(("https://", "http://")):
            errors.append("OPENROUTER_BASE_URL должен начинаться с https://")
        if self.json_mode not in JSON_MODES:
            errors.append(f"OPENROUTER_JSON_MODE должен быть одним из: {', '.join(sorted(JSON_MODES))}")
        positive = {
            "OPENROUTER_TIMEOUT": self.timeout,
            "OPENROUTER_DEADLINE": self.deadline_seconds,
            "OPENROUTER_MIN_CONTEXT": self.min_context,
            "OPENROUTER_MAX_MODELS_TRIED": self.max_models_tried,
            "OPENROUTER_CATALOG_TTL": self.catalog_ttl_seconds,
            "OPENROUTER_MAX_LIMITED_MODELS": self.max_limited_attempts,
            "OPENROUTER_MAX_TRANSPORT_FAILURES": self.max_transport_failures,
        }
        errors.extend(f"{name} должен быть больше нуля" for name, value in positive.items() if value <= 0)
        non_negative = {
            "OPENROUTER_MIN_COMPLETION_TOKENS": self.min_completion_tokens,
            "OPENROUTER_QUOTA_CACHE": self.quota_cache_seconds,
            "OPENROUTER_DAILY_REQUEST_LIMIT": self.daily_request_limit,
            "OPENROUTER_KEY_QUARANTINE": self.key_quarantine_seconds,
            "OPENROUTER_MODEL_QUARANTINE": self.model_quarantine_seconds,
            "OPENROUTER_INCOMPATIBLE_QUARANTINE": self.incompatible_quarantine_seconds,
            "OPENROUTER_UPSTREAM_QUARANTINE": self.upstream_quarantine_seconds,
            "OPENROUTER_RATE_PAUSE": self.rate_pause_seconds,
            "OPENROUTER_ACCOUNT_PAUSE": self.account_pause_seconds,
        }
        errors.extend(f"{name} не может быть отрицательным" for name, value in non_negative.items() if value < 0)
        return errors
