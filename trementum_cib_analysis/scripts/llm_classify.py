"""Прогон LLM-классификатора на валидационной выборке (те же 100 текстов, что и для ручной разметки) и оценка надёжности.

Примеры (провайдер задаётся в конфиге или через --set; ключ - только в переменной окружения):
  # OpenRouter, бесплатные модели (ключи и список моделей - в .env, см. .env.example):
  python scripts/llm_classify.py --config final_config.yaml
  # локально, Ollama:
  python scripts/llm_classify.py --config final_config.yaml --set llm.backend=openai_compatible --set llm.model=llama3.1:8b
  # другой OpenAI-совместимый API (ключ - только в переменной окружения):
  ... --set llm.backend=openai_compatible --set llm.base_url=https://api.mistral.ai/v1 --set llm.api_key_env=MISTRAL_API_KEY --set llm.model=mistral-small-latest
  # с имитированной разметкой и проверкой устойчивости к порядку определений:
  python scripts/llm_classify.py --config final_config.yaml --annotations results/validation/simulated_annotations_consensus.csv --annotator simulated_consensus --consistency
Результаты: <output.dir>/llm/llm_labels.csv и llm_report.json."""
import argparse, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cib.config import Config
from cib.dataset import Dataset
from cib.llm import BackendError, Item, agreement, build_classifier, consistency, reliability_report
from cib.narratives import LexiconClassifier
from cib.utils import get_logger
from cib.validation import draw_sample, read_annotations


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--config", required=True)
    ap.add_argument("--set", action="append", default=[]); ap.add_argument("--annotations"); ap.add_argument("--annotator", default="annotator")
    ap.add_argument("--consistency", action="store_true")
    ap.add_argument("--all", action="store_true", help="все уникальные тексты, а не только выборка")
    ap.add_argument("--limit", type=int, help="максимум уникальных текстов в этом запуске")
    ap.add_argument("--offset", type=int, default=0, help="сколько уникальных текстов пропустить перед этим пакетом")
    a = ap.parse_args()
    cfg = Config.load(a.config, a.set)
    out = Path(cfg.get("output.dir", "out")) / "llm"; out.mkdir(parents=True, exist_ok=True)
    log = get_logger("cib.llm", "INFO", str(out / "llm_run.log"))
    log.info("Загрузка данных из %s", cfg.get("source.path"))
    ds = Dataset.from_config(cfg)
    rules = LexiconClassifier(cfg).classify(ds.posts)["narrative"]
    v = cfg.section("content")["validation"]
    sheet, key = draw_sample(ds.posts, rules, v["sample_size"], v["per_class_cap"], v["seed"])
    texts = ds.posts.assign(rule=rules)
    texts["raw"] = texts["text"].fillna("").map(lambda s: " ".join(str(s).split()))
    if a.offset < 0:
        ap.error("--offset должен быть неотрицательным")
    if a.limit is not None and a.limit < 1:
        ap.error("--limit должен быть положительным")

    if a.all:
        selection_pool = texts.drop_duplicates("raw").copy()
    else:
        sample_posts = texts[texts.post_id.isin(set(sheet.post_id))].copy()
        selection_pool = sample_posts.drop_duplicates("raw").copy()

    stop = None if a.limit is None else a.offset + a.limit
    unique_texts = selection_pool.iloc[a.offset:stop].copy()
    if unique_texts.empty:
        ap.error("Пакет пуст: проверьте --offset и --limit для выбранной выборки")

    # Идентичный текст размечаем один раз; результаты sample-режима затем переносятся на все выбранные посты.
    if a.all:
        report_posts = unique_texts.copy()
    else:
        selected_raw = set(unique_texts["raw"])
        report_posts = sample_posts[sample_posts["raw"].isin(selected_raw)].copy()

    log.info(
        "К разметке %d постов / %d уникальных текстов (режим: %s, offset=%d, limit=%s), backend=%s, consistency=%s",
        len(report_posts), len(unique_texts), "все" if a.all else "выборка", a.offset, a.limit, cfg.get("llm.backend"), a.consistency,
    )
    calls_per_text = 3 if a.consistency else 1
    log.info(
        "Оценка: около %d базовых генераций (%d на уникальный текст); повторы и деградация JSON-формата могут увеличить число HTTP-запросов",
        len(unique_texts) * calls_per_text, calls_per_text,
    )
    try:
        clf = build_classifier(cfg, log, cfg.get("output.dir", "out"))
        items = [Item(r.post_id, r.raw, r.rule) for r in unique_texts.itertuples()]
        unique_res = clf.classify(items)
        cons = consistency(clf, items) if a.consistency else None
    except BackendError as exc:
        print(f"LLM-прогон остановлен: {exc}\nОтветы, уже полученные от модели, лежат в кэше и не будут запрошены повторно.", file=sys.stderr); sys.exit(2)

    if a.all:
        res = unique_res
    else:
        representative_by_text = unique_texts.set_index("raw")["post_id"].to_dict()
        representative_ids = report_posts["raw"].map(representative_by_text).tolist()
        res = unique_res.reindex(representative_ids).copy()
        res.index = report_posts["post_id"].tolist()

    res.to_csv(out / "llm_labels.csv", index_label="post_id")
    log.info("Метки сохранены: %s", out / "llm_labels.csv")
    reference = None
    if a.annotations:
        ann = read_annotations(a.annotations).set_index("post_id")["annotator_label"]
        reference = ann.reindex(res.index)
    selected_rules = report_posts.set_index("post_id")["rule"].reindex(res.index)
    rep = reliability_report(res, rules=selected_rules, reference=reference, consistency_result=cons)
    rep["selection"] = {
        "mode": "all_unique" if a.all else "validation_sample",
        "offset": a.offset,
        "limit": a.limit,
        "unique_texts": int(len(unique_texts)),
        "consistency_runs": 3 if a.consistency else 1,
    }
    if reference is not None:
        rep["rules_vs_reference"] = agreement(selected_rules, reference)       # для сравнения: что лучше - правила или LLM
        rep["annotator"] = a.annotator
    (out / "llm_report.json").write_text(json.dumps(rep, indent=2, default=str), encoding="utf-8")
    log.info("Отчёт сохранён: %s", out / "llm_report.json")
    print(json.dumps(rep, indent=2, default=str))


if __name__ == "__main__":
    main()
