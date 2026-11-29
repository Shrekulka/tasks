"""Поведенческие детекторы: тайминг публикаций, охват, схожесть названий аккаунтов."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import binomtest
from sklearn.feature_extraction.text import TfidfVectorizer

from ..similarity import radius_pairs
from .base import Computation, Detector, register


@register
class BurstPostingDetector(Detector):
    name = "burst_posting"
    description = "Серийная публикация с интервалами короче gap_sec (признак автоматизации)"
    evidence_template = "{burst_share:.0%} of inter-post gaps are below the threshold; median gap {median_gap_sec:.0f} s; {n_posts:.0f} posts"

    def compute(self, ctx):
        gap_sec = float(self.params["gap_sec"])
        p = ctx.dataset.posts.sort_values(["account_id", "ts"])
        gaps = p.groupby("account_id")["ts"].diff()
        frame = pd.DataFrame({"account_id": p["account_id"], "gap": gaps, "burst": gaps <= gap_sec})
        g = frame.groupby("account_id")
        metrics = pd.DataFrame({
            "n_posts": p.groupby("account_id").size(),
            "median_gap_sec": g["gap"].median(),
            "burst_share": g["burst"].sum() / g["gap"].count().replace(0, float("nan")),
            "active_hours": p.groupby("account_id")["hour"].nunique(),
        })
        return Computation(metrics)

    def decide(self, m, ctx):
        return ((m.burst_share >= self.thr("min_burst_share", m.burst_share))
                & (m.n_posts >= self.thr("min_posts", m.n_posts)))


@register
class VolumeReachMismatchDetector(Detector):
    name = "volume_reach_mismatch"
    description = "Много публикаций при аномально низком охвате (слабый индикатор аккаунтов-усилителей)"
    required_fields = ("views",)
    fill_missing = False                       # нет данных о просмотрах - не «нулевой охват»
    evidence_template = "{n_posts:.0f} posts with a median reach of only {median_views:.0f} views"

    def compute(self, ctx):
        g = ctx.dataset.posts.groupby("account_id")
        return Computation(pd.DataFrame({"n_posts": g.size(), "median_views": g["views"].median()}))

    def decide(self, m, ctx):
        return ((m.n_posts >= self.thr("min_posts", m.n_posts))
                & (m.median_views <= self.thr("max_median_views", m.median_views)))


@register
class NameSimilarityDetector(Detector):
    name = "name_similarity"
    description = "Названия аккаунтов подозрительно похожи (клоны, подмена символов)"
    required_fields = ("account_name",)
    evidence_template = "account name resembles {similar_names:.0f} other accounts (max similarity {max_name_similarity:.2f})"

    def compute(self, ctx):
        ds = ctx.dataset
        acc = ds.accounts
        names = acc["account_name"].map(ds.normalizer.normalize_name)
        names = names[names.str.len() > 0]
        if len(names) < 2:
            return Computation(pd.DataFrame({"similar_names": pd.Series(dtype=float)}))
        x = TfidfVectorizer(analyzer="char_wb", ngram_range=tuple(self.params.get("ngram_range", (2, 4)))).fit_transform(names.values)
        raw = radius_pairs(x, self.fixed("min_similarity"))
        ids = names.index.to_numpy()
        edges = pd.DataFrame({"a": ids[raw.i.to_numpy()], "b": ids[raw.j.to_numpy()], "weight": raw.sim.to_numpy()})
        links = pd.concat([edges.set_axis(["acc", "other", "w"], axis=1),
                           edges[["b", "a", "weight"]].set_axis(["acc", "other", "w"], axis=1)])
        g = links.groupby("acc").agg(similar_names=("other", "nunique"), max_name_similarity=("w", "max"))
        return Computation(g, edges)

    def decide(self, m, ctx):
        return m.similar_names >= self.thr("min_similar_names", m.similar_names)


@register
class ClockRegularityDetector(Detector):
    name = "clock_regularity"
    description = "Аномально много постов ровно на нулевой секунде (признак планировщика/скрипта)"
    evidence_template = ("{zero_second_posts:.0f} of {n_posts:.0f} posts ({zero_second_share:.0%}) published exactly at :00; "
                         "baseline in other accounts {baseline:.1%} (p={p_value:.1e})")

    def compute(self, ctx):
        p = ctx.dataset.posts
        zero = (p["second"] == int(self.params.get("target_second", 0)))
        g = pd.DataFrame({"n_posts": p.groupby("account_id").size(), "zero_second_posts": zero.groupby(p["account_id"]).sum()})
        tot_n, tot_z = g.n_posts.sum(), g.zero_second_posts.sum()
        # фон считается по ОСТАЛЬНЫМ аккаунтам (leave-one-out), чтобы сам аккаунт не завышал базовую линию
        g["baseline"] = (tot_z - g.zero_second_posts) / (tot_n - g.n_posts).replace(0, np.nan)
        g["zero_second_share"] = g.zero_second_posts / g.n_posts
        g["p_value"] = [binomtest(int(k), int(n), float(b), alternative="greater").pvalue if n > 0 and b == b and 0 < b < 1 else 1.0
                        for k, n, b in zip(g.zero_second_posts, g.n_posts, g.baseline.fillna(0))]
        return Computation(g)

    def decide(self, m, ctx):
        return ((m.n_posts >= self.thr("min_posts", m.n_posts)) & (m.zero_second_share >= self.thr("min_zero_share"))
                & (m.p_value <= self.thr("max_p")))
