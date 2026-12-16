# providers/openai_compatible.py

from typing import ClassVar

import openai
from openai.types.chat import ChatCompletionMessageParam

from interfaces.llm import LLMError, LLMInterface
from utils.retry import RetryPolicy, is_transient_error, retry_call

_TRANSIENT_TYPES = (openai.APIConnectionError, openai.APITimeoutError)


class OpenAICompatibleProvider(LLMInterface):
    """
    Общий адаптер для API, совместимых с OpenAI Chat Completions.

    Конкретный провайдер — это подкласс из двух строк:

        class MyProvider(OpenAICompatibleProvider):
            provider_name = "my"

    max_tokens_param:
        Новые модели OpenAI требуют ``max_completion_tokens`` (``max_tokens``
        они отклоняют), а большинство совместимых API (DeepSeek и др.)
        знают только ``max_tokens``. Имя параметра — атрибут класса.
    """

    provider_name: ClassVar[str] = "openai-compatible"
    max_tokens_param: ClassVar[str] = "max_tokens"

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout: float = 60.0,
        retry: RetryPolicy | None = None,
        base_url: str | None = None,
    ) -> None:
        if not api_key:
            raise LLMError("API key не задан", provider=self.provider_name)
        if timeout <= 0:
            raise ValueError("LLM_TIMEOUT должен быть больше нуля")

        self._model = model
        self._retry = retry or RetryPolicy()
        self._client = openai.OpenAI(api_key=api_key, base_url=base_url, timeout=timeout, max_retries=0)

    def get_model_name(self) -> str:
        return self._model

    def _request(self, messages: list[ChatCompletionMessageParam], max_tokens: int) -> str:
        response = self._client.chat.completions.create(  # type: ignore[call-overload]  # имя параметра токенов динамическое
            model=self._model,
            messages=messages,
            **{self.max_tokens_param: max_tokens},
        )

        if not response.choices:
            raise LLMError("Провайдер вернул пустой список ответов", provider=self.provider_name)

        content = response.choices[0].message.content
        if not isinstance(content, str) or not content.strip():
            raise LLMError("Провайдер вернул пустой текст", provider=self.provider_name)

        return content.strip()

    def complete(self, prompt: str, system: str = "", max_tokens: int = 1024) -> str:
        messages: list[ChatCompletionMessageParam] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        try:
            return retry_call(
                lambda: self._request(messages, max_tokens),
                retryable=lambda exc: is_transient_error(exc, _TRANSIENT_TYPES),
                policy=self._retry,
            )
        except openai.AuthenticationError as exc:
            raise LLMError("Ошибка авторизации API", provider=self.provider_name, original_error=exc) from exc
        except openai.OpenAIError as exc:
            raise LLMError(str(exc), provider=self.provider_name, original_error=exc) from exc

    def close(self) -> None:
        self._client.close()
