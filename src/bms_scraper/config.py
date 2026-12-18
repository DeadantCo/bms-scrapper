"""Settings and fixed scraper configuration."""

from dataclasses import dataclass
from datetime import timedelta
from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

@dataclass(frozen=True)
class City:
    slug: str  # as in https://in.bookmyshow.com/explore/events-{slug}
    region_code: str  # BookMyShow region code (GET /api/explore/v1/discover/regions)

    @property
    def listing_url(self) -> str:
        return f"https://in.bookmyshow.com/explore/events-{self.slug}?categories=comedy-shows"


# The JSON API behind the explore pages (found in BookMyShow's web app, Dec 2026).
DISCOVERY_BASE_URL = "https://in.bookmyshow.com/api/explore/v1/discover"
DISCOVERY_HEADERS = {"x-app-code": "WEB", "x-platform-code": "DESKTOP-WEB", "x-bms-id": "1"}
CATEGORY = "comedy-shows"

CITIES: tuple[City, ...] = (
    City("national-capital-region-ncr", "NCR"),
    City("mumbai", "MUMBAI"),
    City("bengaluru", "BANG"),
    City("hyderabad", "HYD"),
)

# A known event gets its "final" snapshot when an occurrence starts within this window.
FINAL_WINDOW = timedelta(hours=24)

_SCHEME_PREFIXES = ("postgresql+psycopg://", "postgresql://", "postgres://")


def normalize_database_url(url: str) -> str:
    """Rewrite postgres:// and postgresql:// (Railway's forms) to the psycopg 3 driver scheme."""
    for prefix in _SCHEME_PREFIXES:
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    proxy_url: str | None = None  # optional HTTP proxy, e.g. residential IPs if BookMyShow blocks the host
    request_interval_seconds: float = 1.0
    max_listing_pages: int = 50  # per city; a listing page holds 32 events
    max_events: int | None = None

    @field_validator("database_url")
    @classmethod
    def _normalize_database_url(cls, value: str) -> str:
        return normalize_database_url(value)

    @field_validator("max_events", "proxy_url", mode="before")
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        # `.env.example` and Railway can leave optional variables set but empty.
        return None if value == "" else value


@lru_cache
def get_settings() -> Settings:
    return Settings()
