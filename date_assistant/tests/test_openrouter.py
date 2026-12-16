# tests/test_openrouter.py
"""OpenRouter без сети: эмулятор сервера на httpx.MockTransport и управляемые часы."""

import json

import httpx
import pytest

from config.openrouter_settings import OpenRouterSettings, parse_csv
from config.provider_factory import ProviderFactory
from config.settings import Config
from interfaces.llm import LLMError
from providers.openrouter_policy import Action, classify, parse_free_model, retry_after_seconds, select_free_models
from providers.openrouter_provider import OpenRouterProvider
from services.recommendation_service import RecommendationService

# ───────────────────────── вспомогательное ─────────────────────────

def model(mid, *, ctx=32000, params=("response_format",), price="0", extra=None,
          inputs=("text",), outputs=("text",)):
    pricing = {"prompt": price, "completion": price, **(extra or {})}
    architecture = {"input_modalities": list(inputs), "output_modalities": list(outputs)}
    return {"id": mid, "context_length": ctx, "pricing": pricing,
            "supported_parameters": list(params), "architecture": architecture}


def ok(text="ok"):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


def err(status, message="x", *, source=None, headers=None):
    meta = {"limit_source": source} if source else {}
    body = {"error": {"message": message, "code": status, "metadata": meta}}
    return httpx.Response(status, headers=headers or {}, json=body)


UPSTREAM_429 = lambda: err(429, "Provider returned error", source="upstream_provider_shared_pool")  # noqa: E731
GONE_404 = lambda: err(404, "m is no longer available on OpenRouter: no provider serves this model anymore")  # noqa: E731, E501
PLATFORM_429 = lambda: err(429, "free-models-per-day", headers={"X-RateLimit-Remaining": "0"})  # noqa: E731


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Server:
    """behaviors: model_id -> функция(key, payload) -> Response | Exception. По умолчанию — успех."""

    def __init__(self, models, behaviors=None, quota=50, clock=None, tick=0.0):
        self.models, self.behaviors, self.quota = models, behaviors or {}, quota
        self.chat = []          # (model, key, payload)
        self.key_calls = 0
        self.clock, self.tick = clock, tick

    def __call__(self, request):
        key = request.headers.get("authorization", "").removeprefix("Bearer ")
        path = request.url.path
        if path.endswith("/models"):
            return httpx.Response(200, json={"data": self.models})
        if path.endswith("/key"):
            self.key_calls += 1
            if self.quota is None:
                return httpx.Response(200, json={"data": {}})
            return httpx.Response(200, json={"data": {"free_model_daily_requests": {
                "limit": 50, "used": 50 - self.quota, "remaining": self.quota}}})
        payload = json.loads(request.content)
        self.chat.append((payload["model"], key, payload))
        if self.clock and self.tick:
            self.clock.now += self.tick
        behavior = self.behaviors.get(payload["model"])
        result = behavior(key, payload) if callable(behavior) else (behavior or ok(f"from-{payload['model']}"))
        if isinstance(result, Exception):
            raise result
        return result

    @property
    def order(self):
        return [m for m, _, _ in self.chat]

    @property
    def keys_used(self):
        return {k for _, k, _ in self.chat}


def build(server, clock=None, **overrides):
    settings = OpenRouterSettings(**{"api_keys": ("k1", "k2", "k3"), "min_context": 1000, **overrides})
    client = httpx.Client(transport=httpx.MockTransport(server))
    return OpenRouterProvider(settings, client=client, clock=clock or Clock())


MODELS = [model(f"vendor/m{i}:free", ctx=32000 - i) for i in range(1, 7)]   # m1 … m6 по убыванию контекста
M1, M2, M3 = "vendor/m1:free", "vendor/m2:free", "vendor/m3:free"


# ───────────────────────── классификатор ─────────────────────────

