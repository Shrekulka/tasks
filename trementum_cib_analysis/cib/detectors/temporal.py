"""Временная синхронность: похожие тексты у разных аккаунтов в узком окне, повторяющаяся в разные дни."""
from __future__ import annotations

from .base import Computation, Detector, posts_flag_series, register, summarize_cross_pairs


@register
class TemporalSyncDetector(Detector):
    name = "temporal_sync"
    description = "Почти-копии у разных аккаунтов в окне window_sec, повторяющиеся минимум в min_days разных дней"
    required_fields = ("text",)
    evidence_template = "{sync_posts:.0f} posts synchronous (within the window) with {sync_partners:.0f} accounts"

    def compute(self, ctx):
        window = float(self.params["window_sec"])
        cross = ctx.pairs.cross()
        sync = cross[cross.gap <= window]
        _, edges, _ = summarize_cross_pairs(sync)
        repeated = edges[edges.days >= self.thr("min_days")][["a", "b"]]
        sync = sync.merge(repeated, left_on=["acc_a", "acc_b"], right_on=["a", "b"], how="inner").drop(columns=["a", "b"])
        metrics, edges, post_idx = summarize_cross_pairs(sync)
        metrics = metrics.rename(columns={"matched_posts": "sync_posts", "partners": "sync_partners"})
        summary = {"window_sec": window, "n_sync_pairs": int(len(sync)), "n_edges": int(len(edges))}
        return Computation(metrics, edges, posts_flag_series(ctx, post_idx), summary)

    def decide(self, m, ctx):
        return ((m.sync_posts >= self.thr("min_sync_posts", m.sync_posts))
                & (m.sync_partners >= self.thr("min_partners", m.sync_partners)))
