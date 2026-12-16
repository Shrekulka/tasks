from __future__ import annotations

import asyncio

from scripts.openrouter_runtime import (
    OPENROUTER_RUNTIME,
    OpenRouterFailure,
    _free_model,
    invoke_openrouter,
)


def model(model_id, *, inputs=("text",), outputs=("text",), prompt="0", completion="0", context=32000):
    return {
        "id": model_id,
        "context_length": context,
        "pricing": {"prompt": prompt, "completion": completion},
        "architecture": {
            "input_modalities": list(inputs),
            "output_modalities": list(outputs),
        },
    }


class FakeResponse:
    def __init__(self, status_code, payload=None, headers=None):
        self.status_code = status_code
        self._payload = payload or {}
        self.headers = headers or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeHTTPError(Exception):
    def __init__(self, status_code, payload=None, headers=None):
        super().__init__(f"Error code: {status_code} - {payload}")
        self.status_code = status_code
        self.response = FakeResponse(status_code, payload, headers)


def test_free_filter_requires_zero_cost_and_text_modalities():
    assert _free_model(model("valid/text:free"), min_context=8000, task="text")
    assert not _free_model(model("paid/text:free", prompt="0.0001"), min_context=8000, task="text")
    assert not _free_model(model("short/text:free", context=4096), min_context=8000, task="text")
    assert not _free_model(model("image/only:free", inputs=("image",)), min_context=8000, task="text")


def test_vision_filter_requires_image_input():
    assert _free_model(
        model("vision/free:free", inputs=("text", "image")), min_context=8000, task="vision"
    )
    assert not _free_model(model("text/free:free"), min_context=8000, task="vision")


def test_upstream_429_is_model_error_not_key_error():
    exc = FakeHTTPError(
        429,
        {"error": {"message": "temporarily rate-limited upstream", "metadata": {
            "limit_source": "upstream_provider_shared_pool"
        }}},
    )
    action, status, _, reason = OPENROUTER_RUNTIME._classify(exc)
    assert (action, status) == ("model", 429)
    assert "upstream" in reason


def test_platform_429_is_global_pause():
    exc = FakeHTTPError(429, {"error": {"message": "rate limit"}}, {"X-RateLimit-Limit": "20"})
    action, status, _, _ = OPENROUTER_RUNTIME._classify(exc)
    assert (action, status) == ("global", 429)


def test_upstream_429_uses_same_key_for_next_model(monkeypatch):
    OPENROUTER_RUNTIME.reset()
    catalog = [model("first/model:free"), model("second/model:free", context=24000)]

    def fake_get(url, headers=None, timeout=None):
        if url.endswith("/models"):
            return FakeResponse(200, {"data": catalog})
        if url.endswith("/key"):
            return FakeResponse(200, {"data": {"free_model_daily_requests": {
                "limit": 50, "used": 0, "remaining": 50
            }}})
        raise AssertionError(url)

    monkeypatch.setattr("scripts.openrouter_runtime.requests.get", fake_get)
    calls = []

    async def call(model_id, key):
        calls.append((model_id, key))
        if model_id == "first/model:free":
            raise FakeHTTPError(429, {"error": {"message": "upstream rate limited", "metadata": {
                "limit_source": "upstream_provider_shared_pool"
            }}})
        return {"content": "ok"}

    result = asyncio.run(invoke_openrouter(
        {
            "provider": "openrouter",
            "base_url": "https://openrouter.ai/api/v1",
            "models": [],
            "min_context_length": 8000,
            "catalog_ttl_seconds": 3600,
            "quota_cache_seconds": 30,
            "max_models_tried": 5,
        },
        ["key-one", "key-two"],
        task="text",
        workload="unit test",
        call=call,
        parse=lambda response: response["content"],
    ))

    assert result == ("second/model:free", "ok")
    assert calls == [
        ("first/model:free", "key-one"),
        ("second/model:free", "key-one"),
    ]


