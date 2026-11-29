"""Кэш ответов по хэшу запроса (JSONL): повторный запуск бесплатен и воспроизводим; повреждённые строки пропускаются."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


def request_key(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()


class JsonlCache:
    def __init__(self, path: str | Path | None):
        self.path = Path(path) if path else None
        self.data: dict[str, dict] = {}
        if self.path and self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                try:
                    rec = json.loads(line)
                    self.data[rec["key"]] = rec["value"]
                except (json.JSONDecodeError, KeyError):
                    continue                                   # битая строка не должна ломать кэш

    def get(self, key: str):
        return self.data.get(key)

    def set(self, key: str, value: dict) -> None:
        self.data[key] = value
        if self.path:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"key": key, "value": value}, ensure_ascii=False) + "\n")
            except OSError:
                pass                                           # кэш - оптимизация, его сбой не должен ронять анализ
