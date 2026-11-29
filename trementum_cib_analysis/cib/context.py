"""Общий контекст запуска: конфиг, датасет, логгер и лениво вычисляемые общие сервисы (кэш пар сходства)."""
from __future__ import annotations

import logging
from functools import cached_property

import pandas as pd

from .config import Config
from .dataset import Dataset
from .similarity import PairTable, build_text_similarity


class Context:
    def __init__(self, cfg: Config, dataset: Dataset, logger: logging.Logger):
        self.cfg, self.dataset, self.log = cfg, dataset, logger

    @property
    def threshold(self) -> float:
        return float(self.cfg.get("similarity.threshold", 0.85))

    @cached_property
    def all_pairs(self) -> PairTable:
        """Пары постов со сходством >= (threshold - sweep); нужны для проверки устойчивости."""
        ds, cfg = self.dataset, self.cfg
        if not ds.has("clean_text"):
            return PairTable.empty()
        min_chars = int(cfg.get("preprocess.min_text_chars", 15))
        texts = ds.posts["clean_text"]
        eligible = texts[texts.str.len() >= min_chars]
        floor = max(0.0, self.threshold - float(cfg.get("similarity.sweep", 0.10)))
        self.log.info("Индекс сходства: %d из %d постов пригодны для сравнения (>= %d символов), порог %.2f (floor %.2f)",
                      len(eligible), len(texts), min_chars, self.threshold, floor)
        return PairTable.build(ds.posts, eligible, build_text_similarity(cfg), floor)

    @cached_property
    def pairs(self) -> PairTable:
        """Рабочая таблица пар на основном пороге."""
        return self.all_pairs.at(self.threshold)

    @cached_property
    def eligible_mask(self):
        min_chars = int(self.cfg.get("preprocess.min_text_chars", 15))
        if not self.dataset.has("clean_text"):
            return pd.Series(False, index=self.dataset.posts.index, dtype=bool)
        return self.dataset.posts["clean_text"].str.len() >= min_chars
