# tests/test_watchmode_provider.py

import httpx
import pytest

from interfaces.streaming import StreamingError
from models.recommendation import AvailabilityStatus
from providers.watchmode_provider import MockStreamingProvider, WatchmodeProvider
from utils.platforms import load_platform_aliases
from utils.retry import RetryPolicy

CATALOG = [{"id": 203, "name": "Netflix", "type": "sub"}, {"id": 26, "name": "Amazon Prime", "type": "sub"}]


def make_provider(routes, **kwargs):
    """routes: функция (request) -> httpx.Response. Реальных запросов нет."""
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return routes(request)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = WatchmodeProvider(
        api_key="key", region="US", timeout=5, platform_aliases=load_platform_aliases(),
        retry=kwargs.pop("retry", RetryPolicy(3, 0, 0)), client=client, **kwargs,
    )
    return provider, seen


def routes_for(search, sources):
    def routes(request):
        path = request.url.path
        if path.endswith("/sources/") and "/title/" not in path:
            return httpx.Response(200, json=CATALOG)
        if path.endswith("/search/"):
            return httpx.Response(200, json={"title_results": search})
        return httpx.Response(200, json=sources)
    return routes


def test_api_key_goes_in_header_not_in_url():
    provider, seen = make_provider(routes_for([{"id": 1, "name": "The Bear", "type": "tv_series", "year": 2022}], []))
    provider.find_show("The Bear", ["netflix"], 2022)
    assert all(r.headers["X-API-Key"] == "key" and "apiKey" not in str(r.url) for r in seen)


def test_rent_or_buy_is_not_streaming_availability():
    search = [{"id": 1, "name": "Fleabag", "type": "tv_series", "year": 2016}]
    sources = [{"source_id": 26, "type": "buy", "web_url": "https://amazon/buy"}]
    provider, _ = make_provider(routes_for(search, sources))
    assert provider.find_show("Fleabag", ["prime"], 2016).status is AvailabilityStatus.NOT_AVAILABLE


def test_subscription_is_available_and_url_returned():
    search = [{"id": 1, "name": "Fleabag", "type": "tv_series", "year": 2016}]
    sources = [{"source_id": 26, "type": "sub", "web_url": "https://prime/fleabag"}]
    provider, _ = make_provider(routes_for(search, sources))
    result = provider.find_show("Fleabag", ["prime", "netflix"], 2016)
    assert result.status is AvailabilityStatus.AVAILABLE
    assert result.available_on == {"prime": "https://prime/fleabag"} and result.not_available_on == ["netflix"]


def test_access_types_are_configurable():
    search = [{"id": 1, "name": "Fleabag", "type": "tv_series", "year": 2016}]
    sources = [{"source_id": 26, "type": "buy", "web_url": "u"}]
    provider, _ = make_provider(routes_for(search, sources), access_types=("sub", "buy"))
    assert provider.find_show("Fleabag", ["prime"], 2016).status is AvailabilityStatus.AVAILABLE


@pytest.mark.parametrize(
    "llm_title,llm_year",
    [("White Lotus", 2022), ("The White Lotus", 2022), ("the white lotus", 2020)],
)
def test_title_matching_ignores_articles_and_tolerates_year_off_by_one(llm_title, llm_year):
    search = [{"id": 7, "name": "The White Lotus", "type": "tv_series", "year": 2021}]
    provider, _ = make_provider(routes_for(search, [{"source_id": 203, "type": "sub", "web_url": "u"}]))
    assert provider.find_show(llm_title, ["netflix"], llm_year).status is AvailabilityStatus.AVAILABLE


def test_far_year_or_ambiguity_gives_unknown_not_a_guess():
    search = [{"id": 1, "name": "Shogun", "type": "tv_series", "year": 1980},
              {"id": 2, "name": "Shogun", "type": "tv_series", "year": 2024}]
    provider, _ = make_provider(routes_for(search, []))
    unknown = AvailabilityStatus.UNKNOWN
    assert provider.find_show("Shogun", ["netflix"], 2024).status is not unknown  # год решает
    assert provider.find_show("Shogun", ["netflix"], None).status is unknown  # без года не гадаем
    assert provider.find_show("Shogun", ["netflix"], 2005).status is unknown


def test_server_error_is_retried_then_succeeds():
    state = {"n": 0}

    def routes(request):
        if request.url.path.endswith("/sources/") and "/title/" not in request.url.path:
            state["n"] += 1
            if state["n"] < 3:
                return httpx.Response(503)
            return httpx.Response(200, json=CATALOG)
        return httpx.Response(200, json={"title_results": []})

    provider, _ = make_provider(routes)
    provider.find_show("X", ["netflix"])
    assert state["n"] == 3


def test_auth_error_is_not_retried_and_is_fatal():
    provider, seen = make_provider(lambda r: httpx.Response(401))
    with pytest.raises(StreamingError) as exc:
        provider.find_show("X", ["netflix"])
    assert exc.value.fatal and len(seen) == 1


def test_429_carries_retry_after():
    provider, _ = make_provider(lambda r: httpx.Response(429, headers={"Retry-After": "2"}), retry=RetryPolicy(1, 0, 0))
    with pytest.raises(StreamingError) as exc:
        provider.find_show("X", ["netflix"])
    assert exc.value.retry_after == 2.0 and exc.value.retryable


def test_preflight_fails_fast_for_unresolvable_platforms():
    provider, _ = make_provider(routes_for([], []))
    provider.preflight(["netflix"])
    with pytest.raises(StreamingError):
        provider.preflight(["disney"])


def test_mock_provider_uses_same_title_normalization():
    result = MockStreamingProvider().find_show("White Lotus", ["hbo"])
    assert result.status is AvailabilityStatus.AVAILABLE
