# tests/test_streaming_service.py

from interfaces.streaming import StreamingInterface
from models.recommendation import (
    AvailabilityStatus,
    ShowRecommendation,
    StreamingAvailability,
)
from services.streaming_service import StreamingService


class UnknownStreamingProvider(StreamingInterface):

    def find_show(
        self,
        title,
        platforms,
        year=None,
    ):

        return StreamingAvailability(
            title=title,
            status=AvailabilityStatus.UNKNOWN,
            requested_platforms=platforms,
            error_message="API unavailable",
        )


def test_api_error_is_not_treated_as_not_available():

    service = StreamingService(
        provider=UnknownStreamingProvider(),
        platforms=["netflix", "hbo"],
    )

    show = ShowRecommendation(
        title="Succession",
        year=2018,
    )

    result = service.find_show_availability(show)

    assert result.status is AvailabilityStatus.UNKNOWN

    assert result.selected_title is None

    assert result.requested_title == "Succession"

# ───────── дополнительные сценарии ─────────

import pytest  # noqa: E402

from interfaces.streaming import StreamingError  # noqa: E402


class ScriptedProvider(StreamingInterface):
    """Возвращает заранее заданный результат на каждое название; фиксирует вызовы."""

    def __init__(self, script):
        self.script = script
        self.calls = []

    def find_show(self, title, platforms, year=None):
        self.calls.append((title, year))
        outcome = self.script[title]
        if isinstance(outcome, Exception):
            raise outcome
        return StreamingAvailability(title=title, status=outcome, available_on={"hbo": "u"} if
                                     outcome is AvailabilityStatus.AVAILABLE else {})


def run(script, alternatives, platforms=("hbo",)):
    provider = ScriptedProvider(script)
    service = StreamingService(provider, list(platforms))
    show = ShowRecommendation(title="Main", year=2020, alternatives=alternatives)
    return provider, service.find_show_availability(show)


def test_falls_back_to_alternative_and_year_only_for_main_title():
    provider, result = run({"Main": AvailabilityStatus.NOT_AVAILABLE, "Alt": AvailabilityStatus.AVAILABLE}, ["Alt"])
    assert result.status is AvailabilityStatus.AVAILABLE and result.selected_title == "Alt"
    assert provider.calls == [("Main", 2020), ("Alt", None)]


def test_all_not_available():
    _, result = run({"Main": AvailabilityStatus.NOT_AVAILABLE, "Alt": AvailabilityStatus.NOT_AVAILABLE}, ["Alt"])
    assert result.status is AvailabilityStatus.NOT_AVAILABLE


def test_fatal_error_stops_further_requests():
    provider, result = run({"Main": StreamingError("bad key", "auth"), "Alt": AvailabilityStatus.AVAILABLE}, ["Alt"])
    assert result.status is AvailabilityStatus.UNKNOWN and provider.calls == [("Main", 2020)]


def test_transient_error_continues_with_alternatives():
    provider, result = run({"Main": StreamingError("t/o", "timeout", retryable=True),
                            "Alt": AvailabilityStatus.AVAILABLE}, ["Alt"])
    assert result.selected_title == "Alt" and len(provider.calls) == 2


def test_duplicate_titles_are_checked_once():
    provider, _ = run({"Main": AvailabilityStatus.NOT_AVAILABLE}, ["main", "MAIN"])
    assert len(provider.calls) == 1


def test_requires_platforms():
    with pytest.raises(ValueError):
        StreamingService(ScriptedProvider({}), ["", "  "])
