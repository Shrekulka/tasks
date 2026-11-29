"""OpenRouter: fail-closed фильтр бесплатных моделей, ротация ключей и карантин, конфигурация из .env.
Каталог в тестах повторяет форму реального ответа https://openrouter.ai/api/v1/models (включая цену "-1" у роутеров)."""
import os

import pytest

from cib.env_config import ConfigError, LLMEnvConfig, load_llm_env_config
from cib.llm import BackendError, QuotaExhausted
from cib.llm.backends import OpenAICompatibleBackend
from cib.llm.openrouter import OpenRouterBackend, select_free_models

CHAT = ["/api/v1/chat/completions", "/api/v1/completions"]


def model(mid, prompt="0", completion="0", *, ctx=262144, endpoints=CHAT, params=("response_format",), reasoning=None, extra_pricing=None, modalities=("text",), out=("text",)):
    pricing = {"prompt": prompt, "completion": completion, **(extra_pricing or {})}
    m = {"id": mid, "context_length": ctx, "pricing": pricing, "endpoints": endpoints, "supported_parameters": list(params),
         "architecture": {"input_modalities": list(modalities), "output_modalities": list(out)}}
    if reasoning is not None:
        m["reasoning"] = {"mandatory": reasoning}
    return m


CATALOG = [
    model("nvidia/nemotron-3.5-super-vl:free", params=("response_format", "structured_outputs"), reasoning=False, ctx=1_000_000),
    model("particle-ai/particle-1:free", reasoning=False, ctx=1_048_576),
    model("recursive/flint-v1.0:free", reasoning=True),
    model("openai/gpt-6.1-terra", "0.000001", "0.000005"),                                   # платная
    model("~unbiased/pareto-latest", "-1", "-1"),                                            # роутер: цена -1, суффикса :free нет
    model("fake/negative:free", "-1", "-1"),                                                 # «меньше нуля» не значит бесплатно
    model("fake/no-pricing:free", prompt=None, completion=None),
    model("fake/websearch:free", extra_pricing={"web_search": "0.01"}),
    model("fake/override:free", extra_pricing={"overrides": [{"min_prompt_tokens": 1000, "prompt": "0.000001", "completion": "0"}]}),
    model("fake/batch:free", endpoints=["/api/v1/batches"]),
    model("fake/video-out:free", out=("video",)),
    model("fake/tiny:free", ctx=4096),
    model("fake/blocked:free"),
]


def ids(models):
    return [m.id for m in models]


def test_filter_is_fail_closed_and_orders_models():
    got = select_free_models(CATALOG, blocklist=("fake/blocked:free",), min_context=8000)
    assert ids(got) == ["nvidia/nemotron-3.5-super-vl:free", "particle-ai/particle-1:free", "recursive/flint-v1.0:free"]
    # порядок: без обязательного размышления и со structured outputs раньше; модель с mandatory reasoning - последней
    assert got[-1].reasoning_mandatory and got[0].structured_outputs


def test_pinned_model_goes_first_but_paid_pin_is_dropped():
    got = select_free_models(CATALOG, pinned=("recursive/flint-v1.0:free", "openai/gpt-6.1-terra"), min_context=8000)
    assert ids(got)[0] == "recursive/flint-v1.0:free" and "openai/gpt-6.1-terra" not in ids(got)


def env(**kw):
    base = dict(provider="openrouter", api_keys=("key-one", "key-two"), models=(), models_blocklist=(), base_url="https://example.test/v1",
                timeout_seconds=5, deadline_seconds=50, max_models_tried=3, max_rpm=600, min_context=8000, catalog_ttl_seconds=3600,
                rate_pause_seconds=60, key_quarantine_seconds=3600, model_quarantine_seconds=600, reasoning_max_tokens=2000)
    return LLMEnvConfig(**{**base, **kw})


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def fake_post(monkeypatch, script):
    """script(model, key, payload) -> ответ-словарь или BackendError. Возвращает журнал вызовов."""
    calls = []

    def _post(self, payload):
        calls.append((self.model, self.api_key, payload))
        r = script(self.model, self.api_key, payload)
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(OpenAICompatibleBackend, "_post", _post)
    return calls


OK = {"choices": [{"message": {"content": "{}"}}], "usage": {}}


def backend(cfg=None, catalog=CATALOG, clock=None):
    return OpenRouterBackend(cfg or env(), {"json_mode": "json_schema"}, catalog_fetcher=lambda: catalog, clock=clock or Clock())


