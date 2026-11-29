"""Оркестратор. Каждый этап - класс; сбой некритичного этапа не останавливает конвейер,
а фиксируется в журнале и итоговом summary.json (отказоустойчивость + прозрачность)."""
from __future__ import annotations

import json
import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import __version__
from .config import Config
from .context import Context
from .deliverables import FlaggedAccountsTable
from .dataset import Dataset
from .detectors import discover
from .graph import CoordinationGraph
from .impact import ImpactAnalyzer
from .narratives import NarrativeAnalyzer
from .nullmodel import PermutationNullModel
from .repository import build_repository
from .schema import SchemaMapper
from .scoring import Scorer
from .utils import get_logger
from .viz import PLOTS


class PipelineAbort(Exception):
    """Критический этап не выполнен - продолжать нельзя."""


class StageSkip(Exception):
    """Этап пропущен осознанно (нет нужных данных/входов)."""


@dataclass
class StageRecord:
    name: str
    status: str                 # ok | skipped | failed
    seconds: float
    message: str = ""


@dataclass
class PipelineState:
    cfg: Config
    log: logging.Logger
    out_dir: Path
    raw: pd.DataFrame | None = None
    posts: pd.DataFrame | None = None
    quality: object = None
    dataset: Dataset | None = None
    ctx: Context | None = None
    detector_results: dict = field(default_factory=dict)
    detector_status: dict = field(default_factory=dict)
    null_results: list = field(default_factory=list)
    null_supported: bool | None = None
    graph: object = None
    scored: pd.DataFrame | None = None
    score_meta: dict = field(default_factory=dict)
    content: object = None
    impact: object = None
    artifacts: list = field(default_factory=list)
    stage_log: list = field(default_factory=list)

    def need(self, *attrs: str) -> None:
        def absent(v) -> bool:
            if v is None:
                return True
            return len(v) == 0 if hasattr(v, "__len__") else False
        missing = [a for a in attrs if absent(getattr(self, a))]
        if missing:
            raise StageSkip(f"нет входных данных: {', '.join(missing)}")


STAGES: dict[str, type["Stage"]] = {}


def stage(cls):
    STAGES[cls.name] = cls
    return cls


class Stage(ABC):
    name = ""
    critical = False

    @abstractmethod
    def run(self, st: PipelineState) -> str | None: ...


@stage
class LoadStage(Stage):
    name, critical = "load", True

    def run(self, st):
        st.raw = build_repository(st.cfg).load()
        return f"{len(st.raw)} строк, {len(st.raw.columns)} колонок"


@stage
class SchemaStage(Stage):
    name, critical = "schema", True

    def run(self, st):
        st.need("raw")
        mapper = SchemaMapper(st.cfg.section("columns"), st.cfg.get("timezone", "UTC"))
        st.posts, st.quality = mapper.apply(st.raw)
        q = st.quality
        for w in q.warnings:
            st.log.warning(w)
        return f"{q.rows_in} -> {q.rows_out} строк; не найдены необязательные поля: {q.missing_optional or 'нет'}"


@stage
class DatasetStage(Stage):
    name, critical = "dataset", True

    def run(self, st):
        st.need("posts")
        st.dataset = Dataset.build(st.posts, st.quality, st.cfg)
        st.ctx = Context(st.cfg, st.dataset, st.log)
        d = st.dataset
        return f"{d.posts.account_id.nunique()} аккаунтов, {d.posts.timestamp.min():%Y-%m-%d} .. {d.posts.timestamp.max():%Y-%m-%d}"


