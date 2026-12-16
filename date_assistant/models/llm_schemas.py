# models/llm_schemas.py
"""
Схемы валидации ответов LLM.

ПРИНЦИП: ответ LLM — недоверенные данные. Схема не «ломает» весь запуск
из-за лишних 50 символов или year=2200, а аккуратно чистит данные:
обрезает, убирает дубли и пустые элементы. Падаем только если нет
главного (title).

Все лимиты вынесены в константы — на них же ссылается промпт
(например {alternatives_count}), поэтому число в промпте и в схеме
не может разойтись.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# ── Лимиты (единый источник правды) ──────────────────────────────────────
MAX_TOPICS = 20
MAX_GENRES = 15
MAX_LIFESTYLE_TAGS = 20
MAX_ALTERNATIVES = 3
MAX_ITEM_CHARS = 100
MAX_VIBE_CHARS = 300
MAX_NOTES_CHARS = 1000
MAX_TITLE_CHARS = 200
MAX_TEXT_CHARS = 2000
MIN_YEAR, MAX_YEAR = 1900, 2100


def _as_list(value: Any) -> list[Any]:
    """LLM иногда возвращает строку или null вместо списка."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def clean_items(values: Any, *, max_items: int, max_chars: int = MAX_ITEM_CHARS) -> list[str]:
    """
    Привести список строк к безопасному виду.

    strip → отбросить пустые/нестроковые → обрезать длину →
    убрать дубли без учёта регистра → ограничить количество.
    """
    result: list[str] = []
    seen: set[str] = set()

    for raw in _as_list(values):
        if not isinstance(raw, str):
            continue
        item = raw.strip()[:max_chars].strip()
        key = item.casefold()
        if not item or key in seen:
            continue
        seen.add(key)
        result.append(item)
        if len(result) >= max_items:
            break

    return result


def _clip(value: Any, limit: int) -> str:
    return value.strip()[:limit].strip() if isinstance(value, str) else ""


class InterestAnalysisSchema(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    topics: list[str] = Field(default_factory=list)
    preferred_genres: list[str] = Field(default_factory=list)
    lifestyle_tags: list[str] = Field(default_factory=list)
    vibe: str = ""
    notes: str = ""

    @model_validator(mode="after")
    def _must_be_complete(self) -> InterestAnalysisSchema:
        """Без topics и vibe это не портрет интересов, а огрызок оборванного ответа."""
        if not self.topics or not self.vibe:
            raise ValueError("ответ неполный: нужны непустые topics и vibe")
        return self

    @field_validator("topics", mode="before")
    @classmethod
    def _topics(cls, value: Any) -> list[str]:
        return clean_items(value, max_items=MAX_TOPICS)

    @field_validator("preferred_genres", mode="before")
    @classmethod
    def _genres(cls, value: Any) -> list[str]:
        return clean_items(value, max_items=MAX_GENRES)

    @field_validator("lifestyle_tags", mode="before")
    @classmethod
    def _lifestyle(cls, value: Any) -> list[str]:
        return clean_items(value, max_items=MAX_LIFESTYLE_TAGS)

    @field_validator("vibe", mode="before")
    @classmethod
    def _vibe(cls, value: Any) -> str:
        return _clip(value, MAX_VIBE_CHARS)

    @field_validator("notes", mode="before")
    @classmethod
    def _notes(cls, value: Any) -> str:
        return _clip(value, MAX_NOTES_CHARS)


class ShowRecommendationSchema(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=MAX_TITLE_CHARS)
    title_ru: str = ""
    year: int | None = None
    genre: str = ""
    description: str = ""
    why_recommended: str = ""
    alternatives: list[str] = Field(default_factory=list)

    @field_validator("title", mode="before")
    @classmethod
    def _title(cls, value: Any) -> Any:
        # Пустой/отсутствующий title остаётся ошибкой — это главное поле.
        return value.strip() if isinstance(value, str) else value

    @field_validator("title_ru", "genre", mode="before")
    @classmethod
    def _short_text(cls, value: Any) -> str:
        return _clip(value, MAX_TITLE_CHARS)

    @field_validator("description", "why_recommended", mode="before")
    @classmethod
    def _long_text(cls, value: Any) -> str:
        return _clip(value, MAX_TEXT_CHARS)

    @field_validator("year", mode="before")
    @classmethod
    def _year(cls, value: Any) -> int | None:
        """Год вне диапазона или нечисловой → None, а не падение всего запуска."""
        if isinstance(value, bool):
            return None
        try:
            year = int(str(value).strip()[:4]) if isinstance(value, str) else int(value)
        except (TypeError, ValueError):
            return None
        return year if MIN_YEAR <= year <= MAX_YEAR else None

    @field_validator("alternatives", mode="before")
    @classmethod
    def _alternatives(cls, value: Any) -> list[str]:
        return clean_items(value, max_items=MAX_ALTERNATIVES + 1, max_chars=MAX_TITLE_CHARS)

    @model_validator(mode="after")
    def _drop_title_from_alternatives(self) -> ShowRecommendationSchema:
        if not self.why_recommended:
            # why_recommended — 6-е из 7 полей: если оно пусто, ответ почти наверняка оборван.
            raise ValueError("ответ неполный: нужно непустое why_recommended")
        main = self.title.casefold()
        self.alternatives = [alt for alt in self.alternatives if alt.casefold() != main][:MAX_ALTERNATIVES]
        return self