@pytest.mark.parametrize("status,headers,body,expected", [
    (401, {}, {}, Action.QUARANTINE_KEY),
    (402, {}, {"error": {"metadata": {"limit_source": "openrouter_key_limit"}}}, Action.QUARANTINE_KEY),
    (402, {}, {"error": {"metadata": {"limit_source": "openrouter_credits"}}}, Action.ACCOUNT_BLOCKED),
    (402, {}, {}, Action.ACCOUNT_BLOCKED),
    (402, {"Retry-After": "5"}, {}, Action.GLOBAL_PAUSE),
    (402, {}, {"error": {"metadata": {"limit_source": "openrouter_in_flight_budget"}}}, Action.GLOBAL_PAUSE),
    (403, {}, {"error": {"message": "X is only available on agentic harnesses"}}, Action.QUARANTINE_MODEL),
    (403, {}, {}, Action.QUARANTINE_PAIR),
    (429, {}, {"error": {"metadata": {"limit_source": "upstream_provider_shared_pool"}}}, Action.NEXT_MODEL),
    (429, {"X-RateLimit-Remaining": "0"}, {}, Action.GLOBAL_PAUSE),
    (404, {}, {"error": {"message": "x is no longer available on OpenRouter"}}, Action.QUARANTINE_MODEL),
    (404, {}, {"error": {"message": "something else"}}, Action.NEXT_MODEL),
    (400, {}, {"error": {"message": "response_format is not supported"}}, Action.INCOMPATIBLE_MODEL),
    (400, {}, {"error": {"message": "requires a non-empty 'tools' array"}}, Action.INCOMPATIBLE_MODEL),
    (500, {}, {}, Action.NEXT_MODEL),
    (408, {}, {}, Action.NEXT_MODEL),
])
def test_classify_table(status, headers, body, expected):
    assert classify(status, headers, body).action is expected


def test_retry_after_and_reset_header():
    assert retry_after_seconds({"Retry-After": "7"}) == 7.0
    now = 1_800_000_000.0
    assert retry_after_seconds({"X-RateLimit-Reset": str(int((now + 30) * 1000))}, now=now) == 30.0   # epoch, мс
    assert retry_after_seconds({"X-RateLimit-Reset": str(int(now + 45))}, now=now) == 45.0            # epoch, с
    assert retry_after_seconds({"X-RateLimit-Reset": "12345"}, now=now) is None                       # не метка времени
    assert retry_after_seconds({}) is None


# ───────────────────────── фильтр моделей ─────────────────────────

def test_free_filter_is_fail_closed():
    ok_model = model("a/b:free")
    assert parse_free_model(ok_model, min_context=1000)
    bad = [
        model("a/b"),                                              # нет суффикса :free
        model("a/b:free", price="0.000001"),                       # платная
        model("a/b:free", extra={"image": "0.01"}),                # платный доп. тариф
        model("a/b:free", ctx=500),                                # мал контекст
        model("a/b:free", inputs=("image",)),                      # нет text на входе
        model("a/b:free", outputs=("image",)),                     # нет text на выходе
        {"id": "a/b:free", "context_length": 9999},                # нет pricing/architecture
        model("a/b:free", ctx=True),                               # bool вместо числа
    ]
    assert all(parse_free_model(item, min_context=1000) is None for item in bad)
    assert parse_free_model(model("a/b:free", extra={"image": None, "request": ""}), min_context=1000)


def test_pinned_first_then_context_desc_with_blocklist_and_quarantine():
    catalog = [model("a:free", ctx=10000), model("b:free", ctx=50000),
               model("c:free", ctx=20000), model("d", ctx=99999)]
    ids = lambda **kw: [m.id for m in select_free_models(catalog, min_context=1000, **kw)]  # noqa: E731
    assert ids() == ["b:free", "c:free", "a:free"]
    # платные и неизвестные модели закрепить нельзя
    assert ids(pinned=["a:free", "d", "zzz:free"]) == ["a:free", "b:free", "c:free"]
    assert ids(blocklist=["b:free"], quarantined=["c:free"]) == ["a:free"]


def test_parse_csv():
    assert parse_csv(" a, b,,a ,") == ("a", "b") and parse_csv(None) == ()


# ───────────────────────── маршрутизация ─────────────────────────

def test_upstream_429_goes_to_next_model_with_same_key():
    server = Server(MODELS, {M1: lambda k, p: UPSTREAM_429()})
    provider = build(server)
    assert provider.complete("hi") == f"from-{M2}"
    assert server.order == [M1, M2] and server.keys_used == {"k1"}      # ключ НЕ менялся
    assert provider.last_model == M2 and M2 in provider.get_model_name()


