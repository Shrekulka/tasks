# providers/openrouter_provider.py
"""
OpenRouter: динамический выбор бесплатных моделей и безопасный перебор.

Главное правило (подтверждено документацией OpenRouter):
  * 429 БЕЗ заголовков X-RateLimit-* — ограничение поставщика конкретной модели
    (общий пул, например Google AI Studio). Смена ключа не поможет → следующая МОДЕЛЬ.
  * 429 С заголовками X-RateLimit-* — лимит платформы OpenRouter (на всех ключах) → пауза.
  * 401 / 402 openrouter_key_limit — проблема КЛЮЧА → следующий ключ, та же модель.
  * 404 «no longer available» — модель снята → следующая модель.
  * 400 — запрос не подходит ЭТОЙ модели → она исключается надолго.
  Дополнительные ключи и аккаунты лимиты НЕ увеличивают; ключи нужны как страховка.

Токены «рассуждения» входят в max_tokens. Если модель потратила весь лимит на рассуждение, приходит
finish_reason="length" и пустой content (или оборванный ответ). Такие ответы ОТБРАСЫВАЮТСЯ, а лимит
токенов по умолчанию поднимается (OPENROUTER_MIN_COMPLETION_TOKENS).

Логика решений вынесена в providers/openrouter_policy.py (чистые функции, тесты без сети).
Здесь — состояние: карантины, пауза, квота, каталог, дедлайн и память между запусками CLI.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Generic, TypeVar

import httpx

from config.logger_config import get_logger
from config.openrouter_settings import OpenRouterSettings
from interfaces.llm import LLMError, LLMInterface
from providers.openrouter_policy import (
    Action,
    ModelInfo,
    classify,
    error_parts,
    provider_name,
    select_free_models,
)

if TYPE_CHECKING:
    from config.settings import Config

logger = get_logger(__name__)

_PROVIDER = "openrouter"
_PAIR_FAILURES_BEFORE_MODEL_QUARANTINE = 2  # отказ у двух разных ключей = дело в модели
_QUOTA_FIELD = "free_model_daily_requests"
_ERROR_DETAIL_LIMIT = 200
_STATE_VERSION = 1

K = TypeVar("K")
Validator = Callable[[str], bool]


class _Quarantine(Generic[K]):
    """Множество с истекающими элементами. Один класс вместо нескольких копий словарей."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._until: dict[K, float] = {}

    def add(self, item: K, seconds: float) -> None:
        self._until[item] = self._clock() + max(seconds, 0.0)

    def remaining(self, item: K) -> float:
        until = self._until.get(item)
        return max(until - self._clock(), 0.0) if until is not None else 0.0

    def __contains__(self, item: object) -> bool:
        until = self._until.get(item)  # type: ignore[arg-type]
        if until is None:
            return False
        if until <= self._clock():
            del self._until[item]  # type: ignore[arg-type]
            return False
        return True

    def active(self) -> set[K]:
        return {item for item in list(self._until) if item in self}

    def remaining_by_item(self) -> dict[K, float]:
        return {item: self.remaining(item) for item in self.active()}


class _StateFile:
    """
    Память между запусками CLI: без неё каждый новый процесс заново пробует заведомо плохие модели,
    а каждая лишняя попытка тратит суточную квоту бесплатных запросов. Любая ошибка файла игнорируется.
    """

    def __init__(self, path: str) -> None:
        self._path = Path(path) if path.strip() else None
        self._last: dict[str, Any] | None = None

    def load(self) -> dict[str, Any]:
        if self._path is None or not self._path.is_file():
            return {}
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) and data.get("version") == _STATE_VERSION else {}

    def save(self, data: dict[str, Any]) -> None:
        if self._path is None or data == self._last:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self._path)  # атомарно: параллельный запуск не увидит половину файла
            self._last = data
        except OSError as exc:
            logger.debug("OpenRouter: состояние не сохранено (%s)", exc)


@dataclass
class _Attempt:
    text: str | None = None
    model: str = ""
    upstream_limited: bool = False
    transport_error: bool = False
    provider: str = ""  # поставщик из тела 429: две модели одного поставщика = один сигнал
    retry_after: float | None = None
    note: str = ""  # причина неудачи — попадает в итоговое сообщение


