"""Базовый класс детектора, реестр и общие помощники.

Чтобы добавить новый индикатор: создайте подкласс Detector с @register, реализуйте compute() и decide(),
добавьте блок в config -> detectors. Правок в остальном коде не требуется.
"""
from __future__ import annotations

import importlib
import pkgutil
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import ClassVar

import numpy as np
import pandas as pd

from ..context import Context
from ..utils import SafeDict, Threshold

REGISTRY: dict[str, type["Detector"]] = {}


def register(cls: type["Detector"]) -> type["Detector"]:
    if not getattr(cls, "name", None):
        raise TypeError(f"{cls.__name__}: не задан атрибут name")
    REGISTRY[cls.name] = cls
    return cls


def discover(extra_modules: list[str] | None = None) -> dict[str, type["Detector"]]:
    """Импортирует все модули пакета detectors и внешние плагины - они регистрируются декоратором."""
    pkg_path = importlib.import_module(__package__).__path__
    for mod in pkgutil.iter_modules(pkg_path):
        if mod.name != "base":
            importlib.import_module(f"{__package__}.{mod.name}")
    for name in extra_modules or []:
        importlib.import_module(name)
    return REGISTRY


@dataclass
class Computation:
    """Результат вычислений детектора до применения порогов."""
    metrics: pd.DataFrame                       # индекс - account_id
    edges: pd.DataFrame | None = None           # колонки a, b, weight (a < b)
    post_flags: pd.Series | None = None         # bool по индексу постов
    summary: dict = field(default_factory=dict)


@dataclass
class DetectorResult:
    name: str
    weight: float
    metrics: pd.DataFrame        # колонки с префиксом "<name>."
    flags: pd.Series
    evidence: pd.Series          # текстовое пояснение для помеченных аккаунтов
    edges: pd.DataFrame | None
    post_flags: pd.Series | None
    summary: dict


class Detector(ABC):
    name: ClassVar[str] = ""
    description: ClassVar[str] = ""
    required_fields: ClassVar[tuple[str, ...]] = ()
    evidence_template: ClassVar[str] = ""
    fill_missing: ClassVar[bool] = True      # False: отсутствующая метрика остаётся NaN и не даёт срабатывания

    def __init__(self, params: dict | None = None, weight: float = 1.0):
        self.params = params or {}
        self.weight = float(weight)

    # --- API для наследников ---------------------------------------------------------------------
    @abstractmethod
    def compute(self, ctx: Context) -> Computation: ...

    @abstractmethod
    def decide(self, metrics: pd.DataFrame, ctx: Context) -> pd.Series:
        """bool-серия по аккаунтам; пороги брать через self.thr(...)."""

    def thr(self, key: str, values: pd.Series | None = None) -> float:
        if key not in self.params:
            raise KeyError(f"{self.name}: нет параметра {key!r} в config -> detectors.{self.name}.params")
        return Threshold(self.params[key]).resolve(values if values is not None else pd.Series(dtype=float))

    def fixed(self, key: str) -> float:
        """Порог, который нельзя вывести из распределения метрики (число; правила q/mad здесь не имеют смысла)."""
        if key not in self.params:
            raise KeyError(f"{self.name}: нет параметра {key!r} в config -> detectors.{self.name}.params")
        rule = Threshold(self.params[key])
        if rule.kind != "abs":
            raise ValueError(f"{self.name}: параметр {key!r} должен быть числом, правило {rule.spec!r} здесь не применимо")
        return rule.arg

    # --- общая логика ------------------------------------------------------------------------------
    def missing_fields(self, ctx: Context) -> list[str]:
        return [f for f in self.required_fields if not ctx.dataset.has(f)]

    def run(self, ctx: Context) -> DetectorResult:
        ids = ctx.dataset.account_ids
        comp = self.compute(ctx)
        raw = comp.metrics.reindex(ids)
        if self.fill_missing:
            raw = raw.fillna(0)
        flags = self.decide(raw, ctx).reindex(ids).fillna(False).astype(bool)
        evidence = pd.Series("", index=ids, dtype=object)
        if self.evidence_template:
            for acc in flags[flags].index:
                evidence[acc] = self.evidence_template.format_map(SafeDict(raw.loc[acc].to_dict()))
        edges = comp.edges
        if edges is not None and not edges.empty:
            edges = edges.copy()
            swap = edges["a"] > edges["b"]
            edges.loc[swap, ["a", "b"]] = edges.loc[swap, ["b", "a"]].to_numpy()
        return DetectorResult(self.name, self.weight, raw.add_prefix(f"{self.name}."), flags, evidence,
                              edges, comp.post_flags, comp.summary)


def summarize_cross_pairs(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, np.ndarray]:
    """Агрегация пар постов между аккаунтами -> (метрики аккаунтов, рёбра, индексы затронутых постов).

    Вес ребра = min(число различных постов a, число различных постов b), чтобы массовое
    дублирование одного слогана не раздувало связь квадратично.
    """
    if frame.empty:
        return (pd.DataFrame(columns=["matched_posts", "partners"], dtype=float),
                pd.DataFrame(columns=["a", "b", "weight", "days"]), np.array([], dtype=int))
    edges = frame.groupby(["acc_a", "acc_b"]).agg(
        posts_a=("post_a", "nunique"), posts_b=("post_b", "nunique"), days=("day_a", "nunique")).reset_index()
    edges["weight"] = edges[["posts_a", "posts_b"]].min(axis=1)
    edges = edges.rename(columns={"acc_a": "a", "acc_b": "b"})[["a", "b", "weight", "days"]]
    posts = pd.concat([frame[["acc_a", "post_a"]].set_axis(["acc", "post"], axis=1),
                       frame[["acc_b", "post_b"]].set_axis(["acc", "post"], axis=1)]).drop_duplicates()
    matched = posts.groupby("acc").size()
    links = pd.concat([edges[["a", "b"]].set_axis(["acc", "other"], axis=1),
                       edges[["b", "a"]].set_axis(["acc", "other"], axis=1)])
    partners = links.groupby("acc")["other"].nunique()
    metrics = pd.DataFrame({"matched_posts": matched, "partners": partners}).fillna(0)
    return metrics, edges, posts["post"].unique().astype(int)


def posts_flag_series(ctx: Context, post_idx: np.ndarray) -> pd.Series:
    return pd.Series(ctx.dataset.posts.index.isin(post_idx), index=ctx.dataset.posts.index)
