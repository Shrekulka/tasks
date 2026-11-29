"""Анализ чувствительности: как меняются уровни аккаунтов при другом пороге сходства текстов.
Запуск: python scripts/sensitivity.py --config final_config.yaml  -> <output.dir>/sensitivity.json"""
import argparse, json, sys, tempfile
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cib.config import Config
from cib.pipeline import Pipeline

STAGES = ["load", "schema", "dataset", "detect", "graph", "score"]


def run_variant(config_path, threshold, tmp):
    cfg = Config.load(config_path, [f"similarity.threshold={threshold}", "similarity.sweep=0.05", f"output.dir={tmp}",
                                    f"pipeline.stages={STAGES}", "logging.level=ERROR"])
    return Pipeline(cfg).run().scored.tier


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--config", required=True)
    ap.add_argument("--thresholds", nargs="+", type=float, default=[0.80, 0.85, 0.90])
    a = ap.parse_args()
    base = Config.load(a.config)
    out_dir = Path(base.get("output.dir", "out"))
    with tempfile.TemporaryDirectory() as tmp:
        tiers = pd.DataFrame({str(t): run_variant(a.config, t, tmp) for t in a.thresholds})
    ref = str(base.get("similarity.threshold", 0.85))
    flagged = lambda s: s.isin(["strong", "moderate"])
    sets = {c: sorted(tiers.index[flagged(tiers[c])]) for c in tiers}
    res = {"thresholds": list(tiers.columns),
           "tier_counts": {c: tiers[c].value_counts().to_dict() for c in tiers},
           "same_flagged_set_across_thresholds": all(sets[c] == sets[ref] for c in tiers) if ref in sets else None,
           "tier_agreement_with_reference": {c: float((tiers[c] == tiers[ref]).mean()) for c in tiers} if ref in tiers else {}}
    (out_dir / "sensitivity.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
