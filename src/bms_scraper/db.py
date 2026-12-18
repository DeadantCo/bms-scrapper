"""Postgres models and repository functions."""

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Engine,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    Text,
    case,
    create_engine,
    func,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from bms_scraper.decide import KnownOccurrence, LoadState
from bms_scraper.records import EventRecord


class Base(DeclarativeBase):
    pass


class ScrapeRun(Base):
    __tablename__ = "scrape_run"
    __table_args__ = (
        CheckConstraint("status IN ('running', 'succeeded', 'failed')", name="ck_scrape_run_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(Text)
    urls_found: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    urls_scraped: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    urls_skipped: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    urls_failed: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    urls_no_data: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    error: Mapped[str | None] = mapped_column(Text)


class EventSnapshot(Base):
    __tablename__ = "event_snapshot"
    __table_args__ = (
        CheckConstraint("load_state IN ('initial', 'final')", name="ck_event_snapshot_load_state"),
        Index("ix_event_snapshot_event_url_start_at", "event_url", "start_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("scrape_run.id"))
    event_url: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    door_time: Mapped[str | None] = mapped_column(Text)
    start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    event_status: Mapped[str | None] = mapped_column(Text)
    venue_name: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(Text)
    country: Mapped[str | None] = mapped_column(Text)
    performers: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"))
    raw_location: Mapped[Any | None] = mapped_column(JSONB)
    raw_offers: Mapped[Any | None] = mapped_column(JSONB)
    raw_performers: Mapped[Any | None] = mapped_column(JSONB)
    load_state: Mapped[str] = mapped_column(Text)
    scraped_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class TicketOfferRow(Base):
    __tablename__ = "ticket_offer"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("event_snapshot.id", ondelete="CASCADE")
    )
    ticket_type: Mapped[str | None] = mapped_column(Text)
    price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    currency: Mapped[str | None] = mapped_column(Text)
    inventory: Mapped[int | None] = mapped_column(Integer)
    availability: Mapped[str | None] = mapped_column(Text)


def make_engine(database_url: str) -> Engine:
    return create_engine(database_url, pool_pre_ping=True)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)


def start_run(session: Session, now: datetime) -> int:
    run = ScrapeRun(started_at=now, status="running")
    session.add(run)
    session.flush()
    return run.id


def finish_run(
    session: Session,
    run_id: int,
    *,
    status: str,
    now: datetime,
    urls_found: int,
    urls_scraped: int,
    urls_skipped: int,
    urls_failed: int,
    urls_no_data: int = 0,
    error: str | None = None,
) -> None:
    run = session.get(ScrapeRun, run_id)
    run.status = status
    run.finished_at = now
    run.urls_found = urls_found
    run.urls_scraped = urls_scraped
    run.urls_skipped = urls_skipped
    run.urls_failed = urls_failed
    run.urls_no_data = urls_no_data
    run.error = error
    session.flush()


def load_known(session: Session) -> dict[str, list[KnownOccurrence]]:
    """One KnownOccurrence per distinct (event_url, start_at) already stored."""
    has_final = func.bool_or(case((EventSnapshot.load_state == "final", True), else_=False))
    rows = session.execute(
        select(EventSnapshot.event_url, EventSnapshot.start_at, has_final).group_by(
            EventSnapshot.event_url, EventSnapshot.start_at
        )
    )
    known: dict[str, list[KnownOccurrence]] = defaultdict(list)
    for event_url, start_at, final in rows:
        known[event_url].append(KnownOccurrence(start_at=start_at, has_final=bool(final)))
    return dict(known)


def save_snapshots(
    session: Session,
    run_id: int,
    records: Sequence[EventRecord],
    load_state: LoadState,
    now: datetime,
) -> int:
    """Add one snapshot per record, with its ticket offers. The caller commits."""
    for record in records:
        snapshot = EventSnapshot(
            run_id=run_id,
            event_url=record.event_url,
            name=record.name,
            description=record.description,
            door_time=record.door_time,
            start_at=record.start_at,
            end_at=record.end_at,
            event_status=record.event_status,
            venue_name=record.venue_name,
            city=record.city,
            country=record.country,
            performers=list(record.performers),
            raw_location=record.raw_location,
            raw_offers=record.raw_offers,
            raw_performers=record.raw_performers,
            load_state=load_state,
            scraped_at=now,
        )
        session.add(snapshot)
        session.flush()
        session.add_all(
            TicketOfferRow(
                snapshot_id=snapshot.id,
                ticket_type=offer.ticket_type,
                price=offer.price,
                currency=offer.currency,
                inventory=offer.inventory,
                availability=offer.availability,
            )
            for offer in record.offers
        )
    session.flush()
    return len(records)
