"""Масштаб и влияние: доли аккаунтов/постов/вовлечённости, доверительные интервалы, концентрация, динамика."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .context import Context


@dataclass
class ImpactResult:
    summary: dict
    scenarios: pd.DataFrame       # кумулятивные наборы уровней: доля аккаунтов/постов/просмотров
    shares: pd.DataFrame          # метрика, всего, у флагнутых, доля, 95% ДИ
    timeline: pd.DataFrame        # день x (flagged, other)


def gini(x: np.ndarray) -> float:
    x = np.sort(np.asarray(x, dtype=float))
    if x.sum() == 0 or len(x) == 0:
        return 0.0
    n = len(x)
    return float((2 * np.arange(1, n + 1) - n - 1).dot(x) / (n * x.sum()))


class ImpactAnalyzer:
    def __init__(self, ctx: Context):
        c = ctx.cfg.section("impact")
        self.ctx = ctx
        self.tiers = list(c.get("flag_tiers", ["strong", "moderate"]))
        self.n_boot = int(c.get("bootstrap", 1000))
        self.rng = np.random.default_rng(int(c.get("seed", 42)))
        self.ci, self.top_k = float(c.get("ci_level")), list(c.get("top_k"))

    def run(self, scored: pd.DataFrame, post_flags: dict[str, pd.Series]) -> ImpactResult:
        posts = self.ctx.dataset.posts
        flagged_acc = scored.index[scored.tier.isin(self.tiers)]
        posts = posts.assign(flagged=posts.account_id.isin(flagged_acc))

        per_acc, shares = self._shares(posts, set(flagged_acc))
        flag_vec = per_acc.index.isin(flagged_acc)
        scenarios = self._scenarios(posts, scored)

        timeline = (posts.groupby(["day", "flagged"]).size().unstack(fill_value=0)
                    .reindex(columns=[True, False], fill_value=0).rename(columns={True: "flagged", False: "other"}))
        timeline.index = pd.to_datetime(timeline.index)
        timeline = timeline.sort_index().asfreq("D", fill_value=0)

        active_days = posts.groupby(["account_id", "flagged"])["day"].nunique().groupby("flagged").sum()
        post_counts = posts.groupby("flagged").size()
        rate = (post_counts / active_days).to_dict()

        summary = {
            "flag_tiers": self.tiers,
            "n_accounts": int(len(per_acc)), "n_flagged_accounts": int(flag_vec.sum()),
            "n_posts": int(len(posts)), "n_flagged_posts": int(posts.flagged.sum()),
            "gini_posts_per_account": gini(per_acc["posts"].to_numpy()),
            "posts_per_active_account_day": {("flagged" if k else "other"): float(v) for k, v in rate.items()},
            "peak_day": str(timeline.sum(axis=1).idxmax().date()) if len(timeline) else None,
            "peak_day_posts": int(timeline.sum(axis=1).max()) if len(timeline) else 0,
            "period": [str(posts.timestamp.min()), str(posts.timestamp.max())],
        }
        for m in ("posts", "reactions", "views"):
            if m in per_acc:
                ranked = per_acc[m].sort_values(ascending=False)
                for k in self.top_k:
                    summary[f"top{k}_accounts_{m}_share"] = float(ranked.head(k).sum() / ranked.sum()) if ranked.sum() else None
        for name, flags in post_flags.items():
            if flags is not None:
                summary[f"posts_with_{name}_evidence_share"] = float(flags.mean())
        return ImpactResult(summary, scenarios, shares, timeline)

    def _shares(self, posts: pd.DataFrame, flagged_acc: set) -> tuple[pd.DataFrame, pd.DataFrame]:
        metric_cols = {"posts": None, **{c: c for c in ("reactions", "comments", "shares", "views") if c in posts}}
        per_acc = posts.groupby("account_id").agg(posts=("account_id", "size"), **{k: (v, "sum") for k, v in metric_cols.items() if v})
        flag_vec = per_acc.index.isin(flagged_acc)
        rows = []
        for m in per_acc.columns:
            vals = per_acc[m].to_numpy(dtype=float)
            rows.append({"metric": m, "total": vals.sum(), "flagged": vals[flag_vec].sum(),
                         "share": vals[flag_vec].sum() / vals.sum() if vals.sum() else np.nan,
                         **dict(zip(("ci_low", "ci_high"), self._bootstrap(vals, flag_vec)))})
        head = pd.DataFrame([{"metric": "accounts", "total": len(per_acc), "flagged": int(flag_vec.sum()),
                              "share": float(flag_vec.mean()), "ci_low": np.nan, "ci_high": np.nan}])
        return per_acc, pd.concat([head, pd.DataFrame(rows)], ignore_index=True)

    def _scenarios(self, posts: pd.DataFrame, scored: pd.DataFrame) -> pd.DataFrame:
        order = self.ctx.cfg.get("impact.tier_order", ["strong", "moderate", "weak"])
        rows = []
        for k in range(1, len(order) + 1):
            tiers = order[:k]
            _, sh = self._shares(posts, set(scored.index[scored.tier.isin(tiers)]))
            row = {"tiers": "+".join(tiers)}
            for r in sh.itertuples():
                row[f"{r.metric}_share"] = r.share
                if r.metric in ("posts", "views", "reactions"):
                    row[f"{r.metric}_ci"] = f"{r.ci_low:.2f}-{r.ci_high:.2f}"
            rows.append(row)
        return pd.DataFrame(rows)

    def _bootstrap(self, vals: np.ndarray, flag: np.ndarray) -> tuple[float, float]:
        """ДИ доли (уровень impact.ci_level) методом бутстрэпа по аккаунтам (аккаунт - единица выборки)."""
        n = len(vals)
        if n < 3 or vals.sum() == 0:
            return (np.nan, np.nan)
        idx = self.rng.integers(0, n, size=(self.n_boot, n))
        num, den = (vals * flag)[idx].sum(axis=1), vals[idx].sum(axis=1)
        share = num[den > 0] / den[den > 0]
        a = (1 - self.ci) / 2
        return (float(np.quantile(share, a)), float(np.quantile(share, 1 - a)))
