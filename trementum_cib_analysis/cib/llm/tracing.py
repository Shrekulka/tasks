"""Трассировка вызовов: трейс = набор спанов; каждый спан - имя, длительность, статус, метаданные.
Пишется в llm_trace.jsonl. Сбой записи трассы никогда не ломает основной анализ."""
from __future__ import annotations

import json
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


class Tracer:
    def __init__(self, path: str | Path | None):
        self.path = Path(path) if path else None
        self.trace_id = uuid.uuid4().hex[:12]

    @contextmanager
    def span(self, name: str, **meta):
        rec = {"trace_id": self.trace_id, "span_id": uuid.uuid4().hex[:8], "name": name, "meta": dict(meta),
               "start": datetime.now(timezone.utc).isoformat(timespec="milliseconds")}
        t0 = time.perf_counter()
        try:
            yield rec["meta"]                                   # внутри спана можно дополнять метаданные (токены, попытки)
            rec["status"] = "OK"
        except Exception as exc:
            rec["status"], rec["error"] = "ERROR", f"{type(exc).__name__}: {exc}"
            raise
        finally:
            rec["duration_sec"] = round(time.perf_counter() - t0, 4)
            self._write(rec)

    def _write(self, rec: dict) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        except OSError:
            pass
