"""Мелкие переиспользуемые помощники (без бизнес-логики)."""
from __future__ import annotations

import logging
import re
from typing import Any

import numpy as np
import pandas as pd

_EPOCH = pd.Timestamp("1970-01-01", tz="UTC")


def norm_key(value: Any) -> str:
    """'Post Created Time' -> 'postcreatedtime'; сохраняет буквы и цифры любых письменностей."""
    return "".join(char.casefold() for char in str(value) if char.isalnum())


def deep_merge(base: dict, override: dict) -> dict:
    """Рекурсивное слияние словарей; значения из override главнее."""
    out = dict(base)
    for key, val in (override or {}).items():
        if isinstance(val, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], val)
        else:
            out[key] = val
    return out


def epoch_seconds(ts: pd.Series) -> np.ndarray:
    """Секунды от epoch независимо от разрешения datetime64 (ns/us/s): защита от тихих ошибок."""
    return ((ts - _EPOCH).dt.total_seconds()).to_numpy(dtype="float64")


class Threshold:
    """Порог, который не зашит в код.

    Принимает число (0.5) либо правило, вычисляемое по данным:
      'q0.9'  - 90-й перцентиль распределения метрики по аккаунтам;
      'mad3'  - медиана + 3 * робастное стд. отклонение (MAD).
    """
    _RULE = re.compile(r"^(q|mad)\s*([0-9]*\.?[0-9]+)$")

    def __init__(self, spec: Any):
        self.spec = spec
        if isinstance(spec, (int, float)) and not isinstance(spec, bool):
            self.kind, self.arg = "abs", float(spec)
        else:
            m = self._RULE.match(str(spec).strip().lower())
            if not m:
                raise ValueError(f"Неизвестный формат порога: {spec!r} (ожидалось число, 'q0.9' или 'mad3')")
            self.kind, self.arg = m.group(1), float(m.group(2))

    def resolve(self, values: pd.Series) -> float:
        if self.kind == "abs":
            return self.arg
        v = pd.to_numeric(values, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
        if v.empty:
            return float("inf")
        if self.kind == "q":
            return float(v.quantile(self.arg))
        med = float(v.median())
        mad = float((v - med).abs().median()) * 1.4826
        return med + self.arg * mad

    def __repr__(self) -> str:
        return f"Threshold({self.spec!r})"


def get_logger(name: str = "cib", level: str = "INFO", log_file: str | None = None) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.flush()
        finally:
            handler.close()
    fmt = logging.Formatter("%(asctime)s | %(levelname)-7s | %(message)s", "%H:%M:%S")
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    logger.addHandler(sh)
    if log_file:
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setFormatter(fmt)
        logger.addHandler(fh)
    logger.propagate = False
    return logger


class SafeDict(dict):
    """Для str.format_map: отсутствующий ключ не роняет форматирование."""
    def __missing__(self, key):
        return "?"
