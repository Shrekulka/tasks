# utils/retry.py

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import TypeVar

T = TypeVar("T")

# HTTP-статусы, при которых повтор запроса имеет смысл.
TRANSIENT_STATUS_CODES = frozenset({408, 409, 429})


@dataclass(frozen=True)
class RetryPolicy:
    """
    Параметры повторных попыток.

    Один объект вместо трёх одинаковых наборов
    ``max_retries / retry_base_delay / retry_max_delay``,
    которые раньше копировались в каждый провайдер.

    max_attempts — общее число попыток, включая первую.
    """

    max_attempts: int = 3
    base_delay: float = 1.0
    max_delay: float = 15.0

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts должен быть >= 1")
        if self.base_delay < 0 or self.max_delay < 0:
            raise ValueError("Задержки не могут быть отрицательными")
        if self.max_delay < self.base_delay:
            raise ValueError("max_delay не может быть меньше base_delay")


def get_retry_after(exc: Exception) -> float | None:
    """
    Извлечь рекомендуемую паузу перед повтором.

    Источники (по приоритету):
      1. заголовок Retry-After в ``exc.response`` (SDK Anthropic/OpenAI, httpx);
      2. атрибут ``exc.retry_after`` (наши собственные исключения).

    Поддерживаются секунды и HTTP-дата.
    """
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) if response is not None else None
    value = headers.get("Retry-After") if headers else None

    if not value:
        own = getattr(exc, "retry_after", None)
        return max(0.0, float(own)) if isinstance(own, (int, float)) else None

    try:
        return max(0.0, float(value))
    except (ValueError, TypeError):
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=UTC)
            return max(0.0, (retry_at - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


def is_transient_error(exc: Exception, transient_types: tuple[type[Exception], ...] = ()) -> bool:
    """
    Универсальная проверка «ошибка временная».

    Заменяет два разных ``is_retryable`` в провайдерах Claude и OpenAI:
    сетевые/таймаут-исключения передаются в ``transient_types``,
    остальное определяется по HTTP-статусу (408, 409, 429, >=500).
    """
    if isinstance(exc, transient_types):
        return True
    status = getattr(exc, "status_code", None)
    return isinstance(status, int) and (status in TRANSIENT_STATUS_CODES or status >= 500)


def retry_call(
    operation: Callable[[], T],
    *,
    retryable: Callable[[Exception], bool],
    policy: RetryPolicy | None = None,
    get_retry_delay: Callable[[Exception], float | None] = get_retry_after,
    sleeper: Callable[[float], None] = time.sleep,
) -> T:
    """
    Выполнить операцию с повторами и экспоненциальной задержкой (jitter ±20%).

    Повторяются только ошибки, для которых ``retryable(exc)`` вернул True.
    Если сервер прислал Retry-After — используется он (но не больше max_delay).
    """
    policy = policy or RetryPolicy()

    for attempt in range(policy.max_attempts):
        try:
            return operation()
        except Exception as exc:
            if attempt == policy.max_attempts - 1 or not retryable(exc):
                raise

            server_delay = get_retry_delay(exc)
            if server_delay is not None:
                delay = min(server_delay, policy.max_delay)
            else:
                exponential = min(policy.base_delay * (2**attempt), policy.max_delay)
                delay = min(random.uniform(exponential * 0.8, exponential * 1.2), policy.max_delay)

            sleeper(delay)

    raise RuntimeError("Недостижимая ветка retry_call")
