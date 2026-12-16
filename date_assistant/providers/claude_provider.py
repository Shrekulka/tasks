# providers/claude_provider.py

import anthropic

from config.logger_config import get_logger
from interfaces.llm import LLMError, LLMInterface
from utils.retry import RetryPolicy, is_transient_error, retry_call

logger = get_logger(__name__)

_PROVIDER = "claude"
_TRANSIENT_TYPES = (anthropic.APIConnectionError, anthropic.APITimeoutError)


class ClaudeProvider(LLMInterface):
    """
    LLM-провайдер через Anthropic Claude API.

    Добавляет к SDK:
    - system prompt как отдельный параметр;
    - повторы с экспоненциальной задержкой и учётом Retry-After;
    - конвертацию исключений SDK в LLMError.

    Повторы SDK отключены (max_retries=0): ими управляет RetryPolicy,
    иначе число попыток перемножилось бы.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        timeout: float = 60.0,
        retry: RetryPolicy | None = None,
    ) -> None:
        if not api_key:
            raise LLMError("ANTHROPIC_API_KEY не задан. Добавьте ключ в .env.", provider=_PROVIDER)
        if timeout <= 0:
            raise ValueError("LLM_TIMEOUT должен быть больше нуля")

        self._model = model
        self._retry = retry or RetryPolicy()
        self._client = anthropic.Anthropic(api_key=api_key, max_retries=0, timeout=timeout)

    def get_model_name(self) -> str:
        return self._model

    def _send(self, prompt: str, system: str, max_tokens: int) -> str:
        extra = {"system": system} if system else {}
        message = self._client.messages.create(  # type: ignore[call-overload]  # system добавляется условно
            model=self._model,
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
            **extra,
        )

        text = "\n".join(block.text for block in message.content if getattr(block, "type", None) == "text").strip()
        if not text:
            raise LLMError("Claude вернул пустой текст", provider=_PROVIDER)
        return text

    def complete(self, prompt: str, system: str = "", max_tokens: int = 1024) -> str:
        try:
            text = retry_call(
                lambda: self._send(prompt, system, max_tokens),
                retryable=lambda exc: is_transient_error(exc, _TRANSIENT_TYPES),
                policy=self._retry,
            )
        except anthropic.AuthenticationError as exc:
            raise LLMError("Неверный ANTHROPIC_API_KEY", provider=_PROVIDER, original_error=exc) from exc
        except anthropic.APIError as exc:
            raise LLMError(f"Anthropic API ошибка: {exc}", provider=_PROVIDER, original_error=exc) from exc

        logger.debug("Claude ответ: %d символов", len(text))
        return text

    def close(self) -> None:
        self._client.close()
