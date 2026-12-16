"""OpenRouter catalog and retry policy shared by semantic LLM and visual QA.

This module intentionally distinguishes an upstream model-pool 429 from an
OpenRouter account/key rate limit. A model-pool 429 moves to another model;
it never causes blind rotation through every API key.
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import logging
import threading
import time
from collections.abc import Awaitable, Callable, Mapping
from decimal import Decimal, InvalidOperation
from typing import Any, TypeVar
from urllib.parse import urlparse

import requests

from scripts.utils import mask_secret

logger = logging.getLogger("generate_landing.openrouter")
T = TypeVar("T")

PLATFORM_RATE_HEADERS = frozenset({
    "x-ratelimit-limit",
    "x-ratelimit-remaining",
    "x-ratelimit-reset",
})
KEY_LIMIT_SOURCES = frozenset({"openrouter_key_limit"})
TRANSIENT_BUDGET_SOURCES = frozenset({"openrouter_in_flight_budget"})
ACCOUNT_BLOCKED_SOURCES = frozenset({
    "openrouter_credits",
    "openrouter_guardrail_budget",
    "openrouter_workspace_budget",
})
MODEL_MISSING_MARKERS = (
    "no endpoints found",
    "not a valid model",
    "model not found",
    "no provider serves this model anymore",
    "no provider serves this model",
    "is no longer available",
    "unavailable for free",
)
MODEL_UNSUPPORTED_MARKERS = (
    "not supported by this model",
    "parameter is not supported",
    "response_format is not supported",
)
MODEL_RESTRICTED_MARKERS = ("only available on",)


class OpenRouterFailure(RuntimeError):
    """A classified OpenRouter failure used to stop or fall back cleanly."""

    def __init__(self, message: str, *, action: str = "next_model", retry_after: float | None = None):
        super().__init__(message)
        self.action = action
        self.retry_after = retry_after


def is_openrouter_config(cfg: Mapping[str, Any]) -> bool:
    provider = str(cfg.get("provider", "")).strip().lower()
    base_url = str(cfg.get("base_url", "")).strip().lower()
    return provider == "openrouter" or "openrouter.ai" in urlparse(base_url).netloc


def _as_zero(value: Any) -> bool:
    if value is None or isinstance(value, bool):
        return False
    try:
        return Decimal(str(value)) == 0
    except (InvalidOperation, ValueError, TypeError):
        return False


def _blank_or_zero(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip()) or _as_zero(value)


def _free_model(raw: Mapping[str, Any], *, min_context: int, task: str) -> bool:
    model_id = raw.get("id")
    if not isinstance(model_id, str) or not model_id.endswith(":free"):
        return False

    pricing = raw.get("pricing")
    if not isinstance(pricing, Mapping):
        return False
    if "prompt" not in pricing or "completion" not in pricing:
        return False
    if not _as_zero(pricing.get("prompt")) or not _as_zero(pricing.get("completion")):
        return False
    if any(not _blank_or_zero(value) for key, value in pricing.items() if key not in {"prompt", "completion"}):
        return False

    architecture = raw.get("architecture")
    if not isinstance(architecture, Mapping):
        return False
    inputs = architecture.get("input_modalities")
    outputs = architecture.get("output_modalities")
    if not isinstance(inputs, (list, tuple, set)) or not isinstance(outputs, (list, tuple, set)):
        return False
    input_modalities = {str(item).lower() for item in inputs}
    output_modalities = {str(item).lower() for item in outputs}
    required_inputs = {"text"} if task == "text" else {"text", "image"}
    if not required_inputs.issubset(input_modalities) or "text" not in output_modalities:
        return False

    context = raw.get("context_length")
    return isinstance(context, int) and not isinstance(context, bool) and context >= min_context


def _response_parts(exc: BaseException) -> tuple[int | None, dict[str, str], dict[str, Any], str]:
    status = getattr(exc, "status_code", None) or getattr(exc, "status", None)
    headers: dict[str, str] = {}
    body: dict[str, Any] = {}
    response = getattr(exc, "response", None)
    if response is not None:
        status = status or getattr(response, "status_code", None)
        try:
            headers = {str(k).lower(): str(v) for k, v in response.headers.items()}
        except Exception:
            headers = {}
        try:
            payload = response.json()
            if isinstance(payload, dict):
                body = payload
        except Exception:
            pass
    if not body:
        payload = getattr(exc, "body", None)
        if isinstance(payload, Mapping):
            body = dict(payload)
        elif isinstance(payload, str):
            try:
                parsed = json.loads(payload)
                if isinstance(parsed, dict):
                    body = parsed
            except json.JSONDecodeError:
                pass

    text = str(exc)
    if not status:
        import re
        match = re.search(r"Error code:\s*(\d{3})", text, re.IGNORECASE)
        if match:
            status = int(match.group(1))
    if not body and "{" in text:
        fragment = text[text.find("{"):]
        # OpenAI SDK stringifies response bodies using Python-style dict repr.
        for candidate in (fragment, fragment.rstrip(" )")):
            try:
                parsed = ast.literal_eval(candidate)
                if isinstance(parsed, dict):
                    body = parsed
                    break
            except (ValueError, SyntaxError):
                continue
    return (status if isinstance(status, int) else None), headers, body, text


def _error_message(body: Mapping[str, Any], fallback: str) -> str:
    error = body.get("error") if isinstance(body, Mapping) else None
    if isinstance(error, Mapping) and isinstance(error.get("message"), str):
        return error["message"]
    return fallback


class TruncatedResponse(ValueError):
    """Модель оборвала ответ по лимиту токенов (finish_reason=length): результат неполон."""


def _is_truncated(raw: Any) -> bool:
    """finish_reason=length в метаданных ответа LangChain (или в словаре с response_metadata)."""
    meta = getattr(raw, "response_metadata", None)
    if meta is None and isinstance(raw, Mapping):
        meta = raw.get("response_metadata")
    return isinstance(meta, Mapping) and str(meta.get("finish_reason") or "").lower() == "length"


def _retry_after(headers: Mapping[str, str], now: float | None = None) -> float | None:
    """Секунды до повтора: Retry-After, иначе X-RateLimit-Reset (epoch в мс или с)."""
    try:
        return max(float(headers.get("retry-after", "")), 0.0)
    except (TypeError, ValueError):
        pass
    try:
        reset = float(headers.get("x-ratelimit-reset", ""))
    except (TypeError, ValueError):
        return None
    now = time.time() if now is None else now
    if reset >= 1e12:  # epoch в миллисекундах
        return max(reset / 1000.0 - now, 0.0)
    if reset >= 1e9:  # epoch в секундах
        return max(reset - now, 0.0)
    return None  # не похоже на метку времени: не гадаем


class OpenRouterRuntime:
    """Small per-process cache/quarantine shared by all OpenRouter workloads."""

    def __init__(self) -> None:
        self._catalogs: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._key_quarantine: dict[str, float] = {}
        self._model_quarantine: dict[tuple[str, str], float] = {}
        self._pair_quarantine: dict[tuple[str, str, str], float] = {}
        self._quota_cache: dict[tuple[str, str], tuple[float, int | None]] = {}
        self._pause_until: dict[str, float] = {}
        # Каталог запрашивается из потоков (asyncio.to_thread): замок не даёт скачать его дважды.
        self._catalog_lock = threading.Lock()

    @staticmethod
    def _key_id(key: str) -> str:
        return hashlib.sha256(key.encode("utf-8")).hexdigest()

    @staticmethod
    def _base_url(cfg: Mapping[str, Any]) -> str:
        return str(cfg.get("base_url", "https://openrouter.ai/api/v1")).rstrip("/")

    def _catalog(self, base_url: str, key: str, ttl: int, timeout: float) -> list[dict[str, Any]]:
        with self._catalog_lock:
            return self._catalog_locked(base_url, key, ttl, timeout)

    def _catalog_locked(self, base_url: str, key: str, ttl: int, timeout: float) -> list[dict[str, Any]]:
        now = time.monotonic()
        cached = self._catalogs.get(base_url)
        if cached and now - cached[0] < ttl:
            return cached[1]
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        try:
            response = requests.get(f"{base_url}/models", headers=headers, timeout=min(timeout, 20.0))
            response.raise_for_status()
            payload = response.json()
            records = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(records, list):
                raise ValueError("OpenRouter /models вернул неверную структуру")
            catalog = [dict(item) for item in records if isinstance(item, Mapping)]
            self._catalogs[base_url] = (now, catalog)
            logger.info("OpenRouter: каталог обновлён, записей: %d", len(catalog))
            return catalog
        except (requests.RequestException, ValueError) as exc:
            if cached:
                logger.warning("OpenRouter: каталог недоступен, используем кэш: %s", type(exc).__name__)
                return cached[1]
            raise OpenRouterFailure(f"Не удалось получить каталог OpenRouter: {type(exc).__name__}") from exc

    def candidates(self, cfg: Mapping[str, Any], keys: list[str], *, task: str) -> list[str]:
        if not keys:
            return []
        base_url = self._base_url(cfg)
        ttl = max(int(cfg.get("catalog_ttl_seconds", 3600)), 1)
        min_context = max(int(cfg.get("min_context_length", 8000)), 1)
        timeout = float(cfg.get("timeout_seconds", 60))
        catalog = self._catalog(base_url, keys[0], ttl, timeout)
        now = time.monotonic()
        blocklist = cfg.get("models_blocklist") or []
        blocked = {str(model) for model in ([blocklist] if isinstance(blocklist, str) else blocklist)}
        allowed = [
            item for item in catalog
            if _free_model(item, min_context=min_context, task=task)
            and str(item.get("id")) not in blocked
            and self._model_quarantine.get((base_url, str(item.get("id"))), 0) <= now
        ]
        by_id = {str(item["id"]): item for item in allowed}
        pinned = cfg.get("models") or []
        if isinstance(pinned, str):
            pinned = [pinned]
        ordered = [by_id[model] for model in dict.fromkeys(pinned) if isinstance(model, str) and model in by_id]
        rest = sorted(
            (item for item in allowed if item not in ordered),
            key=lambda item: (-int(item.get("context_length", 0)), str(item.get("id", ""))),
        )
        result = [str(item["id"]) for item in (*ordered, *rest)]
        maximum = max(int(cfg.get("max_models_tried", 10)), 1)
        result = result[:maximum]
        logger.info(
            "OpenRouter: найдено бесплатных %s-моделей: %d; кандидаты: %s",
            "vision" if task == "vision" else "text",
            len(allowed),
            result,
        )
        return result

    def _active_keys(self, base_url: str, keys: list[str]) -> list[int]:
        now = time.monotonic()
        return [i for i, key in enumerate(keys) if self._key_quarantine.get(self._key_id(key), 0) <= now]

    def _quota_remaining(self, base_url: str, key: str, ttl: int, timeout: float) -> int | None:
        key_id = self._key_id(key)
        now = time.monotonic()
        cached = self._quota_cache.get((base_url, key_id))
        if cached and now - cached[0] < ttl:
            return cached[1]
        try:
            response = requests.get(
                f"{base_url}/key",
                headers={"Authorization": f"Bearer {key}"},
                timeout=min(timeout, 15.0),
            )
            if response.status_code != 200:
                self._quota_cache[(base_url, key_id)] = (now, None)
                return None
            payload = response.json()
            data = payload.get("data", {}) if isinstance(payload, dict) else {}
            quota = data.get("free_model_daily_requests", {}) if isinstance(data, dict) else {}
            remaining = quota.get("remaining") if isinstance(quota, dict) else None
            if isinstance(remaining, bool) or not isinstance(remaining, int):
                remaining = None
            self._quota_cache[(base_url, key_id)] = (now, remaining)
            return remaining
        except (requests.RequestException, ValueError):
            self._quota_cache[(base_url, key_id)] = (now, None)
            return None

    async def _await_pause(self, base_url: str, max_wait: float) -> None:
        """Короткую общую паузу пережидаем, длинную сообщаем наверх.

        Пайплайн пакетный, не интерактивный: ждать до минуты выгоднее, чем молча
        отдать все оставшиеся секции детерминированному fallback.
        """
        remaining = self._pause_until.get(base_url, 0.0) - time.monotonic()
        if remaining <= 0:
            return
        if remaining > max_wait:
            raise OpenRouterFailure(
                f"OpenRouter: глобальная пауза ещё {remaining:.0f} сек.",
                action="global_pause",
                retry_after=remaining,
            )
        logger.info("OpenRouter: ждём окончания общей паузы %.0f сек.", remaining)
        await asyncio.sleep(remaining)

    @staticmethod
    def _classify(exc: BaseException) -> tuple[str, int | None, float | None, str]:
        status, headers, body, raw_text = _response_parts(exc)
        message = _error_message(body, raw_text)
        lowered = message.lower()
        error = body.get("error") if isinstance(body, Mapping) else None
        metadata = error.get("metadata", {}) if isinstance(error, Mapping) else {}
        source = metadata.get("limit_source") if isinstance(metadata, Mapping) else None
        retry_after = _retry_after(headers, time.time())

        if status == 401:
            return "key", status, retry_after, "401 unauthorized key"
        if status in (402, 403):
            if source in KEY_LIMIT_SOURCES:
                return "key", status, retry_after, f"key limit: {source}"
            if source in TRANSIENT_BUDGET_SOURCES:
                return "global", status, retry_after, f"temporary account budget: {source}"
            if source in ACCOUNT_BLOCKED_SOURCES:
                return "account", status, retry_after, f"account blocked: {source}"
            if status == 402 and retry_after is not None:
                return "global", status, retry_after, "402 with Retry-After"
            if status == 402:
                return "account", status, retry_after, "402 account/billing limit"
            if any(marker in lowered for marker in MODEL_RESTRICTED_MARKERS):
                return "model", status, retry_after, "model restricted"
            return "pair", status, retry_after, "403 forbidden for this model/key pair"
        if status == 429:
            if any(name in headers for name in PLATFORM_RATE_HEADERS):
                return "global", status, retry_after, "OpenRouter platform rate limit"
            return "model", status, retry_after, "upstream model/provider rate limit"
        if status == 404 and any(marker in lowered for marker in MODEL_MISSING_MARKERS):
            return "model", status, retry_after, "model endpoint unavailable"
        if status == 400 and any(marker in lowered for marker in MODEL_UNSUPPORTED_MARKERS):
            return "model", status, retry_after, "request unsupported by model"
        return "next_model", status, retry_after, f"HTTP {status or 'unknown'}"

    async def invoke(
        self,
        cfg: Mapping[str, Any],
        keys: list[str],
        *,
        task: str,
        workload: str,
        call: Callable[[str, str], Awaitable[Any]],
        parse: Callable[[Any], T],
    ) -> tuple[str, T]:
        """Try catalog-approved model/key pairs and return first parsed response.

        Если OpenRouter просит подождать недолго (<= pause_max_wait_seconds), один раз
        пережидаем паузу и повторяем, вместо того чтобы сразу сдаваться.
        """
        if not keys:
            raise OpenRouterFailure("OPENROUTER_API_KEYS не заданы", action="key")
        base_url = self._base_url(cfg)
        max_wait = max(float(cfg.get("pause_max_wait_seconds", 90)), 0.0)
        waits_left = max(int(cfg.get("pause_retries", 1)), 0)
        while True:
            try:
                await self._await_pause(base_url, max_wait)
                return await self._invoke_once(cfg, keys, task=task, workload=workload, call=call, parse=parse)
            except OpenRouterFailure as failure:
                waitable = (
                    failure.action == "global_pause"
                    and failure.retry_after is not None
                    and failure.retry_after <= max_wait
                )
                if not waitable or waits_left <= 0:
                    raise
                waits_left -= 1
                logger.warning(
                    "OpenRouter [%s]: пауза %.0f сек. — ждём и повторяем (осталось повторов: %d)",
                    workload, failure.retry_after, waits_left,
                )
                await asyncio.sleep(failure.retry_after or 0.0)

    async def _invoke_once(
        self,
        cfg: Mapping[str, Any],
        keys: list[str],
        *,
        task: str,
        workload: str,
        call: Callable[[str, str], Awaitable[Any]],
        parse: Callable[[Any], T],
    ) -> tuple[str, T]:
        base_url = self._base_url(cfg)

        key_indices = self._active_keys(base_url, keys)
        if not key_indices:
            raise OpenRouterFailure("Все OpenRouter API-ключи временно отключены", action="key")

        # Free-model daily quota is an account-level pool; checking more keys does not
        # create extra allowance. Query it once using the first active key.
        # requests блокирующий: выносим в поток, чтобы не замораживать цикл событий.
        quota_remaining = await asyncio.to_thread(
            self._quota_remaining,
            base_url,
            keys[key_indices[0]],
            max(int(cfg.get("quota_cache_seconds", 30)), 1),
            float(cfg.get("timeout_seconds", 60)),
        )
        if quota_remaining is not None and quota_remaining <= 0:
            raise OpenRouterFailure("Дневная квота бесплатных моделей OpenRouter исчерпана", action="account")

        models = await asyncio.to_thread(self.candidates, cfg, keys, task=task)
        if not models:
            raise OpenRouterFailure(f"Не найдено бесплатных OpenRouter-моделей для задачи {task}")

        limited_models = 0
        max_limited = max(int(cfg.get("max_upstream_limited_models", 2)), 1)
        timeout_quarantine = max(float(cfg.get("upstream_quarantine_seconds", 60)), 1.0)
        for model in models:
            model_failed_for_all_keys = 0
            for key_index in self._active_keys(base_url, keys):
                key = keys[key_index]
                key_id = self._key_id(key)
                pair_id = (base_url, model, key_id)
                if self._pair_quarantine.get(pair_id, 0) > time.monotonic():
                    continue
                try:
                    raw = await call(model, key)
                except Exception as exc:
                    action, status, retry_after, reason = self._classify(exc)
                    logger.warning(
                        "OpenRouter [%s]: модель=%s, key#%d/%d, HTTP=%s, решение=%s (%s): %s",
                        workload, model, key_index + 1, len(keys), status, action, reason,
                        str(exc)[:350],
                    )
                    if action == "key":
                        self._key_quarantine[key_id] = time.monotonic() + max(retry_after or 3600.0, 60.0)
                        self._quota_cache.pop((base_url, key_id), None)
                        continue
                    if action == "pair":
                        self._pair_quarantine[pair_id] = time.monotonic() + max(retry_after or 600.0, 60.0)
                        model_failed_for_all_keys += 1
                        continue
                    if action == "model":
                        wait = max(retry_after or (timeout_quarantine if status == 429 else 600.0), 1.0)
                        self._model_quarantine[(base_url, model)] = time.monotonic() + wait
                        if status == 429:
                            limited_models += 1
                            if limited_models >= max_limited:
                                pause = max(float(cfg.get("rate_pause_seconds", 60)), retry_after or 0.0)
                                self._pause_until[base_url] = time.monotonic() + pause
                                raise OpenRouterFailure(
                                    f"Несколько бесплатных моделей получили upstream 429; пауза {pause:.0f} сек.",
                                    action="global_pause",
                                    retry_after=pause,
                                ) from exc
                        break  # следующая модель с тем же первым рабочим ключом
                    if action == "global":
                        pause = max(retry_after or float(cfg.get("rate_pause_seconds", 60)), 1.0)
                        self._pause_until[base_url] = time.monotonic() + pause
                        raise OpenRouterFailure(
                            f"OpenRouter platform rate limit; пауза {pause:.0f} сек.",
                            action="global_pause",
                            retry_after=pause,
                        ) from exc
                    if action == "account":
                        pause = max(retry_after or float(cfg.get("account_pause_seconds", 3600)), 60.0)
                        self._pause_until[base_url] = time.monotonic() + pause
                        raise OpenRouterFailure(
                            f"OpenRouter account limit: {reason}", action="account", retry_after=pause
                        ) from exc
                    # Timeout, transport/5xx, malformed request: don't spray it across every key.
                    break

                try:
                    # Оборванный ответ нельзя разбирать: json_repair превращает огрызок JSON в «валидный»
                    # объект с потерянными полями (например, без найденных нарушений в AI Visual QA).
                    if _is_truncated(raw):
                        raise TruncatedResponse("ответ оборван по лимиту токенов (finish_reason=length)")
                    parsed = parse(raw)
                except Exception as parse_exc:
                    logger.warning(
                        "OpenRouter [%s]: модель %s вернула ответ, не прошедший разбор (%s: %s); следующая модель.",
                        workload, model, type(parse_exc).__name__, str(parse_exc)[:120],
                    )
                    self._model_quarantine[(base_url, model)] = time.monotonic() + 60.0
                    break

                # Count successful completions locally only for quota estimates when /key
                # cannot be read; provider's value is refreshed on the next TTL expiry.
                self._quota_cache.pop((base_url, key_id), None)
                logger.info(
                    "OpenRouter [%s]: успешно: model=%s, key#%d, key=%s",
                    workload, model, key_index + 1, mask_secret(key, prefix=5, suffix=4),
                )
                return model, parsed

            else:
                # Exhausted key-specific/403 pair attempts for this model.
                if model_failed_for_all_keys >= len(keys):
                    self._model_quarantine[(base_url, model)] = time.monotonic() + 600.0

        raise OpenRouterFailure(f"Все допустимые бесплатные модели не дали ответа ({workload})")

    def reset(self) -> None:
        """Reset process state; intended for isolated unit tests."""
        self._catalogs.clear()
        self._key_quarantine.clear()
        self._model_quarantine.clear()
        self._pair_quarantine.clear()
        self._quota_cache.clear()
        self._pause_until.clear()


OPENROUTER_RUNTIME = OpenRouterRuntime()


async def invoke_openrouter(
    cfg: Mapping[str, Any],
    keys: list[str],
    *,
    task: str,
    workload: str,
    call: Callable[[str, str], Awaitable[Any]],
    parse: Callable[[Any], T],
) -> tuple[str, T]:
    return await OPENROUTER_RUNTIME.invoke(
        cfg, keys, task=task, workload=workload, call=call, parse=parse
    )


def list_openrouter_models(cfg: Mapping[str, Any], keys: list[str], *, task: str = "text") -> list[str]:
    return OPENROUTER_RUNTIME.candidates(cfg, keys, task=task)
