"""Классификатор постов через LLM: схема Pydantic, повтор с обратной связью об ошибке, кэш, трассировка, проверка обоснованности.

Принципы: температура 0 и ограничение max_tokens, few-shot примеры, структурированный вывод (схема Pydantic),
трассировка вызовов в виде спанов, проверка обоснованности ответа по тексту поста.
LLM только РАЗМЕЧАЕТ тексты; кого помечать подозрительным, решают детекторы и правила оценки.
"""
from __future__ import annotations

import re
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass

import pandas as pd

from .backends import BackendError, ChatBackend, QuotaExhausted
from .cache import JsonlCache, request_key
from .prompts import PromptBuilder
from .schema import LabelParseError, build_label_model, parse_label
from .tracing import Tracer

_TOKEN = re.compile(r"[\w]+", re.UNICODE)
CACHE_VERSION = "structured-llm-v2"


def _tokens(value: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", value or "").casefold()
    return _TOKEN.findall(normalized)


def grounding_score(quote: str, text: str) -> float:
    """Доля цитаты, покрытая самой длинной непрерывной последовательностью слов из поста."""
    quote_tokens = _tokens(quote)
    text_tokens = _tokens(text)
    if not quote_tokens or not text_tokens:
        return 0.0

    previous = [0] * (len(text_tokens) + 1)
    longest = 0
    for quote_token in quote_tokens:
        current = [0] * (len(text_tokens) + 1)
        for index, text_token in enumerate(text_tokens, start=1):
            if quote_token == text_token:
                current[index] = previous[index - 1] + 1
                longest = max(longest, current[index])
        previous = current
    return longest / len(quote_tokens)


@dataclass
class Item:
    key: str
    text: str
    fallback_label: str


class StructuredLLMClassifier:
    def __init__(self, backend: ChatBackend, llm_cfg: dict, narratives: list[dict], default: str, log, cache: JsonlCache | None = None,
                 tracer: Tracer | None = None, sleep=time.sleep):
        self.backend, self.cfg, self.narratives, self.default, self.log = backend, llm_cfg, narratives, default, log
        self.cache, self.tracer, self.sleep = cache or JsonlCache(None), tracer or Tracer(None), sleep
        self.stances = list(llm_cfg.get("stances", ["neutral", "unclear"]))
        self.model = build_label_model([n["name"] for n in narratives] + [default], self.stances)
        self.schema = self.model.model_json_schema()
        self.t = float(llm_cfg.get("temperature", 0))
        self.max_tokens, self.retries = int(llm_cfg.get("max_tokens", 250)), int(llm_cfg.get("max_retries", 3))
        self.backoff, self.g_min = float(llm_cfg.get("backoff_sec", 1.5)), float(llm_cfg.get("grounding_min", 0.8))
        self.require_grounding = bool(llm_cfg.get("require_grounding", False))

    def _builder(self, seed):
        return PromptBuilder(self.cfg.get("task", "Classify the social-media post."), self.narratives, self.default, self.stances,
                             self.cfg.get("few_shot", []), seed)

    def classify(self, items: list[Item], variant_seed: int | None = None, progress_every: int = 5) -> pd.DataFrame:
        if progress_every < 1:
            raise ValueError("progress_every должен быть не меньше 1")
        keys = [item.key for item in items]
        if len(keys) != len(set(keys)):
            raise ValueError("Ключи Item.key должны быть уникальными в одном пакете")
        total, started = len(items), time.monotonic()
        self.log.info("LLM: старт, текстов %d, порядок определений seed=%s", total, variant_seed)
        rows = {}
        for i, it in enumerate(items, 1):
            try:
                rows[it.key] = self.classify_one(it, variant_seed)
            except QuotaExhausted as exc:
                self.log.error("LLM: остановка на тексте %d из %d - исчерпан суточный лимит провайдера. Уже полученные ответы сохранены в кэше; "
                               "повторите запуск после сброса лимита (недостающие тексты будут запрошены заново). %s", i, total, str(exc)[:160])
                raise
            if i % progress_every == 0 or i == total:
                elapsed = time.monotonic() - started
                eta = elapsed / i * (total - i)
                done = Counter(r["label_method"] for r in rows.values())
                self.log.info("LLM: %d/%d | llm=%d fallback=%d из кэша=%d | прошло %.0f с, осталось ~%.0f с",
                              i, total, done["llm"], done["fallback"], sum(r["cache_hit"] for r in rows.values()), elapsed, eta)
        out = pd.DataFrame.from_dict(rows, orient="index")
        models = Counter(m for m in out.get("model", []) if m)
        self.log.info("LLM: готово за %.0f с; ответы моделей (включая отклонённые): %s",
                      time.monotonic() - started, dict(models) or "нет ответов")
        return out

    def classify_one(self, item: Item, variant_seed: int | None = None) -> dict:
        if not item.text.strip():                                # пустой текст: модель не нужна
            return self._record(item, {"narrative": self.default, "stance": "unclear", "evidence_quote": "", "confidence": 1.0}, "rule", 0, "", False, None, None, "")
        messages = self._builder(variant_seed).messages(item.text)
        ckey = request_key(
            CACHE_VERSION,
            self.backend.cache_identity(),
            messages,
            self.schema,
            {
                "temperature": self.t,
                "max_tokens": self.max_tokens,
                "json_mode": self.cfg.get("json_mode", "json_schema"),
            },
        )
        cached = self.cache.get(ckey)
        if cached:
            return self._record(item, cached, "llm", 0, "", True, cached.get("prompt_tokens"), cached.get("completion_tokens"), cached.get("model", ""))
        err, attempts, payload, served_by = "", 0, None, ""
        usage_total = [0, 0]
        has_usage = False
        with self.tracer.span("llm_classify", model=self.cfg.get("model", ""), text_chars=len(item.text)) as meta:
            while attempts < self.retries:
                attempts += 1
                try:
                    res = self.backend.chat(messages, temperature=self.t, max_tokens=self.max_tokens, json_schema=self.schema)
                except QuotaExhausted:
                    raise
                except BackendError as exc:
                    err = str(exc)
                    self.log.warning("LLM: попытка %d/%d не удалась (retryable=%s): %s", attempts, self.retries, exc.retryable, err[:300])
                    if not exc.retryable:
                        break
                    delay = self.backoff * 2 ** (attempts - 1)
                    if exc.retry_after is not None:
                        delay = max(delay, exc.retry_after)
                    self.sleep(delay)
                    continue
                served_by = res.model or served_by
                if res.prompt_tokens is not None:
                    usage_total[0] += int(res.prompt_tokens)
                    has_usage = True
                if res.completion_tokens is not None:
                    usage_total[1] += int(res.completion_tokens)
                    has_usage = True
                try:
                    label = parse_label(res.text, self.model)
                except LabelParseError as exc:
                    err = f"parse: {exc}"
                    self.log.warning("LLM: модель %s вернула неразбираемый ответ (попытка %d/%d): %s | начало ответа: %r",
                                     res.model, attempts, self.retries, exc, res.text[:120])
                    messages = messages + [{"role": "assistant", "content": res.text},
                                           {"role": "user", "content": f"Your reply was invalid ({exc}). Reply with ONLY a valid JSON object that follows the schema."}]
                    continue
                candidate = label.model_dump()
                candidate_grounding = (
                    1.0 if candidate["narrative"] == self.default
                    else grounding_score(candidate["evidence_quote"], item.text)
                )
                if self.require_grounding and candidate_grounding < self.g_min:
                    err = (f"ungrounded evidence quote: score {candidate_grounding:.3f} "
                           f"is below required {self.g_min:.3f}")
                    self.log.warning("LLM: цитата не подтверждена исходным текстом (%.3f < %.3f), повтор %d/%d",
                                     candidate_grounding, self.g_min, attempts, self.retries)
                    messages = messages + [
                        {"role": "assistant", "content": res.text},
                        {"role": "user", "content": (
                            "Your evidence_quote is not a sufficiently long exact contiguous phrase from post_text. "
                            "Choose a shorter verbatim phrase that appears consecutively in post_text, or use the default narrative. "
                            "Return only the required JSON object."
                        )},
                    ]
                    continue
                payload, err = candidate, ""
                break
            meta.update(attempts=attempts, ok=payload is not None, error=err[:120])
        prompt_tokens = usage_total[0] if has_usage else None
        completion_tokens = usage_total[1] if has_usage else None
        if payload is None:
            self.log.warning("LLM: текст %r не размечен после %d попыток (%s) - запасная метка", item.text[:50], attempts, err[:200])
            return self._record(item, None, "fallback", attempts, err, False, prompt_tokens, completion_tokens, served_by)
        self.cache.set(ckey, {**payload, "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens, "model": served_by})
        return self._record(item, payload, "llm", attempts, "", False, prompt_tokens, completion_tokens, served_by)

    def _record(self, item, payload, method, attempts, err, cache_hit, pt, ct, model) -> dict:
        if payload is None:
            return {"narrative": item.fallback_label, "stance": "unclear", "evidence_quote": "", "confidence": 0.0, "grounding_score": 0.0,
                    "grounded": False, "ok": False, "label_method": method, "attempts": attempts, "error": err, "cache_hit": cache_hit,
                    "prompt_tokens": pt, "completion_tokens": ct, "model": model}
        g = grounding_score(payload["evidence_quote"], item.text) if payload["narrative"] != self.default else 1.0
        grounded = g >= self.g_min
        if method == "llm" and self.require_grounding and not grounded:
            return {**self._record(item, None, "fallback", attempts, "ungrounded evidence quote", cache_hit, pt, ct, model), "grounding_score": g}
        return {**{k: payload[k] for k in ("narrative", "stance", "evidence_quote", "confidence")}, "grounding_score": round(g, 3),
                "grounded": grounded, "ok": True, "label_method": method, "attempts": attempts, "error": err, "cache_hit": cache_hit,
                "prompt_tokens": pt, "completion_tokens": ct, "model": model}
