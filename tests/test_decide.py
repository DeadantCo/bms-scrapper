from datetime import UTC, datetime, timedelta, timezone

import pytest

from bms_scraper.decide import KnownOccurrence, decide_load_state

URL = "https://in.bookmyshow.com/events/x/ET001"
NOW = datetime(2026, 12, 18, 3, 30, tzinfo=UTC)


def known(*occurrences: KnownOccurrence) -> dict:
    return {URL: list(occurrences)}


def test_unknown_url_is_initial():
    assert decide_load_state(URL, {}, NOW) == "initial"


def test_known_within_window_is_final():
    assert decide_load_state(URL, known(KnownOccurrence(NOW + timedelta(hours=23), False)), NOW) == "final"


def test_known_within_window_already_final_skips():
    assert decide_load_state(URL, known(KnownOccurrence(NOW + timedelta(hours=23), True)), NOW) is None


def test_known_outside_window_skips():
    assert decide_load_state(URL, known(KnownOccurrence(NOW + timedelta(hours=25), False)), NOW) is None


def test_past_only_skips():
    assert decide_load_state(URL, known(KnownOccurrence(NOW - timedelta(hours=1), False)), NOW) is None


def test_boundary_exactly_24h_is_final():
    assert decide_load_state(URL, known(KnownOccurrence(NOW + timedelta(hours=24), False)), NOW) == "final"


def test_starting_exactly_now_is_not_upcoming():
    assert decide_load_state(URL, known(KnownOccurrence(NOW, False)), NOW) is None


def test_null_start_ignored():
    assert decide_load_state(URL, known(KnownOccurrence(None, False)), NOW) is None


def test_one_pending_occurrence_among_others_is_final():
    occurrences = known(
        KnownOccurrence(NOW - timedelta(days=1), True),
        KnownOccurrence(NOW + timedelta(hours=5), True),
        KnownOccurrence(NOW + timedelta(hours=20), False),
        KnownOccurrence(NOW + timedelta(days=3), False),
    )
    assert decide_load_state(URL, occurrences, NOW) == "final"


def test_non_utc_now_compared_as_instant():
    ist_now = NOW.astimezone(timezone(timedelta(hours=5, minutes=30)))
    assert decide_load_state(URL, known(KnownOccurrence(NOW + timedelta(hours=23), False)), ist_now) == "final"


def test_naive_now_rejected():
    with pytest.raises(ValueError):
        decide_load_state(URL, {}, datetime(2026, 12, 18, 3, 30))
