"""Порт ChatBackend и адаптеры. Конвейер не знает, какая модель отвечает; провайдер выбирается в YAML.

- openai_compatible: Ollama (локально), Mistral, OpenRouter, vLLM и любой OpenAI-совместимый API.
  Только стандартная библиотека (urllib): без лишних зависимостей. Ключ берётся из переменной окружения, имя которой задано в конфиге.
- anthropic: через официальный SDK (опционально).
- fallback: роутер - при сбое одного провайдера запрос уходит следующему из цепочки.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Callable


class BackendError(Exception):
    """Нормализованная ошибка backend без привязки к конкретному провайдеру."""

    def __init__(
        self,
        message: str,
        retryable: bool = True,
        format_rejected: bool = False,
        status: int | None = None,
        retry_after: float | None = None,
        provider_code: str | None = None,
    ):
        super().__init__(message)
        self.retryable = bool(retryable)
        self.format_rejected = bool(format_rejected)
        self.status = status
        self.retry_after = max(0.0, float(retry_after)) if retry_after is not None else None
        self.provider_code = str(provider_code) if provider_code is not None else None


class QuotaExhausted(BackendError):
    """Исчерпана общая квота бесплатных запросов: смена API-ключа не помогает."""


@dataclass
class ChatResult:
    text: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    model: str = ""


BACKENDS: dict[str, type["ChatBackend"]] = {}


def register_backend(name: str):
    def deco(cls):
        cls.name = name
        BACKENDS[name] = cls
        return cls
    return deco


class ChatBackend(ABC):
    name = ""

    def cache_identity(self) -> dict:
        """Стабильная конфигурационная идентичность backend без секретов."""
        return {"backend": self.name or type(self).__name__}

    def __init__(self, min_interval_sec: float = 0.0):
        self.min_interval, self._last = float(min_interval_sec), 0.0

    def _throttle(self) -> None:
        """Ограничение частоты (бесплатные тарифы режут запросы): пауза между вызовами."""
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()

    @classmethod
    @abstractmethod
    def from_spec(cls, spec: dict) -> "ChatBackend": ...

    @abstractmethod
    def chat(self, messages: list[dict], *, temperature: float, max_tokens: int, json_schema: dict | None = None) -> ChatResult: ...


@register_backend("openai_compatible")
class OpenAICompatibleBackend(ChatBackend):
    def __init__(self, model: str, base_url: str, api_key_env: str = "", timeout_sec: float = 30, json_mode: str = "json_schema", min_interval_sec: float = 0.0,
                 api_key: str = "", extra_body: dict | None = None, request_gate: Callable[[], None] | None = None):
        super().__init__(min_interval_sec)
        if not model:
            raise BackendError("llm.model is not set", retryable=False)
        self.model, self.url = model, base_url.rstrip("/") + "/chat/completions"
        self.api_key_env, self.timeout, self.json_mode = api_key_env, float(timeout_sec), json_mode
        self.api_key, self.extra_body = api_key, dict(extra_body or {})
        self.request_gate = request_gate

    @classmethod
    def from_spec(cls, spec):
        return cls(spec.get("model", ""), spec.get("base_url", "http://localhost:11434/v1"), spec.get("api_key_env", ""),
                   spec.get("timeout_sec", 30), spec.get("json_mode", "json_schema"), spec.get("min_interval_sec", 0.0))

    @staticmethod
    def _retry_after(headers) -> float | None:
        """Читает Retry-After как число секунд или HTTP-date."""
        raw = headers.get("Retry-After") if headers is not None else None
        if not raw:
            return None
        try:
            return max(0.0, float(raw))
        except (TypeError, ValueError):
            try:
                parsed = parsedate_to_datetime(str(raw))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                return max(0.0, (parsed - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                return None

    @staticmethod
    def _is_format_rejection(message: str) -> bool:
        text = message.casefold()
        markers = (
            "response_format",
            "json_schema",
            "json_object",
            "structured output",
            "structured_outputs",
        )
        return any(marker in text for marker in markers)

    def cache_identity(self) -> dict:
        return {
            "backend": self.name,
            "model": self.model,
            "url": self.url,
            "json_mode": self.json_mode,
            "extra_body": self.extra_body,
        }

    def _post(self, payload: dict) -> dict:
        headers = {"Content-Type": "application/json"}
        key = self.api_key
        if not key and self.api_key_env:
            key = os.environ.get(self.api_key_env, "")
            if not key:
                raise BackendError(f"environment variable {self.api_key_env} is not set", retryable=False)
        if key:
            headers["Authorization"] = f"Bearer {key}"        # ключ нигде не логируется и не попадает в тексты ошибок
        req = urllib.request.Request(self.url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw_detail = exc.read().decode("utf-8", "replace")
            try:
                error_payload = json.loads(raw_detail)
            except json.JSONDecodeError:
                error_payload = {}

            error_obj = error_payload.get("error", {}) if isinstance(error_payload, dict) else {}
            if not isinstance(error_obj, dict):
                error_obj = {"message": str(error_obj)}
            metadata = error_obj.get("metadata", {})
            if not isinstance(metadata, dict):
                metadata = {}
            message = str(error_obj.get("message") or raw_detail or exc.reason)
            detail = message[:500]
            retry_after = self._retry_after(exc.headers)
            provider_code = metadata.get("provider_code")
            normalized_message = f"{message} {raw_detail}".casefold()

            # Эта квота OpenRouter относится к бесплатным запросам в целом,
            # а не к конкретному API-ключу или отдельной модели.
            if exc.code == 429 and "free-models-per-day" in normalized_message:
                raise QuotaExhausted(
                    f"HTTP 429: OpenRouter free-models-per-day quota exhausted ({detail})",
                    retryable=False,
                    status=429,
                    retry_after=retry_after,
                ) from exc

            if exc.code in (400, 422):
                format_rejected = self._is_format_rejection(normalized_message)
                raise BackendError(
                    f"HTTP {exc.code}: {detail}",
                    retryable=False,
                    format_rejected=format_rejected,
                    status=exc.code,
                ) from exc

            raise BackendError(
                f"HTTP {exc.code}: {detail}",
                retryable=exc.code in (408, 409, 425, 429) or exc.code >= 500,
                status=exc.code,
                retry_after=retry_after,
                provider_code=provider_code,
            ) from exc
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            raise BackendError(f"transport error: {exc}", retryable=True) from exc
        except json.JSONDecodeError as exc:
            raise BackendError(f"server returned invalid JSON: {exc}", retryable=False) from exc

    def chat(self, messages, *, temperature, max_tokens, json_schema=None):
        formats: list[dict | None] = []
        if self.json_mode == "json_schema" and json_schema:
            formats.append({"type": "json_schema", "json_schema": {"name": "post_label", "schema": json_schema, "strict": True}})
        if self.json_mode in ("json_schema", "json_object"):
            formats.append({"type": "json_object"})
        formats.append(None)                                   # постепенная деградация: схема -> json_object -> без формата
        last: BackendError | None = None
        body = None
        for fmt in formats:
            if self.request_gate is not None:
                self.request_gate()
            else:
                self._throttle()
            payload = {**self.extra_body, "model": self.model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
            if fmt:
                payload["response_format"] = fmt
            try:
                body = self._post(payload)
                break
            except BackendError as exc:
                if exc.format_rejected and fmt is not None:
                    last = exc
                    continue
                raise
        if body is None:
            raise last or BackendError("no response", retryable=False)
        try:
            text = body["choices"][0]["message"].get("content") or ""
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise BackendError(f"unexpected response shape: {exc}", retryable=False) from exc
        if not text.strip():                                   # модель ответила пустотой (часто: лимит токенов съело «размышление»)
            raise BackendError(f"empty reply from model {body.get('model', self.model)}", retryable=True)
        usage = body.get("usage") or {}
        return ChatResult(text, usage.get("prompt_tokens"), usage.get("completion_tokens"), body.get("model", self.model))


@register_backend("anthropic")
class AnthropicBackend(ChatBackend):
    """Через официальный SDK (пакет anthropic ставится отдельно)."""
    RETRYABLE = {"RateLimitError", "APIConnectionError", "APITimeoutError", "InternalServerError", "OverloadedError"}

    def __init__(self, model: str, api_key_env: str = "ANTHROPIC_API_KEY", min_interval_sec: float = 0.0, timeout_sec: float = 30):
        super().__init__(min_interval_sec)
        self.model, self.api_key_env, self.timeout = model, api_key_env or "ANTHROPIC_API_KEY", timeout_sec

    @classmethod
    def from_spec(cls, spec):
        return cls(spec.get("model", ""), spec.get("api_key_env", "ANTHROPIC_API_KEY"), spec.get("min_interval_sec", 0.0), spec.get("timeout_sec", 30))

    def cache_identity(self) -> dict:
        return {"backend": self.name, "model": self.model}

    def chat(self, messages, *, temperature, max_tokens, json_schema=None):
        key = os.environ.get(self.api_key_env, "")
        if not key or not self.model:
            raise BackendError(f"{self.api_key_env} or llm.model is not set", retryable=False)
        try:
            import anthropic
        except ImportError as exc:
            raise BackendError("package 'anthropic' is not installed", retryable=False) from exc
        self._throttle()
        system = "\n".join(m["content"] for m in messages if m["role"] == "system")
        chat = [m for m in messages if m["role"] != "system"]
        try:
            msg = anthropic.Anthropic(api_key=key, timeout=self.timeout).messages.create(
                model=self.model, max_tokens=max_tokens, temperature=temperature, system=system, messages=chat)
        except Exception as exc:  # noqa: BLE001 - SDK бросает разные типы; классифицируем по имени
            raise BackendError(f"{type(exc).__name__}: {exc}", retryable=type(exc).__name__ in self.RETRYABLE) from exc
        text = "".join(getattr(b, "text", "") for b in msg.content)
        return ChatResult(text, getattr(msg.usage, "input_tokens", None), getattr(msg.usage, "output_tokens", None), self.model)


class FallbackBackend(ChatBackend):
    """Роутер: пробует провайдеров по очереди; сбой одного не останавливает разметку."""
    name = "fallback"

    def __init__(self, chain: list[ChatBackend]):
        super().__init__(0.0)
        self.chain = chain

    @classmethod
    def from_spec(cls, spec):
        base = {k: v for k, v in spec.items() if k not in ("chain", "backend")}
        chain = [build_backend({**base, **c}) for c in spec.get("chain", [])]
        if not chain:
            raise BackendError("llm.chain is empty for backend=fallback", retryable=False)
        return cls(chain)

    def cache_identity(self) -> dict:
        return {"backend": self.name, "chain": [backend.cache_identity() for backend in self.chain]}

    def chat(self, messages, *, temperature, max_tokens, json_schema=None):
        errors = []
        quota_error = None
        for backend in self.chain:
            try:
                return backend.chat(messages, temperature=temperature, max_tokens=max_tokens, json_schema=json_schema)
            except QuotaExhausted as exc:
                quota_error = quota_error or exc
                errors.append(f"{backend.name}: {exc}")
            except BackendError as exc:
                errors.append(f"{backend.name}: {exc}")
        if quota_error is not None:
            raise QuotaExhausted(
                "all fallback providers failed; free-model quota was exhausted: " + " | ".join(errors),
                retryable=False,
                status=quota_error.status,
                retry_after=quota_error.retry_after,
            ) from quota_error
        raise BackendError("all providers failed: " + " | ".join(errors), retryable=True)


def build_backend(spec: dict) -> ChatBackend:
    name = spec.get("backend", "openai_compatible")
    if name == "fallback":
        return FallbackBackend.from_spec(spec)
    if name not in BACKENDS:
        raise BackendError(f"unknown llm.backend {name!r}; available: {sorted(BACKENDS) + ['fallback']}", retryable=False)
    return BACKENDS[name].from_spec(spec)
