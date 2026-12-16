# main.py

"""
Точка входа CLI.

ЗАПУСК:
    python main.py natasha_travels
    python main.py @natasha --llm openai
    python main.py anyname --mock-instagram
    python main.py --config
    python main.py natasha --platforms netflix prime --debug

ПОЧЕМУ argparse, А НЕ click/typer?
    argparse — стандартная библиотека, без зависимостей. Для одной команды
    его достаточно; при 5+ командах стоит перейти на click.
"""

import argparse
import sys
import time
from collections.abc import Sequence
from contextlib import ExitStack
from typing import TypeVar

from environs import EnvValidationError

from config.logger_config import get_logger, reconfigure_logging
from config.provider_factory import ProviderFactory
from config.provider_registry import LLM_PROVIDER_NAMES
from config.settings import Config, load_config
from interfaces.instagram import InstagramError
from interfaces.llm import LLMError
from interfaces.streaming import StreamingError
from presentation.console import ConsolePresenter
from services.instagram_service import InstagramService
from services.recommendation_service import RecommendationService
from services.streaming_service import StreamingService
from use_cases.analyze_profile import AnalyzeProfileUseCase
from utils.platforms import normalize_platforms, supported_platforms

logger = get_logger(__name__)

P = TypeVar("P")

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_INTERRUPTED = 130  # соглашение Unix: 128 + SIGINT


