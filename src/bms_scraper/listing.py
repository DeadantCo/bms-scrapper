"""City listings from BookMyShow's discovery API (the JSON behind the explore pages)."""

import logging
from dataclasses import dataclass
from typing import Any
from urllib.parse import urljoin, urlsplit

from bms_scraper.config import CATEGORY, DISCOVERY_BASE_URL, DISCOVERY_HEADERS, City
from bms_scraper.http import FetchError, PoliteClient

BASE_URL = "https://in.bookmyshow.com"
EVENT_HOST = "in.bookmyshow.com"

log = logging.getLogger("bms_scraper")


@dataclass(frozen=True)
class DiscoveryPage:
    urls: list[str]  # canonical event URLs, in card order, de-duplicated
    scroll_id: str | None
    page_id: str | None  # None ⇒ this was the last page


def canonical_event_url(href: str) -> str | None:
    """https://in.bookmyshow.com/events/... with no query, fragment or trailing slash; else None."""
    parts = urlsplit(urljoin(BASE_URL + "/", href.strip()))
    path = parts.path.rstrip("/")
    if parts.scheme not in ("http", "https") or parts.hostname != EVENT_HOST:
        return None
    if not path.startswith("/events/"):
        return None
    return f"https://{EVENT_HOST}{path}"


def parse_discovery_page(payload: Any) -> DiscoveryPage:
    """Raises FetchError if the body is not a JSON object (an error page from a proxy or WAF)."""
    if not isinstance(payload, dict):
        raise FetchError(f"discovery response is not a JSON object: {str(payload)[:80]!r}")
    data = payload["data"] if isinstance(payload.get("data"), dict) else payload
    urls: list[str] = []
    for block in _dicts(data.get("listings")):
        for card in _dicts(block.get("cards")):
            url = canonical_event_url(card.get("ctaUrl") or "")
            if url and url not in urls:
                urls.append(url)
    return DiscoveryPage(urls=urls, scroll_id=_text(data.get("scrollId")), page_id=_text(data.get("pageId")))


def list_city_events(client: PoliteClient, city: City, *, max_pages: int = 50) -> set[str]:
    """Page through the city's comedy listing. A failure on page 1 raises FetchError;
    a failure on a later page keeps what was collected so far."""
    url = f"{DISCOVERY_BASE_URL}/events-{city.slug}"
    headers = {**DISCOVERY_HEADERS, "x-region-code": city.region_code}
    params = {"region": city.region_code, "categories": CATEGORY, "embedded": "true"}
    found: set[str] = set()
    for page_number in range(1, max_pages + 1):
        try:
            page = parse_discovery_page(client.get_json(url, params=params, headers=headers))
        except FetchError:
            if page_number == 1:
                raise
            log.warning("listing %s: page %d failed; keeping %d URLs", city.slug, page_number, len(found))
            break
        new = set(page.urls) - found
        found |= new
        if page.page_id is None or not new:
            break
        params = {**params, "scrollId": page.scroll_id or "", "pageId": page.page_id}
    else:
        log.warning("listing %s: stopped at MAX_LISTING_PAGES=%d", city.slug, max_pages)
    return found


def _dicts(value: Any) -> list[dict]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _text(value: Any) -> str | None:
    return str(value) if value not in (None, "") else None