def ask(b, max_tokens=250):
    return b.chat([{"role": "user", "content": "x"}], temperature=0, max_tokens=max_tokens, json_schema={"type": "object"})


def test_bad_key_is_quarantined_and_next_key_is_used(monkeypatch):
    calls = fake_post(monkeypatch, lambda m, k, p: BackendError("HTTP 401: bad", retryable=False, status=401) if k == "key-one" else OK)
    b = backend()
    assert ask(b).text == "{}"
    assert [c[1] for c in calls] == ["key-one", "key-two"]
    calls.clear()
    ask(b); ask(b)
    assert {c[1] for c in calls} == {"key-two"}                      # key-one больше не пробуется


def test_upstream_429_checks_all_keys_then_switches_model(monkeypatch):
    first = "nvidia/nemotron-3.5-super-vl:free"
    calls = fake_post(
        monkeypatch,
        lambda m, k, p: BackendError("HTTP 429: upstream rate limit", status=429, provider_code="UPSTREAM_RATE_LIMIT")
        if m == first else OK,
    )
    ask(backend())
    assert [(c[0], c[1]) for c in calls] == [
        (first, "key-one"),
        (first, "key-two"),
        ("particle-ai/particle-1:free", "key-one"),
    ]


def test_platform_429_checks_every_key_and_preserves_retry_after(monkeypatch):
    calls = fake_post(monkeypatch, lambda m, k, p: BackendError("HTTP 429: platform rate limit", status=429, retry_after=10))
    with pytest.raises(BackendError, match="platform rate limit") as exc:
        ask(backend())
    assert exc.value.retry_after == 10
    assert [c[1] for c in calls] == ["key-one", "key-two"]


def test_daily_free_quota_checks_all_keys_then_stops(monkeypatch):
    calls = fake_post(monkeypatch, lambda m, k, p: QuotaExhausted("free-models-per-day", retryable=False, status=429))
    with pytest.raises(QuotaExhausted, match="free-models-per-day"):
        ask(backend())
    assert [c[1] for c in calls] == ["key-one", "key-two"]


def test_rate_limit_falls_through_all_keys_until_one_succeeds(monkeypatch):
    calls = fake_post(
        monkeypatch,
        lambda m, k, p: BackendError("HTTP 429: rate limit exceeded", retryable=True, status=429)
        if k in ("key-one", "key-two") else OK,
    )
    cfg = env(api_keys=("key-one", "key-two", "key-three"))
    assert ask(backend(cfg)).text == "{}"
    assert [c[1] for c in calls] == ["key-one", "key-two", "key-three"]


def test_403_tries_other_key_then_other_model(monkeypatch):
    first = "nvidia/nemotron-3.5-super-vl:free"
    calls = fake_post(monkeypatch, lambda m, k, p: BackendError("HTTP 403: region", retryable=False, status=403) if m == first else OK)
    ask(backend())
    pairs = [(c[0], c[1]) for c in calls]
    assert {k for m, k in pairs if m == first} == {"key-one", "key-two"}          # оба ключа пробовались на закрытой модели
    assert pairs[-1][0] == "particle-ai/particle-1:free"                            # затем успех на следующей модели


def test_all_fail_error_does_not_leak_keys(monkeypatch):
    fake_post(monkeypatch, lambda m, k, p: BackendError(f"HTTP 500: boom for {k}", status=500))
    with pytest.raises(BackendError) as ei:
        ask(backend())
    assert "key-one" not in str(ei.value) and "key-two" not in str(ei.value) and "***" in str(ei.value)


def test_mandatory_reasoning_model_gets_bigger_token_budget(monkeypatch):
    calls = fake_post(monkeypatch, lambda m, k, p: OK)
    ask(backend(catalog=[model("recursive/flint-v1.0:free", reasoning=True)]), max_tokens=250)
    assert calls[0][2]["max_tokens"] == 2000
    calls.clear()
    ask(backend(catalog=[model("particle-ai/particle-1:free", reasoning=False)]), max_tokens=250)
    assert calls[0][2]["max_tokens"] == 250


def test_json_mode_follows_model_capabilities(monkeypatch):
    calls = fake_post(monkeypatch, lambda m, k, p: OK)
    ask(backend(catalog=[model("a/schema:free", params=("structured_outputs",)), ]))
    assert calls[0][2]["response_format"]["type"] == "json_schema"
    calls.clear()
    ask(backend(catalog=[model("a/obj:free", params=("response_format",))]))
    assert calls[0][2]["response_format"]["type"] == "json_object"
    calls.clear()
    ask(backend(catalog=[model("a/plain:free", params=())]))
    assert "response_format" not in calls[0][2]


