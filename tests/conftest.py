"""Database fixtures. DB tests are skipped when TEST_DATABASE_URL is not set (env or .env)."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import text

from bms_scraper.config import normalize_database_url
from bms_scraper.db import make_engine, make_session_factory

ROOT = Path(__file__).resolve().parent.parent


class _TestSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")
    test_database_url: str | None = None


def alembic_config(database_url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes["dburl"] = database_url
    return cfg


@pytest.fixture(scope="session")
def db_engine():
    url = _TestSettings().test_database_url
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    engine = make_engine(normalize_database_url(url))
    # Start every session from an empty schema, then build it with the real migrations.
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    command.upgrade(alembic_config(normalize_database_url(url)), "head")
    yield engine
    engine.dispose()


@pytest.fixture
def db_session_factory(db_engine):
    factory = make_session_factory(db_engine)
    yield factory
    with db_engine.begin() as conn:
        conn.execute(text("TRUNCATE scrape_run, event_snapshot, ticket_offer RESTART IDENTITY CASCADE"))


@pytest.fixture
def db_session(db_session_factory):
    session = db_session_factory()
    yield session
    session.rollback()
    session.close()
