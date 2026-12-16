# config/provider_registry.py
"""
Реестр LLM-провайдеров.

Чтобы добавить нового провайдера, нужно:
  1. написать класс с конструктором (api_key, model, timeout, retry[, base_url]);
  2. добавить секцию в config/settings.py;
  3. добавить ОДНУ запись в LLM_PROVIDER_REGISTRY ниже.

Фабричные функции больше не нужны: сборка аргументов универсальна
(раньше _create_claude/_create_openai/_create_deepseek были копиями друг друга).
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from config.settings import Config
    from interfaces.llm import LLMInterface


@dataclass(frozen=True)
class LLMProviderSpec:
    config_section: str  # атрибут Config: "anthropic" | "openai" | ...
    env_key: str  # имя переменной ключа — для сообщений об ошибках
    provider_class: str  # "пакет.модуль:Класс"; импорт ленивый

    def create(self, settings: Config) -> LLMInterface:
        module_name, _, class_name = self.provider_class.partition(":")
        provider_cls = getattr(importlib.import_module(module_name), class_name)

        # Провайдеры со сложной конфигурацией (несколько ключей, десятки параметров) сами
        # собираются из Config через from_config(); остальные получают стандартный набор аргументов.
        from_config = getattr(provider_cls, "from_config", None)
        if callable(from_config):
            return from_config(settings)

        section = getattr(settings, self.config_section)
        kwargs: dict[str, Any] = {
            "api_key": section.api_key,
            "model": section.model,
            "timeout": settings.llm.timeout,
            "retry": settings.llm.retry_policy(),
        }
        # base_url есть не у всех секций (например, у DeepSeek есть, у Anthropic нет).
        base_url = getattr(section, "base_url", None)
        if base_url:
            kwargs["base_url"] = base_url

        return provider_cls(**kwargs)


LLM_PROVIDER_REGISTRY: dict[str, LLMProviderSpec] = {
    "openrouter": LLMProviderSpec(
        "openrouter", "OPENROUTER_API_KEYS", "providers.openrouter_provider:OpenRouterProvider"
    ),
    "claude": LLMProviderSpec("anthropic", "ANTHROPIC_API_KEY", "providers.claude_provider:ClaudeProvider"),
    "openai": LLMProviderSpec("openai", "OPENAI_API_KEY", "providers.openai_provider:OpenAIProvider"),
    "deepseek": LLMProviderSpec("deepseek", "DEEPSEEK_API_KEY", "providers.deepseek_provider:DeepSeekProvider"),
}

LLM_PROVIDER_NAMES = tuple(LLM_PROVIDER_REGISTRY)