@stage
class DetectStage(Stage):
    name = "detect"

    def run(self, st):
        st.need("ctx")
        registry = discover(st.cfg.get("plugins", []))
        for name, spec in st.cfg.section("detectors").items():
            if not spec.get("enabled", True):
                st.detector_status[name] = "disabled"
                continue
            if name not in registry:
                st.detector_status[name] = "failed: детектор не зарегистрирован"
                st.log.error("Детектор %r есть в конфиге, но не найден в реестре %s", name, sorted(registry))
                continue
            det = registry[name](spec.get("params", {}), spec.get("weight", 1.0))
            missing = det.missing_fields(st.ctx)
            if missing:
                st.detector_status[name] = f"skipped: нет полей {missing}"
                st.log.warning("Детектор %s пропущен: нет полей %s", name, missing)
                continue
            try:
                t0 = time.time()
                st.detector_results[name] = det.run(st.ctx)
                n = int(st.detector_results[name].flags.sum())
                st.detector_status[name] = f"ok ({n} аккаунтов помечено, {time.time() - t0:.1f}s)"
                st.log.info("  детектор %-22s помечено аккаунтов: %d", name, n)
            except Exception as exc:  # noqa: BLE001 - изоляция сбоя одного детектора
                st.detector_status[name] = f"failed: {type(exc).__name__}: {exc}"
                st.log.exception("Детектор %s завершился с ошибкой - остальные продолжают", name)
        if not st.detector_results:
            raise PipelineAbort("Ни один детектор не отработал")
        ok = sum(1 for v in st.detector_status.values() if v.startswith("ok"))
        return f"успешно: {ok} из {len(st.detector_status)}"


@stage
class NullModelStage(Stage):
    name = "null_model"

    def run(self, st):
        st.need("ctx")
        nm = st.cfg.section("null_model")
        if not nm.get("enabled", True):
            raise StageSkip("отключено в конфиге")
        window = st.cfg.get("detectors.temporal_sync.params.window_sec")
        if window is None:
            raise StageSkip("не задано окно detectors.temporal_sync.params.window_sec")
        dw = float(window)
        windows = sorted({*map(float, nm.get("windows", [])), dw})
        model = PermutationNullModel(st.ctx, windows, int(nm.get("n_permutations", 300)),
                                     float(nm.get("alpha", 0.05)), int(nm.get("seed", 42)),
                                     nm.get("statistics", ["pairs", "events", "links"]))
        strategies = nm.get("strategies", ["block_swap_day"])
        for strat in strategies:
            try:
                results = model.run(strat)
                st.null_results.extend(results)
                for at in (r for r in results if r.window_sec == dw):
                    st.log.info("  null[%-18s] %-6s окно %ds: наблюдено=%d, случайно=%.1f±%.1f, x%.2f, p_adj=%.3f",
                                strat, at.statistic, dw, at.observed, at.null_mean, at.null_std, at.excess_ratio, at.p_adjusted)
            except Exception as exc:  # noqa: BLE001
                st.log.warning("Нулевая модель %s не выполнена: %s: %s", strat, type(exc).__name__, exc)
        gate = set(nm.get("gate_strategies", strategies))
        stat = nm.get("gate_statistic", "links")
        by_strategy = {
            name: [r for r in st.null_results if r.strategy == name and r.window_sec == dw and r.statistic == stat]
            for name in gate
        }
        missing = sorted(name for name, rows in by_strategy.items() if not rows)
        if not gate or missing:
            st.null_supported = None
            if missing:
                st.log.warning("Гейтинг синхронности не определён: нет результатов для моделей %s", missing)
        else:
            st.null_supported = all(all(r.supports for r in rows) for rows in by_strategy.values())
        return f"синхронность над случайной в окне {dw:.0f}s ({stat}) по моделям {sorted(gate)}: {st.null_supported}"


@stage
class GraphStage(Stage):
    name = "graph"

    def run(self, st):
        st.need("detector_results")
        st.graph = CoordinationGraph(st.cfg).build(st.detector_results, st.dataset.account_ids)
        n_cl = len(st.graph.clusters)
        return f"рёбер: {st.graph.graph.number_of_edges()}, кластеров: {n_cl}"


@stage
class ScoreStage(Stage):
    name, critical = "score", True

    def run(self, st):
        st.need("detector_results")
        st.scored, st.score_meta = Scorer(st.cfg).score(st.ctx, st.detector_results, st.graph, st.null_supported)
        vc = st.scored.tier.value_counts().to_dict()
        return f"уровни: {vc}"


