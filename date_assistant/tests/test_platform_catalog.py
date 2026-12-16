# tests/test_platform_catalog.py

import pytest

from interfaces.streaming import StreamingError
from services.platform_catalog import PlatformCatalog
from utils.platforms import load_platform_aliases

SOURCES = [
    {"id": 203, "name": "Netflix", "type": "sub"},
    {"id": 26, "name": "Amazon Prime", "type": "sub"},   # так источник называется в документации Watchmode
    {"id": 157, "name": "HBO Max", "type": "sub"},
    {"id": 388, "name": "Max", "type": "sub"},            # вторая запись той же платформы
    {"id": 999, "name": "Unrelated TV", "type": "free"},
]


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def make(fetch, clock=None, ttl=100, stale=1000):
    return PlatformCatalog(fetch, load_platform_aliases(), ttl_seconds=ttl, stale_if_error_seconds=stale,
                           clock=clock or Clock())


def test_resolves_amazon_prime_and_multiple_ids_for_one_platform():
    ids = make(lambda region: SOURCES).resolve(["netflix", "prime", "hbo"], "us")
    assert ids["prime"] == {26}
    assert ids["hbo"] == {157, 388}      # раньше это падало «Неоднозначный ID платформы»


def test_missing_platform_is_skipped_but_not_all():
    catalog = make(lambda region: [{"id": 203, "name": "Netflix"}])
    assert list(catalog.resolve(["netflix", "disney"], "US")) == ["netflix"]


def test_error_when_nothing_resolved():
    with pytest.raises(StreamingError) as exc:
        make(lambda region: [{"id": 203, "name": "Netflix"}]).resolve(["disney"], "US")
    assert exc.value.error_type == "platform_unresolved" and exc.value.fatal


def test_cache_is_used_until_ttl():
    calls = []
    clock = Clock()
    catalog = make(lambda r: calls.append(r) or SOURCES, clock)
    catalog.get_source_ids("US")
    catalog.get_source_ids("US")
    assert len(calls) == 1
    clock.now = 101
    catalog.get_source_ids("US")
    assert len(calls) == 2


def test_stale_cache_used_on_retryable_failure_only():
    clock = Clock()
    state = {"fail": None}

    def fetch(region):
        if state["fail"]:
            raise state["fail"]
        return SOURCES

    catalog = make(fetch, clock)
    catalog.get_source_ids("US")
    clock.now = 500                                   # TTL истёк, stale ещё действует

    state["fail"] = StreamingError("down", "server", retryable=True)
    assert "netflix" in catalog.get_source_ids("US")  # отдали устаревший кэш

    state["fail"] = StreamingError("bad key", "auth")
    with pytest.raises(StreamingError):
        catalog.get_source_ids("US")                  # ошибку авторизации не маскируем


def test_alias_conflict_is_rejected():
    with pytest.raises(ValueError):
        PlatformCatalog(lambda r: [], {"a": ["Same"], "b": ["same"]})
