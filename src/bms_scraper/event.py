"""Parse a BookMyShow event page's JSON-LD into EventRecords. Pure: no network, no DB."""

import json
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from bms_scraper.records import EventRecord, TicketOffer

# BookMyShow India lists local times; a time without an offset is read as IST.
DEFAULT_TZ = ZoneInfo("Asia/Kolkata")


class NoEventData(Exception):
    """The page has no JSON-LD Event items (Event or a subtype such as ComedyEvent)."""


def parse_events(html: str, event_url: str) -> list[EventRecord]:
    items = [item for item in _jsonld_items(html) if _is_event_type(item.get("@type"))]
    if not items:
        raise NoEventData(f"no JSON-LD Event items on {event_url}")
    return [_to_record(item, event_url) for item in items]


def parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=DEFAULT_TZ)
    return parsed.astimezone(UTC)


def _jsonld_items(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    items: list[dict] = []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            # strict=False: descriptions can contain raw newlines and tabs.
            data = json.loads(script.string or "", strict=False)
        except json.JSONDecodeError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict):
                items.append(item)
    return items


def _to_record(item: dict, event_url: str) -> EventRecord:
    raw_location = item.get("location")
    place = _first_dict(raw_location)
    address = place.get("address") if place else None
    address = address if isinstance(address, dict) else {}

    raw_performers = item["performers"] if "performers" in item else item.get("performer")
    raw_offers = item.get("offers")

    return EventRecord(
        event_url=item.get("url") or item.get("URL") or event_url,
        name=item.get("name") or "",
        description=item.get("description"),
        door_time=item.get("doorTime") or item.get("doortime"),
        start_at=parse_datetime(item.get("startDate")),
        end_at=parse_datetime(item.get("endDate")),
        event_status=item.get("eventStatus"),
        venue_name=place.get("name") if place else None,
        city=address.get("addressLocality"),
        country=address.get("addressCountry"),
        performers=_performer_names(raw_performers),
        offers=[_to_offer(offer) for offer in _offer_list(raw_offers) if isinstance(offer, dict)],
        raw_location=raw_location,
        raw_offers=raw_offers,
        raw_performers=raw_performers,
    )


def _to_offer(offer: dict) -> TicketOffer:
    return TicketOffer(
        ticket_type=offer.get("name"),
        price=_to_decimal(offer.get("price")),
        currency=offer.get("priceCurrency"),
        inventory=_to_int(offer.get("inventoryLevel")),
        availability=_availability(offer.get("availability")),
    )


def _is_event_type(value: Any) -> bool:
    """schema.org Event or one of its subtypes (ComedyEvent, MusicEvent, ...)."""
    return any(isinstance(t, str) and t.endswith("Event") for t in _as_list(value))


def _offer_list(raw: Any) -> list:
    # BookMyShow wraps the real offers in an AggregateOffer {lowPrice, highPrice, offers: [...]}.
    if isinstance(raw, dict) and "offers" in raw:
        return _as_list(raw["offers"])
    return _as_list(raw)


def _availability(value: Any) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    return value.rstrip("/").rsplit("/", 1)[-1]


def _performer_names(raw: Any) -> list[str]:
    names = []
    for performer in _as_list(raw):
        name = performer.get("name") if isinstance(performer, dict) else performer
        if isinstance(name, str) and name:
            names.append(name)
    return names


def _as_list(value: Any) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _first_dict(value: Any) -> dict | None:
    for entry in _as_list(value):
        if isinstance(entry, dict):
            return entry
    return None


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _to_int(value: Any) -> int | None:
    if isinstance(value, dict):  # schema.org QuantitativeValue
        value = value.get("value")
    number = _to_decimal(value)
    return int(number) if number is not None else None
