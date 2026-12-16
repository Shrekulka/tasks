# providers/openai_provider.py

from providers.openai_compatible import OpenAICompatibleProvider


class OpenAIProvider(OpenAICompatibleProvider):
    provider_name = "openai"
    max_tokens_param = "max_completion_tokens"