def test_401_rotates_to_next_key_for_same_model(monkeypatch):
    OPENROUTER_RUNTIME.reset()
    catalog = [model("first/model:free")]

    def fake_get(url, headers=None, timeout=None):
        if url.endswith("/models"):
            return FakeResponse(200, {"data": catalog})
        if url.endswith("/key"):
            return FakeResponse(200, {"data": {"free_model_daily_requests": {
                "limit": 50, "used": 0, "remaining": 50
            }}})
        raise AssertionError(url)

    monkeypatch.setattr("scripts.openrouter_runtime.requests.get", fake_get)
    calls = []

    async def call(model_id, key):
        calls.append((model_id, key))
        if key == "key-one":
            raise FakeHTTPError(401, {"error": {"message": "invalid key"}})
        return {"content": "ok"}

    result = asyncio.run(invoke_openrouter(
        {
            "provider": "openrouter",
            "base_url": "https://openrouter.ai/api/v1",
            "models": [],
            "min_context_length": 8000,
            "catalog_ttl_seconds": 3600,
            "quota_cache_seconds": 30,
        },
        ["key-one", "key-two"],
        task="text",
        workload="unit test",
        call=call,
        parse=lambda response: response["content"],
    ))

    assert result == ("first/model:free", "ok")
    assert calls == [("first/model:free", "key-one"), ("first/model:free", "key-two")]



# ───────────── дополнения: пакетный режим ─────────────

import time  # noqa: E402

import scripts.openrouter_runtime as runtime_module  # noqa: E402
from scripts.openrouter_runtime import OpenRouterRuntime  # noqa: E402

CFG = {"provider": "openrouter", "base_url": "https://openrouter.ai/api/v1", "models": [], "max_models_tried": 5}
KEYS = ["sk-or-v1-aaaa1111", "sk-or-v1-bbbb2222"]
UPSTREAM = {"error": {"message": "Provider returned error", "code": 429,
                      "metadata": {"limit_source": "upstream_provider_shared_pool"}}}


def _install_catalog(monkeypatch, ids=("a/one:free", "b/two:free", "c/three:free"), delay=0.0, counter=None):
    def fake_get(url, headers=None, timeout=None):
        if delay:
            time.sleep(delay)
        if counter is not None:
            counter.append(url)
        if url.endswith("/models"):
            return FakeResponse(200, {"data": [model(i) for i in ids]})
        return FakeResponse(200, {"data": {"free_model_daily_requests": {"limit": 50, "used": 1, "remaining": 49}}})

    monkeypatch.setattr(runtime_module.requests, "get", fake_get)


def test_blocking_requests_do_not_freeze_event_loop(monkeypatch):
    _install_catalog(monkeypatch, delay=0.4)

    async def scenario():
        ticks = []

        async def ticker():
            for _ in range(6):
                ticks.append(time.monotonic())
                await asyncio.sleep(0.1)

        async def work():
            async def call(model_name, key):
                return "ok"
            await OpenRouterRuntime().invoke(CFG, KEYS, task="text", workload="t", call=call, parse=lambda r: r)

        await asyncio.gather(ticker(), work())
        return max(b - a for a, b in zip(ticks, ticks[1:], strict=False))

    # раньше requests.get блокировал цикл на ~0.8 с (два вызова подряд)
    assert asyncio.run(scenario()) < 0.35


def test_catalog_is_downloaded_once_for_concurrent_sections(monkeypatch):
    urls = []
    _install_catalog(monkeypatch, delay=0.05, counter=urls)

    async def scenario():
        runtime = OpenRouterRuntime()

        async def call(model_name, key):
            return "ok"

        await asyncio.gather(*[
            runtime.invoke(CFG, KEYS, task="text", workload=f"s{i}", call=call, parse=lambda r: r) for i in range(4)
        ])

    asyncio.run(scenario())
    assert sum(url.endswith("/models") for url in urls) == 1


