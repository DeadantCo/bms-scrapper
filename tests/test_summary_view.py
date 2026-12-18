from datetime import UTC, datetime, timedelta
from decimal import Decimal

from helpers import make_offer, make_record
from sqlalchemy import text

from bms_scraper.db import save_snapshots, start_run

NOW = datetime(2026, 12, 18, 3, 30, tzinfo=UTC)
URL = "https://in.bookmyshow.com/events/test-comic-live/ET00000001"
SHOW = NOW + timedelta(hours=12)


def summary_rows(session):
    return session.execute(text("SELECT * FROM event_ticket_summary ORDER BY event_url, start_at, ticket_type")).mappings().all()


def save(session, inventory, price, load_state, scraped_at, ticket_type="Gold"):
    run_id = start_run(session, scraped_at)
    record = make_record(URL, SHOW, offers=[make_offer(ticket_type, price, inventory)])
    save_snapshots(session, run_id, [record], load_state, scraped_at)
    session.commit()


def test_summary_numeric_minmax(db_session):
    save(db_session, 100, "1000", "initial", NOW)
    save(db_session, 9, "999", "final", NOW + timedelta(hours=1))

    (row,) = summary_rows(db_session)
    # Comparing as strings (as the original Snowflake job did) would make "9" > "100".
    assert (row["min_inventory"], row["max_inventory"]) == (9, 100)
    assert (row["min_price"], row["max_price"]) == (Decimal("999"), Decimal("1000"))


def test_summary_latest_snapshot_only(db_session):
    save(db_session, 100, "499", "initial", NOW)
    save(db_session, 40, "599", "final", NOW + timedelta(hours=1))

    (row,) = summary_rows(db_session)
    assert row["ticket_inventory"] == 40
    assert row["ticket_price"] == Decimal("599")
    assert row["scraped_at"] == NOW + timedelta(hours=1)
    assert row["initial_scraped_at"] == NOW
    assert row["final_scraped_at"] == NOW + timedelta(hours=1)
    assert row["performers"] == ["Test Comic"]
    assert row["city"] == "Mumbai"


def test_summary_one_row_per_ticket_type(db_session):
    run_id = start_run(db_session, NOW)
    record = make_record(URL, SHOW, offers=[make_offer("Gold", "499", 10), make_offer("Silver", "299", 20)])
    save_snapshots(db_session, run_id, [record], "initial", NOW)
    db_session.commit()

    rows = summary_rows(db_session)
    assert [(r["ticket_type"], r["min_inventory"]) for r in rows] == [("Gold", 10), ("Silver", 20)]
    assert rows[0]["final_scraped_at"] is None


def test_summary_keeps_event_without_offers(db_session):
    run_id = start_run(db_session, NOW)
    save_snapshots(db_session, run_id, [make_record(URL, SHOW, offers=[])], "initial", NOW)
    db_session.commit()

    (row,) = summary_rows(db_session)
    assert row["ticket_type"] is None and row["min_price"] is None


def test_summary_exposes_availability(db_session):
    for availability, at in (("InStock", NOW), ("SoldOut", NOW + timedelta(hours=1))):
        run_id = start_run(db_session, at)
        record = make_record(URL, SHOW, offers=[make_offer("Gold", "499", None, availability=availability)])
        save_snapshots(db_session, run_id, [record], "initial", at)
        db_session.commit()

    (row,) = summary_rows(db_session)
    assert row["ticket_availability"] == "SoldOut"
