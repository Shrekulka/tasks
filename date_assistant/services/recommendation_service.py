# services/recommendation_service.py

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from config.logger_config import get_logger
from interfaces.llm import LLMInterface, LLMResponseError
from models.llm_schemas import MAX_ALTERNATIVES, InterestAnalysisSchema, ShowRecommendationSchema
from models.profile import InstagramProfile
from models.recommendation import InterestProfile, ShowRecommendation
from utils.platforms import normalize_platforms

T = TypeVar("T", bound=BaseModel)

logger = get_logger(__name__)

_PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
_PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")

DEFAULT_CONTEXT = "сериал для романтического вечера вдвоём"
INTERESTS_MAX_TOKENS = 800
RECOMMENDATION_MAX_TOKENS = 1000


@lru_cache(maxsize=8)
def _load_prompt(filename: str) -> str:
    """Прочитать файл промпта (один раз за процесс)."""
    path = _PROMPTS_DIR / filename
    if not path.is_file():
        raise FileNotFoundError(f"Промпт не найден: {path}")
    return path.read_text(encoding="utf-8")


def render_prompt(template: str, **values: object) -> str:
    """
    Подставить значения в шаблон за ОДИН проход.

    Почему не цепочка ``.replace("{a}", ...).replace("{b}", ...)``:
    текст, вставленный первой заменой, сканировался второй. Если в интересах
    (данных из Instagram, прошедших через LLM) встретится «{platforms}»,
    он тоже подменялся. Здесь вставленный текст повторно не просматривается,
    а неизвестные {плейсхолдеры} остаются как есть.
    """

    def substitute(match: re.Match[str]) -> str:
        key = match.group(1)
        return str(values[key]) if key in values else match.group(0)

    return _PLACEHOLDER_RE.sub(substitute, template)


def _parse_llm_json(text: str, context: str = "") -> dict:
    """
    Преобразовать ответ LLM в JSON-словарь.

    Поддерживает обычный JSON, JSON в markdown-блоке, JSON с текстом вокруг
    и восстановление через json_repair. Корень обязан быть объектом.
    """
    if not isinstance(text, str):
        raise LLMResponseError(f"Ответ LLM должен быть строкой: {context}")

    text = text.strip()
    if not text:
        raise LLMResponseError(f"LLM вернула пустой ответ: {context}")

    def as_object(candidate: str) -> dict | None:
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            return None
        return data if isinstance(data, dict) else None

    candidates: list[str] = [text]

    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL | re.IGNORECASE)
    if fenced:
        candidates.append(fenced.group(1))

    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        candidates.append(text[start : end + 1])

    for candidate in candidates:
        data = as_object(candidate)
        if data is not None:
            return data

    # Оборванный ответ (модель упёрлась в лимит токенов) НЕ чиним: json_repair превращает огрызок
    # {"topics": ["путе в «валидный» объект с тематикой «путе». Целый ответ заканчивается на «}».
    if not text.rstrip("`\n\r\t ").endswith("}"):
        raise LLMResponseError(f"Ответ LLM оборван, не закрыт «}}» ({context}): {text[-120:]}")

    try:
        from json_repair import repair_json

        data = as_object(repair_json(text))
        if data is not None:
            return data
    except ImportError:
        logger.warning("json_repair не установлен")
    except (ValueError, TypeError):
        logger.warning("Не удалось восстановить JSON: %s", context)

    raise LLMResponseError(f"Не удалось получить корректный JSON ({context}). Ответ LLM: {text[:500]}")


def validate_llm_response(response: str, schema: type[T], context: str) -> T:
    """Разобрать ответ LLM и проверить его по схеме."""
    data = _parse_llm_json(response, context=context)
    try:
        return schema.model_validate(data)
    except ValidationError as exc:
        raise LLMResponseError(f"Неверная структура ответа LLM ({context}): {exc}") from exc


