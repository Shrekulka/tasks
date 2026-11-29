"""Схема ответа LLM: Enum-метки + Pydantic-валидация + «сырой» разбор JSON.

Два уровня защиты: (1) вырезаем JSON из ответа, даже если модель обернула его в markdown-блок или добавила пояснения;
(2) проверяем структуру и допустимые значения схемой Pydantic.
Схема строится ИЗ КОНФИГА (список нарративов и позиций), а не зашита в код.
"""
from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, create_model


class LabelParseError(ValueError):
    """Ответ модели нельзя разобрать или он не соответствует схеме (текст ошибки возвращается модели при повторе)."""


def build_label_model(narratives: list[str], stances: list[str]) -> type[BaseModel]:
    return create_model(
        "PostLabel",
        narrative=(Literal[tuple(narratives)], ...),
        stance=(Literal[tuple(stances)], ...),
        evidence_quote=(str, Field("", max_length=300)),
        confidence=(float, Field(0.5, ge=0.0, le=1.0)),
    )


def extract_json(raw: str) -> dict:
    """Извлекает первый корректный JSON-объект из текста, markdown-блока или ответа с пояснениями."""
    if not raw or not raw.strip():
        raise LabelParseError("empty reply")
    decoder = json.JSONDecoder()
    last_error = None
    for start, char in enumerate(raw):
        if char != "{":
            continue
        try:
            data, _ = decoder.raw_decode(raw[start:])
        except json.JSONDecodeError as exc:
            last_error = exc
            continue
        if isinstance(data, dict):
            return data
    if last_error is not None:
        raise LabelParseError(f"invalid JSON: {last_error}") from last_error
    raise LabelParseError("no JSON object found in the reply")


def parse_label(raw: str, model: type[BaseModel]) -> BaseModel:
    data = extract_json(raw)
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise LabelParseError(f"schema violation ({problems})") from exc
