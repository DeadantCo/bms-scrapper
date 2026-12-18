import json

from bms_scraper.config import CITIES, City
from bms_scraper.http import FetchError
from bms_scraper.probe import probe

MUMBAI = City("mumbai", "MUMBAI")
A = "https://in.bookmyshow.com/events/a/ET1"
B = "https://in.bookmyshow.com/events/b/ET2"
EVENT = '<script type="application/ld+json">' + json.dumps(
    {"@type": "ComedyEvent", "name": "X", "startDate": "2026-12-20T20:00:00+05:30",
     "offers": {"@type": "AggregateOffer", "offers": [{"name": "Gold", "price": "499"}]}}
) + "</script>"


class FakeSource:
    def __init__(self, listing, pages):
        self.listing, self.pages, self.fetched = listing, pages, []

    def list_event_urls(self, city):
        if isinstance(self.listing, Exception):
            raise self.listing
        return set(self.listing)

    def fetch_event_page(self, url):
        self.fetched.append(url)
        page = self.pages[url]
        if isinstance(page, Exception):
            raise page
        return page


def test_default_city_is_mumbai():
    assert CITIES[1] == MUMBAI


def test_probe_ok(capsys):
    assert probe(FakeSource({A, B}, {A: EVENT, B: EVENT}), MUMBAI) is True
    out = capsys.readouterr().out
    assert "listing mumbai: OK 2 urls" in out
    assert "OK 1 occurrences, 1 offers" in out


def test_probe_listing_blocked(capsys):
    source = FakeSource(FetchError("GET … failed: HTTP 403: Attention Required"), {})
    assert probe(source, MUMBAI) is False
    assert "listing mumbai: FAIL" in capsys.readouterr().out
    assert source.fetched == []


def test_probe_empty_listing_fails(capsys):
    assert probe(FakeSource(set(), {}), MUMBAI) is False
    assert "FAIL no event urls" in capsys.readouterr().out


def test_probe_skips_no_data_pages(capsys):
    source = FakeSource({A, B}, {A: "<html></html>", B: EVENT})
    assert probe(source, MUMBAI) is True
    out = capsys.readouterr().out
    assert f"event {A}: NO_DATA" in out
    assert f"event {B}: OK" in out


def test_probe_event_fetch_failure(capsys):
    assert probe(FakeSource({A}, {A: FetchError("HTTP 403")}), MUMBAI) is False
    assert f"event {A}: FAIL" in capsys.readouterr().out
