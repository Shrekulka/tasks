"""FigmaClient: ошибки авторизации не повторяются, отклонённый токен пропускается, постоянные ошибки — сразу."""

import json

import pytest
import requests

import scripts.figma_extractor as fe
from scripts.figma_extractor import FigmaAuthError, FigmaClient, FigmaRequestError


class Resp:
    def __init__(self, status=200, body=None, headers=None):
        self.status_code, self._body, self.headers = status, body if body is not None else {}, headers or {}

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"{self.status_code} Error", response=self)


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(fe, "TOKEN_COOLDOWN_PATH", tmp_path / "cooldowns.json")
    monkeypatch.setattr(fe, "RAW_DIR", tmp_path / "raw")
    sleeps, calls = [], []
    monkeypatch.setattr(fe.time, "sleep", sleeps.append)

    def install(handler):
        def fake_get(url, headers=None, timeout=None):
            calls.append((url, headers["X-Figma-Token"]))
            result = handler(url, headers["X-Figma-Token"], len(calls))
            if isinstance(result, Exception):
                raise result
            return result
        monkeypatch.setattr(fe.requests, "get", fake_get)

    return install, calls, sleeps


def client(tokens=("t1", "t2", "t3")):
    return FigmaClient(list(tokens), {"figma": {"max_retries": 3, "backoff_factor": 2}}, {})


def test_all_tokens_forbidden_fails_fast_without_sleeping(env):
    install, calls, sleeps = env
    install(lambda url, tok, n: Resp(403, {"status": 403, "err": "Invalid token"}))
    c = client()
    with pytest.raises(FigmaAuthError, match="отклонил все токены"):
        c.request("files/KEY?depth=1")
    assert [t for _, t in calls] == ["t1", "t2", "t3"] and sleeps == []     # раньше: 9 попыток с паузами 1-2-4 с
    with pytest.raises(FigmaAuthError):
        c.request("files/KEY/nodes?ids=1:2")
    assert len(calls) == 3                                                   # сеть больше не трогаем


def test_rejected_token_is_skipped_and_next_token_is_used(env):
    install, calls, sleeps = env
    install(lambda url, tok, n: Resp(403) if tok == "t1" else Resp(200, {"ok": tok}))
    c = client()
    assert c.request("files/KEY") == {"ok": "t2"}
    assert c.request("files/KEY") == {"ok": "t2"}
    assert [t for _, t in calls] == ["t1", "t2", "t2"] and sleeps == []      # t1 больше не используется


def test_permanent_4xx_is_not_retried(env):
    install, calls, sleeps = env
    install(lambda url, tok, n: Resp(404, {"err": "Not found"}))
    with pytest.raises(FigmaRequestError, match="404"):
        client().request("files/NOPE")
    assert len(calls) == 1 and sleeps == []


def test_server_errors_and_timeouts_are_still_retried_with_backoff(env):
    install, calls, sleeps = env
    outcomes = [Resp(503), requests.exceptions.Timeout(), Resp(200, {"ok": 1})]
    install(lambda url, tok, n: outcomes[n - 1])
    assert client(("t1",)).request("files/KEY") == {"ok": 1}
    assert len(calls) == 3 and sleeps == [1, 2]


def test_429_still_switches_token_without_sleeping(env):
    install, calls, sleeps = env
    install(lambda url, tok, n: Resp(429, headers={"Retry-After": "30"}) if tok == "t1" else Resp(200, {"ok": tok}))
    assert client().request("files/KEY") == {"ok": "t2"} and sleeps == []


def test_get_nodes_with_forbidden_tokens_uses_cache_after_one_pass(env, tmp_path):
    """Ваш лог: --force + 403 на всех токенах. Раньше: ~60 попыток и минуты ожидания, теперь: по одной на токен."""
    install, calls, sleeps = env
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "KEY_1_abc.json").write_text(json.dumps({"nodes": {"1:2": {"document": {}}}}), encoding="utf-8")
    install(lambda url, tok, n: Resp(403, {"err": "Invalid token"}))
    data = client().get_nodes("KEY", ["1:2"], force=True)
    assert "1:2" in data["nodes"]
    assert len(calls) == 3 and sleeps == []


# ───────── экспорт ассетов не трогает сеть, когда всё уже на диске ─────────

def test_asset_cache_probe(monkeypatch, tmp_path):
    builder = fe.SectionBuilder.__new__(fe.SectionBuilder)           # без тяжёлого конструктора
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "a.svg").write_text("<svg/>", encoding="utf-8")
    monkeypatch.setattr(fe, "PROJECT_ROOT", tmp_path)
    builder.asset_manifest = {
        fe._manifest_key(file_key="KEY", node_id="1:1"): "assets/a.svg",     # файл есть
        fe._manifest_key(file_key="KEY", node_id="1:2"): "assets/gone.svg",  # в манифесте есть, на диске нет
    }
    assert builder._is_asset_cached("1:1", "KEY") is True
    assert builder._is_asset_cached("1:2", "KEY") is False
    assert builder._is_asset_cached("9:9", "KEY") is False


# ───────── --force не должен рапортовать «успешно», если Figma не обновилась ─────────

def test_force_refresh_summary():
    warning, code = fe.summarize_refresh(force=True, cache_fallbacks=["a.json", "a.json", "b.json"])
    assert code == fe.EXIT_DEGRADED == 2 and "НЕ обновлены" in warning and "a.json, b.json" in warning
    assert "3 запрос" in warning
    warning, code = fe.summarize_refresh(force=False, cache_fallbacks=["a.json"])
    assert code == 0 and warning                                   # без --force кэш штатен: только информирование
    assert fe.summarize_refresh(force=True, cache_fallbacks=[]) == (None, 0)


def test_get_nodes_records_cache_fallback(env, tmp_path):
    install, calls, sleeps = env
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "KEY_1_abc.json").write_text(json.dumps({"nodes": {"1:2": {"document": {}}}}), encoding="utf-8")
    install(lambda url, tok, n: Resp(403, {"err": "Token expired"}))
    c = client()
    c.get_nodes("KEY", ["1:2"], force=True)
    assert c.cache_fallbacks == ["KEY_1_abc.json"]
