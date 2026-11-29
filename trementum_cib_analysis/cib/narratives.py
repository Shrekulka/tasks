"""Анализ контента: шаблоны текстов (копипаста), хэштеги, разметка наративов, оценка надёжности.

Шаблоны выводятся из данных (кластеры почти-идентичных текстов); нарративы постов определяет словарь из конфигурации
(content.narratives). Разметчик шаблонов (Labeler) подключаемый: по умолчанию - ключевые слова; опционально - LLM.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections import Counter
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.sparse.csgraph import connected_components
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import adjusted_rand_score

from .context import Context


class TemplateClusterer:
    """Кластеры почти-идентичных текстов = компоненты связности графа сходства (single linkage)."""

    def labels(self, ctx: Context, threshold: float) -> pd.Series:
        posts = ctx.dataset.posts
        elig = np.flatnonzero(ctx.eligible_mask.to_numpy())
        pos = {int(p): k for k, p in enumerate(elig)}
        lab = pd.Series(-1, index=posts.index, dtype=int)
        if len(elig) == 0:
            return lab
        pairs = ctx.all_pairs.at(threshold).frame
        if len(pairs):
            ia = pairs.post_a.astype(int).map(pos).to_numpy()
            ib = pairs.post_b.astype(int).map(pos).to_numpy()
            adj = sparse.coo_matrix((np.ones(len(ia)), (ia, ib)), shape=(len(elig), len(elig)))
        else:
            adj = sparse.coo_matrix((len(elig), len(elig)))
        _, comp = connected_components(adj, directed=False)
        lab.iloc[elig] = comp
        return lab

    def stability(self, ctx: Context, delta: float) -> dict:
        """ARI между кластеризациями при порогах thr-delta, thr, thr+delta (1.0 = идентичны)."""
        base = ctx.threshold
        elig = ctx.eligible_mask.to_numpy()
        ref = self.labels(ctx, base).to_numpy()[elig]
        out = {}
        for d in (-delta, delta):
            thr = round(base + d, 4)
            other = self.labels(ctx, thr).to_numpy()[elig]
            out[f"ari_at_{thr}"] = float(adjusted_rand_score(ref, other))
        return out


class Labeler(ABC):
    name = ""

    @abstractmethod
    def label(self, templates: pd.DataFrame, ctx: Context) -> pd.DataFrame:
        """Добавляет к таблице шаблонов колонку 'label' (и при желании 'stance')."""


class KeywordLabeler(Labeler):
    """Метка = самые характерные слова шаблона (TF-IDF по представительным текстам шаблонов)."""
    name = "keywords"

    def label(self, templates, ctx):
        t = templates.copy()
        if t.empty:
            t["label"], t["label_method"] = [], []
            return t
        t["label_method"] = "keywords"
        vec = TfidfVectorizer(token_pattern=r"(?u)\b\w{3,}\b", max_df=float(ctx.cfg.get("content.keyword_max_df")))
        try:
            x = vec.fit_transform(t["representative_text"].fillna(""))
        except ValueError:                       # пустой словарь
            t["label"] = ""
            return t
        terms = np.array(vec.get_feature_names_out())
        n_terms = int(ctx.cfg.get("content.keyword_terms"))
        # Lexicographic tie-break makes labels stable across NumPy/scikit-learn versions.
        t["label"] = [", ".join(terms[np.lexsort((terms, -row.toarray().ravel()))[:n_terms]]) for row in x]
        return t


class StructuredLLMLabeler(Labeler):
    """Разметка представителей шаблонов через LLM со схемой Pydantic (подсистема cib.llm). Метка + позиция + цитата-обоснование;
    при недоступности провайдера бросает исключение - вызывающий код откатывается к ключевым словам (label_method='keywords (fallback)')."""
    name = "llm"

    def label(self, templates, ctx):
        from .llm import Item, build_classifier
        out_dir = ctx.cfg.get("output.dir", "out")
        clf = build_classifier(ctx.cfg, ctx.log, out_dir)
        t = KeywordLabeler().label(templates, ctx)                       # запасные метки и колонки
        items = [Item(str(i), str(r.representative_text), str(r.label)) for i, r in t.iterrows()]
        res = clf.classify(items)
        t["label_keywords"] = t["label"]
        t["label"] = [res.at[str(i), "narrative"] for i in t.index]
        t["stance"] = [res.at[str(i), "stance"] for i in t.index]
        t["evidence_quote"] = [res.at[str(i), "evidence_quote"] for i in t.index]
        t["grounded"] = [bool(res.at[str(i), "grounded"]) for i in t.index]
        t["label_method"] = [res.at[str(i), "label_method"] for i in t.index]
        return t


@dataclass
class ContentResult:
    post_narratives: pd.DataFrame      # narrative + теги по каждому посту (+ narrative_llm, label_method, если включён LLM)
    narrative_summary: pd.DataFrame    # масштаб по нарративам
    templates: pd.DataFrame
    hashtags: pd.DataFrame
    stability: dict
    labeler: str
    llm_report: dict | None = None


class NarrativeAnalyzer:
    def __init__(self, ctx: Context):
        self.ctx = ctx
        c = ctx.cfg.section("content")
        self.min_posts = int(c.get("min_template_posts", 3))
        self.top_n = int(c.get("top_templates", 12))
        self.rep_chars, self.tag_n = int(c.get("representative_chars")), int(c.get("top_hashtags_per_template"))
        self.delta = float(c.get("stability_delta", 0.05))
        self.labeler_name = c.get("labeler", "keywords")

    def _labeler(self) -> Labeler:
        return StructuredLLMLabeler() if self.labeler_name == "llm" else KeywordLabeler()

    def run(self, scored: pd.DataFrame, flagged_tiers: list[str]) -> ContentResult:
        ctx, posts = self.ctx, self.ctx.dataset.posts
        clusterer = TemplateClusterer()
        lab = clusterer.labels(ctx, ctx.threshold)
        flagged_acc = set(scored.index[scored.tier.isin(flagged_tiers)])
        df = posts.assign(template=lab, flagged=posts.account_id.isin(flagged_acc))
        df = df[df.template >= 0]
        size = df.groupby("template").size()
        keep = size[size >= self.min_posts].index
        rows = []
        for tid in keep:
            g = df[df.template == tid]
            tags = Counter(h for hs in g["hashtags"] for h in hs)
            rows.append({
                "template_id": int(tid), "n_posts": len(g), "n_accounts": g.account_id.nunique(),
                "share_of_posts": len(g) / len(posts), "flagged_post_share": float(g.flagged.mean()),
                "first_seen": g.timestamp.min(), "last_seen": g.timestamp.max(),
                "engagement": float(g["engagement"].sum()) if "engagement" in g else np.nan,
                "representative_text": g["text"].mode().iloc[0][:self.rep_chars] if len(g) else "",
                "top_hashtags": " ".join(h for h, _ in tags.most_common(self.tag_n)),
            })
        templ = pd.DataFrame(rows).sort_values(["n_posts", "template_id"], ascending=[False, True], kind="stable").head(self.top_n).reset_index(drop=True) \
            if rows else pd.DataFrame(columns=["template_id", "n_posts", "representative_text"])
        try:
            templ = self._labeler().label(templ, ctx)
            used = self.labeler_name
        except Exception as exc:  # noqa: BLE001 - деградируем до ключевых слов
            ctx.log.warning("Разметчик %r недоступен (%s) - используем keywords", self.labeler_name, exc)
            templ, used = KeywordLabeler().label(templ, ctx), "keywords (fallback)"
        narr = LexiconClassifier(ctx.cfg).classify(posts) if ctx.cfg.get("content.narratives") else pd.DataFrame(index=posts.index)
        llm_report = None
        if ctx.cfg.get("llm.classify_posts") and "narrative" in narr:
            try:
                narr, llm_report = self._classify_posts_llm(posts, narr)
            except Exception as exc:  # noqa: BLE001 - LLM необязателен: деградируем к правилам
                ctx.log.warning("LLM-разметка постов пропущена (%s: %s) - остаются метки по правилам", type(exc).__name__, exc)
        summary = self._narrative_summary(posts, narr, flagged_acc) if "narrative" in narr else pd.DataFrame()
        return ContentResult(narr, summary, templ, self._hashtag_table(posts, flagged_acc), self._stability(), used, llm_report)

    def _classify_posts_llm(self, posts: pd.DataFrame, narr: pd.DataFrame):
        """LLM размечает УНИКАЛЬНЫЕ тексты (а не все посты) и метки переносятся на посты; сбои дают запасную метку по правилам."""
        from .llm import Item, build_classifier, reliability_report
        ctx = self.ctx
        clf = build_classifier(ctx.cfg, ctx.log, ctx.cfg.get("output.dir", "out"))
        raw = posts["text"].fillna("").map(lambda s: " ".join(str(s).split()))
        uniq = pd.DataFrame({"key": raw, "rule": narr["narrative"]}).drop_duplicates("key").head(int(ctx.cfg.get("llm.max_texts", 700)))
        res = clf.classify([Item(k, k, r) for k, r in zip(uniq.key, uniq.rule)])
        mapped = res.reindex(raw.values)
        out = narr.copy()
        out["narrative_llm"] = mapped["narrative"].to_numpy()
        out["stance_llm"] = mapped["stance"].to_numpy()
        out["label_method"] = mapped["label_method"].fillna("rule").to_numpy()
        out["narrative_llm"] = out["narrative_llm"].fillna(out["narrative"])          # тексты сверх лимита max_texts
        report = reliability_report(res, rules=uniq.set_index("key")["rule"])
        report["texts_classified"], report["texts_total_unique"] = int(len(uniq)), int(raw.nunique())
        return out, report

    @staticmethod
    def _narrative_summary(posts: pd.DataFrame, narr: pd.DataFrame, flagged_acc: set) -> pd.DataFrame:
        d = posts.assign(narrative=narr["narrative"], flagged=posts.account_id.isin(flagged_acc))
        cols = {"posts": ("post_id", "size"), "accounts": ("account_id", "nunique"), "flagged_post_share": ("flagged", "mean")}
        for m in ("reactions", "views"):
            if m in d:
                cols[f"{m}_sum"] = (m, "sum")
        g = d.groupby("narrative").agg(**cols).reset_index()
        g["post_share"] = g["posts"] / g["posts"].sum()
        for m in ("reactions", "views"):
            if f"{m}_sum" in g:
                g[f"{m}_share"] = g[f"{m}_sum"] / g[f"{m}_sum"].sum()
        return g.sort_values(["posts", "narrative"], ascending=[False, True], kind="stable").reset_index(drop=True)

    def _stability(self) -> dict:
        try:
            return TemplateClusterer().stability(self.ctx, self.delta)
        except Exception as exc:  # noqa: BLE001
            self.ctx.log.warning("Оценка устойчивости кластеров не выполнена: %s", exc)
            return {}

    def _hashtag_table(self, posts: pd.DataFrame, flagged_acc: set) -> pd.DataFrame:
        """Считаются ПОСТЫ с хэштегом (повтор хэштега внутри одного поста не удваивает счёт)."""
        tags = posts[["post_id", "account_id", "hashtags"]].explode("hashtags").dropna(subset=["hashtags"])
        tags = tags.drop_duplicates(["post_id", "hashtags"])
        if tags.empty:
            return pd.DataFrame(columns=["hashtag", "posts", "accounts", "flagged_share", "lift_flagged"])
        tags["flagged"] = tags.account_id.isin(flagged_acc)
        g = tags.groupby("hashtags").agg(posts=("post_id", "size"), accounts=("account_id", "nunique"),
                                         flagged_share=("flagged", "mean")).reset_index().rename(columns={"hashtags": "hashtag"})
        base = tags["flagged"].mean() or np.nan
        g["lift_flagged"] = g["flagged_share"] / base
        return g.sort_values(["posts", "hashtag"], ascending=[False, True], kind="stable").head(int(self.ctx.cfg.get("content.hashtag_table_size"))).reset_index(drop=True)

class LexiconClassifier:
    """Прозрачный классификатор нарративов по словарю из конфигурации (детерминированный, воспроизводимый).

    Первичный нарратив: первый сработавший по приоритету; ТЕКСТ сильнее хэштегов (иначе протестный лозунг с
    кликбейт-хэштегами был бы ошибочно отнесён к «тайнам»). Колонка narrative_source говорит, чем определён нарратив:
    text | hashtag | default. Теги (monetization_cta, bait_hashtags) - независимые признаки.
    """

    def __init__(self, cfg):
        import re
        c = cfg.section("content")
        self.default = c.get("default_narrative", "unclassified")
        self.rules = [(r["name"], [re.compile(p) for p in r.get("text", [])], {h.lower() for h in r.get("hashtags", [])})
                      for r in c.get("narratives", [])]
        self.tags = {n: ([re.compile(p) for p in spec.get("text", [])], {h.lower() for h in spec.get("hashtags", [])})
                     for n, spec in c.get("tags", {}).items()}

    def _narrative(self, text: str, tags: list[str]) -> tuple[str, str]:
        for name, patterns, hashes in self.rules:
            if any(p.search(text) for p in patterns):
                return name, "text"
        for name, patterns, hashes in self.rules:
            if hashes and hashes.intersection(tags):
                return name, "hashtag"
        return self.default, "default"

    def classify(self, posts: pd.DataFrame) -> pd.DataFrame:
        text = posts["clean_text"].fillna("")
        tags = posts["hashtags"]
        res = [self._narrative(t, h) for t, h in zip(text, tags)]
        out = pd.DataFrame(index=posts.index)
        out["narrative"] = [r[0] for r in res]
        out["narrative_source"] = [r[1] for r in res]
        for name, (patterns, hashes) in self.tags.items():
            out[name] = [any(p.search(t) for p in patterns) or bool(hashes.intersection(h)) for t, h in zip(text, tags)]
        return out
