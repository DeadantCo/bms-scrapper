import json
from pathlib import Path

import httpx
import pytest

from bms_scraper.config import City
from bms_scraper.http import FetchError, PoliteClient
from bms_scraper.source import BmsSource

FIXTURES = Path(__file__).parent / "fixtures"
HYDERABAD = City("hyderabad", "HYD")


def source_serving(handler, **kwargs) -> BmsSource:
    client = PoliteClient(client=httpx.Client(transport=httpx.MockTransport(handler)), min_interval_seconds=0)
    return BmsSource(client, **kwargs)


def test_list_event_urls_uses_discovery_api():
    requested = []
    page1 = json.loads((FIXTURES / "discovery_page1.json").read_text())

    def handler(request):
        requested.append(request)
        return httpx.Response(200, json=page1)

    urls = source_serving(handler, max_listing_pages=1).list_event_urls(HYDERABAD)
    assert len(urls) == 3
    assert len(requested) == 1
    assert "/api/explore/v1/discover/events-hyderabad" in str(requested[0].url)


def test_fetch_event_page_returns_html():
    url = "https://in.bookmyshow.com/events/x/ET1"
    source = source_serving(lambda request: httpx.Response(200, text="<html>event</html>"))
    assert source.fetch_event_page(url) == "<html>event</html>"


CHALLENGE_PAGES = [
    "<html><head><title>Attention Required! | Cloudflare</title></head><body>blocked</body></html>",
    "<html><head><title>Just a moment...</title></head><body><script>window._cf_chl_opt={}</script></body></html>",
]


@pytest.mark.parametrize("body", CHALLENGE_PAGES)
def test_challenge_page_is_fetch_error(body):
    source = source_serving(lambda request: httpx.Response(200, text=body))
    with pytest.raises(FetchError) as exc_info:
        source.fetch_event_page("https://in.bookmyshow.com/events/x/ET1")
    assert "challenge" in str(exc_info.value)


def test_normal_page_with_cloudflare_script_is_not_a_challenge():
    # Cloudflare injects this script into ordinary BookMyShow pages.
    body = ('<html><head><title>Show | BookMyShow</title></head><body>'
            '<script src="/cdn-cgi/challenge-platform/scripts/jsd/main.js"></script></body></html>')
    source = source_serving(lambda request: httpx.Response(200, text=body))
    assert source.fetch_event_page("https://in.bookmyshow.com/events/x/ET1") == body
