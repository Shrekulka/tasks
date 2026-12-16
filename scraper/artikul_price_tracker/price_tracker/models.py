"""Data model shared by scraper, parser and storage."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum


class Status(str, Enum):
    OK = "ok"
    NOT_FOUND = "not_found"
    BLOCKED = "blocked"
    UNREACHABLE = "unreachable"
    ERROR = "error"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class ProductSnapshot:
    """State of one product at one moment. Prices are numbers, not strings."""

    article: str
    marketplace: str
    url: str
    status: Status = Status.ERROR
    sku: str | None = None            # the shop's own product code ("Код" on the page)
    name: str | None = None
    price: float | None = None        # price the customer pays now
    old_price: float | None = None    # price before discount (== price if no discount)
    previous_price: float | None = None   # price at the previous successful run (not stored in the history)
    in_stock: bool | None = None
    currency: str | None = None
    seller: str | None = None
    error: str | None = None
    scraped_at: str = field(default_factory=_now_iso)

    @property
    def discount_percent(self) -> float | None:
        if self.price is None or not self.old_price:
            return None
        return round(max(0.0, (1 - self.price / self.old_price) * 100), 1)

    @property
    def price_change(self) -> float | None:
        """Absolute change since the previous run (negative = cheaper)."""
        if self.price is None or self.previous_price is None:
            return None
        return round(self.price - self.previous_price, 2)

    @property
    def price_change_percent(self) -> float | None:
        change = self.price_change
        if change is None or not self.previous_price:
            return None
        return round(change / self.previous_price * 100, 1)

    def to_record(self) -> dict:
        """Flat, language-independent dict (used for the CSV history)."""
        record = asdict(self)
        record["status"] = self.status.value
        record["discount_percent"] = self.discount_percent
        record["price_change"] = self.price_change
        record["price_change_percent"] = self.price_change_percent
        return record
