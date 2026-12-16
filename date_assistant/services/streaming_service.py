# services/streaming_service.py

from config.logger_config import get_logger
from interfaces.streaming import StreamingError, StreamingInterface
from models.recommendation import (
    AvailabilityStatus,
    ShowRecommendation,
    StreamingAvailability,
    StreamingSearchResult,
)
from utils.platforms import normalize_platforms

logger = get_logger(__name__)


class StreamingService:
    """
    Сервис поиска сериала и его альтернатив.

    Не отвечает за HTTP и не знает деталей Watchmode — работает через StreamingInterface.
    """

    def __init__(self, provider: StreamingInterface, platforms: list[str]) -> None:
        self._provider = provider
        self._platforms = normalize_platforms(platforms)

        if not self._platforms:
            raise ValueError("Необходимо указать хотя бы одну платформу")

    def find_show_availability(self, show: ShowRecommendation) -> StreamingSearchResult:
        """
        Проверить основную рекомендацию и альтернативы по порядку.

        Останавливается на первом доступном варианте. Если сбой «фатальный»
        (неверный ключ, исчерпана квота, платформы не определены), остальные
        названия не проверяются — это только тратило бы запросы.
        Оригинальный ShowRecommendation не изменяется.
        """
        titles = self._unique_titles([show.title, *show.alternatives])
        attempts: list[StreamingAvailability] = []

        logger.info("Проверяем '%s' на: %s", show.title, ", ".join(self._platforms))

        for index, title in enumerate(titles):
            # Год относится только к основной рекомендации.
            result, fatal = self._try_find(title=title, year=show.year if index == 0 else None)
            attempts.append(result)

            if result.status is AvailabilityStatus.AVAILABLE:
                logger.info("Найден доступный вариант: %s", title)
                return StreamingSearchResult(
                    requested_title=show.title,
                    status=AvailabilityStatus.AVAILABLE,
                    selected_title=title,
                    selected_availability=result,
                    attempts=attempts,
                )

            if fatal:
                logger.warning("Фатальная ошибка проверки, остальные названия пропущены: %s", result.error_message)
                break

        has_unknown = any(result.status is AvailabilityStatus.UNKNOWN for result in attempts)
        return StreamingSearchResult(
            requested_title=show.title,
            status=AvailabilityStatus.UNKNOWN if has_unknown else AvailabilityStatus.NOT_AVAILABLE,
            attempts=attempts,
        )

    @staticmethod
    def _unique_titles(titles: list[str]) -> list[str]:
        """Дубликаты без учёта регистра: «The Bear» и «the bear» — один запрос."""
        seen: dict[str, str] = {}
        for title in titles:
            seen.setdefault(title.strip().casefold(), title.strip())
        return [title for key, title in seen.items() if key]

    def _try_find(self, title: str, year: int | None = None) -> tuple[StreamingAvailability, bool]:
        """Вернуть (результат, фатальна_ли_ошибка). Сбой API — это UNKNOWN, а не «не найдено»."""
        try:
            return self._provider.find_show(title=title, platforms=self._platforms, year=year), False

        except StreamingError as exc:
            logger.warning("Ошибка проверки '%s': %s", title, exc)
            return (
                StreamingAvailability(
                    title=title,
                    status=AvailabilityStatus.UNKNOWN,
                    requested_platforms=self._platforms.copy(),
                    error_message=str(exc),
                ),
                exc.fatal,
            )
