# use_cases/analyze_profile.py

from config.logger_config import get_logger
from models.recommendation import FinalRecommendation
from services.instagram_service import InstagramService
from services.recommendation_service import RecommendationService
from services.streaming_service import StreamingService

logger = get_logger(__name__)


class AnalyzeProfileUseCase:
    """
    Сценарий анализа Instagram-профиля.

    Зависимости приходят извне.

    Класс не создаёт провайдеры.
    Класс не знает о CLI.
    Класс не занимается отображением результата.
    """

    def __init__(self, ig_service: InstagramService, rec_service: RecommendationService,
                 str_service: StreamingService, ) -> None:
        self._ig = ig_service
        self._rec = rec_service
        self._str = str_service

    def execute(self, username: str, ) -> FinalRecommendation:
        logger.info("Начинаем анализ профиля @%s", username, )

        # -----------------------------------
        # Этап 1. Instagram
        # -----------------------------------

        profile = self._ig.get_profile(username)

        logger.info("Instagram: posts=%d, hashtags=%d", len(profile.posts), len(profile.hashtags_used), )

        # -----------------------------------
        # Этап 2. Анализ интересов
        # -----------------------------------

        interests = self._rec.analyze_interests(profile)

        logger.info("Интересы определены: %s", ", ".join(interests.topics[:4]), )

        # -----------------------------------
        # Этап 3. Рекомендация сериала
        # -----------------------------------

        show = self._rec.recommend_show(interests)

        logger.info("Рекомендован сериал: %s", show.title, )

        # -----------------------------------
        # Этап 4. Доступность
        # -----------------------------------

        streaming_result = (self._str.find_show_availability(show))

        # -----------------------------------
        # Формирование результата
        # -----------------------------------

        return FinalRecommendation(
            username=profile.username,
            interests=interests,
            show=show,
            streaming=streaming_result,
            model_name=self._rec.model_name,
        )
