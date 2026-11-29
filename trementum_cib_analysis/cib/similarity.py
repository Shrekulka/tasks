"""Поиск похожих объектов (тексты, хэштеги, имена) - одна реализация для всех детекторов.

Слабое место при росте данных - O(n^2) в brute-force. Для >100k постов замените
TfidfCharSimilarity на реализацию с MinHash/LSH или ANN-индексом: интерфейс не изменится.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.neighbors import NearestNeighbors

from .config import Config


def radius_pairs(matrix, min_similarity: float) -> pd.DataFrame:
    """Все пары строк (i<j) с косинусным сходством >= min_similarity. Работает с sparse и dense."""
    n = matrix.shape[0]
    if n < 2:
        return pd.DataFrame({"i": [], "j": [], "sim": []}).astype({"i": int, "j": int, "sim": float})
    nn = NearestNeighbors(radius=max(0.0, 1.0 - min_similarity), metric="cosine", algorithm="brute").fit(matrix)
    dist, idx = nn.radius_neighbors(matrix)
    counts = [len(r) for r in idx]
    i = np.repeat(np.arange(n), counts)
    j = np.concatenate(idx) if sum(counts) else np.array([], dtype=int)
    d = np.concatenate(dist) if sum(counts) else np.array([], dtype=float)
    keep = i < j
    return pd.DataFrame({"i": i[keep], "j": j[keep], "sim": 1.0 - d[keep]})


class TextSimilarity(ABC):
    @abstractmethod
    def pairs(self, texts: pd.Series, min_similarity: float) -> pd.DataFrame:
        """DataFrame[post_a, post_b, sim] в индексах texts."""


class TfidfCharSimilarity(TextSimilarity):
    def __init__(self, ngram_range=(3, 5)):
        self.ngram_range = tuple(ngram_range)

    def pairs(self, texts: pd.Series, min_similarity: float) -> pd.DataFrame:
        if len(texts) < 2:
            return pd.DataFrame({"post_a": [], "post_b": [], "sim": []})
        x = TfidfVectorizer(analyzer="char_wb", ngram_range=self.ngram_range, min_df=1).fit_transform(texts.values)
        raw = radius_pairs(x, min_similarity)
        labels = texts.index.to_numpy()
        return pd.DataFrame({"post_a": labels[raw.i.to_numpy()], "post_b": labels[raw.j.to_numpy()], "sim": raw.sim.to_numpy()})


SIMILARITY_METHODS = {"tfidf_char": TfidfCharSimilarity}


class PairTable:
    """Пары похожих постов с атрибутами аккаунтов/времени. Считается один раз, фильтруется на лету."""

    def __init__(self, frame: pd.DataFrame):
        self.frame = frame

    @classmethod
    def build(cls, posts: pd.DataFrame, texts: pd.Series, sim: TextSimilarity, floor: float) -> "PairTable":
        raw = sim.pairs(texts, floor)
        f = raw.copy()
        f["acc_a"] = posts["account_id"].to_numpy()[f.post_a.to_numpy().astype(int)]
        f["acc_b"] = posts["account_id"].to_numpy()[f.post_b.to_numpy().astype(int)]
        f["ts_a"] = posts["ts"].to_numpy()[f.post_a.to_numpy().astype(int)]
        f["ts_b"] = posts["ts"].to_numpy()[f.post_b.to_numpy().astype(int)]
        f["day_a"] = posts["day"].to_numpy()[f.post_a.to_numpy().astype(int)]
        f["gap"] = (f.ts_a - f.ts_b).abs()
        return cls(f)

    @classmethod
    def empty(cls) -> "PairTable":
        cols = ["post_a", "post_b", "sim", "acc_a", "acc_b", "ts_a", "ts_b", "day_a", "gap"]
        return cls(pd.DataFrame({c: [] for c in cols}))

    def at(self, threshold: float) -> "PairTable":
        return PairTable(self.frame[self.frame.sim >= threshold])

    def same(self) -> pd.DataFrame:
        return self.frame[self.frame.acc_a == self.frame.acc_b]

    def cross(self) -> pd.DataFrame:
        """Пары между разными аккаунтами; ориентация нормализована: acc_a < acc_b."""
        f = self.frame[self.frame.acc_a != self.frame.acc_b].copy()
        swap = (f.acc_a > f.acc_b).to_numpy()
        for a, b in (("acc_a", "acc_b"), ("post_a", "post_b"), ("ts_a", "ts_b")):
            f.loc[swap, [a, b]] = f.loc[swap, [b, a]].to_numpy()
        return f

    def __len__(self) -> int:
        return len(self.frame)


def build_text_similarity(cfg: Config) -> TextSimilarity:
    s = cfg.section("similarity")
    method = s.get("method", "tfidf_char")
    if method not in SIMILARITY_METHODS:
        raise ValueError(f"Неизвестный similarity.method={method!r}; доступно: {sorted(SIMILARITY_METHODS)}")
    return SIMILARITY_METHODS[method](ngram_range=s.get("ngram_range", (3, 5)))
