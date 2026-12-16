# models/recommendation.py

from dataclasses import dataclass, field
from enum import StrEnum


@dataclass
class InterestProfile:
    topics: list[str] = field(default_factory=list)
    preferred_genres: list[str] = field(default_factory=list)
    lifestyle_tags: list[str] = field(default_factory=list)
    vibe: str = ""
    notes: str = ""

    def to_prompt_text(self) -> str:
        lines = []
        if self.topics:
            lines.append(f"Интересы: {', '.join(self.topics)}")
        if self.preferred_genres:
            lines.append(f"Любимые жанры: {', '.join(self.preferred_genres)}")
        if self.lifestyle_tags:
            lines.append(f"Стиль жизни: {', '.join(self.lifestyle_tags)}")
        if self.vibe:
            lines.append(f"Настроение: {self.vibe}")
        if self.notes:
            lines.append(f"Заметки: {self.notes}")
        return "\n".join(lines)


@dataclass
class ShowRecommendation:
    title: str
    title_ru: str = ""
    year: int | None = None
    genre: str = ""
    description: str = ""
    why_recommended: str = ""
    alternatives: list[str] = field(default_factory=list)


class AvailabilityStatus(StrEnum):
    AVAILABLE = "available"

    NOT_AVAILABLE = "not_available"

    UNKNOWN = "unknown"


@dataclass
class StreamingAvailability:
    title: str

    status: AvailabilityStatus = AvailabilityStatus.UNKNOWN

    available_on: dict[str, str] = field(default_factory=dict)

    not_available_on: list[str] = field(default_factory=list)

    requested_platforms: list[str] = field(default_factory=list)

    checked_platforms: list[str] = field(default_factory=list)

    error_message: str | None = None


@dataclass
class StreamingSearchResult:
    requested_title: str

    status: AvailabilityStatus

    selected_title: str | None = None

    selected_availability: StreamingAvailability | None = None

    attempts: list[StreamingAvailability] = field(default_factory=list)


@dataclass
class FinalRecommendation:
    username: str
    interests: InterestProfile
    show: ShowRecommendation
    streaming: StreamingSearchResult | None = None
    model_name: str = ""
