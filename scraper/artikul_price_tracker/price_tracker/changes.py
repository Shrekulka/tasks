"""Price changes between runs: compare a fresh snapshot with the last known price in the history."""

from __future__ import annotations

from collections import Counter
from typing import Iterable, Mapping

from .models import ProductSnapshot, Status

PreviousPrices = Mapping[tuple[str, str], float]   # (marketplace, article) -> last known price

NEW, DOWN, UP, SAME = "new", "down", "up", "same"


def attach_previous(snapshot: ProductSnapshot, previous: PreviousPrices) -> None:
    """Remember what this product cost the last time it was successfully read."""
    snapshot.previous_price = previous.get((snapshot.marketplace, snapshot.article))


def trend(snapshot: ProductSnapshot) -> str | None:
    """'new' | 'down' | 'up' | 'same', or None when there is no price to talk about."""
    if snapshot.status is not Status.OK or snapshot.price is None:
        return None
    change = snapshot.price_change
    if change is None:
        return NEW
    return SAME if change == 0 else (DOWN if change < 0 else UP)


def _plain(value: float, signed: bool = False) -> str:
    """1000 / 110.5 / +4.2 / -1000 : at most 2 decimals, never an exponent (unlike '{:g}')."""
    return f"{value:{'+' if signed else ''}.2f}".rstrip("0").rstrip(".")


def describe(snapshot: ProductSnapshot) -> str | None:
    """One log line for a price that moved; None when nothing changed (or nothing to compare)."""
    kind = trend(snapshot)
    if kind not in (DOWN, UP):
        return None
    currency = f" {snapshot.currency}" if snapshot.currency else ""
    return (f"PRICE {kind.upper()} {snapshot.article}: {_plain(snapshot.previous_price)} -> "
            f"{_plain(snapshot.price)}{currency} ({_plain(snapshot.price_change, True)}, "
            f"{_plain(snapshot.price_change_percent, True)}%)")


def summarize(snapshots: Iterable[ProductSnapshot]) -> str | None:
    counts = Counter(kind for kind in map(trend, snapshots) if kind)
    if not counts:
        return None
    return (f"Price changes: {counts[DOWN]} down, {counts[UP]} up, "
            f"{counts[SAME]} unchanged, {counts[NEW]} new")
