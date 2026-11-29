"""Нулевые модели: сколько синхронных пар похожих постов возникло бы без связи текста и времени.

Фиксируем пары "похожий текст у разных аккаунтов" и случайно меняем время постов по правилу стратегии.
Распределение числа пар в окне даёт базовую линию. Стратегии (каждая - отдельный класс, добавляются без правок ядра):

  within_day          (N1) перемешать время между всеми постами одних суток.   Нижняя граница: стирает ритм аккаунтов.
  shift_account_days  (N2) сдвинуть каждый аккаунт на случайное число суток.    Верхняя граница: волна совпадает "по дням".
  block_swap_day      (N3) переставить суточные блоки аккаунтов целиком.         Рабочая модель: сохраняет объём по дням,
                           присутствие аккаунтов по дням и их серийность; ломает только расклад внутри суток.
  within_account, within_account_day - дополнительные варианты для чувствительности.

Статистики (одни и те же перестановки):
  pairs  - число пар похожих постов в окне; раздувается серийностью: 3 поста одного аккаунта рядом с чужим постом = 3 пары.
  events - число независимых кластеров (связные компоненты постов, соединённых такими парами); серия = 1 кластер,
           но кластер из 5 аккаунтов тоже = 1 (статистика теряет мощность на группах).
  links  - сумма по кластерам (число различных аккаунтов - 1): не зависит от длины серии и растёт с числом связанных аккаунтов.
Результат оценивается сразу для списка окон; p-значения корректируются на число окон (Бенджамини-Хохберг).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.sparse.csgraph import connected_components

from .context import Context

DAY = 86400.0


class ShuffleStrategy(ABC):
    name: str = ""
    description: str = ""

    def prepare(self, posts: pd.DataFrame) -> None:
        """Единоразовая подготовка структур (группы, блоки)."""

    @abstractmethod
    def shuffle(self, ts: np.ndarray, rng: np.random.Generator) -> np.ndarray:
        """Возвращает новый массив времён (длина = число постов)."""


class _GroupPermute(ShuffleStrategy):
    keys: list[str] = []

    def prepare(self, posts):
        self.groups = [ix for ix in posts.groupby(self.keys).indices.values() if len(ix) > 1]

    def shuffle(self, ts, rng):
        t = ts.copy()
        for ix in self.groups:
            t[ix] = rng.permutation(t[ix])
        return t


class WithinDay(_GroupPermute):
    name, keys = "within_day", ["day"]
    description = "N1: перемешать время между всеми постами одних суток (нижняя граница)"


class WithinAccount(_GroupPermute):
    name, keys = "within_account", ["account_id"]
    description = "перемешать времена внутри аккаунта (сохраняет набор времён аккаунта)"


class WithinAccountDay(_GroupPermute):
    name, keys = "within_account_day", ["account_id", "day"]
    description = "перемешать времена внутри аккаунта и суток"


class ShiftAccountDays(ShuffleStrategy):
    name = "shift_account_days"
    description = "N2: циклически сдвинуть каждый аккаунт на случайное число суток (верхняя граница)"

    def prepare(self, posts):
        self.groups = list(posts.groupby("account_id").indices.values())
        self.t0 = float(posts["ts"].min())
        self.n_days = max(int(np.ceil((float(posts["ts"].max()) - self.t0 + 1.0) / DAY)), 1)

    def shuffle(self, ts, rng):
        t = ts.copy()
        for ix in self.groups:
            k = int(rng.integers(0, self.n_days))
            t[ix] = self.t0 + np.mod(ts[ix] - self.t0 + k * DAY, self.n_days * DAY)
        return t


class BlockSwapDay(ShuffleStrategy):
    name = "block_swap_day"
    description = "N3: переставить суточные блоки аккаунтов целиком (рабочая модель)"

    def prepare(self, posts):
        self.days = []
        for _, g in posts.groupby("day"):
            labels = g.index.to_numpy()
            self.days.append([labels[b] for b in g.groupby("account_id").indices.values()])

    def shuffle(self, ts, rng):
        t = ts.copy()
        for blocks in self.days:
            if len(blocks) < 2:
                continue
            starts = np.array([ts[b].min() for b in blocks])
            perm = rng.permutation(len(blocks))
            for k, b in enumerate(blocks):
                t[b] = ts[b] - starts[k] + starts[perm[k]]
        return t


STRATEGIES: dict[str, type[ShuffleStrategy]] = {
    c.name: c for c in (WithinDay, ShiftAccountDays, BlockSwapDay, WithinAccount, WithinAccountDay)}


STATISTICS = ("pairs", "events", "links")


@dataclass
class NullResult:
    strategy: str
    statistic: str
    window_sec: float
    observed: int
    null_mean: float
    null_std: float
    z_score: float
    excess_ratio: float
    p_value: float
    p_adjusted: float
    supports: bool
    n_permutations: int
    null: np.ndarray

    def to_dict(self) -> dict:
        d = {k: v for k, v in self.__dict__.items() if k != "null"}
        return {k: (float(v) if isinstance(v, np.floating) else v) for k, v in d.items()}


def benjamini_hochberg(p: np.ndarray) -> np.ndarray:
    """Поправка Бенджамини-Хохберга (контроль FDR) для массива p-значений."""
    p = np.asarray(p, dtype=float)
    n = len(p)
    order = np.argsort(p)
    adj = np.empty(n)
    prev = 1.0
    for rank, i in zip(range(n, 0, -1), order[::-1]):
        prev = min(prev, p[i] * n / rank)
        adj[i] = prev
    return adj


class PermutationNullModel:
    def __init__(self, ctx: Context, windows: list[float], n_perm: int, alpha: float, seed: int, statistics=("pairs", "events", "links")):
        self.ctx, self.windows = ctx, sorted(float(w) for w in windows)
        self.n_perm, self.alpha, self.seed = n_perm, alpha, seed
        bad = [x for x in statistics if x not in STATISTICS]
        if bad:
            raise ValueError(f"Неизвестные статистики {bad}; доступно: {list(STATISTICS)}")
        self.statistics = list(statistics)

    def run(self, strategy_name: str) -> list[NullResult]:
        """Один проход перестановок -> результаты для всех окон и статистик."""
        if strategy_name not in STRATEGIES:
            raise ValueError(f"Неизвестная стратегия {strategy_name!r}; доступно: {sorted(STRATEGIES)}")
        posts = self.ctx.dataset.posts
        cross = self.ctx.pairs.cross()
        a, b = cross.post_a.to_numpy().astype(int), cross.post_b.to_numpy().astype(int)
        ts = posts["ts"].to_numpy()
        win, n = np.array(self.windows), len(posts)
        codes = pd.factorize(posts["account_id"])[0]
        observed = self._counts(ts, a, b, win, n, codes)
        strat = STRATEGIES[strategy_name]()
        strat.prepare(posts)
        rng = np.random.default_rng(self.seed)
        null = {st: np.zeros((self.n_perm, len(win)), dtype=int) for st in self.statistics}
        if len(cross):
            for k in range(self.n_perm):
                c = self._counts(strat.shuffle(ts, rng), a, b, win, n, codes)
                for st in self.statistics:
                    null[st][k] = c[st]
        out = []
        for st in self.statistics:
            p = np.array([(1 + int((null[st][:, j] >= observed[st][j]).sum())) / (1 + self.n_perm) for j in range(len(win))])
            p_adj = benjamini_hochberg(p)                      # поправка на число окон внутри (стратегия, статистика)
            for j, w in enumerate(win):
                mean = float(null[st][:, j].mean())
                std = float(null[st][:, j].std(ddof=1)) if self.n_perm > 1 else 0.0
                obs = int(observed[st][j])
                out.append(NullResult(strategy_name, st, float(w), obs, mean, std, (obs - mean) / std if std > 0 else 0.0,
                                      float(obs / mean) if mean > 0 else float("nan"), float(p[j]), float(p_adj[j]),
                                      bool(p_adj[j] <= self.alpha), self.n_perm, null[st][:, j]))
        return out

    def _counts(self, ts: np.ndarray, a: np.ndarray, b: np.ndarray, windows: np.ndarray, n_posts: int, codes: np.ndarray) -> dict[str, np.ndarray]:
        if len(a) == 0:
            return {st: np.zeros(len(windows), dtype=int) for st in self.statistics}
        gap = np.abs(ts[a] - ts[b])
        res = {}
        if "pairs" in self.statistics:
            res["pairs"] = np.array([(gap <= w).sum() for w in windows], dtype=int)
        if "events" in self.statistics or "links" in self.statistics:
            ev, lk = [], []
            n_acc = int(codes.max()) + 1
            for w in windows:
                m = gap <= w
                if not m.any():
                    ev.append(0); lk.append(0)
                    continue
                g = sparse.coo_matrix((np.ones(int(m.sum())), (a[m], b[m])), shape=(n_posts, n_posts))
                _, lab = connected_components(g, directed=False)
                sizes = np.bincount(lab)
                big = sizes[lab] >= 2                                  # посты в кластерах из >= 2 постов
                ev.append(int((sizes >= 2).sum()))
                uniq = np.unique(lab[big].astype(np.int64) * n_acc + codes[big])        # пары (кластер, аккаунт)
                per_cluster = np.bincount((uniq // n_acc).astype(np.int64))
                lk.append(int((per_cluster[per_cluster > 0] - 1).sum()))
            res["events"], res["links"] = np.array(ev, dtype=int), np.array(lk, dtype=int)
        return res
