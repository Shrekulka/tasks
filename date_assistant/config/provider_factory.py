# config/provider_factory.py

from config.logger_config import get_logger
from config.provider_registry import LLM_PROVIDER_REGISTRY
from config.settings import Config
from interfaces.instagram import InstagramInterface
from interfaces.llm import LLMInterface
from interfaces.streaming import StreamingInterface
from utils.platforms import load_platform_aliases

logger = get_logger(__name__)


class ProviderFactory:
    """
    Централизованное создание внешних провайдеров.

    Конфигурация передаётся извне; бизнес-логика фабрику не использует.
    """

    def __init__(self, settings: Config) -> None:
        self._settings = settings

    def create_llm(self, provider_name: str | None = None) -> LLMInterface:
        name = (provider_name or self._settings.app.default_llm).strip().lower()
        spec = LLM_PROVIDER_REGISTRY.get(name)

        if spec is None:
            raise ValueError(f"Неизвестный LLM-провайдер: {name}. Доступные: {', '.join(LLM_PROVIDER_REGISTRY)}")

        logger.info("Создаём LLM-провайдер: %s", name)
        return spec.create(self._settings)

    def create_instagram(self, *, force_mock: bool = False) -> InstagramInterface:
        cfg = self._settings.instagram

        if force_mock or cfg.use_mock:
            from providers.instagram_provider import MockInstagramProvider

            logger.info("Instagram провайдер: MOCK")
            return MockInstagramProvider()

        from providers.instagram_provider import InstaloaderInstagramProvider

        logger.info("Instagram провайдер: REAL")
        return InstaloaderInstagramProvider(
            max_posts=cfg.max_posts,
            request_delay=cfg.request_delay,
            request_timeout=cfg.request_timeout,
        )

    def create_streaming(self) -> StreamingInterface:
        cfg = self._settings.watchmode

        if cfg.provider == "mock":
            from providers.watchmode_provider import MockStreamingProvider

            logger.info("Streaming провайдер: MOCK")
            return MockStreamingProvider()

        if cfg.provider == "watchmode":
            if not cfg.api_key:
                raise ValueError("WATCHMODE_API_KEY не задан")

            from providers.watchmode_provider import WatchmodeProvider

            logger.info("Streaming провайдер: WATCHMODE (region=%s)", cfg.region)
            return WatchmodeProvider(
                api_key=cfg.api_key,
                region=cfg.region,
                timeout=cfg.timeout,
                platform_aliases=load_platform_aliases(),
                catalog_ttl_seconds=cfg.catalog_ttl_seconds,
                catalog_stale_seconds=cfg.catalog_stale_seconds,  # раньше не передавался — настройка не работала
                access_types=cfg.access_types,
                retry=cfg.retry_policy(),
            )

        raise ValueError(f"Неизвестный Streaming Provider: {cfg.provider}")
