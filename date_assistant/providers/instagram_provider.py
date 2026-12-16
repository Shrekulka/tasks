# providers/instagram_provider.py

import re
import time
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from config.logger_config import get_logger
from interfaces.instagram import InstagramError, InstagramInterface
from models.fixtures import InstagramProfileFixture
from models.profile import InstagramPost, InstagramProfile

logger = get_logger(__name__)


class InstaloaderInstagramProvider(InstagramInterface):
    """
    Реальный Instagram-провайдер на базе Instaloader.

    Ответственность:
    - лениво инициализировать Instaloader;
    - получать публичный профиль;
    - собирать ограниченное количество публикаций;
    - извлекать хэштеги;
    - соблюдать настроенную задержку между публикациями;
    - классифицировать ошибки Instaloader;
    - преобразовывать внешние ошибки в InstagramError.

    Внешние зависимости:
    - Instaloader;
    - Instagram.

    Параметры:
        max_posts:
            Максимальное количество загружаемых публикаций.

        request_delay:
            Задержка между обработкой публикаций в секундах.

        loader:
            Необязательный экземпляр Instaloader.
            Предназначен преимущественно для тестирования.
    """

    def __init__(
            self,
            max_posts: int = 20,
            request_delay: float = 2.0,
            loader: Any | None = None,
            request_timeout: float = 30.0,
    ) -> None:
        if isinstance(max_posts, bool) or not isinstance(max_posts, int):
            raise ValueError("max_posts должен быть целым числом")

        if max_posts < 1:
            raise ValueError("max_posts должен быть больше нуля")

        if isinstance(request_delay, bool) or not isinstance(request_delay, (int, float)):
            raise ValueError("request_delay должен быть числом")

        if request_delay < 0:
            raise ValueError("request_delay не может быть отрицательным")

        if isinstance(request_timeout, bool) or not isinstance(request_timeout, (int, float)) or request_timeout <= 0:
            raise ValueError("request_timeout должен быть положительным числом")

        self._max_posts = max_posts
        self._request_delay = float(request_delay)
        self._request_timeout = float(request_timeout)

        self._loader = loader
        self._instaloader_module: Any = None

    def _get_instaloader(self) -> Any:
        """
        Лениво импортировать библиотеку Instaloader.

        Импорт выполняется только при реальном обращении
        к Instagram-провайдеру.

        Это позволяет импортировать остальные модули приложения,
        даже если Instaloader ещё не установлен.
        """

        if self._instaloader_module is not None:
            return self._instaloader_module

        try:
            import instaloader

        except ImportError as exc:
            logger.exception("Не удалось импортировать библиотеку Instaloader")

            raise InstagramError(
                "Библиотека Instaloader не установлена. "
                "Установите её командой: "
                "pip install instaloader",
                error_type="missing_dependency",
            ) from exc

        self._instaloader_module = instaloader

        return self._instaloader_module

    def _get_loader(self) -> Any:
        """
        Создать и вернуть экземпляр Instaloader.

        Экземпляр создаётся только один раз и переиспользуется
        при последующих запросах в рамках жизненного цикла
        провайдера.
        """

        if self._loader is not None:
            return self._loader

        instaloader = self._get_instaloader()

        try:
            self._loader = instaloader.Instaloader(
                sleep=True,
                quiet=True,
                download_pictures=False,
                download_videos=False,
                download_video_thumbnails=False,
                download_geotags=False,
                download_comments=False,
                save_metadata=False,
                request_timeout=self._request_timeout,
            )

            logger.debug("Instaloader успешно инициализирован")

        except Exception as exc:
            logger.exception("Ошибка инициализации Instaloader")

            raise InstagramError(
                f"Не удалось инициализировать Instaloader: {exc}",
                error_type="initialization_failed",
            ) from exc

        return self._loader

    @staticmethod
    def _get_exception_types(instaloader: Any, *exception_names: str, ) -> tuple[type[Exception], ...]:
        """
        Получить существующие классы исключений Instaloader.

        Некоторые исключения могут отсутствовать в отдельных
        версиях библиотеки.

        Поэтому не обращаемся к ним напрямую через атрибуты:
        это предотвращает AttributeError при несовпадении версий.
        """

        exceptions_module = getattr(instaloader, "exceptions", None, )

        if exceptions_module is None:
            return ()

        result = []

        for name in exception_names:
            exception_class = getattr(exceptions_module, name, None, )

            if (isinstance(exception_class, type) and issubclass(exception_class, Exception)):
                result.append(exception_class)

        return tuple(result)

    def _build_instagram_error(self, exc: Exception, username: str, operation: str,
                               instaloader: Any, ) -> InstagramError:
        """
        Преобразовать исключение Instaloader в InstagramError.

        Каждый известный тип ошибки получает отдельный error_type.

        Неизвестные ошибки не маскируются под отсутствие профиля
        или приватность аккаунта.
        """

        if isinstance(
                exc,
                self._get_exception_types(
                    instaloader,
                    "ProfileNotExistsException",
                    "QueryReturnedNotFoundException",
                ),
        ):
            return InstagramError(f"Профиль @{username} не найден.", username=username, error_type="not_found", )

        if isinstance(
                exc,
                self._get_exception_types(
                    instaloader,
                    "PrivateProfileNotFollowedException",
                    "PrivateProfileException",
                ),
        ):
            return InstagramError(
                f"Профиль @{username} приватный "
                "или недоступен для просмотра.",
                username=username,
                error_type="private",
            )

        if isinstance(exc, self._get_exception_types(instaloader, "LoginRequiredException", ), ):
            return InstagramError(
                "Instagram требует авторизацию для получения "
                f"данных профиля @{username}.",
                username=username,
                error_type="authentication_required",
            )

        if isinstance(exc, self._get_exception_types(instaloader, "TooManyRequestsException", ), ):
            return InstagramError(
                "Instagram ограничил количество запросов. "
                "Попробуйте повторить операцию позже.",
                username=username,
                error_type="rate_limited",
            )

        if isinstance(exc, self._get_exception_types(instaloader, "ConnectionException", ), ):
            return InstagramError(
                f"Ошибка соединения с Instagram "
                f"при операции '{operation}': {exc}",
                username=username,
                error_type="connection",
            )

        logger.exception(
            "Необработанная ошибка Instaloader: "
            "username=%s, operation=%s",
            username,
            operation,
            exc_info=exc,
        )

        return InstagramError(
            f"Не удалось выполнить операцию '{operation}' "
            f"для профиля @{username}: {exc}",
            username=username,
            error_type=f"{operation}_failed",
        )

    @staticmethod
    def _extract_hashtags(caption: str) -> list[str]:
        """
        Извлечь уникальные хэштеги из текста публикации.

        - Поддерживает Unicode.
        - Приводит хэштеги к нижнему регистру.
        - Удаляет дубликаты внутри одной публикации.
        - Сохраняет порядок первого появления.
        """

        matches = re.findall(r"#(\w+)", caption, flags=re.UNICODE, )

        return list(dict.fromkeys(tag.lower() for tag in matches))

    def _collect_posts(self, profile: Any, username: str, ) -> list[InstagramPost]:
        """
        Получить не более max_posts публикаций.

        Особенности:
        - ограничивает число получаемых публикаций;
        - применяет задержку перед получением каждой публикации,
          начиная со второй;
        - не запрашивает публикации сверх установленного лимита;
        - извлекает хэштеги;
        - преобразует ошибки Instaloader в InstagramError.

        При ошибке получения публикаций частичный результат
        не возвращается как полноценный профиль.
        """

        posts: list[InstagramPost] = []

        try:
            post_iterator = iter(profile.get_posts())

            for index in range(self._max_posts):

                # Ограничиваем частоту получения публикаций.
                # Задержка перед первым запросом не нужна.
                if index > 0 and self._request_delay > 0:
                    time.sleep(self._request_delay)

                try:
                    post = next(post_iterator)

                except StopIteration:
                    break

                caption = post.caption or ""

                hashtags = self._extract_hashtags(caption)

                likes = post.likes or 0

                instagram_post = InstagramPost(
                    caption=caption,
                    hashtags=hashtags,
                    likes=likes,
                    post_type="video" if post.is_video else "image",
                )

                posts.append(instagram_post)

                logger.debug(
                    "Пост %d/%d: likes=%d, hashtags=%d, type=%s",
                    len(posts),
                    self._max_posts,
                    likes,
                    len(hashtags),
                    instagram_post.post_type,
                )

        except Exception as exc:
            instaloader = self._get_instaloader()

            logger.warning(
                "Ошибка получения публикаций: username=%s, collected=%d, limit=%d: %s",
                username,
                len(posts),
                self._max_posts,
                exc,
            )

            raise self._build_instagram_error(
                exc=exc,
                username=username,
                operation="posts_fetch",
                instaloader=instaloader,
            ) from exc

        return posts

    def fetch_profile(self, username: str, ) -> InstagramProfile:
        """
        Получить профиль Instagram.

        Последовательность:

        1. Проверить входные параметры.
        2. Получить экземпляр Instaloader.
        3. Получить объект профиля.
        4. Извлечь основные данные профиля.
        5. Получить ограниченное количество публикаций.
        6. Вернуть InstagramProfile.

        Ошибки внешней библиотеки преобразуются в InstagramError.
        """

        if not isinstance(username, str) or not username.strip():
            raise InstagramError(
                "Username Instagram не может быть пустым.",
                username=str(username or ""),
                error_type="invalid_username",
            )

        username = username.strip().lstrip("@")

        logger.info(
            "Получение Instagram-профиля @%s "
            "(max_posts=%d, delay=%.2fs)",
            username,
            self._max_posts,
            self._request_delay,
        )

        # Получаем библиотеку и экземпляр загрузчика.
        instaloader = self._get_instaloader()
        loader = self._get_loader()

        # Получаем профиль.
        try:
            profile = instaloader.Profile.from_username(loader.context, username, )

        except Exception as exc:
            logger.warning("Не удалось получить профиль @%s: %s", username, exc)

            raise self._build_instagram_error(
                exc=exc,
                username=username,
                operation="profile_fetch",
                instaloader=instaloader,
            ) from exc

        # Извлекаем основные данные профиля.
        try:
            ig_profile = InstagramProfile(
                username=profile.username,
                full_name=profile.full_name or "",
                bio=profile.biography or "",
                followers_count=profile.followers,
                following_count=profile.followees,
            )

        except Exception as exc:
            logger.warning("Ошибка чтения метаданных профиля @%s: %s", username, exc)

            raise InstagramError(
                f"Не удалось прочитать данные профиля "
                f"@{username}: {exc}",
                username=username,
                error_type="profile_metadata_failed",
            ) from exc

        logger.info(
            "Профиль @%s получен: followers=%d, bio_chars=%d",
            ig_profile.username,
            ig_profile.followers_count,
            len(ig_profile.bio),
        )

        # Получаем публикации.
        ig_profile.posts = self._collect_posts(profile=profile, username=username, )

        # hashtags_used — вычисляемое свойство модели.
        # Никакого ручного присваивания здесь не требуется.

        logger.info(
            "Скрапинг @%s завершён: posts=%d, hashtags=%d",
            ig_profile.username,
            len(ig_profile.posts),
            len(ig_profile.hashtags_used),
        )

        return ig_profile


