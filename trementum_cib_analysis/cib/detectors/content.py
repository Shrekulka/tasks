"""Детекторы, основанные на содержании постов: копирование текстов, самоповторы, общие наборы хэштегов."""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import CountVectorizer

from ..similarity import radius_pairs
from .base import Computation, Detector, posts_flag_series, register, summarize_cross_pairs


@register
class NearDuplicateDetector(Detector):
    name = "near_duplicate"
    description = "Доля постов аккаунта, у которых есть почти-копии в других аккаунтах"
    required_fields = ("text",)
    evidence_template = ("{matched_posts:.0f} of {eligible_posts:.0f} posts ({shared_share:.0%}) "
                         "have near-copies in {partners:.0f} other accounts")

    def compute(self, ctx):
        ds = ctx.dataset
        metrics, edges, post_idx = summarize_cross_pairs(ctx.pairs.cross())
        eligible = ds.posts[ctx.eligible_mask].groupby("account_id").size().rename("eligible_posts")
        m = pd.concat([metrics, eligible], axis=1).fillna(0)
        m["shared_share"] = m["matched_posts"] / m["eligible_posts"].replace(0, np.nan)
        return Computation(m, edges, posts_flag_series(ctx, post_idx), {"n_cross_pairs": int(len(ctx.pairs.cross()))})

    def decide(self, m, ctx):
        return ((m.shared_share >= self.thr("min_shared_share", m.shared_share))
                & (m.partners >= self.thr("min_partners", m.partners))
                & (m.eligible_posts >= self.thr("min_posts", m.eligible_posts)))


@register
class SelfRepetitionDetector(Detector):
    name = "self_repetition"
    description = "Аккаунт повторяет собственные тексты (спам/фермы контента)"
    required_fields = ("text",)
    evidence_template = "{repeated_posts:.0f} of {eligible_posts:.0f} posts ({repeat_share:.0%}) repeat the account's own texts"

    def compute(self, ctx):
        ds = ctx.dataset
        same = ctx.pairs.same()
        if same.empty:
            rep = pd.Series(dtype=float, name="repeated_posts")
        else:
            posts = pd.concat([same[["acc_a", "post_a"]].set_axis(["acc", "post"], axis=1),
                               same[["acc_b", "post_b"]].set_axis(["acc", "post"], axis=1)]).drop_duplicates()
            rep = posts.groupby("acc").size().rename("repeated_posts")
        eligible = ds.posts[ctx.eligible_mask].groupby("account_id").size().rename("eligible_posts")
        m = pd.concat([rep, eligible], axis=1).fillna(0)
        m["repeat_share"] = m["repeated_posts"] / m["eligible_posts"].replace(0, np.nan)
        return Computation(m)

    def decide(self, m, ctx):
        return ((m.repeat_share >= self.thr("min_repeat_share", m.repeat_share))
                & (m.eligible_posts >= self.thr("min_posts", m.eligible_posts)))


@register
class HashtagOverlapDetector(Detector):
    name = "hashtag_overlap"
    description = "Аккаунты с практически идентичными профилями хэштегов"
    required_fields = ("text",)
    evidence_template = "hashtag profile nearly identical to {similar_accounts:.0f} other accounts (max similarity {max_similarity:.2f})"

    def compute(self, ctx):
        posts = ctx.dataset.posts
        tagged = posts[posts["hashtags"].map(len) > 0]
        counts = tagged.groupby("account_id").size().rename("tagged_posts")
        usable = counts[counts >= self.thr("min_tagged_posts", counts)].index
        by_acc = tagged[tagged.account_id.isin(usable)].groupby("account_id")["hashtags"].agg(lambda s: [h for tags in s for h in tags])
        if len(by_acc) < 2:
            return Computation(pd.DataFrame({"tagged_posts": counts}))
        x = CountVectorizer(analyzer=lambda doc: doc).fit_transform(by_acc.values)
        raw = radius_pairs(x, self.fixed("min_similarity"))
        ids = by_acc.index.to_numpy()
        edges = pd.DataFrame({"a": ids[raw.i.to_numpy()], "b": ids[raw.j.to_numpy()], "weight": raw.sim.to_numpy()})
        links = pd.concat([edges[["a", "b", "weight"]].set_axis(["acc", "other", "w"], axis=1),
                           edges[["b", "a", "weight"]].set_axis(["acc", "other", "w"], axis=1)])
        g = links.groupby("acc").agg(similar_accounts=("other", "nunique"), max_similarity=("w", "max"))
        return Computation(pd.concat([counts, g], axis=1).fillna(0), edges)

    def decide(self, m, ctx):
        if "similar_accounts" not in m:
            return pd.Series(False, index=m.index)
        return m.similar_accounts >= self.thr("min_similar_accounts", m.similar_accounts)