def test_catalog_unavailable_fails_closed(monkeypatch):
    calls = fake_post(monkeypatch, lambda m, k, p: OK)

    def broken():
        raise BackendError("model catalog unavailable", retryable=True)
    with pytest.raises(BackendError):
        ask(OpenRouterBackend(env(), {}, catalog_fetcher=broken, clock=Clock()))
    assert calls == []                                              # без проверенного каталога ни один платный запрос не уходит


def test_quarantined_model_returns_after_pause(monkeypatch):
    clock = Clock()
    first = "nvidia/nemotron-3.5-super-vl:free"
    state = {"fail": True}
    calls = fake_post(monkeypatch, lambda m, k, p: BackendError("HTTP 429", status=429, provider_code="UPSTREAM_RATE_LIMIT") if (m == first and state["fail"]) else OK)
    b = backend(clock=clock)
    ask(b)
    state["fail"] = False
    calls.clear(); ask(b)
    assert calls[0][0] != first                                     # пока пауза не прошла, модель пропускается
    clock.t += 61
    calls.clear(); ask(b)
    assert calls[0][0] == first


# --- конфигурация из .env -------------------------------------------------------------------------------------------
@pytest.fixture
def clean_environ(monkeypatch):
    monkeypatch.setattr(
        os,
        "environ",
        {k: v for k, v in os.environ.items() if not k.startswith("LLM_") and k != "OPENROUTER_API_KEYS"},
    )


def test_env_file_is_read_and_real_env_wins(tmp_path, clean_environ):
    f = tmp_path / ".env"
    f.write_text("LLM_API_KEYS=aaa, bbb ,aaa\nLLM_MODELS=m1:free,m2:free\nLLM_MAX_RPM=7\n", encoding="utf-8")
    os.environ["LLM_MAX_RPM"] = "9"
    cfg = load_llm_env_config(f)
    assert cfg.api_keys == ("aaa", "bbb") and cfg.models == ("m1:free", "m2:free") and cfg.max_rpm == 9


def test_reference_project_env_name_and_json_key_list_are_supported(tmp_path, clean_environ):
    f = tmp_path / ".env"
    f.write_text('OPENROUTER_API_KEYS=["aaa", "bbb", "aaa"]\n', encoding="utf-8")
    cfg = load_llm_env_config(f)
    assert cfg.api_keys == ("aaa", "bbb")


def test_llm_api_keys_takes_precedence_over_compatibility_alias(tmp_path, clean_environ):
    f = tmp_path / ".env"
    f.write_text("LLM_API_KEYS=primary-one,primary-two\nOPENROUTER_API_KEYS=legacy-one,legacy-two\n", encoding="utf-8")
    cfg = load_llm_env_config(f)
    assert cfg.api_keys == ("primary-one", "primary-two")


def test_secrets_never_appear_in_repr_or_summary(tmp_path, clean_environ):
    f = tmp_path / ".env"
    f.write_text("LLM_API_KEYS=sk-or-secret-123\n", encoding="utf-8")
    cfg = load_llm_env_config(f)
    assert "sk-or-secret-123" not in repr(cfg) and "sk-or-secret-123" not in cfg.summary()


def test_all_problems_reported_at_once(tmp_path, clean_environ):
    f = tmp_path / ".env"
    f.write_text("LLM_PROVIDER=nope\nLLM_BASE_URL=ftp://x\nLLM_TIMEOUT_SECONDS=60\nLLM_DEADLINE_SECONDS=10\n", encoding="utf-8")
    with pytest.raises(ConfigError) as ei:
        load_llm_env_config(f)
    assert set(ei.value.problems) == {"LLM_PROVIDER", "LLM_API_KEYS", "LLM_DEADLINE_SECONDS", "LLM_BASE_URL"}


def test_keys_optional_for_catalog_script(tmp_path, clean_environ):
    assert load_llm_env_config(tmp_path / "missing.env", require_keys=False).api_keys == ()


def test_empty_reply_quarantines_model_and_switches(monkeypatch):
    first = "nvidia/nemotron-3.5-super-vl:free"
    empty = {"choices": [{"message": {"content": None}}], "usage": {}}
    calls = fake_post(monkeypatch, lambda m, k, p: empty if m == first else OK)
    b = backend()
    assert ask(b).text == "{}"
    assert [c[0] for c in calls] == [first, "particle-ai/particle-1:free"]
    calls.clear()
    ask(b)
    assert first not in {c[0] for c in calls}                                   # модель с пустым ответом на паузе


