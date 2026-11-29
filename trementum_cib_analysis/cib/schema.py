"""Приведение произвольной таблицы к канонической модели поста.

Каноническая модель (имена полей) - часть предметной области; соответствие реальным колонкам
берётся из конфигурации (columns.*), поэтому другой датасет = другой YAML, а не правка кода.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .utils import norm_key


class SchemaError(Exception):
    """Данные не соответствуют минимально необходимой схеме."""


@dataclass(frozen=True)
class FieldSpec:
    name: str
    kind: str          # id | text | datetime | number
    required: bool = False


CANONICAL_FIELDS: tuple[FieldSpec, ...] = (
    FieldSpec("account_id", "id", True),
    FieldSpec("timestamp", "datetime", True),
    FieldSpec("account_name", "text"),
    FieldSpec("account_url", "text"),
    FieldSpec("post_id", "id"),
    FieldSpec("post_url", "text"),
    FieldSpec("text", "text"),
    FieldSpec("comments", "number"),
    FieldSpec("shares", "number"),
    FieldSpec("reactions", "number"),
    FieldSpec("views", "number"),
)


@dataclass
class DataQualityReport:
    rows_in: int = 0
    rows_out: int = 0
    mapping: dict = field(default_factory=dict)          # каноническое поле -> исходная колонка
    missing_optional: list = field(default_factory=list)
    unmapped_columns: list = field(default_factory=list)
    dropped: dict = field(default_factory=dict)          # причина -> число строк, исключённых из набора
    repaired: dict = field(default_factory=dict)         # исправление -> число строк, сохранённых после исправления
    warnings: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return self.__dict__.copy()


class SchemaMapper:
    def __init__(self, aliases: dict[str, list[str]], timezone: str = "UTC"):
        self.aliases = aliases
        self.timezone = timezone

    # --- 1. сопоставление колонок --------------------------------------------------------------
    def resolve(self, columns: list[str]) -> tuple[dict[str, str], list[str]]:
        """Возвращает (каноническое поле -> колонка, список не найденных полей).

        Приоритет: порядок алиасов в конфиге, затем само имя поля; одна колонка не используется дважды.
        """
        normalized = [norm_key(c) for c in columns]
        counts = pd.Series(normalized).value_counts()
        duplicates = set(counts[(counts.index != "") & (counts > 1)].index)
        if duplicates:
            ambiguous = [c for c in columns if norm_key(c) in duplicates]
            raise SchemaError(f"Неоднозначные названия колонок после нормализации: {ambiguous}")
        by_key = {key: column for key, column in zip(normalized, columns) if key}
        used: set[str] = set()
        mapping: dict[str, str] = {}
        for spec in CANONICAL_FIELDS:
            # алиасы из конфига приоритетнее имени поля: 'reactions' иначе совпало бы с JSON-колонкой "Reactions"
            candidates = [*self.aliases.get(spec.name, []), spec.name]
            for cand in candidates:
                col = by_key.get(norm_key(cand))
                if col is not None and col not in used:
                    mapping[spec.name] = col
                    used.add(col)
                    break
        missing = [s.name for s in CANONICAL_FIELDS if s.name not in mapping]
        return mapping, missing

    # --- 2. приведение типов -------------------------------------------------------------------
    def apply(self, raw: pd.DataFrame) -> tuple[pd.DataFrame, DataQualityReport]:
        rep = DataQualityReport(rows_in=len(raw))
        if raw.empty:
            raise SchemaError("Источник данных пуст.")
        mapping, missing = self.resolve(list(raw.columns))
        rep.mapping = mapping
        required_missing = [s.name for s in CANONICAL_FIELDS if s.required and s.name in missing]
        if required_missing:
            raise SchemaError(
                f"Не найдены обязательные поля {required_missing}. Доступные колонки: {list(raw.columns)}. "
                f"Добавьте алиасы в config -> columns.<поле>."
            )
        rep.missing_optional = [m for m in missing if m not in required_missing]
        rep.unmapped_columns = [c for c in raw.columns if c not in mapping.values()]

        df = pd.DataFrame(index=raw.index)
        for spec in CANONICAL_FIELDS:
            if spec.name in mapping:
                df[spec.name] = self._coerce(raw[mapping[spec.name]], spec)

        # обязательные значения
        before = len(df)
        df = df[df["account_id"].notna() & df["timestamp"].notna()]
        if before - len(df):
            rep.dropped["missing_account_or_timestamp"] = before - len(df)

        # Идентификатор поста должен быть непустым и устойчивым в пределах исходного порядка строк.
        # Повреждённые/пустые ID сначала заменяются URL, а при его отсутствии — локальным ID строки.
        df = df.reset_index(drop=True)
        if "post_id" not in df:
            df["post_id"] = pd.Series(pd.NA, index=df.index, dtype="object")
            rep.warnings.append("post_id отсутствует: для строк без URL будут созданы локальные идентификаторы")

        ids = df["post_id"].astype("string").str.strip()
        bad_scientific = ids.str.fullmatch(r"\d+(\.\d+)?[eE]\+\d+").fillna(False)
        missing_id = ids.isna() | ids.eq("")
        invalid_id = bad_scientific | missing_id
        if bad_scientific.any():
            rep.repaired["corrupted_post_id"] = int(bad_scientific.sum())
        if missing_id.any():
            rep.repaired["missing_post_id"] = int(missing_id.sum())

        urls = (df["post_url"].astype("string").str.strip()
                if "post_url" in df else pd.Series(pd.NA, index=df.index, dtype="string"))
        usable_url = invalid_id & urls.notna() & urls.ne("")
        df.loc[usable_url, "post_id"] = urls.loc[usable_url].astype(object)

        generate = invalid_id & ~usable_url
        used_ids = set(ids[~invalid_id].dropna().astype(str)) | set(urls[usable_url].dropna().astype(str))
        for row_pos in df.index[generate]:
            candidate = f"row_{row_pos}"
            while candidate in used_ids:
                candidate = f"_{candidate}"
            df.at[row_pos, "post_id"] = candidate
            used_ids.add(candidate)

        if bad_scientific.any():
            repaired_count = int((bad_scientific & usable_url).sum())
            generated_count = int((bad_scientific & generate).sum())
            rep.warnings.append(
                f"{int(bad_scientific.sum())} Post ID повреждены записью в научной нотации; "
                f"заменены URL: {repaired_count}, сгенерированы: {generated_count}"
            )
        if missing_id.any():
            rep.warnings.append(
                f"{int(missing_id.sum())} Post ID отсутствуют; заменены URL или локальными идентификаторами строки"
            )

        before = len(df)
        df = df.drop_duplicates("post_id", keep="first")
        if before - len(df):
            rep.dropped["duplicate_post_id"] = before - len(df)

        for col in ("text", "account_name", "account_url", "post_url"):
            if col in df:
                df[col] = df[col].fillna("")
        df = df.sort_values("timestamp", kind="stable").reset_index(drop=True)
        rep.rows_out = len(df)
        if rep.rows_out == 0:
            raise SchemaError("После очистки не осталось ни одной строки.")
        return df, rep

    def _coerce(self, s: pd.Series, spec: FieldSpec) -> pd.Series:
        if spec.kind == "id":
            # ID всегда строка: float теряет точность на 17+ значных идентификаторах
            return s.astype("string").str.strip().str.replace(r"\.0+$", "", regex=True).astype(object).where(s.notna(), None)
        if spec.kind == "number":
            return pd.to_numeric(s, errors="coerce")
        if spec.kind == "datetime":
            ts = pd.to_datetime(s, errors="coerce", utc=False)
            if getattr(ts.dt, "tz", None) is None:
                ts = ts.dt.tz_localize(self.timezone, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
            else:
                ts = ts.dt.tz_convert("UTC")
            return ts
        return s.astype("string").astype(object).where(s.notna(), None)
