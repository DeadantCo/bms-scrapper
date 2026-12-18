"""Decide whether an event URL gets an initial snapshot, a final snapshot, or is skipped. Pure."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from bms_scraper.config import FINAL_WINDOW

LoadState = Literal["initial", "final"]


@dataclass(frozen=True)
class KnownOccurrence:
    start_at: datetime | None
    has_final: bool


def decide_load_state(
    url: str,
    known: Mapping[str, Sequence[KnownOccurrence]],
    now: datetime,
    window: timedelta = FINAL_WINDOW,
) -> LoadState | None:
    """None means skip.

    - URL never seen → "initial".
    - An occurrence with now < start_at <= now + window and no final snapshot yet → "final".
    - Anything else → None.
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if url not in known:
        return "initial"
    for occurrence in known[url]:
        if in_final_window(occurrence.start_at, now, window) and not occurrence.has_final:
            return "final"
    return None


def in_final_window(start_at: datetime | None, now: datetime, window: timedelta = FINAL_WINDOW) -> bool:
    return start_at is not None and now < start_at <= now + window
