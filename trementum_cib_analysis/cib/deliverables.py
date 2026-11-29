"""Формирование итоговых таблиц-«сдач» из результатов конвейера (например, CSV подозрительных аккаунтов)."""
from __future__ import annotations

import pandas as pd

from .config import Config
from .nullmodel import benjamini_hochberg


class FlaggedAccountsTable:
    """CSV помеченных аккаунтов: уровень, расшифровка уверенности, независимые семейства, доказательства, масштаб, метрики."""

    def __init__(self, cfg: Config):
        o = cfg.section("output")
        self.tiers = o.get("suspicious_tiers", ["strong", "moderate", "weak"])
        self.descriptions = o.get("tier_descriptions", {})
        self.metric_cols = o.get("csv_metrics", [])
        self.mix = float(cfg.get("content.mix_min_share"))
        self.alt = o.get("alt_explanations", {})
        self.alt_default = o.get("alt_explanation_default", "")
        self.default_method = "lexicon_rules"      # нарративы аккаунтов размечает LexiconClassifier (словарь: текст, затем хэштеги)
        self.p_col = o.get("p_value_column", "clock_regularity.p_value")

    def _alt_explanation(self, indicators: str) -> str:
        names = [s.strip() for s in str(indicators).split(";") if s.strip()]
        found = [f"{n}: {self.alt[n]}" for n in names if n in self.alt]
        return " | ".join(found) if found else self.alt_default

    def _label_method(self, df: pd.DataFrame, narratives: pd.DataFrame | None) -> pd.Series:
        """Как размечены нарративы аккаунта: 'llm' / 'fallback' (если включена LLM-разметка постов), иначе 'lexicon_rules'."""
        if narratives is not None and "label_method" in narratives:
            return df.assign(m=narratives["label_method"]).groupby("account_id")["m"].agg(lambda s: s.mode().iloc[0])
        return pd.Series(self.default_method, index=df["account_id"].unique())

    def build(self, scored: pd.DataFrame, posts: pd.DataFrame, narratives: pd.DataFrame | None = None) -> pd.DataFrame:
        n_posts = posts.groupby("account_id").size()
        # стабильные нейтральные метки: A01 = больше всего постов (в тексте отчёта вместо имён страниц)
        order = n_posts.sort_values(ascending=False, kind="stable").index
        label = pd.Series([f"A{i + 1:02d}" for i in range(len(order))], index=order)

        df = scored[scored.tier.isin(self.tiers)].copy()
        out = pd.DataFrame(index=df.index)
        out["label"] = label.reindex(df.index)
        out["account_id"] = df.index
        out["account_name"] = df["account_name"]
        if "account_url" in df:
            out["account_url"] = df["account_url"]
        out["tier"] = df["tier"]
        out["confidence"] = df["tier"].map(self.descriptions).fillna("")
        out["score"], out["n_independent_families"] = df["score"], df["n_families"]
        out["families"], out["indicators"], out["evidence"] = df["families"], df["indicators"], df["evidence"]
        if "unverified_indicators" in df:
            out["unverified_indicators"] = df["unverified_indicators"]
        out["n_posts"] = df["n_posts"]
        if "n_active_days" in df:
            out["n_active_days"] = df["n_active_days"]
        out["share_of_all_posts"] = (df["n_posts"] / len(posts)).round(4)
        for metric in ("reactions", "views"):
            if metric in posts:
                tot = posts[metric].sum()
                out[f"share_of_all_{metric}"] = (posts.groupby("account_id")[metric].sum().reindex(df.index) / tot).round(4) if tot else None
        if narratives is not None and "narrative" in narratives:
            d = posts.assign(narrative=narratives["narrative"])
            out["primary_narrative"] = d.groupby("account_id")["narrative"].agg(lambda s: s.mode().iloc[0]).reindex(df.index)
            out[f"n_narratives_ge{round(self.mix * 100)}pct"] = d.groupby("account_id")["narrative"].agg(lambda s: int((s.value_counts(normalize=True) >= self.mix).sum())).reindex(df.index)
        for col in self.metric_cols:
            if col in df:
                is_p = "p_value" in col or "p_adj" in col
                if is_p:
                    out[col] = df[col].map(lambda v: float(f"{v:.6g}") if pd.notna(v) else v)      # 6 значащих цифр: сохраняет порядок малых p
                else:
                    out[col] = df[col].round(4) if pd.api.types.is_float_dtype(df[col]) else df[col]
        out["alt_explanation"] = df["indicators"].map(self._alt_explanation)
        if narratives is not None:
            out["label_method"] = self._label_method(posts, narratives).reindex(df.index)
        else:
            out["label_method"] = self.default_method
        if self.p_col in scored:                                   # поправка Бенджамини-Хохберга по ВСЕМ аккаунтам, не только по помеченным
            p = scored[self.p_col].astype(float)
            ok = p.notna()
            adj = pd.Series(float("nan"), index=scored.index)
            if ok.any():
                adj[ok] = benjamini_hochberg(p[ok].to_numpy())
            out[self.p_col.replace("p_value", "p_adj_bh")] = adj.reindex(df.index).map(lambda v: float(f"{v:.6g}") if pd.notna(v) else v)
        tier_rank = {t: i for i, t in enumerate(self.tiers)}
        return out.assign(_r=out["tier"].map(tier_rank)).sort_values(["_r", "score", "n_posts"], ascending=[True, False, False], kind="stable").drop(columns="_r").reset_index(drop=True)
