"""Подключение нового OpenRouter-пути.

Юнит-тесты openrouter_runtime проверяют сам модуль, но проходят и тогда, когда generate_landing.py
или конфиги остались СТАРЫМИ (так и вышло при неполной установке патча). Эти тесты ловят именно это.
"""

import json
import re
from pathlib import Path

from scripts.openrouter_runtime import is_openrouter_config

ROOT = Path(__file__).resolve().parent.parent
SOURCE = (ROOT / "scripts" / "generate_landing.py").read_text(encoding="utf-8")


def test_generate_landing_uses_the_runtime_for_both_stages():
    assert "from scripts.openrouter_runtime import" in SOURCE
    assert SOURCE.count("await invoke_openrouter(") >= 2           # семантика и AI Visual QA


def test_sdk_retries_are_disabled_for_openrouter():
    """Иначе SDK сам повторяет 429 («Retrying request in 0.48 seconds») и расходует лимит."""
    assert re.search(r"max_retries\s*=\s*0 if is_openrouter_config\(", SOURCE)


def test_manifest_has_no_static_free_models():
    llm = json.loads((ROOT / "configs" / "landing_manifest.json").read_text(encoding="utf-8"))["llm"]
    assert is_openrouter_config(llm) and llm.get("models") == []    # устаревшие :free-модели давали 404


def test_visual_qa_has_no_static_model():
    qa = json.loads((ROOT / "configs" / "pipeline_settings.json").read_text(encoding="utf-8"))["visual_qa_ai"]
    assert is_openrouter_config(qa) and not qa.get("models") and not qa.get("model")
