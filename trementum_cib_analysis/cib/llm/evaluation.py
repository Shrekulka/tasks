"""Оценка надёжности LLM-разметки: метрики согласия для классификации и проверки валидности, обоснованности и устойчивости.

Проверки: валидность схемы (ok_rate), обоснованность цитаты (grounded_rate), доля запасных меток, устойчивость к порядку определений
в промпте (consistency), согласие с правилами и с ручной разметкой (accuracy, Cohen's kappa)."""
from __future__ import annotations

import itertools

import pandas as pd
from ..validation import agreement  # noqa: F401  (общая реализация; реэкспорт для cib.llm)


def consistency(classifier, items, seeds=(None, 1, 2)) -> dict:
    """Одни и те же тексты с разным порядком определений нарративов: доля одинаковых ответов и средняя попарная kappa."""
    runs = []
    for n, s in enumerate(seeds, 1):
        classifier.log.info("LLM: проверка устойчивости, проход %d/%d", n, len(seeds))
        runs.append(classifier.classify(items, variant_seed=s)["narrative"])
    df = pd.concat(runs, axis=1, keys=range(len(runs)))
    same = float((df.nunique(axis=1) == 1).mean())
    kappas = [agreement(df[i], df[j])["kappa"] for i, j in itertools.combinations(df.columns, 2)]
    kappas = [k for k in kappas if k is not None]
    return {"n_runs": len(runs), "identical_share": same, "mean_pairwise_kappa": float(sum(kappas) / len(kappas)) if kappas else None}


def reliability_report(res: pd.DataFrame, rules: pd.Series | None = None, reference: pd.Series | None = None, consistency_result: dict | None = None) -> dict:
    llm = res[res.label_method == "llm"]
    model_column = res["model"] if "model" in res else pd.Series("", index=res.index)
    model_responses = res[model_column.fillna("").astype(str).str.len() > 0]
    rep = {"n": int(len(res)), "ok_rate": float(res.ok.mean()), "fallback_rate": float((res.label_method == "fallback").mean()),
           "grounded_rate": float(model_responses.grounded.mean()) if len(model_responses) else None,
           "grounded_n": int(model_responses.grounded.sum()), "model_response_n": int(len(model_responses)),
           "accepted_llm_grounded_rate": float(llm.grounded.mean()) if len(llm) else None,
           "grounding_rejected_n": int(((res.label_method == "fallback") & res.error.fillna("").str.startswith("ungrounded evidence quote")).sum()),
           "cache_hit_rate": float(res.cache_hit.mean()), "mean_attempts": float(res.attempts.mean()),
           "prompt_tokens": int(res.prompt_tokens.fillna(0).sum()),
           "completion_tokens": int(res.completion_tokens.fillna(0).sum())}
    if rules is not None:
        rep["vs_rules"] = agreement(res.narrative, rules)
    if reference is not None:
        rep["vs_reference"] = agreement(res.narrative, reference)
    if consistency_result:
        rep["consistency"] = consistency_result
    return rep