def test_your_log_scenario_gone_models_then_429_then_success():
    server = Server(MODELS, {M1: lambda k, p: GONE_404(), M2: lambda k, p: UPSTREAM_429()})
    provider = build(server)
    assert provider.complete("hi") == f"from-{M3}"
    assert server.order == [M1, M2, M3] and server.keys_used == {"k1"}


def test_revoked_key_rotates_key_not_model():
    server = Server(MODELS, {M1: lambda k, p: err(401, "No auth") if k == "k1" else ok("fine")})
    provider = build(server)
    assert provider.complete("hi") == "fine"
    assert [(m, k) for m, k, _ in server.chat] == [(M1, "k1"), (M1, "k2")]
    provider.complete("again")                                   # k1 в карантине: сразу k2
    assert server.chat[-1][1] == "k2" and len(server.chat) == 3


def test_platform_429_pauses_everything_and_does_not_rotate_keys():
    server = Server(MODELS, {M1: lambda k, p: PLATFORM_429()})
    provider = build(server)
    with pytest.raises(LLMError, match="повторите через"):
        provider.complete("hi")
    calls = len(server.chat)
    with pytest.raises(LLMError, match="приостановлен"):
        provider.complete("hi")
    assert calls == 1 and len(server.chat) == 1                   # второй вызов не дошёл до сети


def test_account_blocked_stops_without_trying_other_keys():
    server = Server(MODELS, {M1: lambda k, p: err(402, "no credits", source="openrouter_credits")})
    with pytest.raises(LLMError, match="аккаунт ограничен"):
        build(server).complete("hi")
    assert len(server.chat) == 1


def test_too_many_upstream_limits_stops_and_pauses():
    server = Server(MODELS, {m["id"]: (lambda k, p: UPSTREAM_429()) for m in MODELS})
    provider = build(server, max_limited_attempts=2)
    with pytest.raises(LLMError, match="Лимит у нескольких поставщиков"):
        provider.complete("hi")
    assert len(server.chat) == 2
    with pytest.raises(LLMError, match="приостановлен"):
        provider.complete("hi")


def test_quarantined_model_returns_after_timeout():
    clock = Clock()
    server = Server(MODELS, {M1: lambda k, p: UPSTREAM_429()})
    provider = build(server, clock, upstream_quarantine_seconds=60, max_limited_attempts=5)
    provider.complete("1")
    provider.complete("2")
    assert server.order == [M1, M2, M2]                           # M1 в карантине
    clock.now += 61
    provider.complete("3")
    assert server.order[-2:] == [M1, M2]                          # карантин истёк


def test_transport_failures_stop_early_instead_of_trying_every_model():
    server = Server(MODELS, {m["id"]: (lambda k, p: httpx.ConnectError("down")) for m in MODELS})
    with pytest.raises(LLMError, match="недоступны"):
        build(server, max_transport_failures=2).complete("hi")
    assert len(server.chat) == 2                                  # а не 6 (раньше — все модели по таймауту)


def test_overall_deadline_bounds_total_time():
    clock = Clock()
    server = Server(MODELS, {m["id"]: (lambda k, p: err(500, "boom")) for m in MODELS}, clock=clock, tick=40)
    with pytest.raises(LLMError, match="OPENROUTER_DEADLINE|лимит времени"):
        build(server, clock, deadline_seconds=90, max_models_tried=6).complete("hi")
    assert len(server.chat) == 3                                  # 40+40+40 > 90


def test_5xx_and_empty_answer_move_to_next_model():
    server = Server(MODELS, {M1: lambda k, p: err(503, "busy"), M2: lambda k, p: ok("   ")})
    assert build(server).complete("hi") == f"from-{M3}"


def test_error_inside_http_200_body_is_treated_as_error():
    body = httpx.Response(200, json={"error": {"code": 429, "message": "Provider returned error"}})
    server = Server(MODELS, {M1: lambda k, p: body})
    assert build(server).complete("hi") == f"from-{M2}"


# ───────────────────────── валидация ответа, JSON-режим ─────────────────────────

def test_invalid_answer_goes_to_next_model_and_bad_model_is_skipped_next_time():
    server = Server(MODELS, {M1: lambda k, p: ok("not json")})
    provider = build(server)
    check = lambda text: text.startswith("from-")  # noqa: E731
    assert provider.complete_validated("hi", validate=check) == f"from-{M2}"
    provider.complete_validated("again", validate=check)
    assert server.order == [M1, M2, M2]                           # M1 не опрашивается повторно


