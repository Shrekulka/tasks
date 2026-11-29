"""Базовые тесты ядра. Запуск: pytest -q"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cib.config import Config, ConfigError
from cib.context import Context
from cib.dataset import Dataset, TextNormalizer
from cib.detectors import Detector, discover, register
from cib.nullmodel import STRATEGIES, benjamini_hochberg
from cib.pipeline import NullModelStage, Pipeline, PipelineAbort, PipelineState
from cib.schema import SchemaError, SchemaMapper
from cib.utils import Threshold, epoch_seconds, get_logger, norm_key


def make_csv(path, n_copy=6):
    rows = []
    slogan = "People of Iran raise their voices for freedom justice and human rights"
    for a in range(4):                                    # 4 аккаунта копируют лозунг в разное время
        for k in range(n_copy):
            rows.append({"User ID": f"1000000000000000{a}", "User Name": f"acc{a}", "Post ID": f"2597464748887350{a}{k}",
                         "Post URL": f"https://x/{a}/{k}", "Text": f"{slogan} #tag{k % 2}",
                         "Post Created Time": f"2026-03-0{1 + k} 1{a}:00:{(a * 7 + k) % 60:02d}",
                         "Reaction Total Count": 10 * (a + 1), "Comments Count": 1, "Share Count": 1, "Play Count": 100})
    distinct = ["Went hiking near the lake yesterday and the weather was perfect",
                "Anyone know a good recipe for sourdough starter maintenance?",
                "Quarterly budget review moved to Thursday afternoon, please confirm",
                "My cat finally learned to open the bathroom door, send help",
                "Reading a fascinating book about medieval trade routes in Asia"]
    for k in range(5):                                    # органический аккаунт: разные темы
        rows.append({"User ID": "999", "User Name": "organic", "Post ID": f"77{k}", "Post URL": f"https://y/{k}",
                     "Text": distinct[k],
                     "Post Created Time": f"2026-03-0{1 + k} 09:15:33", "Reaction Total Count": 5, "Comments Count": 0,
                     "Share Count": 0, "Play Count": 50})
    pd.DataFrame(rows).to_csv(path, index=False)


def test_threshold_forms():
    s = pd.Series(range(101))
    assert Threshold(5).resolve(s) == 5
    assert Threshold("q0.9").resolve(s) == pytest.approx(90)
    assert Threshold("mad3").resolve(s) > 50
    with pytest.raises(ValueError):
        Threshold("banana")


def test_schema_alias_priority_and_id_precision():
    raw = pd.DataFrame({"User ID": ["100002648296428"], "Post ID": ["25974647488873506"], "Reactions": ['{"Like": 1}'],
                        "Reaction Total Count": ["322"], "Post Created Time": ["2026-03-21 01:18:58"]})
    cfg = Config.load()
    df, rep = SchemaMapper(cfg.section("columns")).apply(raw)
    assert df.reactions.iloc[0] == 322                       # не JSON-колонка "Reactions"
    assert df.post_id.iloc[0] == "25974647488873506"          # без потери точности float
    assert str(df.timestamp.dt.tz) == "UTC"


def test_schema_errors_are_explicit():
    with pytest.raises(SchemaError, match="обязательные"):
        SchemaMapper(Config.load().section("columns")).apply(pd.DataFrame({"foo": [1]}))


def test_corrupted_post_id_replaced_by_url():
    raw = pd.DataFrame({"User ID": ["1"], "Post ID": ["2.58531E+16"], "Post URL": ["https://u/1"],
                        "Post Created Time": ["2026-03-21 01:18:58"]})
    df, rep = SchemaMapper(Config.load().section("columns")).apply(raw)
    assert df.post_id.iloc[0] == "https://u/1" and rep.warnings
    assert rep.repaired["corrupted_post_id"] == 1
    assert "corrupted_post_id_repaired" not in rep.dropped


def test_normalizer_handles_obfuscation():
    n = TextNormalizer(Config.load())
    assert n.normalize("Pᴀʀɪsᴀ\u200b FALCON #x https://a.b") == "parisa falcon"
    assert n.hashtags("#Free\u200bIran") == ["#freeiran"]




def test_schema_repairs_blank_and_corrupted_ids_without_collapsing_rows():
    raw = pd.DataFrame({
        "User ID": ["1", "1", "1", "1"],
        "Post ID": ["", None, "3.0E+16", "row_3"],
        "Post URL": ["https://x/1", "", "", ""],
        "Post Created Time": [f"2026-03-21 01:18:{i:02d}" for i in range(4)],
    })
    df, report = SchemaMapper(Config.load().section("columns")).apply(raw)
    assert len(df) == 4
    assert df.post_id.tolist() == ["https://x/1", "row_1", "row_2", "row_3"]
    assert report.repaired == {"missing_post_id": 2, "corrupted_post_id": 1}


def test_schema_rejects_ambiguous_normalized_headers_and_supports_unicode():
    mapper = SchemaMapper(Config.load().section("columns"))
    with pytest.raises(SchemaError, match="Неоднозначные"):
        mapper.resolve(["Post ID", "post-id"])
    assert norm_key("Пост ID № 12") == "постid12"


def test_keyword_template_labels_have_deterministic_tie_break_and_method():
    from types import SimpleNamespace
    from cib.narratives import KeywordLabeler

    cfg = Config.load()
    templates = pd.DataFrame({"representative_text": [
        "alpha bravo charlie", "alpha bravo delta", "alpha charlie echo", "bravo delta echo", "charlie delta foxtrot"
    ]})
    ctx = SimpleNamespace(cfg=cfg)
    first = KeywordLabeler().label(templates, ctx)
    second = KeywordLabeler().label(templates, ctx)
    assert first["label"].tolist() == second["label"].tolist()
    assert (first["label_method"] == "keywords").all()


def test_normalizer_respects_explicit_empty_step_chain():
    cfg = Config.load(overrides=["preprocess.steps=[]"])
    normalizer = TextNormalizer(cfg)
    assert normalizer.normalize("Keep #Tag https://example.test") == "Keep #Tag https://example.test"


def test_dataset_uses_first_nonempty_account_url():
    raw = pd.DataFrame({
        "User ID": ["1", "1"],
        "Post ID": ["p1", "p2"],
        "User URL": ["", "https://facebook.com/account"],
        "Post Created Time": ["2026-03-21 01:18:58", "2026-03-21 01:19:58"],
    })
    posts, quality = SchemaMapper(Config.load().section("columns")).apply(raw)
    dataset = Dataset.build(posts, quality, Config.load())
    assert dataset.accounts.loc["1", "account_url"] == "https://facebook.com/account"


def test_context_missing_text_mask_is_false_and_index_aligned():
    from types import SimpleNamespace

    posts = pd.DataFrame({"account_id": ["a", "b"]}, index=[10, 20])
    ctx = Context(Config.load(), SimpleNamespace(posts=posts, has=lambda field: False), get_logger("test.context"))
    mask = ctx.eligible_mask
    assert mask.index.tolist() == [10, 20] and not mask.any() and mask.dtype == bool


def test_config_rejects_non_mapping_root_and_non_mapping_detector(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("- not-a-mapping\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="верхнего уровня"):
        Config.load(path)
    with pytest.raises(ConfigError, match="YAML-объектом"):
        Config.load(overrides=["detectors.near_duplicate=true"])


def test_logger_closes_previous_file_handlers(tmp_path):
    path = tmp_path / "first.log"
    logger = get_logger("test.handler.lifecycle", log_file=str(path))
    old_handler = next(h for h in logger.handlers if isinstance(h, __import__("logging").FileHandler))
    get_logger("test.handler.lifecycle")
    assert old_handler.stream is None


def test_null_model_gate_is_unknown_when_any_required_strategy_fails(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import logging
    import cib.pipeline as pipeline_module

    cfg = Config.load()
    cfg.set("null_model.strategies", ["working", "unavailable"])
    cfg.set("null_model.gate_strategies", ["working", "unavailable"])
    cfg.set("null_model.n_permutations", 1)
    cfg.set("detectors.temporal_sync.params.window_sec", 300)

    class FakeNullModel:
        def __init__(self, *args, **kwargs):
            pass

        def run(self, strategy):
            if strategy == "unavailable":
                raise RuntimeError("synthetic failure")
            return [SimpleNamespace(strategy=strategy, window_sec=300.0, statistic="links", supports=True)]

    monkeypatch.setattr(pipeline_module, "PermutationNullModel", FakeNullModel)
    state = PipelineState(cfg, logging.getLogger("test.null.gate"), tmp_path, ctx=object())
    NullModelStage().run(state)
    assert state.null_supported is None


def test_epoch_seconds_unit_independent():
    for unit in ("s", "ms", "us", "ns"):
        t = pd.Series(pd.to_datetime(["2026-03-21 01:18:58"], utc=True)).astype(f"datetime64[{unit}, UTC]")
        assert epoch_seconds(t)[0] == 1774055938.0


def test_registry_discovery_and_bh():
    assert {"near_duplicate", "temporal_sync", "burst_posting", "clock_regularity"} <= set(discover())
    adj = benjamini_hochberg(np.array([0.01, 0.04, 0.03, 0.5]))
    assert (adj >= np.array([0.01, 0.04, 0.03, 0.5])).all() and adj.max() <= 1


def test_block_swap_preserves_daily_volume_and_block_shape():
    posts = pd.DataFrame({"account_id": list("aabbcc"), "day": ["d1"] * 3 + ["d2"] * 3,
                          "ts": [0.0, 10, 5000, 86400.0, 86500, 90000]})
    s = STRATEGIES["block_swap_day"]()
    s.prepare(posts)
    new = s.shuffle(posts.ts.to_numpy(), np.random.default_rng(1))
    assert sorted(np.diff(new[:2])) == [10.0]                # интервал внутри блока сохранён


def test_end_to_end_and_failure_isolation(tmp_path):
    csv = tmp_path / "p.csv"
    make_csv(csv)

    @register
    class Broken(Detector):
        name = "broken_for_test"

        def compute(self, ctx):
            raise RuntimeError("boom")

        def decide(self, m, ctx):
            return m.iloc[:, 0] > 0

    cfg = Config.load(overrides=[f"source.path={csv}", f"output.dir={tmp_path / 'out'}", "null_model.n_permutations=30",
                                 "pipeline.plots=[timeline]"])
    cfg.set("detectors.broken_for_test", {"enabled": True, "weight": 1.0, "params": {}})
    st = Pipeline(cfg).run()
    assert st.detector_status["broken_for_test"].startswith("failed")     # сбой изолирован
    assert "near_duplicate" in st.detector_results and (tmp_path / "out" / "suspicious_accounts.csv").exists()
    sus = pd.read_csv(tmp_path / "out" / "suspicious_accounts.csv", dtype={"account_id": str})
    assert "999" not in set(sus.account_id)                               # органический аккаунт не помечен
    tiers = pd.read_csv(tmp_path / "out" / "all_accounts_scored.csv", dtype={"account_id": str}).set_index("account_id").tier
    assert "strong" not in set(tiers)                                     # копирование лозунга без второго семейства - не strong


def test_missing_file_and_bad_override_fail_cleanly(tmp_path):
    cfg = Config.load(overrides=[f"source.path={tmp_path / 'nope.csv'}", f"output.dir={tmp_path / 'o'}"])
    with pytest.raises(PipelineAbort):
        Pipeline(cfg).run()
    with pytest.raises(ConfigError):
        Config.load(overrides=["no_equals_sign"])


def test_missing_optional_columns_degrade_gracefully(tmp_path):
    csv = tmp_path / "p.csv"
    make_csv(csv)
    pd.read_csv(csv)[["User ID", "Text", "Post Created Time"]].to_csv(csv, index=False)   # нет охвата/имён/ID
    cfg = Config.load(overrides=[f"source.path={csv}", f"output.dir={tmp_path / 'out'}", "null_model.n_permutations=20",
                                 "pipeline.plots=[]"])
    st = Pipeline(cfg).run()
    assert st.detector_status["volume_reach_mismatch"].startswith("skipped")
    assert st.detector_status["name_similarity"].startswith("skipped")


def test_config_typo_is_an_error_with_hint():
    with pytest.raises(ConfigError, match="threshold"):
        Config.load(overrides=["similarity.threshhold=0.9"])
    with pytest.raises(ConfigError, match="неизвестные ключи"):
        Config.load(overrides=["detectors.near_duplicate.wieght=1"])
    Config.load(overrides=["detectors.my_plugin={enabled: false}", "plots.events=[{date: '2026-01-01', label: x}]"])   # свободные части разрешены


def test_event_statistics_series_vs_group():
    from cib.nullmodel import PermutationNullModel
    nm = PermutationNullModel.__new__(PermutationNullModel)
    nm.statistics = ["pairs", "events", "links"]
    ts = np.array([0.0, 1, 2, 3, 100000, 100001, 100002, 100003, 100004])
    # серия: аккаунт 0 (посты 0,1,2) рядом с постом 3 аккаунта 1 -> пар 3, кластер 1, связей 1
    # группа: посты 4..8 от 5 разных аккаунтов -> пар 10, кластер 1, связей 4
    a, b = [], []
    for i in range(3): a.append(i); b.append(3)
    for i in range(4, 9):
        for j in range(i + 1, 9): a.append(i); b.append(j)
    codes = np.array([0, 0, 0, 1, 2, 3, 4, 5, 6])
    r = nm._counts(ts, np.array(a), np.array(b), np.array([10.0]), 9, codes)
    assert (r["pairs"][0], r["events"][0], r["links"][0]) == (13, 2, 5)


def test_flagged_table_has_alt_explanation_label_method_and_bh(tmp_path):
    from cib.deliverables import FlaggedAccountsTable
    scored = pd.DataFrame({
        "account_name": ["a", "b", "c"], "tier": ["strong", "weak", "none"], "score": [3.0, 1.0, 0.0], "n_families": [2, 1, 0],
        "families": ["content; timing", "content", ""], "indicators": ["near_duplicate; clock_regularity", "near_duplicate", ""],
        "evidence": ["e1", "e2", ""], "n_posts": [12, 11, 10], "clock_regularity.p_value": [0.001, 0.5, 0.9]}, index=pd.Index(["1", "2", "3"], name="account_id"))
    posts = pd.DataFrame({"account_id": ["1"] * 12 + ["2"] * 11 + ["3"] * 10})
    out = FlaggedAccountsTable(Config.load()).build(scored, posts)
    assert list(out.tier) == ["strong", "weak"]                                   # none не попадает в CSV
    assert out.alt_explanation.str.len().gt(0).all() and "Viral copy-paste" in out.alt_explanation.iloc[0]
    assert (out.label_method == "lexicon_rules").all()                               # а не имя разметчика шаблонов
    assert out["clock_regularity.p_adj_bh"].iloc[0] == pytest.approx(0.003)       # BH по трём аккаунтам: 0.001 * 3 / 1
    assert out["clock_regularity.p_value"].iloc[0] == pytest.approx(0.001)         # p не округляется до 4 знаков


def test_annotation_reader_accepts_legacy_column_and_evaluate_works(tmp_path):
    from cib.validation import evaluate, read_annotations
    f = tmp_path / "a.csv"
    pd.DataFrame({"post_id": ["1", "2"], "annotator_label": ["x", "y"]}).to_csv(f, index=False)
    ann = read_annotations(f)
    assert list(ann.columns) == ["post_id", "annotator_label"]
    key = pd.DataFrame({"post_id": ["1", "2"], "label": ["x", "x"], "weight": [1, 1]})
    assert evaluate(ann, key)["accuracy"] == 0.5


def test_strong_requires_persistence_over_days():
    from types import SimpleNamespace
    from cib.detectors.base import DetectorResult
    from cib.scoring import Scorer
    ids = pd.Index(["one_day", "many_days"], name="account_id")
    posts = pd.DataFrame({"account_id": ["one_day"] * 12 + ["many_days"] * 12,
                          "day": ["d1"] * 12 + [f"d{i}" for i in range(12)]})
    ds = SimpleNamespace(account_ids=ids, posts=posts, accounts=pd.DataFrame({"n_posts": [12, 12], "account_name": ["a", "b"]}, index=ids))
    flag = pd.Series(True, index=ids)

    def res(name, w):
        return DetectorResult(name, w, pd.DataFrame(index=ids), flag, pd.Series("", index=ids, dtype=object), None, None, {})
    results = {"near_duplicate": res("near_duplicate", 2.0), "burst_posting": res("burst_posting", 1.5)}
    scored, _ = Scorer(Config.load()).score(SimpleNamespace(dataset=ds), results, None, None)
    assert scored.loc["many_days", "tier"] == "strong" and scored.loc["one_day", "tier"] != "strong"      # те же сигналы, но все посты в одни сутки


def test_missing_required_scoring_family_cannot_qualify_for_strong():
    from types import SimpleNamespace

    from cib.detectors.base import DetectorResult
    from cib.scoring import Scorer

    cfg = Config.load()
    cfg.set("scoring", {
        "gate_by_null": [],
        "families": {"content": ["near_duplicate"]},
        "tiers": [{
            "name": "strong",
            "min_families": 1,
            "min_score": 1.0,
            "min_posts": 1,
            "min_active_days": 1,
            "require_family": ["content", "timing"],
        }],
    })

    account_ids = pd.Index(["account-1"], name="account_id")
    dataset = SimpleNamespace(
        account_ids=account_ids,
        accounts=pd.DataFrame({"account_name": ["A"], "n_posts": [10]}, index=account_ids),
        posts=pd.DataFrame({"account_id": ["account-1"] * 3, "day": ["d1", "d2", "d3"]}),
    )
    ctx = SimpleNamespace(dataset=dataset)
    result = DetectorResult(
        name="near_duplicate",
        weight=2.0,
        metrics=pd.DataFrame(index=account_ids),
        flags=pd.Series([True], index=account_ids),
        evidence=pd.Series(["matched posts"], index=account_ids),
        edges=None,
        post_flags=None,
        summary={},
    )

    scored, _ = Scorer(cfg).score(ctx, {"near_duplicate": result}, None, null_supported=None)
    assert scored.loc["account-1", "tier"] == "none"


def test_dataset_from_config_reuses_repository_schema_and_normalizer(tmp_path):
    path = tmp_path / "posts.csv"
    make_csv(path, n_copy=1)
    cfg = Config.load()
    cfg.set("source.path", str(path))
    dataset = Dataset.from_config(cfg)
    assert len(dataset.posts) == 9
    assert dataset.posts["clean_text"].notna().all()
    assert dataset.quality.rows_in == 9
