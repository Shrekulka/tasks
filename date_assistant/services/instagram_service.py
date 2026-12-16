# services/instagram_service.py

import re
from urllib.parse import urlsplit

from config.logger_config import get_logger
from interfaces.instagram import InstagramError, InstagramInterface
from models.profile import InstagramProfile

logger = get_logger(__name__)

_USERNAME_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")


class InstagramService:
    """
    Бизнес-логика работы с Instagram.

    ЗАЧЕМ СЕРВИС, ЕСЛИ ЕСТЬ ПРОВАЙДЕР?

    Провайдер = почтальон (доставляет данные)
    Сервис    = офис-менеджер (решает что с ними делать)

    Провайдер знает КАК скачать (HTTP, SDK).
    Сервис знает ЧТО делать: нормализовать, валидировать, логировать.

    DEPENDENCY INJECTION — получаем провайдер через __init__:

    ❌ Жёсткая зависимость:
        class InstagramService:
            def __init__(self):
                self._p = InstaloaderProvider()  # намертво!
                # В тестах нельзя подменить

    ✅ Dependency Injection:
        class InstagramService:
            def __init__(self, provider: InstagramInterface):
                self._p = provider  # любая реализация

        # Продакшен:
        service = InstagramService(InstaloaderProvider())
        # Тест:
        service = InstagramService(MockInstagramProvider())
    """

    def __init__(self, provider: InstagramInterface) -> None:
        self._provider = provider

    def get_profile(self, username: str) -> InstagramProfile:
        """
        Получить и нормализовать профиль Instagram.

        Нормализация обрабатывает все варианты ввода пользователя:
            "@natasha_travels"                → "natasha_travels"
            "https://instagram.com/natasha"   → "natasha"
            " Natasha.TRAVELS "              → "natasha.travels"
        """
        clean = self._normalize_username(username)
        self._validate_username(clean)

        logger.info("Получаем профиль @%s...", clean)
        try:
            profile = self._provider.fetch_profile(clean)
            logger.info(
                "@%s: %d постов, bio=%d символов",
                clean, len(profile.posts), len(profile.bio)
            )
            return profile
        except InstagramError:
            raise  # перебрасываем как есть — use_case обработает
        except Exception as e:
            logger.error("Неожиданная ошибка @%s: %s", clean, e)
            raise InstagramError(
                f"Неожиданная ошибка: {e}",
                username=clean, error_type="unexpected"
            ) from e

    @staticmethod
    def _normalize_username(value: str) -> str:
        """
        Нормализует Instagram username или URL профиля.

        Поддерживаемые варианты:

            username
            @username
            username/
            instagram.com/username
            www.instagram.com/username
            https://instagram.com/username/
            https://www.instagram.com/username/?igsh=123

        Query-параметры и fragments игнорируются.
        Ссылки на публикации вместо профиля отклоняются.
        """

        if not isinstance(value, str):
            raise ValueError("Username должен быть строкой")

        value = value.strip()

        if not value:
            return ""

        if value.startswith("@"):
            value = value[1:]

        looks_like_url = ("://" in value or value.lower().startswith(("instagram.com", "www.instagram.com")))

        if looks_like_url:
            url = (value if "://" in value else f"https://{value}")

            parsed = urlsplit(url)

            if parsed.scheme not in {"http", "https"}:
                raise ValueError("Недопустимая схема URL")

            host = (parsed.hostname or "").lower()

            if host not in {"instagram.com", "www.instagram.com", }:
                raise ValueError("Ссылка должна вести на instagram.com")

            parts = [part for part in parsed.path.split("/") if part]

            if len(parts) != 1:
                raise ValueError("Передайте ссылку именно на профиль Instagram")

            value = parts[0]

        else:
            value = value.rstrip("/")

        return value.strip().lower()

    @staticmethod
    def _validate_username(username: str) -> None:
        """
        Проверить корректность username по правилам Instagram.

        Правила Instagram:
        - 1-30 символов
        - Только буквы, цифры, точки, подчёркивания

        Raises:
            ValueError: если username некорректен
        """
        if not username:
            raise ValueError("Username не может быть пустым")
        if len(username) > 30:
            raise ValueError(
                f"Username слишком длинный: {len(username)} символов (макс. 30)"
            )
        if not _USERNAME_RE.fullmatch(username):
            raise ValueError(
                f"Некорректный username: {username!r}. "
                "Допустимы буквы, цифры, точки и подчёркивания."
            )
