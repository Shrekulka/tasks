# config/logger_config.py

import logging
import os
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path

from colorama import Back, Fore, Style, init

# ──────────────────────────────────────────────────────────────────────────
# ФОРМАТЫ СТРОК
# ──────────────────────────────────────────────────────────────────────────
_DATE_FMT = "%Y-%m-%d %H:%M:%S"

_FIELDS = (
    "%(asctime)s",
    "%(levelname)-8s",
    "%(name)-25s",
    "%(funcName)-20s",
    "%(message)s",
)


def _uniform_format(style: str) -> str:
    """Все поля одним цветом — для WARNING/ERROR/CRITICAL (один шаблон вместо трёх копий)."""
    return " | ".join(f"{style}{field}{Style.RESET_ALL}" for field in _FIELDS)


_CONSOLE_FMT_BASE = (
    f"{Fore.MAGENTA}%(asctime)s{Style.RESET_ALL} | "
    f"{Back.GREEN + Style.BRIGHT + Fore.BLACK}%(levelname)-8s{Style.RESET_ALL} | "
    f"{Fore.CYAN}%(name)-25s{Style.RESET_ALL} | "
    f"{Fore.GREEN}%(funcName)-20s{Style.RESET_ALL} | "
    f"{Style.BRIGHT}%(message)s{Style.RESET_ALL}"
)

# Формат файла — БЕЗ escape-кодов, иначе лог нечитаем в текстовом редакторе.
_FILE_FMT = "%(asctime)s | %(levelname)-8s | %(name)-25s | %(funcName)-20s:%(lineno)d | %(message)s"

_CONSOLE_HANDLER_NAME = "date_assistant_console"
_FILE_HANDLER_NAME = "date_assistant_file"
_OWN_HANDLER_NAMES = frozenset({_CONSOLE_HANDLER_NAME, _FILE_HANDLER_NAME})

# Библиотечные логгеры: в --debug httpcore печатал трассировку каждого сокета и заголовков (нечитаемо).
# Оставляем только строки httpx «HTTP Request: ... 200 OK» — их достаточно, чтобы видеть запросы.
_NOISY_LOGGERS = ("instaloader", "urllib3", "httpcore", "hpack", "anthropic", "openai")
_DEBUG_VISIBLE_LOGGERS = ("httpx",)


class _ColoredFormatter(logging.Formatter):
    """Выбирает цветовой формат по уровню записи. Форматтеры создаются один раз."""

    _STYLES: dict[int, str] = {
        logging.DEBUG: _CONSOLE_FMT_BASE,
        logging.INFO: _CONSOLE_FMT_BASE,
        logging.WARNING: _uniform_format(Back.YELLOW + Style.BRIGHT + Fore.BLACK),
        logging.ERROR: _uniform_format(Back.MAGENTA + Style.BRIGHT + Fore.BLACK),
        logging.CRITICAL: _uniform_format(Back.RED + Style.BRIGHT + Fore.BLACK),
    }

    def __init__(self) -> None:
        super().__init__(datefmt=_DATE_FMT)
        self._formatters = {level: logging.Formatter(fmt, datefmt=_DATE_FMT) for level, fmt in self._STYLES.items()}

    def format(self, record: logging.LogRecord) -> str:
        return self._formatters.get(record.levelno, self._formatters[logging.INFO]).format(record)


