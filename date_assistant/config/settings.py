# config/settings.py

import re
from dataclasses import dataclass, field
from pathlib import Path

from environs import Env

from config.logger_config import get_logger
from config.openrouter_settings import OpenRouterSettings
from config.provider_registry import LLM_PROVIDER_REGISTRY
from utils.platforms import normalize_platforms, supported_platforms
from utils.retry import RetryPolicy

logger = get_logger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_RECOMMENDATION_CONTEXT = "сериал для романтического вечера вдвоём"


@dataclass
class AnthropicConfig:
    api_key: str
    model: str


@dataclass
class OpenAIConfig:
    api_key: str
    model: str


@dataclass
class DeepSeekConfig:
    api_key: str
    model: str
    base_url: str


@dataclass
class InstagramConfig:
    max_posts: int  # сколько постов скачать
    request_delay: float  # пауза между постами (защита от бана)
    request_timeout: float  # таймаут одного HTTP-запроса Instaloader
    use_mock: bool  # True = тестовые данные


@dataclass
class WatchmodeConfig:
    api_key: str
    user_platforms: list[str]
    provider: str = "watchmode"  # "watchmode" | "mock"
    region: str = "US"
    timeout: float = 10.0
    catalog_ttl_seconds: int = 86400
    catalog_stale_seconds: int = 604800
    # Какие типы доступа считаем «доступно на платформе»:
    # sub — подписка, free — бесплатно с рекламой, tve — через кабельный логин,
    # rent/buy — разовая аренда/покупка (по умолчанию НЕ считаем).
    access_types: list[str] = field(default_factory=lambda: ["sub", "free"])
    max_retries: int = 2
    retry_base_delay: float = 1.0
    retry_max_delay: float = 10.0

    def retry_policy(self) -> RetryPolicy:
        return RetryPolicy(self.max_retries, self.retry_base_delay, self.retry_max_delay)


@dataclass
class AppConfig:
    debug: bool
    default_llm: str
    recommendation_context: str = DEFAULT_RECOMMENDATION_CONTEXT


@dataclass
class LLMRuntimeConfig:
    timeout: float
    max_retries: int
    retry_base_delay: float
    retry_max_delay: float
    output_retries: int = 1  # повторные запросы, если LLM вернула невалидный JSON

    def retry_policy(self) -> RetryPolicy:
        return RetryPolicy(self.max_retries, self.retry_base_delay, self.retry_max_delay)


def _mask(key: str) -> str:
    if not key:
        return "(не задан)"
    return f"{'*' * 8}...{key[-4:]}" if len(key) > 8 else "*" * len(key)


