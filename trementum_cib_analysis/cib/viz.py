"""Графики. Каждый график - класс с @register_plot; список включённых задаётся в config -> pipeline.plots.
Язык подписей - output.language (en|ru); внешние события для аннотаций - plots.events (config)."""
from __future__ import annotations

import textwrap
import unicodedata
from abc import ABC, abstractmethod
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import networkx as nx  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

PLOTS: dict[str, type["Plot"]] = {}
TIER_COLORS = {"strong": "#c0392b", "moderate": "#e67e22", "weak": "#f1c40f", "none": "#bdc3c7"}
NARR_COLORS = ["#2980b9", "#c0392b", "#27ae60", "#8e44ad", "#7f8c8d", "#e67e22"]

TEXT = {
    "en": {
        "other": "other accounts", "flagged": "flagged", "posts": "posts", "tl_title": "Posts per day",
        "narr_title": "Posts per day by narrative", "share_title": "Share of the conversation held by flagged accounts",
        "share_x": "% of total (95% bootstrap CI over accounts)", "null_y": "observed / expected under chance",
        "null_x": "time window, seconds", "null_t": "Synchrony above background (filled = adjusted p <= alpha)",
        "net_t": "Account network (edges = shared content / hashtags / names / timing)", "tier": "tier",
        "tmpl_t": "Largest text templates (copy-paste)", "tmpl_x": "posts", "acc": "acc.", "heat_t": "Hourly profile of the most active accounts",
        "heat_x": "hour of day (UTC)", "heat_c": "share of the account's posts", "scen_t": "Share of accounts, posts and reach by evidence level (cumulative)",
        "scen_y": "% of total", "adopt_t": "Adoption of the '{n}' narrative: cumulative accounts using it", "adopt_y": "accounts", "adopt_x": "date of first use",
        "accounts": "accounts", "reactions": "reactions", "views": "views"},
    "ru": {
        "other": "остальные аккаунты", "flagged": "помеченные", "posts": "постов", "tl_title": "Публикации по дням",
        "narr_title": "Публикации по дням и нарративам", "share_title": "Доля помеченных аккаунтов в общем разговоре",
        "share_x": "% от всего (95% бутстрэп-ДИ по аккаунтам)", "null_y": "наблюдено / ожидаемо при случайности",
        "null_x": "окно, секунды", "null_t": "Синхронность над фоном (заполненные точки: скорр. p <= alpha)",
        "net_t": "Сеть аккаунтов (рёбра = общие тексты / хэштеги / имена / время)", "tier": "уровень",
        "tmpl_t": "Крупнейшие текстовые шаблоны (копипаста)", "tmpl_x": "постов", "acc": "акк.", "heat_t": "Суточный профиль самых активных аккаунтов",
        "heat_x": "час суток (UTC)", "heat_c": "доля постов аккаунта", "scen_t": "Доля аккаунтов, постов и охвата по уровню доказательств (кумулятивно)",
        "scen_y": "% от всего", "adopt_t": "Распространение нарратива '{n}': накопленное число аккаунтов", "adopt_y": "аккаунтов", "adopt_x": "дата первого использования",
        "accounts": "аккаунты", "reactions": "реакции", "views": "просмотры"},
}


def tr(st, key: str, **kw) -> str:
    lang = st.cfg.get("output.language", "en")
    return TEXT.get(lang, TEXT["en"])[key].format(**kw)


def plain(text: str, width: int = 70) -> str:
    """Убирает эмодзи/символы вне шрифта (категории S*, C*) и сокращает подпись."""
    t = "".join(ch for ch in unicodedata.normalize("NFKC", str(text)) if unicodedata.category(ch)[0] not in "SC")
    return textwrap.shorten(" ".join(t.split()), width)


def register_plot(cls):
    PLOTS[cls.name] = cls
    return cls


def add_events(ax, st):
    """Вертикальные линии внешних событий из config -> plots.events: [{date, label}]."""
    for ev in st.cfg.get("plots.events", []) or []:
        d = pd.Timestamp(ev["date"])
        ax.axvline(d, color="black", ls="--", lw=0.9)
        ax.text(d, ax.get_ylim()[1] * 0.97, " " + ev["label"], rotation=90, va="top", ha="right", fontsize=7)


class Plot(ABC):
    name = ""
    filename = ""

    @abstractmethod
    def render(self, st) -> plt.Figure: ...

    def save(self, st, out_dir: Path) -> Path:
        fig = self.render(st)
        path = out_dir / (self.filename or f"{self.name}.png")
        fig.savefig(path, dpi=160, bbox_inches="tight")
        plt.close(fig)
        return path


