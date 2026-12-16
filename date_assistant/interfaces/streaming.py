# interfaces/streaming.py

from abc import ABC, abstractmethod

from models.recommendation import StreamingAvailability


class StreamingInterface(ABC):
    """
    Абстрактный поиск на стриминговых сервисах.

    Ни Netflix, ни HBO не дают публичного API.
    Используем агрегатор Watchmode API (watchmode.com).

    Абстракция позволяет переключиться на другой источник
    (JustWatch, TMDB, RapidAPI), не трогая бизнес-логику.
    """

    @abstractmethod
    def find_show(self, title: str, platforms: list[str], year: int | None = None) -> StreamingAvailability:
        """
        Найти сериал на выбранных платформах.

        Args:
            title: название сериала.
            platforms: нормализованный список платформ.
            year: год выхода для уточнения поиска (None — неизвестен).

        Raises:
            StreamingError: ошибка внешнего сервиса.
        """
        ...

    def preflight(self, platforms: list[str]) -> None:
        """
        Проверить конфигурацию платформ ДО дорогих шагов (скрапинг, LLM).

        По умолчанию ничего не делает. Провайдеры с внешним каталогом
        переопределяют метод и бросают StreamingError.
        """
        return None


class StreamingError(Exception):
    """
    Ошибка стримингового провайдера.

    error_type   — машиночитаемый код: "auth", "quota", "timeout", "connection",
                   "server", "platform_unresolved", "unknown".
    retryable    — имеет ли смысл повторить запрос / использовать кэш.
    retry_after  — рекомендованная пауза в секундах (из Retry-After), если есть.
    fatal        — повтор с другим названием сериала бессмысленен
                   (неверный ключ, исчерпана квота, платформы не определены).
    """

    FATAL_TYPES = frozenset({"auth", "quota", "platform_unresolved"})

    def __init__(
        self,
        message: str,
        error_type: str = "unknown",
        retryable: bool = False,
        retry_after: float | None = None,
    ) -> None:
        self.error_type = error_type
        self.retryable = retryable
        self.retry_after = retry_after
        super().__init__(message)

    @property
    def fatal(self) -> bool:
        return self.error_type in self.FATAL_TYPES
