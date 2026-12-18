"""Can this machine reach BookMyShow? Run before scheduling the cron on a new host.

    python -m bms_scraper.probe

Needs no database. Exit 0 only if a city listing and an event page both work.
"""

import sys

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from bms_scraper.config import CITIES, City
from bms_scraper.event import NoEventData, parse_events
from bms_scraper.http import FetchError, PoliteClient
from bms_scraper.source import BmsSource, Source

MAX_EVENT_TRIES = 3


class ProbeSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    proxy_url: str | None = None
    request_interval_seconds: float = 1.0

    @field_validator("proxy_url", mode="before")
    @classmethod
    def _blank_is_none(cls, value: object) -> object:
        return None if value == "" else value


def probe(source: Source, city: City = CITIES[1]) -> bool:
    try:
        urls = sorted(source.list_event_urls(city))
    except FetchError as exc:
        print(f"listing {city.slug}: FAIL {exc}")
        return False
    if not urls:
        print(f"listing {city.slug}: FAIL no event urls (blocked, or the API changed?)")
        return False
    print(f"listing {city.slug}: OK {len(urls)} urls")

    for url in urls[:MAX_EVENT_TRIES]:
        try:
            records = parse_events(source.fetch_event_page(url), url)
        except FetchError as exc:
            print(f"event {url}: FAIL {exc}")
            return False
        except NoEventData:
            print(f"event {url}: NO_DATA (trying another)")
            continue
        offers = sum(len(record.offers) for record in records)
        print(f"event {url}: OK {len(records)} occurrences, {offers} offers")
        return True
    print(f"no event data on the first {MAX_EVENT_TRIES} pages")
    return False


def main() -> int:
    settings = ProbeSettings()
    print(f"proxy={'on' if settings.proxy_url else 'off'}")
    client = PoliteClient(proxy_url=settings.proxy_url, min_interval_seconds=settings.request_interval_seconds)
    return 0 if probe(BmsSource(client)) else 1


if __name__ == "__main__":
    sys.exit(main())
