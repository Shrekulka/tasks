"""Печатает бесплатные модели провайдера после того же fail-closed фильтра, что и конвейер.

Запуск из корня проекта: python -m scripts.list_free_models   (или python scripts/list_free_models.py)
По списку выбирайте значения для LLM_MODELS в .env. Каталог моделей публичный: ключ в этом запросе не отправляется,
поэтому скрипт работает и без LLM_API_KEYS.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cib.env_config import ConfigError, load_llm_env_config
from cib.llm.backends import BackendError
from cib.llm.openrouter import fetch_catalog, select_free_models


def main() -> int:
    try:
        config = load_llm_env_config(require_keys=False)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 3
    try:
        models = select_free_models(fetch_catalog(config.base_url, config.timeout_seconds), pinned=config.models,
                                    blocklist=config.models_blocklist, min_context=config.min_context)
    except BackendError as exc:
        print(f"Каталог недоступен: {exc}", file=sys.stderr)
        return 1
    if not models:
        print("Бесплатных моделей, прошедших фильтр, нет.")
        return 2
    print(f"Бесплатные модели ({config.provider}); сначала закреплённые в LLM_MODELS, затем без обязательного размышления, с structured outputs, контекст по убыванию:")
    for m in models:
        flags = ", ".join(f for f, on in (("json_schema", m.structured_outputs), ("json_object", m.response_format and not m.structured_outputs),
                                           ("обязательное размышление", m.reasoning_mandatory)) if on) or "-"
        print(f"  {m.id}  контекст={m.context_length}  [{flags}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
