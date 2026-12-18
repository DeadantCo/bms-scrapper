"""Test-only builders."""

from datetime import datetime
from decimal import Decimal

from bms_scraper.records import EventRecord, TicketOffer


def make_offer(ticket_type="Gold", price="499", inventory=100, currency="INR", availability=None) -> TicketOffer:
    return TicketOffer(
        ticket_type=ticket_type,
        price=Decimal(price) if price is not None else None,
        currency=currency,
        inventory=inventory,
        availability=availability,
    )


def make_record(url: str, start_at: datetime | None, offers=None, name="Test Comic Live") -> EventRecord:
    offers = [make_offer()] if offers is None else offers
    return EventRecord(
        event_url=url,
        name=name,
        description="desc",
        door_time="19:30",
        start_at=start_at,
        end_at=None,
        event_status="https://schema.org/EventScheduled",
        venue_name="Test Auditorium",
        city="Mumbai",
        country="IN",
        performers=["Test Comic"],
        offers=offers,
        raw_location=[{"name": "Test Auditorium"}],
        raw_offers=[{"name": o.ticket_type} for o in offers],
        raw_performers=[{"name": "Test Comic"}],
    )
