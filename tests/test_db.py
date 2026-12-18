from datetime import UTC, datetime, timedelta

import pytest
from helpers import make_offer, make_record
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from bms_scraper.db import (
    EventSnapshot,
    ScrapeRun,
    TicketOfferRow,
    finish_run,
    load_known,
    save_snapshots,
    start_run,
)
from bms_scraper.decide import KnownOccurrence

NOW = datetime(2026, 12, 18, 3, 30, tzinfo=UTC)
URL = "https://in.bookmyshow.com/events/test-comic-live/ET00000001"


def test_migration_creates_tables(db_session, db_engine):
    tables = set(inspect(db_engine).get_table_names())
    assert {"scrape_run", "event_snapshot", "ticket_offer"} <= tables

    run_id = db_session.execute(
        text("INSERT INTO scrape_run (started_at, status) VALUES (now(), 'running') RETURNING id")
    ).scalar_one()
    with pytest.raises(IntegrityError):
        db_session.execute(
            text(
                "INSERT INTO event_snapshot (run_id, event_url, name, load_state, scraped_at) "
                "VALUES (:run_id, 'u', 'n', 'bogus', now())"
            ),
            {"run_id": run_id},
        )



def test_save_and_load_known(db_session):
    first, second = NOW + timedelta(days=1), NOW + timedelta(days=2)
    run_id = start_run(db_session, NOW)
    saved = save_snapshots(db_session, run_id, [make_record(URL, first), make_record(URL, second)], "initial", NOW)
    save_snapshots(db_session, run_id, [make_record(URL, first)], "final", NOW + timedelta(hours=1))
    db_session.commit()

    assert saved == 2
    known = load_known(db_session)
    assert set(known) == {URL}
    assert sorted(known[URL], key=lambda o: o.start_at) == [
        KnownOccurrence(first, True),
        KnownOccurrence(second, False),
    ]


def test_save_snapshots_writes_fields_and_offers(db_session):
    run_id = start_run(db_session, NOW)
    record = make_record(URL, NOW, offers=[make_offer("Gold", "499.50", 120), make_offer("Free", None, None)])
    save_snapshots(db_session, run_id, [record], "initial", NOW)
    db_session.commit()

    snapshot = db_session.query(EventSnapshot).one()
    assert (snapshot.run_id, snapshot.load_state, snapshot.scraped_at) == (run_id, "initial", NOW)
    assert snapshot.performers == ["Test Comic"]
    assert snapshot.raw_performers == [{"name": "Test Comic"}]
    assert snapshot.start_at == NOW
    offers = db_session.query(TicketOfferRow).order_by(TicketOfferRow.id).all()
    assert [(o.ticket_type, o.price, o.inventory) for o in offers] == [
        ("Gold", make_offer(price="499.50").price, 120),
        ("Free", None, None),
    ]


def test_run_bookkeeping(db_session):
    run_id = start_run(db_session, NOW)
    db_session.commit()
    assert db_session.get(ScrapeRun, run_id).status == "running"

    finish_run(
        db_session, run_id, status="succeeded", now=NOW + timedelta(minutes=5),
        urls_found=10, urls_scraped=6, urls_skipped=2, urls_failed=2,
    )
    db_session.commit()
    db_session.expire_all()
    row = db_session.get(ScrapeRun, run_id)
    assert (row.status, row.urls_found, row.urls_scraped, row.urls_skipped, row.urls_failed) == (
        "succeeded", 10, 6, 2, 2,
    )
    assert row.finished_at == NOW + timedelta(minutes=5)
    assert row.error is None


def test_save_snapshots_stores_availability(db_session):
    run_id = start_run(db_session, NOW)
    record = make_record(URL, NOW, offers=[make_offer("Gold", "1299.00", None, availability="SoldOut")])
    save_snapshots(db_session, run_id, [record], "initial", NOW)
    db_session.commit()
    offer = db_session.query(TicketOfferRow).one()
    assert (offer.availability, offer.inventory) == ("SoldOut", None)


def test_finish_run_stores_no_data_count(db_session):
    run_id = start_run(db_session, NOW)
    finish_run(
        db_session, run_id, status="succeeded", now=NOW,
        urls_found=10, urls_scraped=6, urls_skipped=1, urls_failed=0, urls_no_data=3,
    )
    db_session.commit()
    db_session.expire_all()
    assert db_session.get(ScrapeRun, run_id).urls_no_data == 3