def test_short_pause_is_waited_out_instead_of_falling_back(monkeypatch):
    _install_catalog(monkeypatch)
    sleeps = []
    real_sleep = asyncio.sleep

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        await real_sleep(0)

    monkeypatch.setattr(runtime_module.asyncio, "sleep", fake_sleep)
    platform_429 = FakeHTTPError(429, {"error": {"message": "per-minute", "code": 429}},
                                 {"X-RateLimit-Limit": "20", "X-RateLimit-Remaining": "0", "Retry-After": "7"})

    async def scenario():
        calls = []

        async def call(model_name, key):
            calls.append(model_name)
            if len(calls) == 1:
                raise platform_429
            return "ANSWER"

        return await OpenRouterRuntime().invoke(CFG, KEYS, task="text", workload="t", call=call, parse=lambda r: r)

    model_used, parsed = asyncio.run(scenario())
    assert parsed == "ANSWER" and 7 in [round(s) for s in sleeps]


def test_long_pause_is_not_waited(monkeypatch):
    _install_catalog(monkeypatch)
    long_429 = FakeHTTPError(429, {"error": {"message": "daily", "code": 429}},
                             {"X-RateLimit-Remaining": "0", "Retry-After": "3000"})

    async def scenario():
        async def call(model_name, key):
            raise long_429

        try:
            await OpenRouterRuntime().invoke(CFG, KEYS, task="text", workload="t", call=call, parse=lambda r: r)
        except OpenRouterFailure as failure:
            return failure

    start = time.monotonic()
    failure = asyncio.run(scenario())
    assert failure.action == "global_pause" and time.monotonic() - start < 1.0


def test_reset_header_is_used_when_retry_after_missing():
    from scripts.openrouter_runtime import _retry_after
    now = 1_800_000_000.0
    assert _retry_after({"x-ratelimit-reset": str(int((now + 30) * 1000))}, now) == 30.0
    assert _retry_after({"x-ratelimit-reset": str(int(now + 45))}, now) == 45.0
    assert _retry_after({"x-ratelimit-reset": "123"}, now) is None
    assert _retry_after({"retry-after": "4", "x-ratelimit-reset": "1"}, now) == 4.0


def test_blocklist_removes_models(monkeypatch):
    _install_catalog(monkeypatch)
    runtime = OpenRouterRuntime()
    cfg = {**CFG, "models_blocklist": ["a/one:free"]}
    assert runtime.candidates(cfg, KEYS, task="text") == ["b/two:free", "c/three:free"]


# ───────────── оборванные ответы (finish_reason=length) ─────────────

class _Msg:
    def __init__(self, content, finish_reason="stop"):
        self.content = content
        self.response_metadata = {"finish_reason": finish_reason}


def test_truncated_answer_is_rejected_and_next_model_is_used(monkeypatch):
    _install_catalog(monkeypatch)

    async def scenario():
        asked = []

        async def call(model_name, key):
            asked.append(model_name)
            if len(asked) == 1:
                return _Msg('{"violations": [', "length")            # оборвано: «починка» дала бы пустой список
            return _Msg('{"violations": ["x"]}')

        used, parsed = await OpenRouterRuntime().invoke(
            CFG, KEYS, task="text", workload="t", call=call, parse=lambda r: r.content
        )
        return asked, used, parsed

    asked, used, parsed = asyncio.run(scenario())
    assert len(asked) == 2 and used == asked[1] and parsed == '{"violations": ["x"]}'


def test_complete_answer_with_normal_finish_reason_is_accepted(monkeypatch):
    _install_catalog(monkeypatch)

    async def scenario():
        async def call(model_name, key):
            return _Msg("ok", "stop")

        return await OpenRouterRuntime().invoke(CFG, KEYS, task="text", workload="t", call=call, parse=lambda r: r.content)

    assert asyncio.run(scenario())[1] == "ok"


def test_is_truncated_handles_missing_metadata_and_dicts():
    from scripts.openrouter_runtime import _is_truncated
    assert not _is_truncated(object())
    assert not _is_truncated({"content": "x"})
    assert _is_truncated({"response_metadata": {"finish_reason": "length"}})
    assert _is_truncated(_Msg("x", "LENGTH"))