class CustomLogger:
    """
    Настраивает Python logging для CLI.

        root_logger
        ├── ConsoleHandler → _ColoredFormatter → stderr (цветной)
        └── FileHandler    → Formatter         → <LOG_DIR>/app_YYYY-MM-DD.log

    ВАЖНО: конструктор не имеет побочных эффектов (раньше импорт модуля
    создавал папку и УДАЛЯЛ старые логи — в том числе при запуске тестов).
    Всё происходит в configure(), который вызывает main().

    Папка логов: переменная LOG_DIR, иначе ``<корень проекта>/logs``.
    """

    def __init__(self, log_to_file: bool = True, retention_days: int = 14) -> None:
        self.is_debug_mode = False
        self.level = logging.INFO
        self.log_to_file = log_to_file
        self.retention_days = retention_days

        self._current_date = datetime.now().strftime("%Y-%m-%d")
        self._logs_dir = self._resolve_logs_dir()
        self._log_file: str | None = None
        self._cleaned = False

    @staticmethod
    def _resolve_logs_dir() -> Path:
        return Path(os.getenv("LOG_DIR") or Path(__file__).parent.parent / "logs")

    def _update_log_file(self) -> None:
        self._logs_dir = self._resolve_logs_dir()  # читаем LOG_DIR в момент настройки, а не импорта
        self._log_file = str(self._logs_dir / f"app_{self._current_date}.log") if self.log_to_file else None

    def configure(self) -> None:
        """
        Настроить root logger. Безопасно вызывать повторно: свои handlers
        удаляются по имени, чужие (pytest caplog и т.п.) не затрагиваются.
        """
        try:
            init(autoreset=True)
            self._update_log_file()

            root = logging.getLogger()
            for handler in root.handlers[:]:
                if handler.get_name() in _OWN_HANDLER_NAMES:
                    root.removeHandler(handler)
                    handler.close()

            root.setLevel(self.level)

            for name in _NOISY_LOGGERS:
                logging.getLogger(name).setLevel(logging.WARNING)
            for name in _DEBUG_VISIBLE_LOGGERS:
                logging.getLogger(name).setLevel(logging.INFO if self.is_debug_mode else logging.WARNING)

            console = logging.StreamHandler()
            console.set_name(_CONSOLE_HANDLER_NAME)
            console.setLevel(self.level)
            console.setFormatter(_ColoredFormatter())
            root.addHandler(console)

            if self._log_file:
                self._logs_dir.mkdir(parents=True, exist_ok=True)
                file_handler = logging.FileHandler(self._log_file, mode="a", encoding="utf-8")
                file_handler.set_name(_FILE_HANDLER_NAME)
                file_handler.setLevel(self.level)
                file_handler.setFormatter(logging.Formatter(_FILE_FMT, datefmt=_DATE_FMT))
                root.addHandler(file_handler)

                if not self._cleaned:
                    self.cleanup_old_logs()
                    self._cleaned = True

            level_label = "DEBUG" if self.is_debug_mode else "INFO"
            logging.getLogger("logger_config").debug(
                "Logger ready | level=%s | %s", level_label, self._log_file or "только консоль"
            )

        except Exception:
            print(f"[CRITICAL] Ошибка логгера:\n{traceback.format_exc()}")
            raise SystemExit(1) from None

    def rotate_if_needed(self) -> None:
        """Переключить файл лога при смене суток (только если логгер уже настроен)."""
        if not (self.log_to_file and self._cleaned):
            return
        today = datetime.now().strftime("%Y-%m-%d")
        if today != self._current_date:
            self._current_date = today
            self.configure()

    def cleanup_old_logs(self) -> None:
        cutoff = date.today() - timedelta(days=self.retention_days)

        for path in self._logs_dir.glob("app_*.log"):
            try:
                if date.fromisoformat(path.stem.removeprefix("app_")) < cutoff:
                    path.unlink()
            except (ValueError, OSError) as exc:
                print(f"Не удалось очистить лог {path}: {exc}")


_custom_logger = CustomLogger(log_to_file=True)


def reconfigure_logging(debug: bool) -> None:
    """Настроить (или перенастроить) логирование. Вызывается из main()."""
    _custom_logger.is_debug_mode = debug
    _custom_logger.level = logging.DEBUG if debug else logging.INFO
    _custom_logger.configure()


def get_logger(name: str) -> logging.Logger:
    """
    Именованный логгер модуля: ``logger = get_logger(__name__)``.

    В вызовах логгера используйте %-форматирование, а не f-строки:
    ``logger.debug("Данные: %s", big_dict)`` — аргумент не сериализуется,
    если уровень выключен.
    """
    _custom_logger.rotate_if_needed()
    return logging.getLogger(name)
