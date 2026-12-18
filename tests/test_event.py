import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from bms_scraper.event import NoEventData, parse_datetime, parse_events

FIXTURES = Path(__file__).parent / "fixtures"
BASIC_URL = "https://in.bookmyshow.com/events/test-comic-live/ET00000001"
EDGE_URL = "https://in.bookmyshow.com/events/edge-open-mic/ET00000002"


def load(name: str) -> str:
    return (FIXTURES / name).read_text()


def test_parses_only_event_items():
    records = parse_events(load("event_basic.html"), BASIC_URL)
    assert len(records) == 2
    assert all(r.name == "Test Comic Live" for r in records)


def test_basic_fields():
    record = parse_events(load("event_basic.html"), "fallback")[0]
    assert record.event_url == BASIC_URL
    assert record.description == "An evening of stand-up."
    assert record.door_time == "19:30"
    assert record.start_at == datetime(2026, 12, 20, 14, 30, tzinfo=UTC)
    assert record.end_at == datetime(2026, 12, 20, 16, 0, tzinfo=UTC)
    assert record.event_status == "https://schema.org/EventScheduled"
    assert (record.venue_name, record.city, record.country) == ("Test Auditorium", "Mumbai", "IN")
    assert record.performers == ["Test Comic"]
    assert record.raw_offers[0]["name"] == "Gold"
    assert record.raw_location[0]["name"] == "Test Auditorium"
    assert record.raw_performers == [{"@type": "Person", "name": "Test Comic"}]


def test_offers_numeric():
    record = parse_events(load("event_basic.html"), BASIC_URL)[0]
    gold, silver = record.offers
    assert gold.ticket_type == "Gold"
    assert gold.price == Decimal("499")
    assert gold.inventory == 120
    assert gold.currency == "INR"
    assert silver.price == Decimal("299")
    assert silver.inventory == 9


@pytest.mark.parametrize(
    "raw", ["2026-12-20T14:30:00Z", "2026-12-20T20:00:00+05:30", "2026-12-20T20:00:00"]
)
def test_start_at_utc(raw):
    parsed = parse_datetime(raw)
    assert parsed == datetime(2026, 12, 20, 14, 30, tzinfo=UTC)
    assert parsed.utcoffset().total_seconds() == 0


@pytest.mark.parametrize("raw", [None, "", "not a date"])
def test_bad_datetime_is_none(raw):
    assert parse_datetime(raw) is None


def test_edge_fields_null_not_dropped():
    no_offers, free = parse_events(load("event_edge.html"), "fallback")

    assert no_offers.event_url == EDGE_URL  # lowercase `url`
    assert no_offers.offers == []
    assert no_offers.raw_offers is None
    assert no_offers.door_time is None
    assert no_offers.description is None
    assert no_offers.performers == ["Edge Comic"]
    assert (no_offers.venue_name, no_offers.city) == ("Edge Cafe", "Bengaluru")
    assert no_offers.start_at == datetime(2026, 12, 20, 14, 30, tzinfo=UTC)

    assert free.event_url == EDGE_URL  # capitalized `URL`
    assert free.venue_name is None and free.city is None
    assert len(free.offers) == 1
    assert free.offers[0].ticket_type == "General"
    assert free.offers[0].price is None
    assert free.offers[0].inventory is None


def test_url_falls_back_to_event_url():
    html = '<script type="application/ld+json">{"@type": "Event", "name": "X"}</script>'
    assert parse_events(html, "https://in.bookmyshow.com/events/x/ET1")[0].event_url == (
        "https://in.bookmyshow.com/events/x/ET1"
    )


def test_no_jsonld_raises():
    with pytest.raises(NoEventData):
        parse_events("<html></html>", "u")


def test_jsonld_without_event_raises():
    html = '<script type="application/ld+json">{"@type": "BreadcrumbList"}</script>'
    with pytest.raises(NoEventData):
        parse_events(html, "u")


# --- Real BookMyShow pages (trimmed to their JSON-LD; see the comment at the top of each fixture) ---

REAL_SINGLE_URL = "https://in.bookmyshow.com/events/papa-don-t-preach-a-standup-show-by-atul-khatri/et20zis47k"
REAL_MULTI_URL = "https://in.bookmyshow.com/events/halki-halki-fati-by-vikas-kush-sharma/ET00407605"


def test_real_single_page():
    (record,) = parse_events(load("event_real_single.html"), REAL_SINGLE_URL)
    assert record.name == "Papa Don't Preach- A Standup Show by Atul Khatri"
    assert record.start_at == datetime(2026, 12, 19, 14, 30, tzinfo=UTC)  # 20:00 IST
    assert record.door_time == "20:00"
    assert record.venue_name == "Bal Gandharva Rang Mandir: Mumbai"
    assert record.city == "Mumbai"
    assert record.performers == ["Atul Khatri"]
    assert len(record.offers) == 4  # offerCount on the page
    for offer in record.offers:
        assert offer.ticket_type
        assert isinstance(offer.price, Decimal)
        assert offer.currency == "INR"
        assert offer.availability in {"InStock", "SoldOut"}
        assert offer.inventory is None  # no longer published
    assert {o.price for o in record.offers} >= {Decimal("999.00"), Decimal("1299.00")}


def test_real_multi_page():
    records = parse_events(load("event_real_multi.html"), REAL_MULTI_URL)
    assert len(records) == 31
    assert len({r.start_at for r in records}) == 31


def test_real_no_ld_page_raises():
    with pytest.raises(NoEventData):
        parse_events(load("event_real_no_ld.html"), "https://in.bookmyshow.com/events/x/ET00513439")


def jsonld(*items) -> str:
    return "".join(f'<script type="application/ld+json">{json.dumps(item)}</script>' for item in items)


@pytest.mark.parametrize("event_type", ["Event", "ComedyEvent", "MusicEvent", ["Event", "Thing"]])
def test_event_subtypes_accepted(event_type):
    assert len(parse_events(jsonld({"@type": event_type, "name": "X"}), "u")) == 1


def test_non_event_type_rejected():
    with pytest.raises(NoEventData):
        parse_events(jsonld({"@type": "BreadcrumbList"}, {"@type": "EventSeries"}), "u")


def test_aggregate_offer_unwrapped():
    item = {
        "@type": "ComedyEvent",
        "name": "X",
        "offers": {
            "@type": "AggregateOffer",
            "lowPrice": 999,
            "offerCount": 2,
            "offers": [
                {"@type": "Offer", "name": "Gold", "price": "1299.00", "priceCurrency": "INR",
                 "availability": "https://schema.org/SoldOut"},
                {"@type": "Offer", "name": "Silver", "price": "999.00", "priceCurrency": "INR",
                 "availability": "https://schema.org/InStock"},
            ],
        },
    }
    (record,) = parse_events(jsonld(item), "u")
    assert [(o.ticket_type, o.price, o.availability) for o in record.offers] == [
        ("Gold", Decimal("1299.00"), "SoldOut"),
        ("Silver", Decimal("999.00"), "InStock"),
    ]
    assert record.raw_offers["@type"] == "AggregateOffer"


def test_zero_price_and_missing_availability():
    item = {"@type": "Event", "name": "X", "offers": [{"name": "Free entry", "price": "0.00"}]}
    (offer,) = parse_events(jsonld(item), "u")[0].offers
    assert offer.price == Decimal("0.00")
    assert offer.availability is None


def test_raw_control_chars_tolerated():
    html = '<script type="application/ld+json">{"@type": "ComedyEvent", "name": "X", "description": "line one\nline two"}</script>'
    (record,) = parse_events(html, "u")
    assert record.description == "line one\nline two"
