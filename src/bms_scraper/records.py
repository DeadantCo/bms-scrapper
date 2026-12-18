"""Plain records passed between the parser, the decision logic and the database."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class TicketOffer:
    ticket_type: str | None
    price: Decimal | None
    currency: str | None
    inventory: int | None  # tickets left; BookMyShow stopped publishing this (Dec 2026)
    availability: str | None = None  # "InStock", "SoldOut", ... (schema.org ItemAvailability)


@dataclass(frozen=True)
class EventRecord:
    """One occurrence (one JSON-LD Event item) of an event page."""

    event_url: str
    name: str
    description: str | None
    door_time: str | None
    start_at: datetime | None
    end_at: datetime | None
    event_status: str | None
    venue_name: str | None
    city: str | None
    country: str | None
    performers: list[str]
    offers: list[TicketOffer]
    raw_location: Any
    raw_offers: Any
    raw_performers: Any
