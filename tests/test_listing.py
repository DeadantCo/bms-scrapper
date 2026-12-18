import json
from pathlib import Path

import httpx
import pytest

from bms_scraper.config import City
from bms_scraper.http import FetchError, PoliteClient
from bms_scraper.listing import DiscoveryPage, canonical_event_url, list_city_events, parse_discovery_page

FIXTURES = Path(__file__).parent / "fixtures"
HYDERABAD = City("hyderabad", "HYD")
API_URL = "https://in.bookmyshow.com/api/explore/v1/discover/events-hyderabad"
PAGE1_URLS = [
    "https://in.bookmyshow.com/events/stupid-philosophy-ft-anand-rathnam/ET00485136",
    "https://in.bookmyshow.com/events/chirag-panjwani-live/ET00420747",
    "https://in.bookmyshow.com/events/gaurav-kapoor-live-bengaluru/ET00331714",
]
LAST_URLS = [
    "https://in.bookmyshow.com/events/corporate-janta-party/etoxy4numw",
    "https://in.bookmyshow.com/events/am-i-audible/et7g3ukiy9",
]


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


def client_serving(responses, requests: list) -> PoliteClient:
    """Serves `responses` in order; the last one repeats."""
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        return item if isinstance(item, httpx.Response) else httpx.Response(200, json=item)

    return PoliteClient(
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        min_interval_seconds=0,
        sleep=lambda s: None,
    )


def test_parse_discovery_page():
    page = parse_discovery_page(fixture("discovery_page1.json"))
    assert page == DiscoveryPage(urls=PAGE1_URLS, scroll_id="0d1ed00d-3b45-4882-90a9-13c8a1db9151", page_id="1")
    last = parse_discovery_page(fixture("discovery_last.json"))
    assert last.urls == LAST_URLS
    assert last.page_id is None


def test_parse_accepts_data_wrapper():
    payload = fixture("discovery_page1.json")
    assert parse_discovery_page({"data": payload}) == parse_discovery_page(payload)


def test_parse_skips_cards_without_event_links():
    payload = {"listings": [{"cards": [{"ctaUrl": "https://in.bookmyshow.com/explore/home"}, {"id": "ad"},
                                       {"ctaUrl": PAGE1_URLS[0] + "?src=x"}, {"ctaUrl": PAGE1_URLS[0]}]}]}
    assert parse_discovery_page(payload).urls == [PAGE1_URLS[0]]


def test_list_city_events_pages_until_last():
    requests = []
    client = client_serving([fixture("discovery_page1.json"), fixture("discovery_last.json")], requests)
    assert list_city_events(client, HYDERABAD) == set(PAGE1_URLS + LAST_URLS)
    assert len(requests) == 2
    first, second = requests
    assert str(first.url).split("?")[0] == API_URL
    assert first.url.params["region"] == "HYD"
    assert first.url.params["categories"] == "comedy-shows"
    assert first.url.params["embedded"] == "true"
    assert "scrollId" not in first.url.params
    assert first.headers["x-app-code"] == "WEB"
    assert first.headers["x-platform-code"] == "DESKTOP-WEB"
    assert first.headers["x-region-code"] == "HYD"
    assert second.url.params["scrollId"] == "0d1ed00d-3b45-4882-90a9-13c8a1db9151"
    assert second.url.params["pageId"] == "1"


def test_list_city_events_stops_when_no_new_urls():
    requests = []
    client = client_serving([fixture("discovery_page1.json")], requests)  # same page forever
    assert list_city_events(client, HYDERABAD) == set(PAGE1_URLS)
    assert len(requests) == 2


def test_list_city_events_max_pages():
    requests = []
    client = client_serving([fixture("discovery_page1.json"), fixture("discovery_last.json")], requests)
    assert list_city_events(client, HYDERABAD, max_pages=1) == set(PAGE1_URLS)
    assert len(requests) == 1


def test_later_page_failure_keeps_earlier_urls():
    requests = []
    client = client_serving([fixture("discovery_page1.json"), httpx.Response(500)], requests)
    assert list_city_events(client, HYDERABAD) == set(PAGE1_URLS)


def test_challenge_page_on_first_page_raises():
    client = client_serving([httpx.Response(200, text="<html>Attention Required! | Cloudflare</html>")], [])
    with pytest.raises(FetchError):
        list_city_events(client, HYDERABAD)


def test_canonicalizes_duplicates():
    hrefs = [
        "https://in.bookmyshow.com/events/x/ET001?src=a",
        "https://in.bookmyshow.com/events/x/ET001/",
        "/events/x/ET001#top",
    ]
    assert {canonical_event_url(h) for h in hrefs} == {"https://in.bookmyshow.com/events/x/ET001"}


@pytest.mark.parametrize(
    "href",
    [
        "https://in.bookmyshow.com/explore/events-mumbai",
        "https://example.com/events/x/ET1",
        "mailto:help@example.com",
        "https://in.bookmyshow.com/events/",
        "",
    ],
)
def test_non_event_links_rejected(href):
    assert canonical_event_url(href) is None


@pytest.mark.parametrize("payload", [None, [], "x", 3])
def test_non_object_payload_is_fetch_error(payload):
    with pytest.raises(FetchError):
        parse_discovery_page(payload)


def test_non_object_later_page_keeps_earlier_urls():
    client = client_serving([fixture("discovery_page1.json"), []], [])
    assert list_city_events(client, HYDERABAD) == set(PAGE1_URLS)