@stage
class ContentStage(Stage):
    name = "content"

    def run(self, st):
        st.need("scored")
        if not st.dataset.has("clean_text"):
            raise StageSkip("в данных нет текста")
        tiers = st.cfg.get("impact.flag_tiers", ["strong", "moderate"])
        st.content = NarrativeAnalyzer(st.ctx).run(st.scored, tiers)
        return f"шаблонов: {len(st.content.templates)}, разметчик: {st.content.labeler}, устойчивость: {st.content.stability}"


@stage
class ImpactStage(Stage):
    name = "impact"

    def run(self, st):
        st.need("scored")
        post_flags = {n: r.post_flags for n, r in st.detector_results.items() if r.post_flags is not None}
        st.impact = ImpactAnalyzer(st.ctx).run(st.scored, post_flags)
        s = st.impact.summary
        return f"помечено аккаунтов {s['n_flagged_accounts']}/{s['n_accounts']}, постов {s['n_flagged_posts']}/{s['n_posts']}"


@stage
class PlotStage(Stage):
    name = "plots"

    def run(self, st):
        st.need("scored")
        done = []
        for name in st.cfg.get("pipeline.plots", []):
            if name not in PLOTS:
                st.log.warning("График %r не зарегистрирован", name)
                continue
            try:
                st.artifacts.append(str(PLOTS[name]().save(st, st.out_dir)))
                done.append(name)
            except Exception as exc:  # noqa: BLE001 - сбой одного графика не критичен
                st.log.warning("График %s не построен: %s: %s", name, type(exc).__name__, exc)
        return f"построено: {done}"


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if np.isnan(o) else float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, (pd.Timestamp, datetime)):
        return str(o)
    if isinstance(o, (np.ndarray, pd.Series)):
        return o.tolist()
    return str(o)


class RunReport:
    """Собирает машиночитаемую сводку запуска (summary.json) - основа для текста отчёта."""

    @staticmethod
    def build(st: PipelineState) -> dict:
        rep = {
            "toolkit_version": __version__,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "data_quality": st.quality.to_dict() if st.quality else None,
            "stages": [r.__dict__ for r in st.stage_log],
            "detectors": st.detector_status,
            "null_model": [r.to_dict() for r in st.null_results],
            "null_supports_synchrony": st.null_supported,
            "scoring": st.score_meta,
        }
        if st.scored is not None:
            rep["tier_counts"] = st.scored.tier.value_counts().to_dict()
        if st.impact is not None:
            rep["impact"] = st.impact.summary
            rep["shares"] = st.impact.shares.to_dict("records")
            rep["scenarios"] = st.impact.scenarios.to_dict("records")
        if st.content is not None:
            rep["content_stability"] = st.content.stability
            rep["content_labeler"] = st.content.labeler
            if st.content.llm_report:
                rep["llm_reliability"] = st.content.llm_report
            rep["top_templates"] = st.content.templates.drop(columns=["first_seen", "last_seen"], errors="ignore").head(8).to_dict("records")
        if st.graph is not None:
            rep["clusters"] = st.graph.clusters.to_dict("records")
        rep["limitations"] = RunReport.limitations(st)
        return rep

    @staticmethod
    def limitations(st: PipelineState) -> list[str]:
        notes = []
        if st.null_supported is not True and "temporal_sync" in st.score_meta.get("gated_indicators", []):
            notes.append("Временная синхронность не превышает случайный уровень (нулевая модель) - индикатор не учитывается в оценке.")
        for name, status in st.detector_status.items():
            if status.startswith(("skipped", "failed")):
                notes.append(f"Детектор {name}: {status}")
        if st.quality and st.quality.missing_optional:
            notes.append(f"В данных отсутствуют поля: {st.quality.missing_optional}; связанные индикаторы недоступны.")
        notes.append("Оценка основана на поведении и текстах; без метаданных аккаунтов (дата создания, подписчики, IP/устройства) "
                     "атрибуция и намерение не устанавливаются.")
        return notes


