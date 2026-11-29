"""Командная строка: python -m cib --csv data/posts.csv --out out"""
from __future__ import annotations

import argparse
import sys

from .config import Config, ConfigError
from .pipeline import Pipeline, PipelineAbort


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="cib", description="Поиск скоординированной активности в соцсетях")
    ap.add_argument("--config", help="YAML с переопределениями (необязательно)")
    ap.add_argument("--csv", help="путь к CSV (то же, что source.path)")
    ap.add_argument("--sql-url", help="SQLAlchemy URL (source.type=sql)")
    ap.add_argument("--out", help="каталог результатов (output.dir)")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                    help="переопределение любого параметра, напр. --set similarity.threshold=0.9")
    a = ap.parse_args(argv)
    try:
        cfg = Config.load(a.config, a.set)
        if a.csv:
            cfg.set("source.type", "csv"); cfg.set("source.path", a.csv)
        if a.sql_url:
            cfg.set("source.type", "sql"); cfg.set("source.url", a.sql_url)
        if a.out:
            cfg.set("output.dir", a.out)
        Pipeline(cfg).run()
    except (ConfigError, PipelineAbort) as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 2
    return 0
