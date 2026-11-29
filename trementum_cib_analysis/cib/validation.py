"""Оценка надёжности автоматической разметки: выборка для ручной аннотации + согласованность (kappa, P/R/F1, матрица ошибок).

Процесс: draw_sample() -> аннотатор заполняет колонку annotator_label (разметчик НЕ видит метки алгоритма) ->
evaluate() сравнивает с метками алгоритма. Выборка берётся по УНИКАЛЬНЫМ текстам, стратифицированно по метке алгоритма:
иначе один лозунг в сотнях постов делал бы проверку тривиальной. Для оценки по всему корпусу доступна
взвешенная точность (вес = число постов с этим текстом).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.metrics import cohen_kappa_score, confusion_matrix, precision_recall_fscore_support



def read_annotations(path) -> pd.DataFrame:
    """Читает лист разметки; колонка меток называется annotator_label (имя не утверждает, кто размечал: человек, LLM или имитация)."""
    return pd.read_csv(path, dtype={"post_id": str})


def agreement(a: pd.Series, b: pd.Series) -> dict:
    """Согласие двух разметок одних и тех же объектов (по индексу): число, точность, Cohen's kappa (None при единственной метке)."""
    d = pd.concat([a.rename("a"), b.rename("b")], axis=1).dropna()
    if d.empty:
        return {"n": 0, "accuracy": None, "kappa": None}
    labels = sorted(set(d.a) | set(d.b))
    kappa = float(cohen_kappa_score(d.a, d.b, labels=labels)) if len(labels) > 1 else None
    return {"n": int(len(d)), "accuracy": float((d.a == d.b).mean()), "kappa": kappa}


def draw_sample(posts: pd.DataFrame, labels: pd.Series, n: int = 100, per_class_cap: int = 20, seed: int = 42) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Возвращает (лист для аннотатора без меток алгоритма, ключ с метками и весами)."""
    rng = np.random.default_rng(seed)
    df = posts.assign(label=labels)
    df["key"] = df["clean_text"].where(df["clean_text"].str.len() > 0, df["hashtags"].map(" ".join))
    uniq = df.groupby("key").agg(post_id=("post_id", "first"), account_id=("account_id", "first"), text=("text", "first"),
                                 label=("label", "first"), weight=("post_id", "size")).reset_index(drop=True)
    classes = uniq["label"].unique()
    quota = max(1, min(per_class_cap, n // max(len(classes), 1)))
    parts = [g.sample(min(len(g), quota), random_state=int(rng.integers(1 << 31))) for _, g in uniq.groupby("label")]
    sample = pd.concat(parts)
    if len(sample) < n:                                         # добираем до n случайными из оставшихся
        rest = uniq.drop(sample.index)
        sample = pd.concat([sample, rest.sample(min(n - len(sample), len(rest)), random_state=int(rng.integers(1 << 31)))])
    sample = sample.sample(frac=1, random_state=seed).reset_index(drop=True)
    sheet = sample[["post_id", "text"]].assign(annotator_label="")
    return sheet, sample[["post_id", "label", "weight"]]


def evaluate(annotated: pd.DataFrame, key: pd.DataFrame, label_col: str = "annotator_label") -> dict:
    d = annotated[["post_id", label_col]].merge(key, on="post_id", how="inner").dropna(subset=[label_col])
    d = d[d[label_col].astype(str).str.len() > 0]
    if d.empty:
        raise ValueError("Нет размеченных строк")
    y_true, y_pred = d[label_col].astype(str), d["label"].astype(str)
    labs = sorted(set(y_true) | set(y_pred))
    p, r, f, s = precision_recall_fscore_support(y_true, y_pred, labels=labs, zero_division=0)
    w = d["weight"].to_numpy(dtype=float)
    return {
        "n": int(len(d)), "labels": labs,
        "accuracy": float((y_true == y_pred).mean()),
        "accuracy_weighted_by_posts": float(((y_true == y_pred).to_numpy() * w).sum() / w.sum()),
        "cohen_kappa": float(cohen_kappa_score(y_true, y_pred, labels=labs)),
        "per_class": pd.DataFrame({"label": labs, "precision": p, "recall": r, "f1": f, "support_reference": s}).round(3),
        "confusion": pd.DataFrame(confusion_matrix(y_true, y_pred, labels=labs), index=[f"reference:{l}" for l in labs],
                                  columns=[f"rule:{l}" for l in labs]),
    }