def build_parser() -> argparse.ArgumentParser:
    """Создать парсер аргументов. Список платформ берётся из platform_aliases.json."""
    try:
        platform_hint = ", ".join(supported_platforms())
    except ValueError:
        platform_hint = "см. config_data/platform_aliases.json"

    parser = argparse.ArgumentParser(
        prog="date-assistant",
        description="Date Assistant — подбор сериала на основе анализа Instagram-профиля.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("username", nargs="?", help="Instagram username, @username или URL профиля.")
    parser.add_argument(
        "--llm",
        choices=LLM_PROVIDER_NAMES,
        default=None,
        help="LLM-провайдер. По умолчанию — DEFAULT_LLM_PROVIDER из .env.",
    )
    parser.add_argument(
        "--platforms",
        nargs="+",
        default=None,
        metavar="PLATFORM",
        help=f"Платформы для проверки (доступны: {platform_hint}). По умолчанию — USER_PLATFORMS из .env.",
    )
    parser.add_argument("--mock-instagram", action="store_true", help="Использовать тестовый Instagram-провайдер.")
    parser.add_argument("--config", action="store_true", help="Показать конфигурацию и завершить работу.")
    parser.add_argument(
        "--list-models",
        action="store_true",
        help="Показать бесплатные модели OpenRouter, которые будут пробоваться (чтобы закрепить или исключить).",
    )
    parser.add_argument("--debug", action="store_true", help="Включить подробное логирование.")
    return parser


def _print_banner(username: str, llm: str, platforms: list[str], mock_instagram: bool, debug: bool) -> None:
    print("\n" + "=" * 58)
    print("             DATE ASSISTANT")
    print("=" * 58)
    print(f"Instagram: @{username.lstrip('@')} ({'MOCK' if mock_instagram else 'REAL'})")
    print(f"LLM:       {llm}")
    print("Платформы: " + ", ".join(platform.upper() for platform in platforms))
    print("Debug:     " + ("ON" if debug else "OFF"))
    print("=" * 58)


def _run(config: Config, args: argparse.Namespace, llm_name: str, platforms: list[str]) -> None:
    """Собрать зависимости, выполнить сценарий и показать результат."""
    use_mock_instagram = bool(args.mock_instagram or config.instagram.use_mock)
    factory = ProviderFactory(config)

    with ExitStack() as resources:

        def register(provider: P) -> P:
            """Зарегистрировать close() СРАЗУ после создания: если следующий провайдер
            не создастся, уже открытые клиенты всё равно будут закрыты."""
            close = getattr(provider, "close", None)
            if callable(close):
                resources.callback(close)
            return provider

        instagram_provider = register(factory.create_instagram(force_mock=use_mock_instagram))
        llm_provider = register(factory.create_llm(llm_name))
        streaming_provider = register(factory.create_streaming())

        # Fail fast: ошибка конфигурации платформ не должна стоить скрапинга и токенов LLM.
        try:
            streaming_provider.preflight(platforms)
        except StreamingError as exc:
            if not exc.retryable:
                raise
            logger.warning("Предпроверка платформ пропущена из-за временного сбоя: %s", exc)

        use_case = AnalyzeProfileUseCase(
            ig_service=InstagramService(provider=instagram_provider),
            rec_service=RecommendationService(
                llm=llm_provider,
                platforms=platforms,
                context=config.app.recommendation_context,
                output_retries=config.llm.output_retries,
            ),
            str_service=StreamingService(provider=streaming_provider, platforms=platforms),
        )

        ConsolePresenter().show_result(use_case.execute(args.username))


def _list_models(config: Config) -> int:
    """Таблица кандидатов OpenRouter: помогает решить, что закрепить (OPENROUTER_MODELS) или исключить."""
    problems = config.openrouter.problems()
    if problems:
        print("\n❌ ОШИБКИ КОНФИГУРАЦИИ OpenRouter:")
        for problem in problems:
            print(f"  • {problem}")
        return EXIT_ERROR
    try:
        provider = ProviderFactory(config).create_llm("openrouter")
        rows = provider.describe_candidates()  # type: ignore[attr-defined]
        close = getattr(provider, "close", None)
        if callable(close):
            close()
    except (LLMError, ValueError) as exc:
        print(f"\n❌ ОШИБКА: {exc}")
        return EXIT_ERROR

    print(f"\nБесплатные текстовые модели OpenRouter (контекст >= {config.openrouter.min_context}): {len(rows)}\n")
    print(f"{'модель':<48}{'контекст':>10}  {'рассужд.':<9}{'JSON':<6}{'карантин':<10}")
    for row in rows:
        quarantine = f"{row['quarantine_seconds']} с" if row["quarantine_seconds"] else "-"
        pinned = " *" if row["pinned"] else ""
        print(f"{row['id'] + pinned:<48}{row['context']:>10}  "
              f"{'да' if row['reasoning'] else '-':<9}{'да' if row['json_mode'] else '-':<6}{quarantine:<10}")
    print("\nЗакрепить: OPENROUTER_MODELS=id1,id2   Исключить: OPENROUTER_MODELS_BLOCKLIST=id3")
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """
    Главная точка входа.

    Возвращает 0 — успех, 1 — ошибка конфигурации/выполнения, 130 — прерывание Ctrl+C.
    """
    parser = build_parser()
    args = parser.parse_args(argv)

    # Логирование настраиваем ДО чтения .env, чтобы предупреждения конфигурации попали в лог.
    reconfigure_logging(debug=args.debug)

    try:
        config = load_config()
    except EnvValidationError as exc:
        print(f"\n❌ ОШИБКА В .env: {exc}")
        return EXIT_ERROR

    # --debug может включить DEBUG, но не должен выключать DEBUG из .env.
    debug_enabled = bool(config.app.debug or args.debug)
    config.app.debug = debug_enabled
    if debug_enabled != args.debug:
        reconfigure_logging(debug=debug_enabled)

    logger.info("Запуск Date Assistant")

    if args.config:
        config.show()
        return EXIT_OK

    if args.list_models:
        return _list_models(config)

    if not args.username:
        parser.print_help()
        return EXIT_ERROR

    # CLI имеет приоритет над .env.
    llm_name = (args.llm or config.app.default_llm).strip().lower()
    platforms = normalize_platforms(args.platforms if args.platforms is not None else config.watchmode.user_platforms)

    errors = config.validate(llm_provider=llm_name, platforms=platforms)
    warnings = [message for message in errors if message.startswith("⚠️")]
    critical = [message for message in errors if not message.startswith("⚠️")]

    for warning in warnings:
        print(warning)

    if critical:
        print("\n❌ ОШИБКИ КОНФИГУРАЦИИ:")
        for error in critical:
            print(f"  • {error}")
        print("\nПроверьте настройки файла .env и параметры запуска.")
        logger.error("Ошибка конфигурации: %s", "; ".join(critical))
        return EXIT_ERROR

    use_mock_instagram = bool(args.mock_instagram or config.instagram.use_mock)
    _print_banner(args.username, llm_name, platforms, use_mock_instagram, debug_enabled)

    started_at = time.perf_counter()

    try:
        _run(config, args, llm_name, platforms)

    except (ValueError, InstagramError, LLMError, StreamingError) as exc:
        logger.error("Ошибка выполнения: %s", exc)
        print(f"\n❌ ОШИБКА: {exc}")
        return EXIT_ERROR

    except KeyboardInterrupt:
        logger.warning("Выполнение прервано пользователем")
        print("\n⚠️ Выполнение прервано.")
        return EXIT_INTERRUPTED

    except Exception:
        logger.exception("Непредвиденная ошибка приложения")
        print("\n❌ Непредвиденная ошибка. Подробности находятся в логах.")
        if debug_enabled:
            raise
        return EXIT_ERROR

    elapsed = time.perf_counter() - started_at
    print(f"\n⏱ Время выполнения: {elapsed:.1f} сек")
    logger.info("Анализ завершён: username=%s, llm=%s, time=%.2f сек", args.username, llm_name, elapsed)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