@register_plot
class TimelinePlot(Plot):
    name = "timeline"

    def render(self, st):
        tl = st.impact.timeline
        fig, ax = plt.subplots(figsize=(8, 3.2))
        ax.bar(tl.index, tl["other"], label=tr(st, "other"), color=TIER_COLORS["none"], width=0.9)
        ax.bar(tl.index, tl["flagged"], bottom=tl["other"], label=f"{tr(st, 'flagged')} ({'+'.join(st.impact.summary['flag_tiers'])})",
               color=TIER_COLORS["strong"], width=0.9)
        ax.set(title=tr(st, "tl_title"), ylabel=tr(st, "posts")); ax.legend(fontsize=8); fig.autofmt_xdate()
        add_events(ax, st)
        return fig


@register_plot
class NarrativeTimelinePlot(Plot):
    name = "narrative_timeline"

    def render(self, st):
        p = st.dataset.posts.assign(narrative=st.content.post_narratives["narrative"])
        d = p.groupby(["day", "narrative"]).size().unstack(fill_value=0)
        d.index = pd.to_datetime(d.index)
        d = d.asfreq("D", fill_value=0)
        order = d.sum().sort_values(ascending=False).index
        fig, ax = plt.subplots(figsize=(8, 3.2))
        bottom = np.zeros(len(d))
        for i, n in enumerate(order):
            ax.bar(d.index, d[n], bottom=bottom, label=n.replace("_", " "), color=NARR_COLORS[i % len(NARR_COLORS)], width=0.9)
            bottom += d[n].to_numpy()
        ax.set(title=tr(st, "narr_title"), ylabel=tr(st, "posts")); ax.legend(fontsize=7, loc="upper left"); fig.autofmt_xdate()
        add_events(ax, st)
        return fig


@register_plot
class SharesPlot(Plot):
    name = "shares"

    def render(self, st):
        s = st.impact.shares
        fig, ax = plt.subplots(figsize=(7, 3.6))
        y = np.arange(len(s))
        ax.barh(y, s["share"] * 100, color=TIER_COLORS["strong"])
        lo, hi = (s["share"] - s["ci_low"]).clip(lower=0) * 100, (s["ci_high"] - s["share"]).clip(lower=0) * 100
        ax.errorbar(s["share"] * 100, y, xerr=[lo.fillna(0), hi.fillna(0)], fmt="none", ecolor="black", capsize=3)
        ax.set_yticks(y, s["metric"]); ax.invert_yaxis()
        ax.set(xlabel=tr(st, "share_x"), title=tr(st, "share_title"))
        for yi, v in zip(y, s["share"] * 100):
            ax.text(v + 0.5, yi, f"{v:.1f}%", va="center", fontsize=8)
        return fig


@register_plot
class ScenarioSharesPlot(Plot):
    name = "scenarios"

    def render(self, st):
        sc = st.impact.scenarios
        metrics = [m for m in ("accounts", "posts", "reactions", "views") if f"{m}_share" in sc]
        fig, ax = plt.subplots(figsize=(7, 3.4))
        w = 0.8 / len(sc)
        palette = [TIER_COLORS["strong"], TIER_COLORS["moderate"], TIER_COLORS["weak"], "#7f8c8d"]
        for i, r in enumerate(sc.itertuples()):
            vals = [getattr(r, f"{m}_share") * 100 for m in metrics]
            bars = ax.bar(np.arange(len(metrics)) + i * w, vals, w, color=palette[i % 4], label=r.tiers.replace("+", " + "))
            for b, v in zip(bars, vals):
                ax.text(b.get_x() + b.get_width() / 2, v + 1, f"{v:.0f}", ha="center", fontsize=7)
        ax.set_xticks(np.arange(len(metrics)) + w * (len(sc) - 1) / 2, [tr(st, m) for m in metrics])
        ax.set(ylabel=tr(st, "scen_y"), title=tr(st, "scen_t"), ylim=(0, 105)); ax.legend(fontsize=7, title=tr(st, "tier"))
        return fig


@register_plot
class AdoptionPlot(Plot):
    name = "adoption"

    def render(self, st):
        p = st.dataset.posts.assign(narrative=st.content.post_narratives["narrative"])
        name = st.cfg.get("plots.adoption_narrative") or p["narrative"].value_counts().index[0]
        first = p[p.narrative == name].groupby("account_id")["timestamp"].min().sort_values()
        fig, ax = plt.subplots(figsize=(7, 3.2))
        ax.step(first.values, np.arange(1, len(first) + 1), where="post", color=NARR_COLORS[0])
        ax.plot(first.values, np.arange(1, len(first) + 1), "o", ms=3, color=NARR_COLORS[0])
        ax.set(title=tr(st, "adopt_t", n=name.replace("_", " ")), ylabel=tr(st, "adopt_y"), xlabel=tr(st, "adopt_x"))
        add_events(ax, st); fig.autofmt_xdate()
        return fig