class RecommendationService:
    """
    Двухшаговый сервис рекомендации сериала через LLM.

    ШАГ 1: analyze_interests(profile) → InterestProfile   (prompts/interests.txt)
    ШАГ 2: recommend_show(interests)  → ShowRecommendation (prompts/recommendations.txt)

    Общие правила безопасности вынесены в system-промпт (prompts/system.txt):
    данные из Instagram и производные от них интересы — недоверенный ввод.
    """

    def __init__(
        self,
        llm: LLMInterface,
        platforms: list[str] | None = None,
        *,
        context: str = DEFAULT_CONTEXT,
        output_retries: int = 1,
    ) -> None:
        if output_retries < 0:
            raise ValueError("output_retries не может быть отрицательным")

        self._llm = llm
        self._platforms = normalize_platforms(platforms)
        self._context = context.strip() or DEFAULT_CONTEXT
        self._output_retries = output_retries

        self._system = _load_prompt("system.txt")
        self._interests_tpl = _load_prompt("interests.txt")
        self._recommendations_tpl = _load_prompt("recommendations.txt")
        logger.debug("RecommendationService: модель %s", llm.get_model_name())

    @property
    def model_name(self) -> str:
        return self._llm.get_model_name()

    def _complete_and_validate(self, *, prompt: str, schema: type[T], context: str, max_tokens: int) -> T:
        """
        Вызвать LLM и проверить ответ. Невалидный ответ (не JSON / не схема)
        запрашивается повторно ``output_retries`` раз; ошибки API (LLMError)
        повторяются на уровне провайдера и здесь пробрасываются сразу.
        """
        attempts = self._output_retries + 1
        last_error: LLMResponseError | None = None

        def is_valid(text: str) -> bool:
            try:
                validate_llm_response(response=text, schema=schema, context=context)
            except LLMResponseError:
                return False
            return True

        for attempt in range(1, attempts + 1):
            # Провайдеры с перебором моделей (OpenRouter) сами переходят на другую модель,
            # если ответ не прошёл is_valid; остальные просто вернут ответ.
            response = self._llm.complete_validated(
                prompt, validate=is_valid, system=self._system, max_tokens=max_tokens
            )
            try:
                return validate_llm_response(response=response, schema=schema, context=context)
            except LLMResponseError as exc:
                last_error = exc
                logger.warning("Некорректный ответ LLM (%s), попытка %d/%d: %s", context, attempt, attempts, exc)

        assert last_error is not None
        raise last_error

    def analyze_interests(self, profile: InstagramProfile) -> InterestProfile:
        profile_text = profile.get_text_for_analysis()

        if not profile_text.strip():
            raise ValueError(
                f"В профиле @{profile.username} нет текста для анализа (био, хэштегов, подписей к постам). "
                "Рекомендация была бы выдумкой модели."
            )

        data = self._complete_and_validate(
            prompt=render_prompt(self._interests_tpl, profile_text=profile_text),
            schema=InterestAnalysisSchema,
            context="анализ интересов",
            max_tokens=INTERESTS_MAX_TOKENS,
        )

        interests = InterestProfile(**data.model_dump())
        logger.info("Интересы @%s: %s", profile.username, ", ".join(interests.topics[:3]))
        return interests

    def recommend_show(self, interests: InterestProfile) -> ShowRecommendation:
        prompt = render_prompt(
            self._recommendations_tpl,
            interests_text=interests.to_prompt_text(),
            platforms=", ".join(self._platforms),
            context=self._context,
            alternatives_count=MAX_ALTERNATIVES,
        )

        data = self._complete_and_validate(
            prompt=prompt,
            schema=ShowRecommendationSchema,
            context="рекомендация сериала",
            max_tokens=RECOMMENDATION_MAX_TOKENS,
        )

        show = ShowRecommendation(**data.model_dump())
        logger.info(
            "Рекомендован: '%s' (%s) | Альтернативы: %s",
            show.title,
            show.year if show.year is not None else "год неизвестен",
            ", ".join(show.alternatives) or "(нет)",
        )
        return show