def _detail(body: Mapping[str, Any]) -> str:
    """Короткая причина из тела ошибки для лога (без ключей и без текста запроса)."""
    message, _ = error_parts(body)
    return " ".join(message.split())[:_ERROR_DETAIL_LIMIT] or "тело ответа без message"


def _content_text(content: Any) -> str | None:
    """content бывает строкой или списком частей [{"type": "text", "text": ...}]."""
    if isinstance(content, str):
        return content.strip() or None
    if isinstance(content, list):
        parts = [
            part["text"]
            for part in content
            if isinstance(part, Mapping) and isinstance(part.get("text"), str) and part["text"].strip()
        ]
        return "\n".join(parts).strip() or None
    return None


class OpenRouterProvider(LLMInterface):
    """Провайдер OpenRouter с перебором бесплатных моделей. Синхронный, как и остальные."""

    def __init__(
        self,
        settings: OpenRouterSettings,
        *,
        client: httpx.Client | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        utc_now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if not settings.api_keys:
            raise LLMError("Не заданы OPENROUTER_API_KEYS (или OPENROUTER_API_KEY)", provider=_PROVIDER)

        self._s = settings
        self._clock = clock
        self._wall = wall_clock
        self._utc_now = utc_now
        self._base = settings.base_url.rstrip("/")
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=settings.timeout, headers={"Accept": "application/json"})

        self._bad_keys: _Quarantine[int] = _Quarantine(clock)
        self._bad_models: _Quarantine[str] = _Quarantine(clock)
        self._bad_pairs: _Quarantine[tuple[str, int]] = _Quarantine(clock)
        self._plain_only: _Quarantine[str] = _Quarantine(clock)  # модели, отвергшие необязательные параметры

        self._catalog: list[Mapping[str, Any]] = []
        self._catalog_at: float | None = None

        self._quota_remaining: int | None = None
        self._quota_at: float | None = None
        self._local_day = utc_now().date()
        self._local_used = 0

        self._pause_until = 0.0
        self._pause_reason = ""
        self._last_model = ""

        self._state = _StateFile(settings.state_file)
        self._restore_state()

    @classmethod
    def from_config(cls, settings: Config) -> OpenRouterProvider:
        """Вызывается реестром провайдеров: секция настроек передаётся целиком."""
        return cls(settings.openrouter)

    # ── LLMInterface ─────────────────────────────────────────────────────

    @property
    def last_model(self) -> str:
        """ID модели, давшей последний успешный ответ (пустая строка, если ответов ещё не было)."""
        return self._last_model

    def get_model_name(self) -> str:
        return f"openrouter: {self._last_model}" if self._last_model else "openrouter (авто, :free)"

    def complete(self, prompt: str, system: str = "", max_tokens: int = 1024) -> str:
        return self.complete_validated(prompt, validate=None, system=system, max_tokens=max_tokens)

    def complete_validated(
        self,
        prompt: str,
        *,
        validate: Validator | None = None,
        system: str = "",
        max_tokens: int = 1024,
    ) -> str:
        try:
            return self._complete(prompt, validate, system, max_tokens)
        finally:
            self._persist_state()

    def _complete(self, prompt: str, validate: Validator | None, system: str, max_tokens: int) -> str:
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        deadline = self._clock() + self._s.deadline_seconds
        self._raise_if_paused()
        if not self._alive_keys():
            raise LLMError(
                "Все ключи OpenRouter временно отключены (неверный ключ или исчерпан лимит ключа)",
                provider=_PROVIDER,
            )

        self._ensure_quota(deadline)
        models = self._candidate_models(deadline)
        if not models:
            raise LLMError(
                "Нет подходящих бесплатных текстовых моделей (:free) в каталоге OpenRouter", provider=_PROVIDER
            )

        limited_providers: set[str] = set()
        transport_failures = 0
        last_note = "нет данных"
        last_retry_after: float | None = None

        for model in models:
            if deadline - self._clock() <= 0:
                last_note = "истёк общий лимит времени OPENROUTER_DEADLINE"
                break

            attempt = self._try_model(model, messages, max_tokens, validate, deadline)

            if attempt.text is not None:
                self._last_model = attempt.model
                logger.info("OpenRouter: ответила модель %s", attempt.model)
                return attempt.text

            last_note = attempt.note or last_note

            if attempt.transport_error:
                transport_failures += 1
                if transport_failures >= self._s.max_transport_failures:
                    last_note = f"сеть или OpenRouter недоступны ({attempt.note})"
                    break
                continue
            transport_failures = 0  # считаем только сбои ПОДРЯД

            if attempt.upstream_limited:
                # Две модели одного поставщика (обе Gemma — Google AI Studio) — это ОДИН сигнал, а не два.
                limited_providers.add(attempt.provider or model.id)
                last_retry_after = attempt.retry_after or last_retry_after
                if len(limited_providers) >= self._s.max_limited_attempts:
                    pause = last_retry_after or self._s.rate_pause_seconds
                    self._start_pause(pause, "лимиты поставщиков бесплатных моделей")
                    raise LLMError(
                        f"Лимит у нескольких поставщиков бесплатных моделей ({', '.join(sorted(limited_providers))}); "
                        f"повторите через {pause:.0f} с.",
                        provider=_PROVIDER,
                    )

        raise LLMError(
            f"Не удалось получить годный ответ ни от одной бесплатной модели OpenRouter: {last_note}",
            provider=_PROVIDER,
        )

    def close(self) -> None:
        self._persist_state()
        if self._owns_client:
            self._client.close()

    def describe_candidates(self) -> list[dict[str, Any]]:
        """Список подходящих бесплатных моделей с признаками — для `--list-models` (закрепить или исключить)."""
        catalog = self._get_catalog(self._clock() + self._s.timeout + 5)
        models = select_free_models(
            catalog, min_context=self._s.min_context, pinned=self._s.models, blocklist=self._s.models_blocklist
        )
        blocked = self._bad_models.remaining_by_item()
        return [
            {
                "id": m.id,
                "context": m.context_length,
                "reasoning": m.supports("reasoning"),
                "json_mode": m.supports("response_format"),
                "pinned": m.id in self._s.models,
                "quarantine_seconds": round(blocked.get(m.id, 0.0)),
            }
            for m in models
        ]

    # ── Перебор ключей для одной модели ──────────────────────────────────

    def _optional_params(self, model: ModelInfo) -> dict[str, Any]:
        """Необязательные параметры: отправляются только моделям, заявившим поддержку, и не отвергнувшим их."""
        if model.id in self._plain_only:
            return {}
        extras: dict[str, Any] = {}
        if self._s.json_mode == "auto" and model.supports("response_format"):
            extras["response_format"] = {"type": "json_object"}
        if self._s.reasoning_effort and model.supports("reasoning"):
            extras["reasoning"] = {"effort": self._s.reasoning_effort}
        return extras

    def _try_model(
        self,
        model: ModelInfo,
        messages: list[dict[str, str]],
        max_tokens: int,
        validate: Validator | None,
        deadline: float,
    ) -> _Attempt:
        # Рассуждающим моделям нужен запас: их «мысли» тратят тот же max_tokens.
        payload: dict[str, Any] = {
            "model": model.id,
            "messages": messages,
            "max_tokens": max(max_tokens, self._s.min_completion_tokens),
        }
        extras = self._optional_params(model)
        payload.update(extras)

        pair_failures = 0
        while True:
            key_index = self._pick_key(model.id)
            if key_index is None:
                if self._alive_keys():  # ключи живы, но все отказали именно для этой модели
                    self._bad_models.add(model.id, self._s.model_quarantine_seconds)
                return _Attempt(note="нет рабочих ключей для модели")

            remaining = deadline - self._clock()
            if remaining <= 0:
                return _Attempt(note="истёк общий лимит времени")

            try:
                response = self._client.post(
                    f"{self._base}/chat/completions",
                    headers={"Authorization": f"Bearer {self._s.api_keys[key_index]}"},
                    json=payload,
                    timeout=min(self._s.timeout, remaining),
                )
            except httpx.HTTPError as exc:
                self._charge(None)  # запрос мог дойти до провайдера и быть засчитан
                logger.warning(
                    "OpenRouter: нет ответа (%s), модель %s, key#%d", type(exc).__name__, model.id, key_index + 1
                )
                return _Attempt(transport_error=True, note=type(exc).__name__)

            status, headers, body = self._unwrap(response)
            self._charge(status)

            if status == 200:
                return self._accept(model, body, validate)

            if status == 400 and extras and self._blames_optional_params(body, extras):
                # Модель заявила необязательный параметр, но отвергла запрос: повторяем без них и запоминаем.
                self._plain_only.add(model.id, self._s.incompatible_quarantine_seconds)
                for name in extras:
                    payload.pop(name, None)
                extras = {}
                logger.warning(
                    "OpenRouter: модель %s отвергла необязательные параметры, повтор без них (%s)",
                    model.id,
                    _detail(body),
                )
                continue

            decision = classify(status, headers, body, now=time.time())
            logger.warning(
                "OpenRouter: HTTP %d, модель %s, key#%d: %s (%s; %s)",
                status,
                model.id,
                key_index + 1,
                decision.action.value,
                decision.reason,
                _detail(body),
            )

            match decision.action:
                case Action.QUARANTINE_KEY:
                    self._bad_keys.add(key_index, max(self._s.key_quarantine_seconds, decision.retry_after or 0))
                    continue
                case Action.QUARANTINE_PAIR:
                    self._bad_pairs.add((model.id, key_index), self._s.model_quarantine_seconds)
                    pair_failures += 1
                    if pair_failures >= _PAIR_FAILURES_BEFORE_MODEL_QUARANTINE:
                        self._bad_models.add(model.id, self._s.model_quarantine_seconds)
                        return _Attempt(note=f"HTTP {status}: модель закрыта для ключей")
                    continue
                case Action.QUARANTINE_MODEL:
                    self._bad_models.add(model.id, self._s.model_quarantine_seconds)
                    return _Attempt(note=f"{decision.reason} ({model.id})")
                case Action.INCOMPATIBLE_MODEL:
                    self._bad_models.add(model.id, self._s.incompatible_quarantine_seconds)
                    return _Attempt(note=f"запрос не подходит модели {model.id}: {_detail(body)}")
                case Action.NEXT_MODEL:
                    if status != 429:
                        return _Attempt(note=f"HTTP {status}")
                    # 429 поставщика: модель отключаем ненадолго, КЛЮЧ НЕ МЕНЯЕМ и пауз не включаем.
                    self._bad_models.add(model.id, max(self._s.upstream_quarantine_seconds, decision.retry_after or 0))
                    return _Attempt(
                        upstream_limited=True,
                        provider=provider_name(body),
                        retry_after=decision.retry_after,
                        note=f"429 поставщика модели {model.id}",
                    )
                case Action.GLOBAL_PAUSE:
                    wait = decision.retry_after or self._s.rate_pause_seconds
                    self._start_pause(wait, decision.reason)
                    raise LLMError(f"OpenRouter: {decision.reason}; повторите через {wait:.0f} с.", provider=_PROVIDER)
                case Action.ACCOUNT_BLOCKED:
                    wait = decision.retry_after or self._s.account_pause_seconds
                    self._start_pause(wait, decision.reason)
                    raise LLMError(
                        f"OpenRouter: аккаунт ограничен ({decision.reason}). Смена ключа не поможет.",
                        provider=_PROVIDER,
                    )

    @staticmethod
    def _blames_optional_params(body: Mapping[str, Any], extras: Mapping[str, Any]) -> bool:
        """Повтор без необязательных параметров имеет смысл, только если 400 жалуется именно на параметры."""
        message, _ = error_parts(body)
        return any(name in message for name in (*extras, "parameter", "unsupported", "not supported"))

    def _accept(self, model: ModelInfo, body: Mapping[str, Any], validate: Validator | None) -> _Attempt:
        text, finish_reason, diagnostics = self._read_choice(body)

        # Обрыв по лимиту токенов: ответ неполон, даже если кусок текста есть (json_repair «чинит» огрызки).
        if finish_reason == "length":
            self._bad_models.add(model.id, self._s.model_quarantine_seconds)
            logger.warning(
                "OpenRouter: ответ модели %s обрезан по лимиту токенов (%s). Рассуждение съело max_tokens; "
                "поднимите OPENROUTER_MIN_COMPLETION_TOKENS или снизьте OPENROUTER_REASONING_EFFORT",
                model.id,
                diagnostics,
            )
            return _Attempt(note=f"ответ модели {model.id} обрезан по лимиту токенов")

        if text is None:
            self._bad_models.add(model.id, self._s.model_quarantine_seconds)
            logger.warning("OpenRouter: пустой ответ, модель %s (%s)", model.id, diagnostics)
            return _Attempt(note=f"пустой ответ модели {model.id} ({diagnostics})")

        if validate is not None and not validate(text):
            self._bad_models.add(model.id, self._s.model_quarantine_seconds)
            logger.warning("OpenRouter: ответ модели %s не прошёл проверку, пробуем другую модель", model.id)
            return _Attempt(note=f"невалидный ответ модели {model.id}")
        return _Attempt(text=text, model=model.id)

    # ── Разбор ответа ────────────────────────────────────────────────────

    @staticmethod
    def _unwrap(response: httpx.Response) -> tuple[int, Mapping[str, str], Mapping[str, Any]]:
        try:
            parsed = response.json()
        except ValueError:
            parsed = {}
        body: Mapping[str, Any] = parsed if isinstance(parsed, dict) else {}
        status = response.status_code
        # Защитная мера: ошибка внутри тела при статусе 200 — это ошибка, а не ответ.
        error = body.get("error")
        if status == 200 and isinstance(error, Mapping):
            code = error.get("code")
            status = code if isinstance(code, int) and 400 <= code <= 599 else 502
        return status, dict(response.headers), body

    @staticmethod
    def _read_choice(body: Mapping[str, Any]) -> tuple[str | None, str, str]:
        """(текст или None, finish_reason, строка диагностики для лога)."""
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], Mapping):
            return None, "", "в ответе нет choices"
        choice = choices[0]
        raw_message = choice.get("message")
        message: Mapping[str, Any] = raw_message if isinstance(raw_message, Mapping) else {}
        finish_reason = str(choice.get("finish_reason") or "")
        raw_usage = body.get("usage")
        usage: Mapping[str, Any] = raw_usage if isinstance(raw_usage, Mapping) else {}
        had_reasoning = bool(message.get("reasoning") or message.get("reasoning_details"))
        diagnostics = (
            f"finish_reason={finish_reason or '?'}, completion_tokens={usage.get('completion_tokens', '?')}, "
            f"рассуждение={'есть' if had_reasoning else 'нет'}"
        )
        return _content_text(message.get("content")), finish_reason, diagnostics

    # ── Состояние ────────────────────────────────────────────────────────

    def _alive_keys(self) -> list[int]:
        return [i for i in range(len(self._s.api_keys)) if i not in self._bad_keys]

    def _pick_key(self, model_id: str) -> int | None:
        for index in self._alive_keys():
            if (model_id, index) not in self._bad_pairs:
                return index
        return None

    def _start_pause(self, seconds: float, reason: str) -> None:
        self._pause_until = self._clock() + seconds
        self._pause_reason = reason

    def _raise_if_paused(self) -> None:
        remaining = self._pause_until - self._clock()
        if remaining > 0:
            raise LLMError(
                f"OpenRouter приостановлен ({self._pause_reason}); повторите через {remaining:.0f} с.",
                provider=_PROVIDER,
            )

    def _restore_state(self) -> None:
        data = self._state.load()
        if not data:
            return
        now = self._wall()
        for key, target in (("models", self._bad_models), ("plain_only", self._plain_only)):
            entries = data.get(key)
            if not isinstance(entries, dict):
                continue
            for item, until in entries.items():
                if isinstance(item, str) and isinstance(until, (int, float)) and until > now:
                    target.add(item, until - now)
        pause = data.get("pause")
        if isinstance(pause, dict) and isinstance(pause.get("until"), (int, float)) and pause["until"] > now:
            self._start_pause(pause["until"] - now, str(pause.get("reason") or "пауза с прошлого запуска"))
        if self._bad_models.active() or self._pause_until > self._clock():
            logger.info(
                "OpenRouter: восстановлено состояние прошлых запусков: моделей в карантине — %d",
                len(self._bad_models.active()),
            )

    def _persist_state(self) -> None:
        now = self._wall()
        pause_left = self._pause_until - self._clock()
        self._state.save(
            {
                "version": _STATE_VERSION,
                "models": {m: round(now + r) for m, r in self._bad_models.remaining_by_item().items()},
                "plain_only": {m: round(now + r) for m, r in self._plain_only.remaining_by_item().items()},
                "pause": {"until": round(now + pause_left), "reason": self._pause_reason} if pause_left > 0 else {},
            }
        )

    # ── Каталог и квота ──────────────────────────────────────────────────

    def _candidate_models(self, deadline: float) -> list[ModelInfo]:
        catalog = self._get_catalog(deadline)
        models = select_free_models(
            catalog,
            min_context=self._s.min_context,
            pinned=self._s.models,
            blocklist=self._s.models_blocklist,
            quarantined=self._bad_models.active(),
        )
        if catalog and not models:
            logger.warning(
                "OpenRouter: каталог (%d моделей) не дал ни одной подходящей бесплатной модели "
                "(цена, контекст, блоклист, карантин)",
                len(catalog),
            )
        selected = models[: self._s.max_models_tried]
        logger.info("OpenRouter: кандидаты (%d из %d): %s", len(selected), len(models), [m.id for m in selected])
        return selected

    def _get_catalog(self, deadline: float) -> list[Mapping[str, Any]]:
        now = self._clock()
        if self._catalog_at is not None and now - self._catalog_at < self._s.catalog_ttl_seconds:
            return self._catalog
        try:
            response = self._client.get(
                f"{self._base}/models", timeout=max(min(self._s.timeout, deadline - now), 0.5)
            )
            data = response.json().get("data") if response.status_code == 200 else None
            if not isinstance(data, list):
                raise ValueError(f"HTTP {response.status_code}")
        except (httpx.HTTPError, ValueError, AttributeError) as exc:
            if not self._catalog:
                raise LLMError(f"Не удалось получить каталог моделей OpenRouter: {exc}", provider=_PROVIDER) from exc
            logger.warning("OpenRouter: каталог недоступен (%s), используем прошлый список", exc)
            return self._catalog
        self._catalog = [item for item in data if isinstance(item, Mapping)]
        self._catalog_at = now
        logger.info("OpenRouter: каталог обновлён (%d записей)", len(self._catalog))
        return self._catalog

    def _ensure_quota(self, deadline: float) -> None:
        """Дневная квота общая для всех ключей, поэтому достаточно одного GET /key."""
        now = self._clock()
        if self._quota_at is None or now - self._quota_at >= self._s.quota_cache_seconds:
            remaining: int | None = None
            alive = self._alive_keys()
            if alive:
                try:
                    response = self._client.get(
                        f"{self._base}/key",
                        headers={"Authorization": f"Bearer {self._s.api_keys[alive[0]]}"},
                        timeout=max(min(self._s.timeout, deadline - now), 0.5),
                    )
                    if response.status_code == 200:
                        remaining = self._parse_remaining(response.json())
                except (httpx.HTTPError, ValueError):
                    logger.debug("OpenRouter: остаток квоты не получен")
            self._quota_remaining, self._quota_at = remaining, now

        if self._quota_exhausted():
            raise LLMError(
                "Дневная квота бесплатных запросов OpenRouter исчерпана (сброс в 00:00 UTC)", provider=_PROVIDER
            )

    @staticmethod
    def _parse_remaining(payload: Any) -> int | None:
        data = payload.get("data", payload) if isinstance(payload, dict) else None
        block = data.get(_QUOTA_FIELD) if isinstance(data, dict) else None
        value = block.get("remaining") if isinstance(block, dict) else None
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    def _quota_exhausted(self) -> bool:
        if self._quota_remaining is not None:
            return self._quota_remaining <= 0
        today = self._utc_now().date()
        if today != self._local_day:
            self._local_day, self._local_used = today, 0
        return self._s.daily_request_limit > 0 and self._local_used >= self._s.daily_request_limit

    def _charge(self, status: int | None) -> None:
        """Консервативный локальный счётчик: считаем и неудачные запросы (кроме 401)."""
        if status == 401:
            return
        if self._quota_remaining is not None:
            self._quota_remaining = max(self._quota_remaining - 1, 0)
        else:
            self._local_used += 1