@stage
class ExportStage(Stage):
    name = "export"

    def run(self, st):
        st.need("scored")
        out = st.out_dir
        out.mkdir(parents=True, exist_ok=True)
        tiers = st.cfg.get("output.suspicious_tiers", ["strong", "moderate", "weak"])
        scored = st.scored.reset_index()
        tables = {
            "suspicious_accounts": scored[scored.tier.isin(tiers)],
            "all_accounts_scored": scored,
        }
        if st.content is not None:
            tables["templates"] = st.content.templates
            tables["hashtags"] = st.content.hashtags
            if len(st.content.narrative_summary):
                tables["narratives"] = st.content.narrative_summary
                pn = st.content.post_narratives.join(st.dataset.posts[["post_id", "account_id", "timestamp"]])
                tables["post_narratives"] = pn[["post_id", "account_id", "timestamp", *st.content.post_narratives.columns]]
        if st.graph is not None:
            tables["clusters"] = st.graph.clusters.assign(members=lambda d: d["members"].map(lambda m: "; ".join(map(str, m))))
            tables["edges"] = st.graph.edges
        if st.impact is not None:
            tables["impact_shares"] = st.impact.shares
            tables["impact_scenarios"] = st.impact.scenarios
            tables["daily_timeline"] = st.impact.timeline.reset_index(names="day")
        narr = st.content.post_narratives if st.content is not None else None
        tables["flagged_accounts"] = FlaggedAccountsTable(st.cfg).build(st.scored, st.dataset.posts, narr)
        for name, df in tables.items():
            path = out / f"{name}.csv"
            tmp = path.with_suffix(".csv.tmp")          # атомарно: упавший прогон не оставит полупустой файл
            df.to_csv(tmp, index=False, encoding="utf-8")
            tmp.replace(path)
            st.artifacts.append(str(path))
        sql_url = st.cfg.get("output.sql_url")
        if sql_url:
            from .repository import SqlSink
            sink = SqlSink(sql_url)
            for name, df in tables.items():
                sink.save(name, df)
        return f"{len(tables)} таблиц -> {out}"


class Pipeline:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.out_dir = Path(cfg.get("output.dir", "out"))
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.log = get_logger("cib", cfg.get("logging.level", "INFO"), str(self.out_dir / "run.log"))

    def run(self) -> PipelineState:
        st = PipelineState(self.cfg, self.log, self.out_dir)
        failed_critical: Exception | None = None
        for name in self.cfg.get("pipeline.stages", list(STAGES)):
            cls = STAGES.get(name)
            if cls is None:
                self.log.warning("Этап %r неизвестен - пропуск (доступно: %s)", name, sorted(STAGES))
                continue
            if failed_critical and name != "export":
                continue
            stg, t0 = cls(), time.time()
            self.log.info("▶ %s", name)
            try:
                msg = stg.run(st) or ""
                st.stage_log.append(StageRecord(name, "ok", round(time.time() - t0, 2), msg))
                if msg:
                    self.log.info("  %s", msg)
            except StageSkip as exc:
                st.stage_log.append(StageRecord(name, "skipped", round(time.time() - t0, 2), str(exc)))
                self.log.warning("  пропущен: %s", exc)
            except Exception as exc:  # noqa: BLE001 - единая точка изоляции сбоев этапов
                st.stage_log.append(StageRecord(name, "failed", round(time.time() - t0, 2), f"{type(exc).__name__}: {exc}"))
                self.log.error("  ОШИБКА на этапе %s: %s: %s", name, type(exc).__name__, exc)
                if stg.critical or isinstance(exc, PipelineAbort):
                    failed_critical = exc
        self._write_summary(st)
        if failed_critical:
            raise PipelineAbort(f"Конвейер остановлен: {failed_critical}") from failed_critical
        return st

    def _write_summary(self, st: PipelineState) -> None:
        try:
            path = self.out_dir / "summary.json"
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(RunReport.build(st), ensure_ascii=False, indent=2, default=_json_default), encoding="utf-8")
            tmp.replace(path)
            st.artifacts.append(str(path))
        except Exception as exc:  # noqa: BLE001
            self.log.error("summary.json не записан: %s", exc)
