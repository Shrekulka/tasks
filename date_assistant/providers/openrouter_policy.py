# providers/openrouter_policy.py
"""
Чистая логика OpenRouter: без сети, без времени, без состояния.

  classify()           — что делать с ответом об ошибке (ключ? модель? пауза?);
  select_free_models() — какие модели каталога разрешено использовать.

Принцип fail-closed: нет данных в каталоге — модель отклонена, деньги не тратим.
Все правила проверены по документации OpenRouter (docs/limits, docs/api-reference/errors).
"""

from __future__ import annotations

import enum
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

# ── Признаки ошибок OpenRouter ───────────────────────────────────────────
# Платформенный 429 несёт X-RateLimit-*; 429 от поставщика модели (Google AI Studio и т.п.) — нет.
PLATFORM_RATE_HEADERS = frozenset({"x-ratelimit-limit", "x-ratelimit-remaining", "x-ratelimit-reset"})
KEY_LIMIT_SOURCES = frozenset({"openrouter_key_limit"})
TRANSIENT_BUDGET_SOURCES = frozenset({"openrouter_in_flight_budget"})
ACCOUNT_BLOCKED_SOURCES = frozenset(
    {"openrouter_credits", "openrouter_guardrail_budget", "openrouter_workspace_budget"}
)
MODEL_MISSING_MARKERS = (
    "no endpoints found",
    "not a valid model",
    "model not found",
    "no provider serves this model",
    "no longer available",
    "unavailable for free",
)
MODEL_RESTRICTED_MARKERS = ("only available on",)


class Action(enum.Enum):
    NEXT_MODEL = "next_model"  # сбой этой попытки: пробуем другую модель, ключ не трогаем
    QUARANTINE_KEY = "quarantine_key"  # ключ неверен/исчерпан: следующий ключ, та же модель
    QUARANTINE_PAIR = "quarantine_pair"  # «модель + ключ»
    QUARANTINE_MODEL = "quarantine_model"  # модель подтверждённо недоступна
    INCOMPATIBLE_MODEL = "incompatible_model"  # HTTP 400: запрос не подходит модели (надолго)
    GLOBAL_PAUSE = "global_pause"  # общий лимит платформы: ждём для всех запросов
    ACCOUNT_BLOCKED = "account_blocked"  # кредиты/бюджет: повторы бесполезны


@dataclass(frozen=True)
class Decision:
    action: Action
    retry_after: float | None = None
    reason: str = ""


def _lower(headers: Mapping[str, str]) -> dict[str, str]:
    return {str(k).lower(): str(v) for k, v in headers.items()}


def retry_after_seconds(headers: Mapping[str, str], *, now: float | None = None) -> float | None:
    """Retry-After (секунды) или X-RateLimit-Reset (epoch в мс или с). Прочее игнорируется."""
    lowered = _lower(headers)
    try:
        if (raw := lowered.get("retry-after")) is not None and float(raw) >= 0:
            return float(raw)
    except ValueError:
        pass
    try:
        reset = float(lowered["x-ratelimit-reset"]) if "x-ratelimit-reset" in lowered else None
    except ValueError:
        return None
    if reset is None or now is None or reset < 0:
        return None
    if reset >= 1e12:  # epoch в миллисекундах
        return max(reset / 1000.0 - now, 0.0)
    if reset >= 1e9:  # epoch в секундах
        return max(reset - now, 0.0)
    return None  # не похоже на метку времени: не гадаем


def error_parts(body: Mapping[str, Any]) -> tuple[str, Mapping[str, Any]]:
    """(сообщение в нижнем регистре, metadata) из тела ошибки OpenRouter."""
    error = body.get("error") if isinstance(body, Mapping) else None
    if not isinstance(error, Mapping):
        return "", {}
    message = error.get("message")
    metadata = error.get("metadata")
    return (
        message.lower() if isinstance(message, str) else "",
        metadata if isinstance(metadata, Mapping) else {},
    )


def provider_name(body: Mapping[str, Any]) -> str:
    """Поставщик модели из тела 429 (например, «Google AI Studio»); пусто, если не указан."""
    _, metadata = error_parts(body)
    name = metadata.get("provider_name")
    return name.strip() if isinstance(name, str) else ""