def test_json_mode_enabled_only_when_model_supports_it_and_falls_back_on_400():
    catalog = [model(M1, params=("response_format",)), model(M2, params=(), ctx=10000)]
    server = Server(catalog)
    build(server).complete("hi")
    assert server.chat[0][2].get("response_format") == {"type": "json_object"}

    def rejects_json_mode(key, payload):
        return err(400, "response_format is not supported") if "response_format" in payload else ok("plain")

    server = Server(catalog, {M1: rejects_json_mode})
    provider = build(server)
    assert provider.complete("hi") == "plain"
    assert [("response_format" in p) for _, _, p in server.chat] == [True, False]
    provider.complete("hi2")
    assert "response_format" not in server.chat[-1][2]            # модель запомнена: JSON-режим отключён

    server = Server(catalog)
    build(server, json_mode="off").complete("hi")
    assert "response_format" not in server.chat[0][2]


def test_pinned_and_blocklist():
    server = Server(MODELS)
    build(server, models=("vendor/m5:free",), models_blocklist=(M1,)).complete("hi")
    assert server.order == ["vendor/m5:free"]
    server = Server(MODELS)
    build(server, models_blocklist=(M1, M2)).complete("hi")
    assert server.order == [M3]


# ───────────────────────── квота ─────────────────────────

def test_exhausted_daily_quota_stops_before_any_chat_request():
    server = Server(MODELS, quota=0)
    with pytest.raises(LLMError, match="квота"):
        build(server).complete("hi")
    assert not server.chat


def test_unknown_quota_falls_back_to_local_limit():
    server = Server(MODELS, quota=None)
    provider = build(server, daily_request_limit=2)
    provider.complete("1")
    provider.complete("2")
    with pytest.raises(LLMError, match="квота"):
        provider.complete("3")


def test_quota_check_is_cached():
    server = Server(MODELS)
    provider = build(server, quota_cache_seconds=30)
    provider.complete("1")
    provider.complete("2")
    assert server.key_calls == 1


def test_no_models_and_no_keys():
    with pytest.raises(LLMError, match="Нет подходящих"):
        build(Server([model("paid/x", price="0.1")])).complete("hi")
    with pytest.raises(LLMError, match="OPENROUTER_API_KEYS"):
        OpenRouterProvider(OpenRouterSettings(api_keys=()))


# ───────────────────────── конфигурация и интеграция ─────────────────────────