class Config:
    """
    Агрегирует все секции настроек.

    ИСПОЛЬЗОВАНИЕ: ``config = load_config()`` внутри main().
    Раньше экземпляр создавался при импорте модуля, и опечатка вида
    INSTAGRAM_MAX_POSTS=abc ломала приложение сырым traceback ещё до main().
    """

    anthropic: AnthropicConfig
    openai: OpenAIConfig
    deepseek: DeepSeekConfig
    openrouter: OpenRouterSettings
    instagram: InstagramConfig
    watchmode: WatchmodeConfig
    app: AppConfig
    llm: LLMRuntimeConfig

    def __init__(self, env_path: str | None = None) -> None:
        env = Env()

        # .env ищем в текущей папке, затем в корне проекта: после `pip install`
        # корень проекта — это site-packages, а не папка пользователя.
        candidates = [Path(env_path)] if env_path else [Path.cwd() / ".env", _PROJECT_ROOT / ".env"]
        dotenv = next((p for p in candidates if p.is_file()), None)

        if dotenv is not None:
            env.read_env(str(dotenv))
            logger.debug("Загружен .env: %s", dotenv)
        else:
            logger.warning(".env не найден (искали: %s), используем переменные окружения",
                           ", ".join(str(p) for p in candidates))

        self.anthropic = AnthropicConfig(
            api_key=env("ANTHROPIC_API_KEY", ""),
            model=env("CLAUDE_MODEL", "claude-sonnet-5-5"),
        )
        self.openai = OpenAIConfig(
            api_key=env("OPENAI_API_KEY", ""),
            model=env("OPENAI_MODEL", "gpt-4o"),
        )
        self.deepseek = DeepSeekConfig(
            api_key=env("DEEPSEEK_API_KEY", ""),
            model=env("DEEPSEEK_MODEL", "deepseek-chat"),
            base_url=env("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
        )
        self.openrouter = OpenRouterSettings.from_env(env)
        self.instagram = InstagramConfig(
            max_posts=env.int("INSTAGRAM_MAX_POSTS", 20),
            request_delay=env.float("INSTAGRAM_REQUEST_DELAY", 2.0),
            request_timeout=env.float("INSTAGRAM_REQUEST_TIMEOUT", 30.0),
            use_mock=env.bool("INSTAGRAM_USE_MOCK", False),
        )
        self.watchmode = WatchmodeConfig(
            api_key=env("WATCHMODE_API_KEY", ""),
            user_platforms=normalize_platforms(env.list("USER_PLATFORMS", ["netflix", "hbo"])),
            provider=env("STREAMING_PROVIDER", "watchmode").strip().lower(),
            region=env("WATCHMODE_REGION", "US").strip().upper(),
            timeout=env.float("WATCHMODE_TIMEOUT", 10.0),
            catalog_ttl_seconds=env.int("WATCHMODE_CATALOG_TTL", 86400),
            catalog_stale_seconds=env.int("WATCHMODE_CATALOG_STALE", 604800),
            access_types=normalize_platforms(env.list("WATCHMODE_ACCESS_TYPES", ["sub", "free"])),
            max_retries=env.int("WATCHMODE_MAX_RETRIES", 2),
            retry_base_delay=env.float("WATCHMODE_RETRY_BASE_DELAY", 1.0),
            retry_max_delay=env.float("WATCHMODE_RETRY_MAX_DELAY", 10.0),
        )
        self.app = AppConfig(
            debug=env.bool("DEBUG", False),
            default_llm=env("DEFAULT_LLM_PROVIDER", "openrouter").strip().lower(),
            recommendation_context=env("RECOMMENDATION_CONTEXT", DEFAULT_RECOMMENDATION_CONTEXT).strip()
            or DEFAULT_RECOMMENDATION_CONTEXT,
        )
        self.llm = LLMRuntimeConfig(
            timeout=env.float("LLM_TIMEOUT", 60.0),
            max_retries=env.int("LLM_MAX_RETRIES", 3),
            retry_base_delay=env.float("LLM_RETRY_BASE_DELAY", 1.0),
            retry_max_delay=env.float("LLM_RETRY_MAX_DELAY", 15.0),
            output_retries=env.int("LLM_OUTPUT_RETRIES", 1),
        )

    def validate(self, *, llm_provider: str | None = None, platforms: list[str] | None = None) -> list[str]:
        """
        Проверить конфигурацию с учётом параметров CLI.

        Возвращает список сообщений. Начинающиеся с ⚠️ — предупреждения,
        остальные — критические ошибки.

        Все проверки выполняются ДО первого обращения к Instagram и LLM:
        ошибка в названии платформы не должна стоить денег.
        """
        errors: list[str] = []

        # ── LLM ──────────────────────────────────────────────
        selected_llm = (llm_provider or self.app.default_llm).strip().lower()
        spec = LLM_PROVIDER_REGISTRY.get(selected_llm)

        if spec is None:
            errors.append(f"Неизвестный LLM: {selected_llm}. Доступные: {', '.join(LLM_PROVIDER_REGISTRY)}")
        else:
            section = getattr(self, spec.config_section)
            section_problems = getattr(section, "problems", None)
            if callable(section_problems):  # секции со сложной конфигурацией проверяют себя сами
                errors.extend(section_problems())
            elif not section.api_key:
                errors.append(f"{spec.env_key} не задан в .env")
            elif not section.api_key.isascii():
                errors.append(f"{spec.env_key} содержит не-ASCII символы — это заглушка из примера, а не ключ")

        if self.llm.timeout <= 0:
            errors.append("LLM_TIMEOUT должен быть больше нуля")
        if self.llm.output_retries < 0:
            errors.append("LLM_OUTPUT_RETRIES не может быть отрицательным")
        errors.extend(self._retry_errors("LLM", self.llm.max_retries, self.llm.retry_base_delay,
                                         self.llm.retry_max_delay))

        # ── Стриминг ─────────────────────────────────────────
        wm = self.watchmode
        if wm.provider not in {"watchmode", "mock"}:
            errors.append(f"Неизвестный STREAMING_PROVIDER: {wm.provider}. Доступные: watchmode, mock")
        elif wm.provider == "watchmode":
            if not wm.api_key:
                errors.append("WATCHMODE_API_KEY не задан. Укажите ключ или явно выберите STREAMING_PROVIDER=mock.")
            if not re.fullmatch(r"[A-Z]{2}", wm.region):
                errors.append(f"WATCHMODE_REGION должен состоять из двух букв (например US), получено: {wm.region!r}")
            if wm.timeout <= 0:
                errors.append("WATCHMODE_TIMEOUT должен быть больше нуля")
            if wm.catalog_ttl_seconds <= 0:
                errors.append("WATCHMODE_CATALOG_TTL должен быть больше нуля")
            if wm.catalog_stale_seconds < 0:
                errors.append("WATCHMODE_CATALOG_STALE не может быть отрицательным")
            if not wm.access_types:
                errors.append("WATCHMODE_ACCESS_TYPES не может быть пустым (например: sub,free)")
            errors.extend(self._retry_errors("WATCHMODE", wm.max_retries, wm.retry_base_delay, wm.retry_max_delay))

        # ── Платформы (имена проверяем по platform_aliases.json) ──
        selected_platforms = normalize_platforms(platforms if platforms is not None else wm.user_platforms)
        if not selected_platforms:
            errors.append("Необходимо выбрать хотя бы одну платформу")
        else:
            try:
                known = set(supported_platforms())
            except ValueError as exc:
                errors.append(str(exc))
            else:
                unknown = [name for name in selected_platforms if name not in known]
                if unknown:
                    errors.append(
                        f"Неизвестные платформы: {', '.join(unknown)}. Доступные: {', '.join(sorted(known))}"
                    )

        # ── Instagram ────────────────────────────────────────
        if self.instagram.max_posts < 1:
            errors.append("INSTAGRAM_MAX_POSTS должен быть больше нуля")
        if self.instagram.request_delay < 0:
            errors.append("INSTAGRAM_REQUEST_DELAY не может быть отрицательным")
        if self.instagram.request_timeout <= 0:
            errors.append("INSTAGRAM_REQUEST_TIMEOUT должен быть больше нуля")

        return errors

    @staticmethod
    def _retry_errors(prefix: str, attempts: int, base: float, maximum: float) -> list[str]:
        """Проверка параметров повторов через сам RetryPolicy — без дублирования правил."""
        try:
            RetryPolicy(attempts, base, maximum)
        except ValueError as exc:
            return [f"{prefix}_MAX_RETRIES / {prefix}_RETRY_*_DELAY: {exc}"]
        return []

    def show(self) -> None:
        """Вывести настройки без секретов (для --config). Список провайдеров берётся из реестра."""
        print("⚙️  ТЕКУЩИЕ НАСТРОЙКИ:")
        print(f"  LLM по умолчанию: {self.app.default_llm}")
        for name, spec in LLM_PROVIDER_REGISTRY.items():
            section = getattr(self, spec.config_section)
            print(f"  {name:<9} модель: {section.model:<28} ключ: {_mask(section.api_key)}")
        wm = self.watchmode
        print(f"  Стриминг:         {wm.provider} (регион {wm.region}, типы доступа: {', '.join(wm.access_types)})")
        print(f"  Watchmode ключ:   {_mask(wm.api_key)}")
        print(f"  Платформы:        {', '.join(wm.user_platforms) or '(не заданы)'}")
        print(f"  Instagram постов: {self.instagram.max_posts}")
        print(f"  Instagram mock:   {self.instagram.use_mock}")
        print(f"  Контекст:         {self.app.recommendation_context}")
        print(f"  Debug:            {self.app.debug}")


def load_config(env_path: str | None = None) -> Config:
    """Создать конфигурацию. Бросает environs.EnvValidationError при неверных значениях .env."""
    return Config(env_path=env_path)
