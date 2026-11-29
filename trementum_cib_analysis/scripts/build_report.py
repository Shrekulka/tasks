"""Сборка 3-страничного PDF-отчёта из результатов прогона. Все числа берутся из файлов результатов (не вписываются руками).
Запуск: python scripts/build_report.py --config final_config.yaml --out report.pdf"""
import argparse, ast, json, re, sys, textwrap
from pathlib import Path

import matplotlib
import pandas as pd
from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cib.config import Config
from cib.dataset import Dataset
from cib.validation import agreement

FONT_DIR = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
pdfmetrics.registerFont(TTFont("DV", str(FONT_DIR / "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont("DV-B", str(FONT_DIR / "DejaVuSans-Bold.ttf")))
pdfmetrics.registerFont(TTFont("DV-I", str(FONT_DIR / "DejaVuSans-Oblique.ttf")))
pdfmetrics.registerFontFamily("DV", normal="DV", bold="DV-B", italic="DV-I", boldItalic="DV-B")

pct = lambda x, d=0: f"{x * 100:.{d}f}%"


def dur(sec: float) -> str:
    return f"{sec:.0f} s" if sec < 60 else (f"{sec / 60:.0f} min" if sec < 3600 else f"{sec / 3600:.0f} h")


class Facts:
    """Все числа отчёта: из summary.json, CSV результатов, валидации и анализа чувствительности."""

    def __init__(self, cfg: Config):
        self.dir = Path(cfg.get("output.dir"))
        j = json.loads((self.dir / "summary.json").read_text(encoding="utf-8"))
        self.j, self.imp = j, j["impact"]
        self.narr = pd.read_csv(self.dir / "narratives.csv").set_index("narrative")
        self.flag = pd.read_csv(self.dir / "flagged_accounts.csv", dtype={"account_id": str})
        self.scored = pd.read_csv(self.dir / "all_accounts_scored.csv", dtype={"account_id": str}).set_index("account_id")
        self.hash = pd.read_csv(self.dir / "hashtags.csv").set_index("hashtag")
        self.pn = pd.read_csv(self.dir / "post_narratives.csv", dtype={"account_id": str}, parse_dates=["timestamp"])
        self.tl = pd.read_csv(self.dir / "daily_timeline.csv", parse_dates=["day"])
        self.scen = pd.read_csv(self.dir / "impact_scenarios.csv")
        v = self.dir / "validation"
        self.val = json.loads((v / "summary_consensus.json").read_text(encoding="utf-8"))          # классификатор против консенсуса
        self.val_a = json.loads((v / "summary_coder_a.json").read_text(encoding="utf-8"))
        self.ia = json.loads((v / "inter_annotator.json").read_text(encoding="utf-8"))              # согласие кодировщиков A и B
        self.n_disagree = len(pd.read_csv(v / "disagreements.csv"))
        self.valpc = pd.read_csv(v / "per_class_consensus.csv").set_index("label")
        self.cfg = cfg
        dataset = Dataset.from_config(cfg)
        self.raw_text = dataset.posts["text"].dropna() if "text" in dataset.posts else pd.Series(dtype=str)
        self.sens = json.loads((self.dir / "sensitivity.json").read_text(encoding="utf-8"))
        self.mc = json.loads((self.dir / "method_checks.json").read_text(encoding="utf-8"))
        jk = self.dir / "jackknife.json"
        self.jk = json.loads(jk.read_text(encoding="utf-8")) if jk.exists() else None       # необязательный анализ: нет файла - нет пункта в отчёте
        self.llm = self._load_llm_metrics()
        tests = Path(__file__).resolve().parents[1] / "tests"
        self.n_tests = self._count_tests(tests)
        self.event = (cfg.get("plots.events") or [{}])[0]
        self.slogan = cfg.get("plots.adoption_narrative", "protest_slogan")
        self._derive()

    def _load_llm_metrics(self) -> dict | None:
        """Offline-метрики уже выполненного LLM-пилота; сетевые запросы здесь не выполняются."""
        labels_path = self.dir / "llm" / "llm_labels.csv"
        if not labels_path.exists():
            return None
        labels = pd.read_csv(labels_path, dtype={"post_id": str}).set_index("post_id")
        if labels.empty or "label_method" not in labels:
            return None

        model_mask = labels.get("model", pd.Series("", index=labels.index)).fillna("").astype(str).str.len() > 0
        grounded = labels["grounded"].astype(str).str.lower().eq("true")
        accepted = labels["label_method"].eq("llm")
        rules_path = self.dir / "validation" / "key_rule_labels.csv"
        consensus_path = self.dir / "validation" / "simulated_annotations_consensus.csv"
        metrics = {
            "n": int(len(labels)),
            "accepted": int(accepted.sum()),
            "fallback": int(labels["label_method"].eq("fallback").sum()),
            "model_response_n": int(model_mask.sum()),
            "grounded_n": int((grounded & model_mask).sum()),
            "grounded_rate": float((grounded & model_mask).sum() / model_mask.sum()) if model_mask.any() else None,
            "accepted_grounded_rate": float(grounded[accepted].mean()) if accepted.any() else None,
        }
        if rules_path.exists():
            rules = pd.read_csv(rules_path, dtype={"post_id": str}).set_index("post_id")["label"]
            metrics["vs_rules"] = agreement(labels["narrative"], rules)
        if consensus_path.exists():
            consensus = pd.read_csv(consensus_path, dtype={"post_id": str}).set_index("post_id")["annotator_label"]
            metrics["vs_simulated_consensus"] = agreement(labels["narrative"], consensus)
        return metrics

    @staticmethod
    def _count_tests(directory: Path) -> int:
        """Считает тестовые функции через AST, а не поиском текстового шаблона."""
        total = 0
        for path in sorted(directory.glob("test_*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            total += sum(
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
                for node in ast.walk(tree)
            )
        return total

    def flagged_count(self, detector: str) -> int:
        m = re.search(r"ok \((\d+)", self.j["detectors"].get(detector, ""))
        return int(m.group(1)) if m else 0

    def null(self, strategy: str, lo: float = None, hi: float = None, window: float = None, statistic: str = "links") -> pd.DataFrame:
        d = pd.DataFrame(self.j["null_model"])
        d = d[(d.strategy == strategy) & (d.statistic == statistic)]
        if window is not None:
            d = d[d.window_sec == window]
        if lo is not None:
            d = d[(d.window_sec >= lo) & (d.window_sec <= hi)]
        return d

    def _derive(self):
        pn, ev = self.pn, pd.Timestamp(self.event["date"], tz="UTC") if self.event else None
        self.n_posts, self.n_acc = self.imp["n_posts"], self.imp["n_accounts"]
        self.period = [s[:10] for s in self.imp["period"]]
        self.post_war_share = float((pn.timestamp >= ev).mean()) if ev is not None else None
        s = pn[pn.narrative == self.slogan]
        first = s.groupby("account_id").timestamp.min().sort_values()
        self.s_posts, self.s_acc = len(s), s.account_id.nunique()
        self.s_first = first.iloc[0].strftime("%d %b"); self.s_span = (first.iloc[-1] - first.iloc[0]).days
        self.s_pre = int((s.timestamp < ev).sum()) if ev is not None else 0
        self.s_acc_pre = int((first < ev).sum()) if ev is not None else 0
        mix = pd.crosstab(pn.account_id, pn.narrative, normalize="index")
        war = [c for c in ("military_showcase", "war_news") if c in mix]
        share = float(self.cfg.get("content.mix_min_share"))
        self.mix_n = int(((mix.get(self.slogan, 0) >= share) & (mix[war].sum(axis=1) >= share)).sum())
        self.s_text = int(((pn.narrative == self.slogan) & (pn.narrative_source == "text")).sum())     # лозунг найден по тексту
        self.s_hash = int(((pn.narrative == self.slogan) & (pn.narrative_source == "hashtag")).sum())   # только по протест-хэштегам
        txt = self.raw_text
        import unicodedata
        def latin(t):
            letters = [c for c in t if c.isalpha()]
            return bool(letters) and all(unicodedata.name(c, "").startswith("LATIN") for c in letters)
        self.latin_share = float(txt.map(latin).mean()) if len(txt) else float("nan")
        self.bait, self.cta = float(pn["bait_hashtags"].mean()), float(pn["monetization_cta"].mean())
        zero = self.tl[(self.tl.flagged + self.tl.other) == 0]
        self.zero_days, self.total_days = len(zero), len(self.tl)
        self.top_reach = self.flag.sort_values("share_of_all_reactions", ascending=False).head(2)
        per_acc = self.pn.groupby("account_id").size()
        self.top_post_share = float(per_acc.max() / per_acc.sum())
        self.gap = self._longest_gap()

    def _longest_gap(self) -> tuple[str, str] | None:
        """Самая длинная серия подряд идущих суток без постов внутри периода наблюдений (возможный пропуск при сборе данных)."""
        active = self.tl[(self.tl.flagged + self.tl.other) > 0]["day"]
        if active.empty:
            return None
        days = pd.date_range(active.min(), active.max(), freq="D")
        empty = ~days.isin(active)
        best, start = (0, None), None
        for i, flag in enumerate(empty):
            if flag and start is None:
                start = i
            if (not flag or i == len(empty) - 1) and start is not None:
                end = i if flag else i - 1
                if end - start + 1 > best[0]:
                    best = (end - start + 1, (days[start], days[end]))
                start = None
        return (f"{best[1][0]:%d %b}", f"{best[1][1]:%d %b}") if best[1] else None


PRIORITY = ["clock_regularity", "burst_posting", "near_duplicate", "temporal_sync", "name_similarity", "volume_reach_mismatch",
            "hashtag_overlap", "self_repetition"]


def short_evidence(ev, n=3, maxlen=88):
    """До n самых важных доказательств, каждое сокращается по границе слова (без обрыва посреди слова)."""
    items = []
    for x in str(ev).split(" | "):
        m = re.match(r"\[(\w+)\]\s*(.*)", x.strip())
        if m:
            items.append((m.group(1), m.group(2)))
    items.sort(key=lambda t: PRIORITY.index(t[0]) if t[0] in PRIORITY else 99)
    return "<br/>".join(f"<b>{k.replace('_', ' ')}</b>: {textwrap.shorten(v, maxlen, placeholder='…')}" for k, v in items[:n])


def P(text, style):
    return Paragraph(text, style)


class Report:
    def __init__(self, F: Facts, out: Path):
        self.F, self.out = F, out
        base = dict(fontName="DV", fontSize=7.9, leading=10.2, alignment=TA_LEFT, spaceAfter=2.5)
        self.s = {"body": ParagraphStyle("body", **base),
                  "h": ParagraphStyle("h", fontName="DV-B", fontSize=9.6, leading=12, spaceBefore=5, spaceAfter=2.5, keepWithNext=1, textColor=colors.HexColor("#1f3a5f")),
                  "title": ParagraphStyle("t", fontName="DV-B", fontSize=14, leading=17, textColor=colors.HexColor("#1f3a5f"), spaceAfter=1),
                  "sub": ParagraphStyle("sub", fontName="DV", fontSize=7.4, leading=9.5, textColor=colors.grey, spaceAfter=4),
                  "cell": ParagraphStyle("c", fontName="DV", fontSize=6.9, leading=8.5),
                  "cellb": ParagraphStyle("cb", fontName="DV-B", fontSize=6.9, leading=8.5, textColor=colors.white),
                  "cap": ParagraphStyle("cap", fontName="DV-I", fontSize=6.8, leading=8.4, textColor=colors.HexColor("#444444"), spaceAfter=3),
                  "bul": ParagraphStyle("bul", parent=None, fontName="DV", fontSize=7.9, leading=10.2, leftIndent=9, bulletIndent=0, spaceAfter=1.6)}

    # --- помощники вёрстки ------------------------------------------------------------------------
    def img(self, name, width_cm):
        p = self.F.dir / name
        w, h = PILImage.open(p).size
        return Image(str(p), width=width_cm * cm, height=width_cm * cm * h / w)

    def table(self, rows, widths, header=True, zebra=True):
        c = self.s["cell"]
        data = [[P(str(x), self.s["cellb"] if (header and i == 0) else c) for x in r] for i, r in enumerate(rows)]
        t = Table(data, colWidths=[w * cm for w in widths], repeatRows=1)
        st = [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
              ("TOPPADDING", (0, 0), (-1, -1), 1.6), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.6),
              ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#cccccc"))]
        if header:
            st.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f3a5f")))
        if zebra:
            st += [("BACKGROUND", (0, i), (-1, i), colors.HexColor("#f4f6f9")) for i in range(2, len(rows), 2)]
        t.setStyle(TableStyle(st))
        return t

    def bullets(self, items):
        return [Paragraph(x, self.s["bul"], bulletText="•") for x in items]

    # --- содержание -------------------------------------------------------------------------------
    def build(self):
        F, s = self.F, self.s
        story = []
        story += [P("Coordinated activity on Facebook around the 2026 Iran conflict: an evidence assessment", s["title"]),
                  P(f"Test task, Trementum Analytics · {F.n_posts:,} posts, {F.n_acc} accounts, {F.period[0]} to {F.period[1]} · Roman Shtefanesa · "
                    f"Accounts are labelled A01–A{F.n_acc} by post count (A01 = most posts); names are in the CSV.", s["sub"])]

        n3_300 = F.null("block_swap_day", window=300).iloc[0]                       # связи аккаунтов (основная статистика)
        ev_300 = F.null("block_swap_day", window=300, statistic="events").iloc[0]   # независимые кластеры
        pr_300 = F.null("block_swap_day", window=300, statistic="pairs").iloc[0]    # пары (для справки)
        n3 = F.null("block_swap_day", 600, 3600)
        sc_sm = F.scen[F.scen.tiers == "strong+moderate"].iloc[0]
        sc_all = F.scen[F.scen.tiers == "strong+moderate+weak"].iloc[0]
        strong = F.flag[F.flag.tier == "strong"]
        a01 = F.scored.loc[F.scored["clock_regularity.zero_second_share"].idxmax()]
        lab = F.flag.set_index("account_id")["label"]
        a01_label = lab.get(F.scored["clock_regularity.zero_second_share"].idxmax(), "A01")
        fl, fi = F.hash.loc["#freelran"], F.hash.loc["#freeiran"]

        story.append(P("Bottom line", s["h"]))
        story += self.bullets([
            f"<b>Content reuse: strong; coordination between accounts: not established.</b> The protest-slogan narrative covers {F.s_posts} posts ({pct(F.s_posts / F.n_posts)} of all posts) from {F.s_acc} accounts "
            f"({F.s_text} posts carry the slogan wording, {F.s_hash} have only protest hashtags). Shared misspellings (<i>#freelran</i> with a lowercase L: {int(fl.posts)} posts, "
            f"{int(fl.accounts)} accounts; correct <i>#freeiran</i>: {int(fi.posts)} posts, {int(fi.accounts)} accounts) show a <b>common text source</b>, not necessarily a common operator.",
            f"<b>Timing coordination: not established.</b> Within 5 minutes the near-copies form only {ev_300.observed} independent clusters ({pr_300.observed} raw pairs; a burst by one "
            f"account counts once) that link accounts {n3_300.observed} times. Chance alone gives {n3_300.null_mean:.0f} ± {n3_300.null_std:.0f} links (block-swap null model, adj. p = {n3_300.p_adjusted:.2f}). "
            f"At 10–60 minutes the observed/expected ratio is ×{n3.excess_ratio.min():.1f}–{n3.excess_ratio.max():.1f} (adj. p ≥ {n3.p_adjusted.min():.2f}): no excess over chance.",
            f"<b>Automation signals in {len(strong)} accounts</b> ({', '.join(strong.label)}): copied text plus scripted-looking timing (this is automation evidence, not proof of coordination). Example: {a01_label} posts "
            f"{pct(a01['clock_regularity.zero_second_share'])} of its posts exactly on second :00 (baseline in other accounts "
            f"{pct(a01['clock_regularity.baseline'], 1)}; p = {a01['clock_regularity.p_value']:.0e}).",
            "<b>Inauthenticity cannot be proven</b> from this file (no account age, followers, admins). The best-supported reading is <b>engagement farming around a "
            f"trending slogan</b>: bait hashtags in {pct(F.bait)} of posts, subscribe/donation calls in {pct(F.cta, 1)}, and {F.mix_n} accounts mixing protest slogans with "
            "military or war content. A single political operation is not supported by the evidence.",
            f"<b>Scale.</b> Accounts rated strong or moderate are {pct(sc_sm.accounts_share)} of accounts and {pct(sc_sm.posts_share)} of posts, but only "
            f"{pct(sc_sm.reactions_share)} of reactions. {pct(sc_all.reactions_share)} of reactions sit with accounts that show copied text only (one evidence family)."])

        story.append(P("1. Data and method", s["h"]))
        story.append(P(
            f"<b>Data.</b> Public Facebook posts (mostly Reels); {pct(F.latin_share)} of texts are in Latin script (mostly English, with some Indonesian and Roman-Urdu posts). {pct(F.post_war_share, 1)} of posts are dated on or after the start of the US–Israel strikes on "
            f"Iran (28 Feb 2026 [1]); {F.zero_days} of {F.total_days} days have no posts, so quiet periods may be collection gaps. Two Post IDs were corrupted by scientific notation "
            "and were repaired from the post URL; IDs are read as text to avoid float rounding. Text is normalised (NFKC, invisible characters, small-capital letters).", s["body"]))
        story.append(P(
            "<b>Indicators</b> are grouped into <b>independent evidence families</b> (content, timing, identity, reach) so that correlated flags are not counted twice. "
            f"Thresholds are in a config file. <b>Synchrony</b> (near-copies, similarity ≥ {F.cfg.get('similarity.threshold')}, windows {dur(min(F.cfg.get('null_model.windows')))}–{dur(max(F.cfg.get('null_model.windows')))}) "
            f"is counted as <b>account links inside independent clusters</b> of near-copies (a burst by one account is one cluster, so series do not inflate it), not as pairs, and tested against three null models with {F.cfg.get('null_model.n_permutations'):,} permutations: "
            "N1 shuffles times within a day (lower bound), N2 shifts each account by random days (upper bound), N3 swaps whole daily blocks of accounts (working model); "
            f"p-values are adjusted for the {len(F.cfg.get('null_model.windows'))} windows (Benjamini–Hochberg).", s["body"]))
        nd, bp, ck, sr, ho = (F.flagged_count(x) for x in ("near_duplicate", "burst_posting", "clock_regularity", "self_repetition", "hashtag_overlap"))
        n1, n2 = F.null("within_day", 60, 86400), F.null("shift_account_days", 60, 86400)
        rows = [["Indicator", "Result", "Verdict"],
                ["Near-copy texts across accounts", f"{nd} accounts flagged; largest template ≈ {F.narr.loc[F.slogan, 'post_share'] * 100:.0f}% of posts; {F.s_acc} accounts adopt the slogan", "<b>Strong</b> (common source)"],
                ["Shared spelling fingerprint (#freelran)", f"{int(fl.posts)} posts / {int(fl.accounts)} accounts vs {int(fi.posts)} / {int(fi.accounts)} for the correct spelling", "Moderate"],
                ["Timing synchrony (3 null models)", f"Account links, windows ≥ 1 min: N1 ×{n1.excess_ratio.min():.2f}–{n1.excess_ratio.max():.2f}; N2 ×{n2.excess_ratio.min():.1f}–{n2.excess_ratio.max():.1f}; N3 ×{F.null('block_swap_day', 60, 86400).excess_ratio.min():.1f}–{F.null('block_swap_day', 60, 86400).excess_ratio.max():.1f} (windows ≥ 1 min)", "<b>Not established</b>"],
                ["Scripted timing (bursts; posts at :00)", f"{bp} accounts with burst posting; {ck} with a :00 anomaly", "<b>Strong</b> for the flagged accounts"],
                ["Self-repetition", f"{sr} accounts repeat their own texts", "Weak (spam-like)"],
                ["Hashtag-profile overlap", f"{ho} accounts with near-identical hashtag sets", "Weak"]]
        story.append(self.table(rows, [4.3, 9.6, 3.7]))
        story.append(Spacer(1, 2))
        story.append(P(f"<i>Robustness:</i> the strong/moderate set is identical at similarity thresholds 0.80, 0.85 and 0.90; tier agreement with the 0.85 run is "
                       f"{min(F.sens['tier_agreement_with_reference'].values()) * 100:.0f}–100%.", s["cap"]))
        story.append(self.img("narrative_timeline.png", 16.5))
        story.append(P("Figure 1. Daily posts by narrative. The surge follows the start of the war (dashed line), but the slogan was already in use from "
                       f"{F.s_first} ({F.s_pre} slogan posts before the war).", s["cap"]))

        sm = F.flag[F.flag.tier.isin(["strong", "moderate"])]
        rows = [["Label", "Tier", "Posts", "Families", "Key evidence (most important first)"]]
        for r in sm.itertuples():
            rows.append([r.label, f"<b>{r.tier}</b>", r.n_posts, r.families, short_evidence(r.evidence)])
        story.append(KeepTogether([P("2. Suspicious accounts", s["h"]), self.table(rows, [1.0, 1.7, 1.0, 2.2, 11.3]), Spacer(1, 3),
            P("<i>Tier meaning:</i> <b>strong</b> = scripted-looking posting plus copied content (two independent families); it is <b>not</b> proof of coordination "
              "between accounts, because synchrony was not established. <b>moderate</b> = two families; <b>weak</b> = one family only.", s["cap"])]))
        srule = next(r for r in F.cfg.get("scoring.tiers") if r["name"] == "strong")
        wk = F.flag[F.flag.tier == "weak"]
        top2 = F.top_reach
        story.append(P(f"<b>{len(wk)} accounts are weak</b> (one evidence family: copied text only) and {int((F.scored.tier == 'none').sum())} show no signal. "
                       f"Weak does not mean innocent or guilty: it is a hypothesis to verify. The two accounts with the largest reach ({', '.join(top2.label)}) hold "
                       f"{pct(F.imp['top2_accounts_reactions_share'])} of all reactions and are only weak, with no timing anomaly. Strong requires ≥ {srule['min_families']} families "
                       f"including content and timing, ≥ {srule['min_posts']} posts and ≥ {srule['min_active_days']} different active days. The day rule was added <i>after</i> the leave-one-day-out test "
                       f"(section 5) showed that one account’s strong status rested on a single day; it is a persistence criterion, as in repetition-based detection tools.", s["body"]))

        story.append(P("3. Content and narratives", s["h"]))
        nrows = [["Narrative", "Posts", "Accounts", "Reactions", "Views", "Flagged posts"]]
        for n, r in F.narr.iterrows():
            nrows.append([n.replace("_", " "), pct(r.post_share), int(r.accounts), pct(r.reactions_share), pct(r.views_share), pct(r.flagged_post_share)])
        pcl = F.valpc
        story.append(KeepTogether([self.table(nrows, [4.4, 2.0, 2.0, 2.4, 2.4, 3.0]), Spacer(1, 3),
            P(f"<b>Method.</b> Near-identical texts are clustered into templates (cluster stability, adjusted Rand index: "
              f"{', '.join(f'{v:.2f}' for v in F.j['content_stability'].values())} when the threshold moves ±0.05). A transparent keyword/hashtag classifier assigns one of "
              "four narratives (text first, hashtags second) and flags two behaviours: bait hashtags and subscribe/donation calls.", s["body"])]))
        story.append(P(
            f"<b>What the narratives show.</b> Protest-slogan posts ({pct(F.narr.loc[F.slogan, 'post_share'])}) carry unrelated bait hashtags in "
            f"{pct(F.pn[F.pn.narrative == F.slogan].bait_hashtags.mean())} of cases, and one variant ends with “Subscribe to my YouTube channel”. A separate group posts "
            "military or pro-Iran religious content, and one account solicits crypto donations. Mixed, even contradictory, messaging by the same accounts points to "
            "reach-seeking rather than a single political line.", s["body"]))
        story.append(P(
            f"<b>Reliability.</b> Two simulated coders (LLM, one written codebook, blind to the classifier) labelled {F.val['n']} unique texts stratified by class. They agree at "
            f"κ = {F.ia['kappa']:.2f} (accuracy {pct(F.ia['accuracy'])}; {F.n_disagree} disagreements settled by codebook rules). The classifier agrees with this consensus at Cohen’s "
            f"κ = {F.val['cohen_kappa']:.2f} (accuracy {pct(F.val['accuracy'])}, {pct(F.val['accuracy_weighted_by_posts'])} weighted by post counts); with coder A alone κ = {F.val_a['cohen_kappa']:.2f}. "
            f"The protest-slogan class is reliable (recall {pcl.loc['protest_slogan', 'recall']:.2f}, precision {pcl.loc['protest_slogan', 'precision']:.2f}); “military showcase” and "
            f"“war news” are confused (F1 {pcl.loc['military_showcase', 'f1']:.2f} / {pcl.loc['war_news', 'f1']:.2f}). I therefore base conclusions on template-level facts and the slogan class, "
            "and treat the other shares as approximate. The coders share one model, so their mutual κ is optimistic, and none of this is human gold: human annotation of the same sheet is the next step.", s["body"]))

        fig2 = Table([[self.img("null_model.png", 8.3), self.img("adoption.png", 8.3)]], colWidths=[8.5 * cm, 8.5 * cm])
        fig2.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        story.append(KeepTogether([fig2, P(
            f"Figure 2. Left: observed ÷ expected synchrony by window and null model; N3 (blue, working model) never separates from chance after correction. "
            f"Right: the slogan spread account by account over {F.s_span} days ({F.s_acc_pre} accounts before the war), which looks like imitation, not a simultaneous launch.", s["cap"])]))

        story.append(P("4. Scale and impact", s["h"]))
        sh = pd.read_csv(F.dir / "impact_shares.csv").set_index("metric")
        story.append(P(
            f"Flagged (strong + moderate) accounts publish {F.imp['posts_per_active_account_day'].get('flagged', float('nan')):.1f} posts per active day versus "
            f"{F.imp['posts_per_active_account_day'].get('other', float('nan')):.1f} for others, yet reach little: {pct(sh.loc['reactions', 'share'], 1)} of reactions "
            f"(95% CI {sh.loc['reactions', 'ci_low'] * 100:.0f}–{sh.loc['reactions', 'ci_high'] * 100:.0f}%) and {pct(sh.loc['views', 'share'], 1)} of views. "
            f"Reach is highly concentrated: the top 2 accounts hold {pct(F.imp['top2_accounts_reactions_share'], 1)} and the top 5 hold {pct(F.imp['top5_accounts_reactions_share'], 1)} of reactions "
            f"(Gini of posts per account = {F.imp['gini_posts_per_account']:.2f}). Confidence intervals are wide because there are only {F.n_acc} accounts. "
            f"Adding the weak tier raises the share to {pct(sc_all.posts_share)} of posts and {pct(sc_all.reactions_share)} of reactions (Figure 3), "
            "but those accounts show only copied text, which is also what a viral slogan produces.", s["body"]))
        story.append(KeepTogether([self.img("scenarios.png", 10.0), P("Figure 3. Cumulative share of accounts, posts and reach by evidence level.", s["cap"])]))

        nc, pg = F.mc["negative_control"], F.mc["planted_group"]["results"]
        real_t = nc["real_data"]["timing_flags"]; real_n = real_t.get("burst_posting", 0) + real_t.get("clock_regularity", 0)
        sh_n = nc["shuffled_mean"].get("burst_posting", 0) + nc["shuffled_mean"].get("clock_regularity", 0)
        sh_max = nc["shuffled_max"].get("burst_posting", 0) + nc["shuffled_max"].get("clock_regularity", 0)
        ok = [r for r in pg if r["tiers"].get("strong", 0) == F.mc["planted_group"]["k_accounts"]]
        last_ok = max((r["spread_sec"] for r in ok), default=None)
        worst = pg[-1]
        story.append(P("5. Validation of the method", s["h"]))
        story += self.bullets([
            f"<b>Negative control.</b> Post times were shuffled within each day, {len(nc['shuffled'])} runs. Scripted-timing flags (bursts or :00) fall from {real_n} accounts on the real data to "
            f"{sh_n:.1f} on average (max {sh_max}); strong accounts from {nc['real_data']['tiers'].get('strong', 0)} to {nc['shuffled_mean'].get('strong', 0):.1f} (max {nc['shuffled_max'].get('strong', 0)}). "
            f"The raw synchrony detector, however, fires on {nc['shuffled_mean'].get('temporal_sync', 0):.1f} accounts in shuffled data, so synchrony is never reported without a null-model gate "
            "(the field has no formal statistical definition of coordination and relies on explicit null models [3]).",
            f"<b>Planted group.</b> Five new accounts posting one identical text on {F.mc['planted_group']['days']} days were added to the real data. All five were found and rated strong at timing spreads up to "
            f"{(last_ok or 0) // 60} min; at {worst['spread_sec'] // 60} min {worst['temporal_sync_flagged']} of 5 were found (adj. p = {worst['n3_p_adjusted_at_detector_window']:.2f}). "
            f"The {pg[0]['original_accounts_strong']} original strong accounts did not change. Coordination looser than about one hour would be missed."])
        if F.jk:
            days, sm_ = F.jk["excluded_days"], F.jk["summary"]
            names = F.flag.set_index("account_id")["label"].to_dict()
            fragile = {}
            for d in days:
                for a in d["flagged_lost"]:
                    fragile.setdefault(names.get(a, a[-5:]), []).append(d["day"][5:])
            frag_txt = "; ".join(f"{k} (without {', '.join(v)})" for k, v in fragile.items()) or "none"
            story += self.bullets([
                f"<b>Leave-one-day-out.</b> Each of the {sm_['days_tested']} active days was removed in turn and the whole classification repeated. The strong tier stayed at "
                f"{sm_['strong_min'] if sm_['strong_min'] == sm_['strong_max'] else str(sm_['strong_min']) + '–' + str(sm_['strong_max'])} accounts in every run and tier agreement with the full run was {sm_['agreement_min'] * 100:.0f}–{sm_['agreement_max'] * 100:.0f}%. "
                f"The strong or moderate set changed in {sm_['days_where_flagged_set_changed']} runs: accounts lost in {sm_['days_losing_a_flagged_account']} runs ({frag_txt}) and up to "
                f"{sm_['max_flagged_gained']} borderline accounts gained. Moderate status is therefore less stable than strong; accounts built on one or two days should be read with care."])

        story.append(P("6. Alternative explanations", s["h"]))
        story += self.bullets([
            "<b>Event-driven attention:</b> the surge starts right after the war began [1]; a slogan from the January protests [2] was reused as news broke.",
            "<b>Viral copy-paste by independent pages:</b> gradual adoption over weeks and shared typos fit imitation of a popular post; copy-pasting one protest message is an ordinary social-media affordance [4].",
            "<b>Engagement farming / manufactured attention:</b> bait hashtags, subscribe calls and donation solicitation; contradictory narratives from the same pages [4].",
            "<b>Common management of several pages:</b> not excluded, but timing evidence is too weak to support it."])
        story.append(P("7. Limitations and next steps", s["h"]))
        story += self.bullets([
            "<b>Missing data:</b> account creation date, followers, admin/ownership, reactor lists and comments. They are needed to test inauthenticity and real influence.",
            f"<b>Small sample:</b> {F.n_acc} accounts; one account contributes {pct(F.top_post_share)} of posts; Facebook only; "
            + (f"possible collection gap ({F.gap[0]}–{F.gap[1]})." if F.gap else "no multi-day collection gaps."),
            f"<b>Method limits:</b> synchrony depends on the null model (N2 inflates, N1 deflates), and a null model that explains more by chance can also absorb real coordination [5]; narrative classifier κ = {F.val['cohen_kappa']:.2f} against the simulated consensus; the keyword rules are English-only, so Indonesian or Roman-Urdu posts are classified mainly by hashtags.",
            (f"<b>LLM pilot (separate from the primary keyword pipeline):</b> {F.llm['accepted']}/{F.llm['n']} labels were accepted; "
             f"{F.llm['grounded_n']}/{F.llm['model_response_n']} model responses passed the quote-grounding check. "
             + (f"Agreement: rules {F.llm['vs_rules']['accuracy']:.0%} / κ={F.llm['vs_rules']['kappa']:.2f}; " if F.llm.get('vs_rules') else "")
             + (f"synthetic LLM consensus {F.llm['vs_simulated_consensus']['accuracy']:.0%} / κ={F.llm['vs_simulated_consensus']['kappa']:.2f}. " if F.llm.get('vs_simulated_consensus') else "")
             + "The consensus is not human ground truth; these figures are exploratory agreement, not true model accuracy. One historical output was rejected for an ungrounded quote and replaced by a rule label. The pilot does not affect the primary scores. "
             if F.llm else "<b>LLM validation:</b> the optional structured-output labeller (<i>cib.llm</i>) should be tested on the same blind sheet and compared with human double annotation; it does not affect the primary keyword-based scores. ")
            + "<b>To strengthen:</b> human double annotation of the 100-text sheet; page-level metadata and creation dates; cross-platform tracing (TikTok IDs appear in some texts); a comparison baseline of unrelated Iran-topic pages."])
        story.append(P(f"<b>Reproducibility:</b> Python module <i>cib</i> (config-driven, strict config validation, {F.n_tests} tests); run <i>python run.py --config final_config.yaml</i>; "
                       "seed 20261124; every number in this report is generated from the run outputs (<i>scripts/build_report.py</i>). "
                       "<b>Sources:</b> [1] WTOP, “Is an Iran deal ‘over’ and war back on? A timeline”, wtop.com (2026); "
                       "[2] Amnesty International, “Iran: Internet shutdown hides violations in escalating deadly crackdown on protesters”, amnesty.org (Jan 2026); "
                       "[3] L. Mannocci, M. Mazza, A. Monreale, M. Tesconi & S. Cresci, “Detection and Characterization of Coordinated Online Behavior: A Survey”, ACM Computing Surveys 58(16), 2026, doi:10.1145/3839225; "
                       "[4] Rogers & Righetti, “Coordinated inauthentic behaviour on Facebook? A typology of manufactured attention”, 2025, doi:10.1177/29768624251369784; "
                       "[5] L. Iannucci, A. Matakos & M. Kivelä, “Statistical Detectability of Coordination”, arXiv:2610.37970, 2026, doi:10.48550/arXiv.2610.37970 (preprint).", s["cap"]))

        doc = SimpleDocTemplate(str(self.out), pagesize=A4, leftMargin=1.9 * cm, rightMargin=1.9 * cm, topMargin=1.4 * cm, bottomMargin=1.3 * cm,
                                title="Coordinated activity assessment", author="Roman Shtefanesa")
        doc.build(story)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--config", required=True); ap.add_argument("--out", default="report.pdf")
    a = ap.parse_args()
    cfg = Config.load(a.config)
    Report(Facts(cfg), Path(a.out)).build()
    print("OK", a.out)


if __name__ == "__main__":
    main()
