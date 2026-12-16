# tests/conftest.py
"""Общие настройки тестов: логи пишутся во временную папку, а не в реальную logs/."""

import tempfile

import pytest


@pytest.fixture(autouse=True, scope="session")
def _isolated_log_dir():
    import os

    previous = os.environ.get("LOG_DIR")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["LOG_DIR"] = tmp
        os.environ["OPENROUTER_STATE_FILE"] = "off"   # тесты не пишут в реальный .cache/
        yield
    os.environ.pop("OPENROUTER_STATE_FILE", None)
    if previous is None:
        os.environ.pop("LOG_DIR", None)
    else:
        os.environ["LOG_DIR"] = previous
