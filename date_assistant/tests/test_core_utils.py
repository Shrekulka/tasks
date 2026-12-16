# tests/test_core_utils.py

import pytest

from interfaces.streaming import StreamingError, StreamingInterface
from utils.platforms import load_platform_aliases, normalize_platforms
from utils.retry import RetryPolicy, get_retry_after, is_transient_error, retry_call


def test_normalize_platforms_dedupes_and_cleans():
    assert normalize_platforms([" Netflix", "netflix", "", None, 5, "HBO "]) == ["netflix", "hbo"]
    assert normalize_platforms(None) == []


def test_aliases_contain_amazon_prime_name_used_by_watchmode():
    assert "Amazon Prime" in load_platform_aliases()["prime"]


def test_aliases_are_returned_as_independent_copies():
    load_platform_aliases()["netflix"].append("X")
    assert "X" not in load_platform_aliases()["netflix"]


def test_streaming_interface_requires_find_show():
    class Broken(StreamingInterface):
        pass

    with pytest.raises(TypeError):
        Broken()


def test_fatal_streaming_errors():
    assert StreamingError("x", "auth").fatal
    assert StreamingError("x", "quota").fatal
    assert not StreamingError("x", "timeout", retryable=True).fatal


@pytest.mark.parametrize("kwargs", [{"max_attempts": 0}, {"base_delay": -1}, {"base_delay": 5, "max_delay": 1}])
def test_retry_policy_validates(kwargs):
    with pytest.raises(ValueError):
        RetryPolicy(**kwargs)


def test_retry_call_retries_then_succeeds():
    calls, sleeps = [], []

    def op():
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionError("boom")
        return "ok"

    result = retry_call(op, retryable=lambda e: isinstance(e, ConnectionError),
                        policy=RetryPolicy(3, 1.0, 5.0), sleeper=sleeps.append)
    assert result == "ok" and len(calls) == 3 and len(sleeps) == 2


def test_retry_call_does_not_retry_non_retryable():
    calls = []

    def op():
        calls.append(1)
        raise ValueError("bad")

    with pytest.raises(ValueError):
        retry_call(op, retryable=lambda e: False, sleeper=lambda d: None)
    assert len(calls) == 1


def test_retry_call_gives_up_after_max_attempts():
    calls = []

    def op():
        calls.append(1)
        raise ConnectionError

    with pytest.raises(ConnectionError):
        retry_call(op, retryable=lambda e: True, policy=RetryPolicy(2, 0, 0), sleeper=lambda d: None)
    assert len(calls) == 2


def test_retry_after_from_own_attribute_is_capped_by_max_delay():
    sleeps = []
    attempts = []

    def op():
        attempts.append(1)
        if len(attempts) == 1:
            raise StreamingError("slow down", "quota", retryable=True, retry_after=99)
        return "ok"

    retry_call(op, retryable=lambda e: e.retryable, policy=RetryPolicy(2, 1, 7), sleeper=sleeps.append)
    assert sleeps == [7]


def test_get_retry_after_parses_header():
    class Resp:
        headers = {"Retry-After": "3"}

    class Err(Exception):
        response = Resp()

    assert get_retry_after(Err()) == 3.0
    assert get_retry_after(Exception()) is None


def test_is_transient_error_by_status_and_type():
    class Http(Exception):
        def __init__(self, status):
            self.status_code = status

    assert is_transient_error(Http(429)) and is_transient_error(Http(503))
    assert not is_transient_error(Http(401)) and not is_transient_error(Http(404))
    assert is_transient_error(TimeoutError(), (TimeoutError,))
