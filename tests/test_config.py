import pytest
from pydantic import ValidationError

from bms_scraper.config import CITIES, FINAL_WINDOW, City, Settings, normalize_database_url


@pytest.mark.parametrize(
    "raw",
    ["postgres://u:p@h:5432/d", "postgresql://u:p@h:5432/d", "postgresql+psycopg://u:p@h:5432/d"],
)
def test_normalize_database_url(raw):
    assert normalize_database_url(raw) == "postgresql+psycopg://u:p@h:5432/d"


@pytest.fixture
def clean_env(monkeypatch):
    for name in ("DATABASE_URL", "PROXY_URL", "REQUEST_INTERVAL_SECONDS", "MAX_EVENTS"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_settings_defaults(clean_env):
    clean_env.setenv("DATABASE_URL", "postgres://u:p@h/d")
    s = Settings(_env_file=None)
    assert s.database_url == "postgresql+psycopg://u:p@h/d"
    assert s.proxy_url is None
    assert s.request_interval_seconds == 1.0
    assert s.max_listing_pages == 50
    assert s.max_events is None


@pytest.mark.parametrize("name", ["MAX_EVENTS", "PROXY_URL"])
def test_settings_blank_optional_is_none(clean_env, name):
    clean_env.setenv("DATABASE_URL", "postgres://u:p@h/d")
    clean_env.setenv(name, "")
    s = Settings(_env_file=None)
    assert getattr(s, name.lower()) is None


def test_settings_reads_overrides(clean_env):
    clean_env.setenv("DATABASE_URL", "postgres://u:p@h/d")
    clean_env.setenv("PROXY_URL", "http://u:p@proxy:8080")
    clean_env.setenv("REQUEST_INTERVAL_SECONDS", "2.5")
    clean_env.setenv("MAX_EVENTS", "3")
    s = Settings(_env_file=None)
    assert (s.proxy_url, s.request_interval_seconds, s.max_events) == ("http://u:p@proxy:8080", 2.5, 3)


def test_settings_missing_database_url_fails(clean_env):
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_cities():
    assert [(c.slug, c.region_code) for c in CITIES] == [
        ("national-capital-region-ncr", "NCR"),
        ("mumbai", "MUMBAI"),
        ("bengaluru", "BANG"),
        ("hyderabad", "HYD"),
    ]
    assert City("mumbai", "MUMBAI").listing_url == (
        "https://in.bookmyshow.com/explore/events-mumbai?categories=comedy-shows"
    )


def test_final_window():
    assert FINAL_WINDOW.total_seconds() == 24 * 3600
