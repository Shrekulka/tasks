"""LLM-подсистема: порт ChatBackend (+адаптеры), схема Pydantic, промпты, кэш, трассировка, классификатор, оценка надёжности."""
from __future__ import annotations

from pathlib import Path

from .backends import BACKENDS, BackendError, ChatBackend, ChatResult, FallbackBackend, QuotaExhausted, build_backend, register_backend  # noqa: F401
from .cache import JsonlCache
from .openrouter import OpenRouterBackend, ModelInfo, select_free_models  # noqa: F401  (регистрирует backend 'openrouter')
from .classifier import Item, StructuredLLMClassifier, grounding_score  # noqa: F401
from .evaluation import agreement, consistency, reliability_report  # noqa: F401
from .tracing import Tracer


def build_classifier(cfg, log, out_dir) -> StructuredLLMClassifier:
    """Собирает классификатор из конфигурации. Бросает BackendError, если провайдер не настроен (вызывающий код деградирует к правилам)."""
    spec = cfg.section("llm")
    backend = build_backend(spec)
    out = Path(out_dir)
    path = lambda p: None if not p else (Path(p) if Path(p).is_absolute() else out / p)
    return StructuredLLMClassifier(backend, spec, cfg.get("content.narratives", []), cfg.get("content.default_narrative", "unclassified"), log,
                                   JsonlCache(path(spec.get("cache_path"))), Tracer(path(spec.get("trace_path"))))
