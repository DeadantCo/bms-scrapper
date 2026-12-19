from sqlalchemy import inspect, text

from bms_scraper.migrate import upgrade_database


def _url(engine) -> str:
    return engine.url.render_as_string(hide_password=False)


def test_upgrade_builds_an_empty_database(db_engine):
    with db_engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))

    upgrade_database(_url(db_engine))

    inspector = inspect(db_engine)
    assert {"scrape_run", "event_snapshot", "ticket_offer"} <= set(inspector.get_table_names())
    assert "event_ticket_summary" in inspector.get_view_names()
    with db_engine.connect() as conn:
        assert conn.execute(text("select version_num from alembic_version")).scalar() == "0003"


def test_upgrade_on_a_current_database_changes_nothing(db_engine):
    upgrade_database(_url(db_engine))
    upgrade_database(_url(db_engine))
    with db_engine.connect() as conn:
        assert conn.execute(text("select count(*) from alembic_version")).scalar() == 1