@register_plot
class NullModelPlot(Plot):
    name = "null_model"

    def render(self, st):
        stat = st.cfg.get("null_model.gate_statistic")
        df = pd.DataFrame([r.to_dict() for r in st.null_results])
        df = df[df.statistic == stat]
        fig, ax = plt.subplots(figsize=(7, 3.6))
        styles = {"within_day": ("#95a5a6", "--"), "shift_account_days": ("#7f8c8d", ":"), "block_swap_day": ("#2980b9", "-")}
        for strat, g in df.groupby("strategy"):
            g = g.sort_values("window_sec")
            color, ls = styles.get(strat, (None, "-"))
            ax.plot(g.window_sec, g.excess_ratio, ls=ls, color=color, label=strat, marker="o", mfc="white")
            sig = g[g.supports]
            ax.plot(sig.window_sec, sig.excess_ratio, "o", color=color)
        ax.axhline(1, color="black", lw=0.8)
        ax.set(xscale="log", yscale="log", xlabel=tr(st, "null_x"), ylabel=tr(st, "null_y").replace("observed", f"observed {stat}").replace("наблюдено", f"наблюдено {stat}"), title=tr(st, "null_t"))
        ax.legend(fontsize=8)
        return fig


@register_plot
class NetworkPlot(Plot):
    name = "network"

    def render(self, st):
        G, scored = st.graph.graph, st.scored
        H = G.subgraph([n for n in G.nodes if G.degree(n) > 0])
        fig, ax = plt.subplots(figsize=(8, 7))
        pos = nx.spring_layout(H, weight="weight", seed=7, k=1.2 / max(np.sqrt(len(H)), 1))
        w = np.array([H[u][v]["weight"] for u, v in H.edges]) if H.number_of_edges() else np.array([])
        nx.draw_networkx_edges(H, pos, ax=ax, alpha=0.25, width=0.4 + 2.5 * (w / w.max()) if len(w) else 1)
        nodes = list(H.nodes)
        nx.draw_networkx_nodes(H, pos, nodelist=nodes, ax=ax, node_color=[TIER_COLORS[scored.at[n, "tier"]] for n in nodes],
                               node_size=[40 + 36 * np.sqrt(scored.at[n, "n_posts"]) for n in nodes], edgecolors="white")
        top = scored.loc[nodes].nlargest(int(st.cfg.get("plots.network_labels")), "score").index
        nx.draw_networkx_labels(H, pos, {n: plain(st.dataset.display_name(n), 22) for n in top}, font_size=7, ax=ax)
        ax.legend(handles=[plt.Line2D([], [], marker="o", ls="", color=c, label=t) for t, c in TIER_COLORS.items()],
                  title=tr(st, "tier"), loc="lower left")
        ax.set_title(tr(st, "net_t"), fontsize=9); ax.axis("off")
        return fig


@register_plot
class TemplatesPlot(Plot):
    name = "templates"

    def render(self, st):
        t = st.content.templates.head(int(st.cfg.get("plots.templates_top"))).iloc[::-1]
        fig, ax = plt.subplots(figsize=(9, 4.6))
        ax.barh(range(len(t)), t["n_posts"], color="#2980b9")
        ax.set_yticks(range(len(t)), [plain(f"{r.label or ''}: {r.representative_text}") for r in t.itertuples()], fontsize=7)
        for i, r in enumerate(t.itertuples()):
            ax.text(r.n_posts, i, f" {r.n_posts} {tr(st, 'posts')} / {r.n_accounts} {tr(st, 'acc')}", va="center", fontsize=7)
        ax.set(title=tr(st, "tmpl_t"), xlabel=tr(st, "tmpl_x"))
        return fig


@register_plot
class ActivityHeatmapPlot(Plot):
    name = "activity_heatmap"

    def render(self, st):
        p = st.dataset.posts
        top = p.groupby("account_id").size().nlargest(int(st.cfg.get("plots.top_accounts_heatmap"))).index
        m = (p[p.account_id.isin(top)].groupby(["account_id", "hour"]).size().unstack(fill_value=0).reindex(columns=range(24), fill_value=0))
        m = m.div(m.sum(axis=1), axis=0)
        fig, ax = plt.subplots(figsize=(9, 4.6))
        im = ax.imshow(m.to_numpy(), aspect="auto", cmap="Reds")
        ax.set_yticks(range(len(m)), [plain(st.dataset.display_name(a), 24) for a in m.index], fontsize=7)
        ax.set_xticks(range(0, 24, 2)); ax.set(xlabel=tr(st, "heat_x"), title=tr(st, "heat_t"))
        fig.colorbar(im, ax=ax, label=tr(st, "heat_c"))
        return fig
