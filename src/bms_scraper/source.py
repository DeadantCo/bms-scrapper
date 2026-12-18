"""Where event URLs and event pages come from: BookMyShow over plain HTTP."""

from typing import Protocol

from bms_scraper.config import City
from bms_scraper.http import FetchError, PoliteClient
from bms_scraper.listing import list_city_events


# Text that appears on Cloudflare block/challenge pages but not on ordinary BookMyShow pages.
# ("challenge-platform" is NOT one: Cloudflare injects that script into every normal page.)
CHALLENGE_MARKERS = ("Attention Required! | Cloudflare", "<title>Just a moment", "_cf_chl_opt", "cf-error-details")


class Source(Protocol):
    def list_event_urls(self, city: City) -> set[str]: ...  # raises FetchError

    def fetch_event_page(self, url: str) -> str: ...  # raises FetchError


class BmsSource:
    def __init__(self, client: PoliteClient, *, max_listing_pages: int = 50) -> None:
        self._client = client
        self._max_listing_pages = max_listing_pages

    def list_event_urls(self, city: City) -> set[str]:
        return list_city_events(self._client, city, max_pages=self._max_listing_pages)

    def fetch_event_page(self, url: str) -> str:
        body = self._client.get_text(url)
        if any(marker in body for marker in CHALLENGE_MARKERS):
            # Served with HTTP 200 it would otherwise parse as "no event data" and hide a block.
            raise FetchError(f"{url} returned a Cloudflare challenge page (blocked?)")
        return body
