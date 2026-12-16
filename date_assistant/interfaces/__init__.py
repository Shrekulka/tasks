# interfaces/__init__.py
# Удобные импорты: from interfaces import LLMInterface

from interfaces.instagram import InstagramError, InstagramInterface
from interfaces.llm import LLMError, LLMInterface, LLMResponseError
from interfaces.streaming import StreamingError, StreamingInterface

__all__ = [
    "InstagramError",
    "InstagramInterface",
    "LLMError",
    "LLMInterface",
    "LLMResponseError",
    "StreamingError",
    "StreamingInterface",
]
