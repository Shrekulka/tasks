"""Объединение индикаторов в уровни уверенности по НЕЗАВИСИМЫМ семействам сигналов. Все правила - в конфигурации.

Принцип: уверенность растёт с числом независимых семейств доказательств (контент, тайминг, идентичность, охват),
а не с количеством флагов. Граф связей - описательный слой (кластеры), а не индикатор: он строится из тех же детекторов,
и его учёт в оценке означал бы двойной счёт.
"""
from __future__ import annotations

import pandas as pd

from .config import Config
from .context import Context
from .detectors.base import DetectorResult
from .graph import GraphResult


class Scorer:
    def __init__(self, cfg: Config):
        s = cfg.section("scoring")
        self.gate = set(s.get("gate_by_null", []))
        self.families: dict[str, list[str]] = s.get("families", {})
        self.tiers = s.get("tiers", [])

    def score(self, ctx: Context, results: dict[str, DetectorResult], graph: GraphResult | None,
              null_supported: bool | None) -> tuple[pd.DataFrame, dict]:
        ids = ctx.dataset.account_ids
        flags = pd.DataFrame({n: r.flags for n, r in results.items()}, index=ids)
        weights = {n: r.weight for n, r in results.items()}

        # гейтинг: индикатор без подтверждения нулевой моделью не получает вес (но остаётся в отчёте как "непроверенный")
        gated = {n for n in self.gate if n in weights and null_supported is not True}
        eff = {n: (0.0 if n in gated else w) for n, w in weights.items()}
        active = [n for n in flags.columns if eff[n] > 0]

        # детекторы вне семейств считаются отдельными семействами (новый детектор не теряется)
        fam = {k: [d for d in v if d in active] for k, v in self.families.items()}
        listed = {d for v in self.families.values() for d in v}
        fam.update({d: [d] for d in active if d not in listed})
        fam = {k: v for k, v in fam.items() if v}

        fam_score = pd.DataFrame({k: (flags[v].astype(float) * pd.Series({d: eff[d] for d in v})).max(axis=1) for k, v in fam.items()},
                                 index=ids) if fam else pd.DataFrame(index=ids)
        fam_on = fam_score > 0
        score = fam_score.sum(axis=1)
        n_fam = fam_on.sum(axis=1)
        n_ind = flags[active].sum(axis=1) if active else pd.Series(0, index=ids)
        acc_posts = ctx.dataset.accounts["n_posts"].reindex(ids)
        acc_days = ctx.dataset.posts.groupby("account_id")["day"].nunique().reindex(ids).fillna(0)       # в сколько разных суток аккаунт публиковал

        tier = pd.Series("none", index=ids, dtype=object)
        for rule in self.tiers:
            ok = ((score >= float(rule.get("min_score", 0))) & (n_fam >= int(rule.get("min_families", 0)))
                  & (acc_posts >= int(rule.get("min_posts", 0))) & (acc_days >= int(rule.get("min_active_days", 0))))
            required_families = list(rule.get("require_family", []))
            if required_families:
                # Неизвестное/отсутствующее требуемое семейство не должно молча
                # исчезать из условия и повышать уровень уверенности.
                missing_required = set(required_families) - set(fam_on.columns)
                if missing_required:
                    ok &= False
                else:
                    ok &= fam_on[required_families].all(axis=1)
            tier[ok & (tier == "none")] = rule["name"]

        out = pd.DataFrame(index=ids)
        acc = ctx.dataset.accounts
        out["account_name"] = acc["account_name"].reindex(ids)
        if "account_url" in acc:
            out["account_url"] = acc["account_url"].reindex(ids)
        out["n_posts"] = acc["n_posts"].reindex(ids)
        out["n_active_days"] = acc_days.astype(int)
        out["tier"], out["score"] = tier, score.round(2)
        out["n_families"], out["n_indicators"] = n_fam.astype(int), n_ind.astype(int)
        out["families"] = fam_on.apply(lambda r: "; ".join(r.index[r]), axis=1) if len(fam_on.columns) else ""
        out["indicators"] = flags[active].apply(lambda r: "; ".join(r.index[r]), axis=1) if active else ""
        gated_flagged = [n for n in gated if n in flags]
        out["unverified_indicators"] = flags[gated_flagged].apply(lambda r: "; ".join(r.index[r]), axis=1) if gated_flagged else ""
        ev = pd.DataFrame({n: results[n].evidence for n in results})
        out["evidence"] = ev[[c for c in ev.columns if c in active]].apply(
            lambda r: " | ".join(f"[{k}] {v}" for k, v in r.items() if v), axis=1) if active else ""
        if graph is not None:
            out["cluster_id"] = graph.node_metrics["cluster_id"].reindex(ids)
            out["cluster_size"] = graph.node_metrics["cluster_size"].reindex(ids)
        metrics = pd.concat([r.metrics for r in results.values()], axis=1)
        out = pd.concat([out, metrics], axis=1)
        out = out.assign(_acc=out.index.astype(str)).sort_values(["score", "n_posts", "_acc"], ascending=[False, False, True], kind="stable").drop(columns="_acc")
        meta = {"gated_indicators": sorted(gated), "null_supported": null_supported, "effective_weights": eff,
                "active_indicators": active, "families": fam}
        return out, meta
