"""Проверка надёжности классификатора нарративов.
1) без --annotations: создаёт слепой лист для ручной разметки (validation/sheet_for_annotators.csv) и ключ;
2) с --annotations <csv с колонками post_id,annotator_label>: считает kappa, точность, P/R/F1, матрицу ошибок.
Запуск: python scripts/validate_narratives.py --config final_config.yaml [--annotations file.csv --annotator name]"""
import argparse, json, sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cib.config import Config
from cib.dataset import Dataset
from cib.narratives import LexiconClassifier
from cib.validation import agreement, draw_sample, evaluate, read_annotations


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--config", required=True)
    ap.add_argument("--annotations"); ap.add_argument("--annotator", default="annotator")
    ap.add_argument("--second-annotations", help="вторая независимая разметка того же листа (для согласия между кодировщиками)")
    ap.add_argument("--adjudication", help="csv post_id,final_label,codebook_rule: решения по расхождениям -> консенсус")
    a = ap.parse_args()
    cfg = Config.load(a.config)
    ds = Dataset.from_config(cfg)
    labels = LexiconClassifier(cfg).classify(ds.posts)["narrative"]
    v = cfg.section("content")["validation"]
    sheet, key = draw_sample(ds.posts, labels, v["sample_size"], v["per_class_cap"], v["seed"])
    out = Path(cfg.get("output.dir", "out")) / "validation"
    out.mkdir(parents=True, exist_ok=True)
    sheet.to_csv(out / "sheet_for_annotators.csv", index=False); key.to_csv(out / "key_rule_labels.csv", index=False)
    if not a.annotations:
        print(f"Лист для разметки: {out / 'sheet_for_annotators.csv'} (заполните annotator_label)"); return
    def report(df, name):
        r = evaluate(df, key.astype({"post_id": str}))
        r["per_class"].to_csv(out / f"per_class_{name}.csv", index=False); r["confusion"].to_csv(out / f"confusion_{name}.csv")
        summary = {k: r[k] for k in ("n", "accuracy", "accuracy_weighted_by_posts", "cohen_kappa")} | {"annotator": name}
        (out / f"summary_{name}.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"== классификатор против {name}: {json.dumps(summary)}"); print(r["per_class"].to_string(index=False)); print(r["confusion"].to_string())

    ann = read_annotations(a.annotations)
    report(ann, a.annotator)
    if a.second_annotations:
        ann2 = read_annotations(a.second_annotations)
        report(ann2, a.annotator + "_second")
        A, B = ann.set_index("post_id")["annotator_label"], ann2.set_index("post_id")["annotator_label"]
        ia = agreement(A, B)
        (out / "inter_annotator.json").write_text(json.dumps(ia, indent=2), encoding="utf-8")
        d = pd.DataFrame({"coder_a": A, "coder_b": B}).reset_index().merge(sheet[["post_id", "text"]], on="post_id")
        d = d[d.coder_a != d.coder_b]
        d.to_csv(out / "disagreements.csv", index=False)
        print(f"== согласие кодировщиков: {json.dumps(ia)}; расхождений: {len(d)}")
        if a.adjudication:
            adj = pd.read_csv(a.adjudication, dtype=str).set_index("post_id")["final_label"]
            cons = A.copy()
            cons.loc[adj.index] = adj
            cdf = cons.rename("annotator_label").reset_index()
            cdf.to_csv(out / "simulated_annotations_consensus.csv", index=False)
            report(cdf, "consensus")

if __name__ == "__main__":
    main()
