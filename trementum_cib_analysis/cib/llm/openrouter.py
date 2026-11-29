"""OpenRouter: каталог бесплатных моделей (fail-closed фильтр), ротация ключей, карантин моделей и ключей.

Правила бесплатности (любое сомнение = модель НЕ бесплатная и не используется, чтобы случайно не потратить деньги):
  * id заканчивается на «:free» И все цены в pricing равны ровно нулю (отрицательные, пустые, нечисловые значения не годятся:
    у роутеров в каталоге встречается цена "-1", которая «меньше нуля», но означает «цена не фиксирована»);
  * то же для всех записей pricing.overrides (скидки/надбавки по времени и по размеру промпта);
  * модель обязана принимать запросы через /chat/completions (у «:batch»-вариантов другой набор endpoints);
  * вход и выход должны включать текст; контекст не меньше LLM_MIN_CONTEXT;
  * приоритетная модель из LLM_MODELS проходит тот же фильтр: платную модель нельзя «закрепить» по ошибке.
Ключ в запросе каталога не отправляется (каталог публичный). Для отказов API сначала проверяются
все доступные ключи текущей модели, затем при необходимости выбирается следующая модель.
Важно: перебор ключей не увеличивает общую квоту OpenRouter (например, free-models-per-day).
"""
from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable

from ..env_config import ConfigError, LLMEnvConfig, load_llm_env_config
from .backends import BackendError, ChatBackend, OpenAICompatibleBackend, QuotaExhausted, register_backend

CHAT_ENDPOINT = "/api/v1/chat/completions"
FREE_SUFFIX = ":free"


@dataclass(frozen=True, slots=True)
class ModelInfo:
    id: str
    context_length: int
    reasoning_mandatory: bool
    structured_outputs: bool        # поддерживает json_schema
    response_format: bool           # поддерживает хотя бы json_object


def _is_zero(value) -> bool:
    """True только для настоящего нуля. None, пустая строка, bool, нечисло, бесконечность и отрицательные значения дают False."""
    if value is None or isinstance(value, bool):
        return False
    try:
        x = float(str(value).strip())
    except ValueError:
        return False
    return math.isfinite(x) and x == 0.0


def _all_prices_zero(pricing) -> bool:
    if not isinstance(pricing, dict) or not _is_zero(pricing.get("prompt")) or not _is_zero(pricing.get("completion")):
        return False
    for key, value in pricing.items():
        if key == "overrides":
            if not isinstance(value, list):
                return False
            for item in value:
                if not isinstance(item, dict):
                    return False
                for k, v in item.items():
                    if k in ("prompt", "completion") or k.startswith(("input_", "output_", "image", "audio", "request", "web_search", "internal_reasoning")):
                        if not _is_zero(v):
                            return False
            continue
        if not _is_zero(value):
            return False                      # любая другая цена (image, web_search, internal_reasoning, ...) обязана быть нулевой
    return True


def _to_info(m: dict, min_context: int) -> ModelInfo | None:
    mid = m.get("id")
    if not isinstance(mid, str) or not mid.endswith(FREE_SUFFIX) or not _all_prices_zero(m.get("pricing")):
        return None
    endpoints = m.get("endpoints")
    if isinstance(endpoints, list) and CHAT_ENDPOINT not in endpoints:
        return None                           # например, «:batch» с единственным endpoint /batches
    arch = m.get("architecture") or {}
    for side in ("input_modalities", "output_modalities"):
        mods = arch.get(side)
        if mods is not None and "text" not in mods:
            return None
    ctx = m.get("context_length")
    if isinstance(ctx, bool) or not isinstance(ctx, int) or ctx < min_context:
        return None
    params = m.get("supported_parameters") or []
    reasoning = m.get("reasoning") or {}
    return ModelInfo(mid, ctx, bool(reasoning.get("mandatory")), "structured_outputs" in params, "response_format" in params or "structured_outputs" in params)


def select_free_models(catalog: list[dict], *, pinned: tuple[str, ...] = (), blocklist: tuple[str, ...] = (), min_context: int = 8000) -> list[ModelInfo]:
    """Бесплатные модели после fail-closed фильтра. Сначала приоритетные (в заданном порядке), затем остальные:
    без обязательного «размышления» (оно съедает max_tokens), с поддержкой structured outputs, с большим контекстом."""
    block = set(blocklist)
    found = {i.id: i for i in (_to_info(m, min_context) for m in catalog if isinstance(m, dict)) if i is not None and i.id not in block}
    first = [found[p] for p in pinned if p in found]
    rest = sorted((i for i in found.values() if i.id not in set(pinned)), key=lambda i: (i.reasoning_mandatory, not i.structured_outputs, -i.context_length, i.id))
    return first + rest