class MockInstagramProvider(InstagramInterface):
    """
    Тестовый провайдер — профиль из JSON-файла config_data/mock_instagram_profile.json.

    ЗАЧЕМ: разработка без интернета, стабильные тесты, демонстрация.
        INSTAGRAM_USE_MOCK=true python main.py anyname

    Единственный источник данных — JSON (раньше был ещё и копия-«failsafe»
    прямо в коде, и обе версии расходились). Путь можно переопределить
    параметром ``fixture_path`` для разных сценариев тестирования.
    Файл лежит в config_data/, а не в tests/: tests/ не попадает в сборку пакета.
    """

    DEFAULT_FIXTURE = Path(__file__).resolve().parent.parent / "config_data" / "mock_instagram_profile.json"

    def __init__(self, fixture_path: Path | None = None) -> None:
        self._fixture_path = Path(fixture_path) if fixture_path else self.DEFAULT_FIXTURE

    def fetch_profile(self, username: str) -> InstagramProfile:
        logger.info("[MOCK] Тестовый профиль для @%s (%s)", username, self._fixture_path.name)

        try:
            raw_data = self._fixture_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise InstagramError(
                f"Не удалось прочитать Instagram-фикстуру: {self._fixture_path}",
                username=username,
                error_type="fixture_read_failed",
            ) from exc

        try:
            data = InstagramProfileFixture.model_validate_json(raw_data)
        except ValidationError as exc:
            raise InstagramError(
                f"Некорректная структура фикстуры {self._fixture_path}: {exc}",
                username=username,
                error_type="invalid_fixture",
            ) from exc

        return InstagramProfile(
            username=username,
            full_name=data.full_name,
            bio=data.bio,
            posts=[InstagramPost(**post.model_dump()) for post in data.posts],
            followers_count=data.followers_count,
            following_count=data.following_count,
        )