@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    for name in list(__import__("os").environ):
        if name.startswith(("OPENROUTER_", "ANTHROPIC_", "OPENAI_", "DEEPSEEK_", "WATCHMODE_")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("STREAMING_PROVIDER", "mock")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("config.settings._PROJECT_ROOT", tmp_path)


def test_settings_from_env_and_validation(clean_env, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEYS", "a, b ,a")
    monkeypatch.setenv("OPENROUTER_MODELS", "x:free,y:free")
    monkeypatch.setenv("OPENROUTER_DEADLINE", "45")
    config = Config()
    assert config.openrouter.api_keys == ("a", "b") and config.openrouter.models == ("x:free", "y:free")
    assert config.openrouter.deadline_seconds == 45.0
    assert config.validate(llm_provider="openrouter", platforms=["netflix"]) == []
    assert config.app.default_llm == "openrouter"

    monkeypatch.setenv("OPENROUTER_JSON_MODE", "weird")
    monkeypatch.setenv("OPENROUTER_DEADLINE", "0")
    errors = "\n".join(Config().validate(llm_provider="openrouter", platforms=["netflix"]))
    assert "OPENROUTER_JSON_MODE" in errors and "OPENROUTER_DEADLINE" in errors


def test_missing_keys_reported_and_single_key_fallback(clean_env, monkeypatch):
    assert any("OPENROUTER_API_KEYS" in e for e in Config().validate(llm_provider="openrouter", platforms=["netflix"]))
    monkeypatch.setenv("OPENROUTER_API_KEY", "solo")
    assert Config().openrouter.api_keys == ("solo",)


def test_factory_builds_openrouter_from_config(clean_env, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEYS", "k1,k2")
    monkeypatch.setenv("OPENROUTER_STATE_FILE", "off")   # не писать в реальный .cache/
    provider = ProviderFactory(Config()).create_llm("openrouter")
    assert isinstance(provider, OpenRouterProvider)
    provider.close()


def test_service_gets_valid_json_from_another_model_in_a_single_call():
    """Модель 1 отвечает не-JSON → ВНУТРИ одного вызова ответит модель 2 (а не повтор той же)."""
    good = json.dumps({"title": "Succession", "year": 2018, "why_recommended": "Подходит",
                       "alternatives": ["The Bear"]})
    server = Server(MODELS, {M1: lambda k, p: ok("sorry, I cannot"), M2: lambda k, p: ok(good)})
    service = RecommendationService(build(server), platforms=["netflix"], output_retries=0)
    from models.recommendation import InterestProfile
    show = service.recommend_show(InterestProfile(topics=["travel"]))
    assert show.title == "Succession" and server.order == [M1, M2]
    assert service.model_name.endswith(M2)


def test_cli_end_to_end_with_openrouter(clean_env, monkeypatch, capsys):
    from main import main

    def route(key, payload):
        text = payload["messages"][-1]["content"]
        if "<instagram_profile>" in text:
            return ok(json.dumps({"topics": ["путешествия"], "vibe": "тёплый"}))
        return ok(json.dumps({"title": "Succession", "year": 2018, "why_recommended": "Подходит",
                              "alternatives": ["The Bear"]}))

    server = Server(MODELS, {M1: lambda k, p: UPSTREAM_429(), M2: route})
    monkeypatch.setattr(ProviderFactory, "create_llm", lambda self, name=None: build(server))
    monkeypatch.setenv("OPENROUTER_API_KEYS", "k1,k2")
    monkeypatch.setenv("OPENROUTER_MIN_CONTEXT", "1000")
    monkeypatch.setenv("USER_PLATFORMS", "hbo,netflix")

    assert main(["someone", "--mock-instagram"]) == 0
    out = capsys.readouterr().out
    assert "Succession" in out and M2 in out                       # пользователь видит, какая модель ответила
    assert server.keys_used == {"k1"}                              # 429 поставщика не вызвал смену ключа


# ═════════════ Регрессии по логам пользователя (14.12.2026) ═════════════

def body(text="ok", *, finish="stop", reasoning=False, content=None, tokens=50):
    message = {"role": "assistant", "content": content if content is not None else text}
    if reasoning:
        message["reasoning"] = "думаю..."
    return httpx.Response(200, json={"choices": [{"message": message, "finish_reason": finish}],
                                     "usage": {"completion_tokens": tokens}})


def test_truncated_answer_is_rejected_even_when_some_text_exists():
    """Лог: «Интересы: путе». Обрезанный по лимиту ответ нельзя принимать, даже если там есть текст."""
    server = Server(MODELS, {M1: lambda k, p: body('{"topics": ["путе', finish="length", reasoning=True, tokens=4096)})
    provider = build(server)
    assert provider.complete("hi") == f"from-{M2}"
    assert server.order == [M1, M2]


def test_empty_answer_after_reasoning_is_diagnosed_and_skipped(caplog):
    """Лог: «пустой ответ» у muse/nemotron при HTTP 200. Причина (finish_reason=length) должна быть видна."""
    server = Server(MODELS, {M1: lambda k, p: body("", finish="length", reasoning=True, tokens=800)})
    with caplog.at_level("WARNING"):
        build(server).complete("hi")
    text = caplog.text
    assert "обрезан по лимиту токенов" in text and "finish_reason=length" in text and "рассуждение=есть" in text


def test_content_given_as_list_of_parts_is_accepted():
    parts = [{"type": "text", "text": '{"a": 1}'}]
    server = Server(MODELS, {M1: lambda k, p: body(content=parts)})
    assert build(server).complete("hi") == '{"a": 1}'


def test_max_tokens_floor_protects_reasoning_models():
    server = Server(MODELS)
    build(server, min_completion_tokens=4096).complete("hi", max_tokens=800)
    assert server.chat[0][2]["max_tokens"] == 4096
    server = Server(MODELS)
    build(server, min_completion_tokens=100).complete("hi", max_tokens=800)
    assert server.chat[0][2]["max_tokens"] == 800                   # больший запрошенный лимит не урезается


def test_reasoning_effort_is_sent_only_to_models_that_support_it():
    catalog = [model(M1, params=("reasoning", "response_format")), model(M2, params=(), ctx=10000)]
    server = Server(catalog)
    build(server, reasoning_effort="low").complete("hi")
    assert server.chat[0][2]["reasoning"] == {"effort": "low"}
    server = Server([model(M2, params=())])
    build(server, reasoning_effort="low").complete("hi")
    assert "reasoning" not in server.chat[0][2]
    server = Server(catalog)
    build(server, reasoning_effort="").complete("hi")
    assert "reasoning" not in server.chat[0][2]


def test_optional_params_rejected_with_400_are_dropped_and_remembered():
    catalog = [model(M1, params=("reasoning", "response_format"))]

    def picky(key, payload):
        optional = "reasoning" in payload or "response_format" in payload
        return err(400, "Unsupported parameter") if optional else ok("fine")

    server = Server(catalog, {M1: picky})
    provider = build(server)
    assert provider.complete("hi") == "fine"
    assert [("reasoning" in p) for _, _, p in server.chat] == [True, False]
    provider.complete("again")
    assert "reasoning" not in server.chat[-1][2] and len(server.chat) == 3     # повторно не пробуем


def test_400_incompatible_model_is_quarantined_for_long_and_not_retried():
    """Лог: scaledown/toolcall → 400 'requires a non-empty tools array' при каждом запуске."""
    tools = lambda k, p: err(400, "the toolcall model requires a non-empty 'tools' array")  # noqa: E731
    server = Server(MODELS, {M1: tools})
    provider = build(server, incompatible_quarantine_seconds=86400)
    assert provider.complete("a") == f"from-{M2}"
    provider.complete("b")
    assert server.order.count(M1) == 1          # один запрос, без повтора «без параметров»


def test_two_models_of_one_provider_count_as_one_rate_limit():
    """Лог: обе Gemma → Google AI Studio → «лимит у 2 поставщиков» и остановка, хотя других моделей не пробовали."""
    google = lambda k, p: err(429, "Provider returned error", source="upstream_provider_shared_pool")  # noqa: E731

    def google_429(key, payload):
        resp = google(key, payload)
        data = json.loads(resp.content)
        data["error"]["metadata"]["provider_name"] = "Google AI Studio"
        return httpx.Response(429, json=data)

    server = Server(MODELS, {M1: google_429, M2: google_429})
    provider = build(server, max_limited_attempts=2)
    assert provider.complete("hi") == f"from-{M3}"                             # дошли до третьей модели
    assert server.order == [M1, M2, M3]


def test_two_different_providers_limited_still_stop():
    def limited(name):
        def handler(key, payload):
            return httpx.Response(429, json={"error": {"message": "x", "code": 429,
                                                       "metadata": {"provider_name": name}}})
        return handler

    server = Server(MODELS, {M1: limited("Google AI Studio"), M2: limited("Chutes")})
    with pytest.raises(LLMError, match="Chutes.*Google AI Studio|Google AI Studio.*Chutes"):
        build(server, max_limited_attempts=2).complete("hi")


# ───────── память между запусками CLI ─────────

def test_quarantine_survives_a_new_process(tmp_path):
    """Лог: каждый запуск заново пробовал muse/nemotron/toolcall (пустой ответ, 400) и тратил квоту."""
    state = str(tmp_path / "state.json")
    wall = [1_000_000.0]
    first = Server(MODELS, {M1: lambda k, p: body("", finish="length")})
    provider = build(first, state_file=state, model_quarantine_seconds=600)
    provider._wall = lambda: wall[0]
    provider.complete("hi")
    provider.close()
    assert (tmp_path / "state.json").is_file()

    second = Server(MODELS)                                                    # «новый запуск»: новый объект
    fresh = build(second, state_file=state, model_quarantine_seconds=600)
    fresh._wall = lambda: wall[0]
    fresh._restore_state()
    fresh.complete("hi again")
    assert M1 not in second.order                                              # M1 не опрашивали

    wall[0] += 601                                                             # карантин истёк
    later = build(Server(MODELS), state_file=state)
    later._wall = lambda: wall[0]
    later._bad_models = type(later._bad_models)(later._clock)
    later._restore_state()
    assert M1 not in later._bad_models.active()


def test_pause_survives_a_new_process(tmp_path):
    state = str(tmp_path / "state.json")
    server = Server(MODELS, {M1: lambda k, p: PLATFORM_429()})
    provider = build(server, state_file=state)
    with pytest.raises(LLMError):
        provider.complete("hi")
    fresh_server = Server(MODELS)
    fresh = build(fresh_server, state_file=state)
    with pytest.raises(LLMError, match="приостановлен"):
        fresh.complete("hi")
    assert not fresh_server.chat                                               # в сеть не ходили


def test_broken_state_file_is_ignored(tmp_path):
    state = tmp_path / "state.json"
    state.write_text("{не json", encoding="utf-8")
    assert build(Server(MODELS), state_file=str(state)).complete("hi") == f"from-{M1}"


def test_state_file_setting_can_be_disabled(clean_env, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEYS", "k")
    assert Config().openrouter.state_file.endswith("openrouter_state.json")
    monkeypatch.setenv("OPENROUTER_STATE_FILE", "off")
    assert Config().openrouter.state_file == ""


def test_describe_candidates_lists_flags_and_quarantine():
    catalog = [model(M1, params=("reasoning",)), model(M2, params=("response_format",), ctx=10000)]
    provider = build(Server(catalog, {M1: lambda k, p: body("", finish="length")}))
    provider.complete("hi")
    rows = {row["id"]: row for row in provider.describe_candidates()}
    assert rows[M1]["reasoning"] and not rows[M1]["json_mode"] and rows[M1]["quarantine_seconds"] > 0
    assert rows[M2]["json_mode"] and not rows[M2]["reasoning"]


def test_list_models_flag(clean_env, monkeypatch, capsys):
    from main import main
    monkeypatch.setenv("OPENROUTER_API_KEYS", "k1")
    monkeypatch.setenv("OPENROUTER_MIN_CONTEXT", "1000")
    monkeypatch.setattr(ProviderFactory, "create_llm", lambda self, name=None: build(Server(MODELS)))
    assert main(["--list-models"]) == 0
    out = capsys.readouterr().out
    assert M1 in out and "OPENROUTER_MODELS_BLOCKLIST" in out


def test_placeholder_keys_are_reported(clean_env, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEYS", "sk-or-v1-ВАШ_КЛЮЧ")
    errors = "\n".join(Config().validate(llm_provider="openrouter", platforms=["netflix"]))
    assert "не-ASCII" in errors
    monkeypatch.setenv("OPENROUTER_API_KEYS", "ok")
    monkeypatch.setenv("OPENROUTER_REASONING_EFFORT", "extreme")
    problems = "\n".join(Config().validate(llm_provider="openrouter", platforms=["netflix"]))
    assert "OPENROUTER_REASONING_EFFORT" in problems
    monkeypatch.setenv("DEFAULT_LLM_PROVIDER", "claude")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ВАШ_КЛЮЧ")
    assert any("ANTHROPIC_API_KEY" in e and "не-ASCII" in e
               for e in Config().validate(llm_provider="claude", platforms=["netflix"]))


def test_debug_logging_hides_httpcore_trace_but_keeps_httpx_lines():
    import logging

    from config.logger_config import reconfigure_logging
    reconfigure_logging(debug=True)
    assert logging.getLogger("httpcore").level == logging.WARNING
    assert logging.getLogger("httpx").level == logging.INFO
    reconfigure_logging(debug=False)
    assert logging.getLogger("httpx").level == logging.WARNING


def test_floating_aliases_are_tried_after_concrete_models():
    """Лог --list-models: ~z-ai/glm-latest шёл сразу за z-ai/glm-5.3 — вероятный «двойник» той же модели."""
    catalog = [model("a/concrete:free", ctx=100000), model("~a/latest:free", ctx=100000),
               model("b/other:free", ctx=50000), model("~b/latest:free", ctx=50000)]
    ids = [m.id for m in select_free_models(catalog, min_context=1000)]
    assert ids == ["a/concrete:free", "b/other:free", "~a/latest:free", "~b/latest:free"]
    pinned = [m.id for m in select_free_models(catalog, min_context=1000, pinned=["~a/latest:free"])]
    assert pinned[0] == "~a/latest:free"                           # явное закрепление сильнее