def fetch_catalog(base_url: str, timeout: float) -> list[dict]:
    """Публичный каталог моделей. Заголовок Authorization НЕ отправляется."""
    req = urllib.request.Request(base_url.rstrip("/") + "/models", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError, json.JSONDecodeError) as exc:
        raise BackendError(f"model catalog unavailable: {type(exc).__name__}: {exc}", retryable=True) from exc
    items = data.get("data") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise BackendError("model catalog has unexpected shape", retryable=True)
    return items


@register_backend("openrouter")
class OpenRouterBackend(ChatBackend):
    """Перебирает бесплатные модели, ключи берёт из .env. Транспорт - OpenAICompatibleBackend (одна реализация HTTP на весь пакет)."""

    def __init__(self, env: LLMEnvConfig, spec: dict | None = None, *, catalog_fetcher: Callable[[], list[dict]] | None = None,
                 clock: Callable[[], float] = time.monotonic):
        super().__init__(60.0 / env.max_rpm)
        self.env, self.spec, self.clock = env, spec or {}, clock
        self._fetch = catalog_fetcher or (lambda: fetch_catalog(env.base_url, env.timeout_seconds))
        self._models: list[ModelInfo] = []
        self._loaded_at: float | None = None
        self._bad_key: dict[str, float] = {}               # ключ -> до какого момента отключён
        self._bad_model: dict[str, float] = {}             # модель -> до какого момента отключена
        self._bad_pair: dict[tuple[str, str], float] = {}  # (модель, ключ) -> до какого момента (403: закрыта для этого аккаунта)
        self._next_key = 0

    @classmethod
    def from_spec(cls, spec):
        try:
            return cls(load_llm_env_config(spec.get("env_file") or None), spec)
        except ConfigError as exc:                         # вызывающий код ловит BackendError и откатывается к правилам
            raise BackendError(str(exc), retryable=False) from None

    def cache_identity(self) -> dict:
        return {
            "backend": self.name,
            "base_url": self.env.base_url,
            "pinned_models": list(self.env.models),
            "blocked_models": list(self.env.models_blocklist),
            "min_context": self.env.min_context,
            "max_models_tried": self.env.max_models_tried,
            "reasoning_max_tokens": self.env.reasoning_max_tokens,
            "json_mode": self.spec.get("json_mode", "json_schema"),
        }

    # --- вспомогательное -------------------------------------------------------------------------------------------
    def _redact(self, text: str) -> str:
        for k in self.env.api_keys:
            text = text.replace(k, "***")
        return text

    def _catalog(self) -> list[ModelInfo]:
        now = self.clock()
        if self._loaded_at is None or now - self._loaded_at > self.env.catalog_ttl_seconds:
            self._models = select_free_models(self._fetch(), pinned=self.env.models, blocklist=self.env.models_blocklist, min_context=self.env.min_context)
            self._loaded_at = now
        if not self._models:
            raise BackendError("no free models passed the filter", retryable=False)
        return self._models

    def _alive(self, table: dict, key) -> bool:
        return table.get(key, 0.0) <= self.clock()

    def _key_order(self) -> list[str]:
        """Один раз выбирает стартовый ключ на весь вызов, не меняя ключ при fallback модели."""
        keys = list(self.env.api_keys)
        if not keys:
            return []
        start = self._next_key % len(keys)
        self._next_key += 1
        return keys[start:] + keys[:start]

    def _keys(self, model: str, key_order: list[str]) -> list[str]:
        """Оставляет ключи в исходном порядке, исключая карантин ключа и пары модель+ключ."""
        return [
            key for key in key_order
            if self._alive(self._bad_key, key) and self._alive(self._bad_pair, (model, key))
        ]

    def _request_gate(self, deadline: float) -> None:
        if self.clock() > deadline:
            raise BackendError("deadline exceeded before provider request", retryable=True)
        self._throttle()
        if self.clock() > deadline:
            raise BackendError("deadline exceeded while waiting for provider rate limit", retryable=True)

    def _backend(self, info: ModelInfo, key: str, deadline: float) -> OpenAICompatibleBackend:
        mode = self.spec.get("json_mode", "json_schema")
        if mode == "json_schema" and not info.structured_outputs:
            mode = "json_object" if info.response_format else "none"
        return OpenAICompatibleBackend(
            info.id,
            self.env.base_url,
            timeout_sec=self.env.timeout_seconds,
            json_mode=mode,
            api_key=key,
            request_gate=lambda: self._request_gate(deadline),
        )

    # --- основной вызов -------------------------------------------------------------------------------------------
    def chat(self, messages, *, temperature, max_tokens, json_schema=None):
        if not self.env.api_keys:
            raise BackendError("no API keys configured (LLM_API_KEYS / OPENROUTER_API_KEYS)", retryable=False)
        deadline = self.clock() + self.env.deadline_seconds
        errors: list[str] = []
        tried = 0
        key_order = self._key_order()
        quota_error: QuotaExhausted | None = None
        last_upstream_rate_limit: BackendError | None = None
        for info in self._catalog():
            if not self._alive(self._bad_model, info.id):
                continue
            if tried >= self.env.max_models_tried:
                break
            tried += 1
            budget = max(max_tokens, self.env.reasoning_max_tokens) if info.reasoning_mandatory else max_tokens
            upstream_rate_limit: BackendError | None = None
            platform_rate_limit: BackendError | None = None
            for key in self._keys(info.id, key_order):
                if self.clock() > deadline:
                    raise BackendError("deadline exceeded: " + self._redact(" | ".join(errors)), retryable=True)
                try:
                    return self._backend(info, key, deadline).chat(messages, temperature=temperature, max_tokens=budget, json_schema=json_schema)
                except QuotaExhausted as exc:
                    # Сначала проверяем остальные настроенные ключи для текущей модели.
                    # Если квота действительно общая для аккаунта, они тоже вернут этот ответ;
                    # после проверки ключей ниже вернём исходную ошибку без перебора моделей.
                    quota_error = quota_error or exc
                    errors.append(f"{info.id}: {self._redact(str(exc))}")
                    continue
                except BackendError as exc:
                    errors.append(f"{info.id}: {self._redact(str(exc))}")
                    now = self.clock()
                    if exc.status in (401, 402):            # ключ неверен или исчерпан: отключаем его и пробуем следующий
                        self._bad_key[key] = now + self.env.key_quarantine_seconds
                        continue
                    if exc.status == 403:                   # модель закрыта для этого аккаунта или региона
                        self._bad_pair[(info.id, key)] = now + self.env.model_quarantine_seconds
                        continue
                    if exc.status == 429:
                        # 429 сначала проверяется на каждом доступном ключе.
                        # Если ошибка пришла от upstream-провайдера, после перебора ключей
                        # переключимся на следующую модель. Platform-level 429 возвращаем
                        # вызывающему коду после перебора ключей, сохраняя Retry-After.
                        if exc.provider_code:
                            upstream_rate_limit = exc
                        else:
                            platform_rate_limit = exc
                        continue
                    else:
                        self._bad_model[info.id] = now + self.env.model_quarantine_seconds
                    break

            # free-models-per-day — общая квота, не зависящая от модели.
            # Все ключи уже проверены; повторять запросы к другим моделям бессмысленно.
            if quota_error is not None:
                raise QuotaExhausted(
                    "OpenRouter free-models-per-day quota exhausted for all available API keys: "
                    + self._redact(" | ".join(errors)),
                    retryable=False,
                    status=quota_error.status,
                    retry_after=quota_error.retry_after,
                ) from quota_error

            if platform_rate_limit is not None:
                # Platform-level 429: все ключи текущей модели уже проверены.
                # Не пробуем другие модели, так как лимит OpenRouter может быть общим.
                raise BackendError(
                    "OpenRouter rate limit returned for all available API keys: "
                    + self._redact(" | ".join(errors)),
                    retryable=True,
                    status=platform_rate_limit.status,
                    retry_after=platform_rate_limit.retry_after,
                    provider_code=platform_rate_limit.provider_code,
                ) from platform_rate_limit

            if upstream_rate_limit is not None:
                # Для upstream 429 смена модели полезнее повторного запроса к той же модели.
                self._bad_model[info.id] = self.clock() + self.env.rate_pause_seconds
                last_upstream_rate_limit = upstream_rate_limit
                continue

        if last_upstream_rate_limit is not None:
            raise BackendError(
                "all tried models were rate-limited by upstream providers: " + self._redact(" | ".join(errors)),
                retryable=True,
                status=last_upstream_rate_limit.status,
                retry_after=last_upstream_rate_limit.retry_after,
                provider_code=last_upstream_rate_limit.provider_code,
            ) from last_upstream_rate_limit
        raise BackendError("all models failed: " + (self._redact(" | ".join(errors)) or "no usable model or key"), retryable=True)
