"""Проверка самого метода (не данных).

1) Отрицательный контроль: времена постов перемешиваются между постами одних суток (координации по времени нет по построению).
   Считаем, сколько аккаунтов временные детекторы отмечают случайно, и сравниваем с реальными данными.
2) Посаженная группа: в реальные данные добавляются k аккаунтов, публикующих один и тот же новый текст в d разных дней
   с разбросом по времени s секунд. Смотрим, при каком разбросе метод её находит (чувствительность).
Запуск: python scripts/method_checks.py --config final_config.yaml  -> <output.dir>/method_checks.json"""
import argparse, json, sys, tempfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cib.config import Config
from cib.pipeline import Pipeline
from cib.schema import SchemaMapper

TIMING = ["temporal_sync", "burst_posting", "clock_regularity"]
STAGES = ["load", "schema", "dataset", "detect", "null_model", "graph", "score"]


def run(config_path, csv_path, tmp, n_perm, extra=()):
    cfg = Config.load(config_path, [f"source.path={csv_path}", f"output.dir={tmp}", f"pipeline.stages={STAGES}",
                                    f"null_model.n_permutations={n_perm}", "logging.level=ERROR", *extra])
    return Pipeline(cfg).run()


def columns(cfg_path, raw: pd.DataFrame):
    m, _ = SchemaMapper(Config.load(cfg_path).section("columns")).resolve(list(raw.columns))
    return m


def timing_flags(st):
    return {d: int(st.detector_results[d].flags.sum()) for d in TIMING if d in st.detector_results}


def negative_control(config_path, raw, cols, n_runs, tmp):
    base_cfg = Config.load(config_path)
    real = run(config_path, base_cfg.get("source.path"), tmp, 100, ["null_model.enabled=false"])
    out = {"real_data": {"timing_flags": timing_flags(real), "tiers": real.scored.tier.value_counts().to_dict()}, "shuffled": []}
    ts_col = cols["timestamp"]
    t = pd.to_datetime(raw[ts_col])
    for seed in range(n_runs):
        rng = np.random.default_rng(1000 + seed)
        shuffled = raw.copy()
        new = t.copy()
        for _, ix in t.groupby(t.dt.date).groups.items():          # перемешивание времён внутри суток (N1)
            new.loc[ix] = rng.permutation(t.loc[ix].to_numpy())
        shuffled[ts_col] = new.dt.strftime("%Y-%m-%d %H:%M:%S")
        p = Path(tmp) / f"neg_{seed}.csv"
        shuffled.to_csv(p, index=False)
        st = run(config_path, p, tmp, 100, ["null_model.enabled=false"])
        out["shuffled"].append({"seed": seed, "timing_flags": timing_flags(st), "tiers": st.scored.tier.value_counts().to_dict()})
    f = pd.DataFrame([{**r["timing_flags"], "strong": r["tiers"].get("strong", 0), "moderate": r["tiers"].get("moderate", 0)} for r in out["shuffled"]])
    out["shuffled_mean"], out["shuffled_max"] = f.mean().round(2).to_dict(), f.max().to_dict()
    return out


def planted(config_path, raw, cols, k, days, spreads, n_perm, tmp):
    base = pd.to_datetime(raw[cols["timestamp"]]).dt.normalize().drop_duplicates().sort_values().tolist()
    rng = np.random.default_rng(7)
    use_days = [base[i] for i in np.linspace(len(base) // 2, len(base) - 1, days).astype(int)]
    text = "Planted test message: local council approves new cycling lanes across the river district this week"
    res = []
    for spread in spreads:
        rows = []
        for d in use_days:
            start = d + pd.Timedelta(hours=int(rng.integers(8, 20)), minutes=int(rng.integers(0, 60)))
            for a in range(k):
                row = {c: None for c in raw.columns}
                row.update({cols["account_id"]: f"9000000000000{a}", cols["account_name"]: f"Planted {a}", cols["post_id"]: f"PL{spread}_{a}_{d:%m%d}",
                            cols["post_url"]: f"https://planted/{spread}/{a}/{d:%m%d}", cols["text"]: text,
                            cols["timestamp"]: (start + pd.Timedelta(seconds=float(rng.uniform(0, spread)))).strftime("%Y-%m-%d %H:%M:%S")})
                rows.append(row)
        df = pd.concat([raw, pd.DataFrame(rows)], ignore_index=True)
        p = Path(tmp) / f"planted_{spread}.csv"
        df.to_csv(p, index=False)
        st = run(config_path, p, tmp, n_perm)
        ids = [f"9000000000000{a}" for a in range(k)]
        sc = st.scored.loc[ids]
        n3 = next((r for r in st.null_results if r.strategy == "block_swap_day" and r.statistic == Config.load(config_path).get("null_model.gate_statistic") and r.window_sec == float(Config.load(config_path).get("detectors.temporal_sync.params.window_sec"))), None)
        res.append({"spread_sec": spread, "temporal_sync_flagged": int(st.detector_results["temporal_sync"].flags.loc[ids].sum()),
                    "near_duplicate_flagged": int(st.detector_results["near_duplicate"].flags.loc[ids].sum()),
                    "null_supports_synchrony": st.null_supported, "n3_p_adjusted_at_detector_window": None if n3 is None else round(n3.p_adjusted, 4),
                    "tiers": sc.tier.value_counts().to_dict(), "original_accounts_strong": int((st.scored.drop(ids).tier == "strong").sum())})
    return res


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--config", required=True)
    ap.add_argument("--runs", type=int, default=5); ap.add_argument("--perms", type=int, default=300)
    ap.add_argument("--spreads", nargs="+", type=int, default=[30, 120, 300, 900, 3600])
    a = ap.parse_args()
    cfg = Config.load(a.config)
    raw = pd.read_csv(cfg.get("source.path"), dtype=str)
    cols = columns(a.config, raw)
    with tempfile.TemporaryDirectory() as tmp:
        res = {"negative_control": negative_control(a.config, raw, cols, a.runs, tmp),
               "planted_group": {"k_accounts": 5, "days": 12, "results": planted(a.config, raw, cols, 5, 12, a.spreads, a.perms, tmp)}}
    out = Path(cfg.get("output.dir", "out")) / "method_checks.json"
    out.write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    print(json.dumps(res, indent=1, default=str)[:3500])


if __name__ == "__main__":
    main()
