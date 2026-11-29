"""Слой доступа к данным (паттерн Repository): конвейер не знает, откуда пришли данные.

Добавить новый источник = написать подкласс Repository и зарегистрировать его в REPOSITORIES.
PostgreSQL подключается без изменения кода: source.type=sql, source.url=postgresql+psycopg://...
"""
from __future__ import annotations

import csv
from abc import ABC, abstractmethod
from pathlib import Path

import pandas as pd

from .config import Config, ConfigError


class RepositoryError(Exception):
    pass


class Repository(ABC):
    @abstractmethod
    def load(self) -> pd.DataFrame:
        """Сырая таблица; типы полей задаёт SchemaMapper."""


class CsvRepository(Repository):
    def __init__(self, path: str | Path, encodings: list[str], sep: str = "auto"):
        self.path, self.encodings, self.sep = Path(path), encodings, sep

    def _sniff_sep(self, encoding: str) -> str:
        with open(self.path, "r", encoding=encoding, newline="") as fh:
            head = fh.read(20000)
        try:
            return csv.Sniffer().sniff(head, delimiters=",;\t|").delimiter
        except csv.Error:
            return ","

    def load(self) -> pd.DataFrame:
        if not self.path.exists():
            raise RepositoryError(f"CSV не найден: {self.path}")
        last_err: Exception | None = None
        for enc in self.encodings:
            try:
                sep = self._sniff_sep(enc) if self.sep == "auto" else self.sep
                # dtype=str: идентификаторы (17+ цифр) не должны превращаться в float
                # Не допускаем молчаливой потери строк: повреждённый CSV должен завершиться явной ошибкой.
                return pd.read_csv(self.path, dtype=str, encoding=enc, sep=sep, on_bad_lines="error")
            except (UnicodeDecodeError, pd.errors.ParserError) as exc:
                last_err = exc
        raise RepositoryError(f"Не удалось прочитать {self.path} ни в одной кодировке {self.encodings}: {last_err}")


def _create_engine(url: str):
    try:
        from sqlalchemy import create_engine
    except ImportError as exc:
        raise RepositoryError("Для SQL-адаптера установите sqlalchemy и драйвер соответствующей БД") from exc
    return create_engine(url)


class SqlRepository(Repository):
    """Любая БД, поддерживаемая SQLAlchemy (PostgreSQL, SQLite, MySQL...)."""

    def __init__(self, url: str, table: str = "posts"):
        self.table = table
        self.engine = _create_engine(url)

    def load(self) -> pd.DataFrame:
        try:
            return pd.read_sql_table(self.table, self.engine).astype(object).where(lambda d: d.notna(), None)
        except Exception as exc:  # noqa: BLE001 - драйверы БД бросают разные исключения
            raise RepositoryError(f"Не удалось прочитать таблицу {self.table!r}: {exc}") from exc


class SqlSink:
    """SQL-приёмник для экспортных таблиц; отделён от интерфейса чтения."""

    def __init__(self, url: str):
        self.engine = _create_engine(url)

    def save(self, name: str, df: pd.DataFrame) -> None:
        df.to_sql(name, self.engine, if_exists="replace", index=False)


REPOSITORIES = {"csv": CsvRepository, "sql": SqlRepository}


def build_repository(cfg: Config) -> Repository:
    kind = cfg.get("source.type", "csv")
    if kind == "csv":
        return CsvRepository(cfg.require("source.path"), cfg.get("source.csv.encodings", ["utf-8"]),
                             cfg.get("source.csv.sep", "auto"))
    if kind == "sql":
        return SqlRepository(cfg.require("source.url"), cfg.get("source.table", "posts"))
    raise ConfigError(f"Неизвестный source.type={kind!r}; доступно: {sorted(REPOSITORIES)}")