def classify(status: int, headers: Mapping[str, str], body: Mapping[str, Any], *, now: float | None = None) -> Decision:
    """Решить, что делать с неуспешным ответом. Чистая функция."""
    message, metadata = error_parts(body)
    retry_after = retry_after_seconds(headers, now=now)
    source = metadata.get("limit_source")
    source = source if isinstance(source, str) else ""

    if status == 401:
        return Decision(Action.QUARANTINE_KEY, reason="invalid or disabled key")

    if status in (402, 403):
        if source in TRANSIENT_BUDGET_SOURCES:
            return Decision(Action.GLOBAL_PAUSE, retry_after, "transient in-flight budget")
        if source in ACCOUNT_BLOCKED_SOURCES:
            return Decision(Action.ACCOUNT_BLOCKED, retry_after, f"budget {source}")
        if source in KEY_LIMIT_SOURCES:
            return Decision(Action.QUARANTINE_KEY, retry_after, "key credit limit exhausted")
        if status == 402 and retry_after is not None:
            return Decision(Action.GLOBAL_PAUSE, retry_after, "payment required, retry hinted")
        if status == 402:
            return Decision(Action.ACCOUNT_BLOCKED, retry_after, "account credits")
        if any(marker in message for marker in MODEL_RESTRICTED_MARKERS):
            return Decision(Action.QUARANTINE_MODEL, reason="model restricted for this use")
        return Decision(Action.QUARANTINE_PAIR, retry_after, "forbidden, cause unknown")

    if status == 429:
        if PLATFORM_RATE_HEADERS & _lower(headers).keys():
            return Decision(Action.GLOBAL_PAUSE, retry_after, "platform rate limit")
        return Decision(Action.NEXT_MODEL, retry_after, "upstream rate limit")

    if status == 404 and any(marker in message for marker in MODEL_MISSING_MARKERS):
        return Decision(Action.QUARANTINE_MODEL, reason="model not found")

    if status == 400:
        # Ошибка в самом запросе для ЭТОЙ модели (например, «requires a non-empty tools array»):
        # повтор бессмыслен, а каждая попытка тратит суточную квоту.
        return Decision(Action.INCOMPATIBLE_MODEL, reason="request rejected by model (HTTP 400)")

    return Decision(Action.NEXT_MODEL, reason=f"status {status}")


# ── Каталог моделей ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class ModelInfo:
    id: str
    context_length: int
    supported_parameters: frozenset[str] = field(default_factory=frozenset)

    def supports(self, parameter: str) -> bool:
        return parameter in self.supported_parameters


def _is_zero(value: Any) -> bool:
    if value is None or isinstance(value, bool):
        return False
    try:
        return Decimal(str(value)) == 0
    except (InvalidOperation, ValueError):
        return False


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _modalities(value: Any) -> frozenset[str]:
    if isinstance(value, (list, tuple, set, frozenset)):
        return frozenset(str(item).lower() for item in value)
    return frozenset()


def parse_free_model(raw: Mapping[str, Any], *, min_context: int) -> ModelInfo | None:
    """ModelInfo, только если ВСЕ условия подтверждены данными каталога."""
    model_id = raw.get("id")
    if not isinstance(model_id, str) or not model_id.endswith(":free"):
        return None

    pricing = raw.get("pricing")
    if not isinstance(pricing, Mapping) or "prompt" not in pricing or "completion" not in pricing:
        return None
    for key, value in pricing.items():
        required = key in ("prompt", "completion")
        if required and not _is_zero(value):
            return None
        if not required and not _is_blank(value) and not _is_zero(value):
            return None  # платные «дополнительные» тарифы (картинки, веб-поиск…)

    architecture = raw.get("architecture")
    if not isinstance(architecture, Mapping):
        return None
    if "text" not in _modalities(architecture.get("input_modalities")):
        return None
    if "text" not in _modalities(architecture.get("output_modalities")):
        return None

    context = raw.get("context_length")
    if isinstance(context, bool) or not isinstance(context, int) or context < min_context:
        return None

    return ModelInfo(model_id, context, _modalities(raw.get("supported_parameters")))


def select_free_models(
    catalog: Iterable[Mapping[str, Any]],
    *,
    min_context: int,
    pinned: Sequence[str] = (),
    blocklist: Sequence[str] = (),
    quarantined: Iterable[str] = (),
) -> list[ModelInfo]:
    """
    Закреплённые модели идут первыми (но только если прошли тот же фильтр),
    остальные — по убыванию контекста. Блоклист и карантин исключаются всегда.

    Плавающие алиасы с префиксом «~» (например, ~z-ai/glm-latest) ставятся ПОСЛЕ конкретных моделей:
    они указывают на ту же серию, что и соседняя версия (glm-5.3), и при сбое последней почти наверняка
    дадут тот же сбой — лишний запрос из суточной квоты. Это предположение по именам и контексту в каталоге;
    модели не исключаются, меняется только очередность.
    """
    free = {m.id: m for raw in catalog if (m := parse_free_model(raw, min_context=min_context))}
    blocked = set(blocklist) | set(quarantined)
    head = [free[model_id] for model_id in dict.fromkeys(pinned) if model_id in free]
    head_ids = {m.id for m in head}
    tail = sorted(
        (m for m in free.values() if m.id not in head_ids),
        key=lambda m: (m.id.startswith("~"), -m.context_length, m.id),
    )
    return [m for m in (*head, *tail) if m.id not in blocked]
