"""Устойчивость по дням (leave-one-day-out): уровни аккаунтов пересчитываются без самых «тяжёлых» суток.
Если вывод держится только на одном дне, это видно здесь. Запуск:
  python scripts/jackknife.py --config final_config.yaml [--top-days N] [--time-column "Post Created Time"]  -> <output.dir>/jackknife.json
По умолчанию (--top-days 0) по очереди исключаются ВСЕ активные сутки; N > 0 - только N самых активных."""
import argparse, json, sys, tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cib.config import Config
from cib.pipeline import Pipeline

STAGES = ["load", "schema", "dataset", "detect", "graph", "score"]
FLAGGED = ("strong", "moderate")


def run_tiers(config_path: str, csv_path: Path, work: Path) -> pd.Series:
    cfg = Config.load(config_path, [f"source.path={csv_path}", f"output.dir={work}", f"pipeline.stages={STAGES}", "logging.level=ERROR"])
    return Pipeline(cfg).run().scored.tier


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--top-days", type=int, default=0, help="0 = все активные сутки; N = только N самых активных")
    ap.add_argument("--time-column", default=None, help="колонка времени в исходном CSV (по умолчанию ищется по алиасам timestamp из конфига)")
    a = ap.parse_args()
    base = Config.load(a.config)
    src = Path(base.get("source.path"))
    raw = pd.read_csv(src, dtype=str)
    aliases = [str(x).lower() for x in (base.get("columns.timestamp") or [])]
    tcol = a.time_column or next((c for c in raw.columns if c.strip().lower() in aliases), None)
    if tcol is None:
        sys.exit("Не найдена колонка времени: укажите --time-column")
    day = pd.to_datetime(raw[tcol], utc=True, errors="coerce").dt.date
    counts = day.value_counts()
    days = (counts.head(a.top_days) if a.top_days > 0 else counts).index.tolist()
    out_dir = Path(base.get("output.dir", "out"))
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        ref = run_tiers(a.config, src, tmp)
        res = {"excluded_days": [], "reference_flagged": sorted(map(str, ref.index[ref.isin(FLAGGED)]))}
        for d in days:
            f = tmp / f"without_{d}.csv"
            raw[day != d].to_csv(f, index=False)
            t = run_tiers(a.config, f, tmp).reindex(ref.index)
            both = t.notna()
            res["excluded_days"].append({
                "day": str(d), "posts_removed": int((day == d).sum()),
                "flagged_set_identical": sorted(map(str, t.index[t.isin(FLAGGED)])) == res["reference_flagged"],
                "flagged_lost": sorted(map(str, ref.index[ref.isin(FLAGGED) & ~t.isin(FLAGGED)])),
                "flagged_gained": sorted(map(str, t.index[t.isin(FLAGGED) & ~ref.isin(FLAGGED)])),
                "tier_agreement": float((t[both] == ref[both]).mean()), "tier_counts": t.value_counts().to_dict()})
    ex = res["excluded_days"]
    res["summary"] = {
        "days_tested": len(ex), "days_where_flagged_set_changed": int(sum(not d["flagged_set_identical"] for d in ex)),
        "days_losing_a_flagged_account": int(sum(len(d["flagged_lost"]) > 0 for d in ex)),
        "max_flagged_lost": max((len(d["flagged_lost"]) for d in ex), default=0),
        "max_flagged_gained": max((len(d["flagged_gained"]) for d in ex), default=0),
        "strong_min": min(d["tier_counts"].get("strong", 0) for d in ex), "strong_max": max(d["tier_counts"].get("strong", 0) for d in ex),
        "agreement_min": min(d["tier_agreement"] for d in ex), "agreement_max": max(d["tier_agreement"] for d in ex),
        "busiest_days_posts": [d["posts_removed"] for d in ex[:3]]}
    (out_dir / "jackknife.json").write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    print(json.dumps(res["summary"], indent=2, default=str))


if __name__ == "__main__":
    main()
