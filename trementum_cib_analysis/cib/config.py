"""Конфигурация: встроенные значения по умолчанию (YAML) + пользовательский файл + переопределения из CLI."""
from __future__ import annotations

import difflib
from pathlib import Path
from typing import Any

import yaml

from .utils import deep_merge

DEFAULT_CONFIG_PATH = Path(__file__).with_name("default_config.yaml")


class ConfigError(Exception):
    pass


# Поддеревья со свободной структурой (ключи задаёт пользователь); остальное сверяется со значениями по умолчанию
FREE_PATHS = {"columns", "scoring.families", "content.tags", "output.tier_descriptions", "plots"}
DETECTOR_KEYS = {"enabled", "weight", "params"}


def validate_keys(default: dict, user: dict, path: str = "") -> None:
    """Неизвестный ключ - ошибка (а не молчаливое значение по умолчанию); в сообщении - ближайшие допустимые."""
    for key, val in (user or {}).items():
        here = f"{path}.{key}" if path else key
        if path == "detectors":                           # имена детекторов свободны (плагины), ключи внутри - нет
            if not isinstance(val, dict):
                raise ConfigError(f"{here}: настройки детектора должны быть YAML-объектом")
            bad = set(val) - DETECTOR_KEYS
            if bad:
                raise ConfigError(f"{here}: неизвестные ключи {sorted(bad)}; допустимо {sorted(DETECTOR_KEYS)}")
            continue
        if path in FREE_PATHS or here in FREE_PATHS:
            continue
        if not isinstance(default, dict) or key not in default:
            near = difflib.get_close_matches(key, list(default) if isinstance(default, dict) else [], n=2)
            hint = f" Возможно, имелось в виду: {near}." if near else ""
            raise ConfigError(f"Неизвестный параметр конфигурации '{here}'.{hint}")
        if isinstance(val, dict) and isinstance(default[key], dict):
            validate_keys(default[key], val, here)


def _nested(dotted: str, value: Any) -> dict:
    out: dict = {}
    node = out
    parts = dotted.split(".")
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value
    return out


class Config:
    """Тонкая обёртка над словарём: доступ по точечному пути ('similarity.threshold')."""

    def __init__(self, data: dict):
        self._data = data

    @classmethod
    def load(cls, path: str | Path | None = None, overrides: list[str] | None = None) -> "Config":
        defaults = yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8")) or {}
        if not isinstance(defaults, dict):
            raise ConfigError("Встроенный default_config.yaml должен содержать YAML-объект верхнего уровня")
        user: dict = {}
        if path:
            p = Path(path)
            if not p.exists():
                raise ConfigError(f"Файл конфигурации не найден: {p}")
            user = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            if not isinstance(user, dict):
                raise ConfigError(f"Конфигурация {p} должна содержать YAML-объект верхнего уровня")
        for item in overrides or []:
            if "=" not in item:
                raise ConfigError(f"Переопределение должно быть вида key.path=value, получено: {item!r}")
            key, raw = item.split("=", 1)
            user = deep_merge(user, _nested(key.strip(), yaml.safe_load(raw)))
        validate_keys(defaults, user)
        return cls(deep_merge(defaults, user))

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self._data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def require(self, dotted: str) -> Any:
        value = self.get(dotted)
        if value is None:
            raise ConfigError(f"В конфигурации не задан обязательный параметр: {dotted}")
        return value

    def set(self, dotted: str, value: Any) -> None:
        parts = dotted.split(".")
        node = self._data
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = value

    def section(self, name: str) -> dict:
        return self.get(name, {}) or {}

    def to_dict(self) -> dict:
        return self._data
