import json
import logging
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from bms_scraper import run as run_module
from bms_scraper.db import EventSnapshot, ScrapeRun
from bms_scraper.config import City
from bms_scraper.http import FetchError
from bms_scraper.run import RunSummary, exit_code_for, main, run

NOW = datetime(2026, 12, 18, 3, 30, tzinfo=UTC)
CITY_A = City("mumbai", "MUMBAI")
CITY_B = City("bengaluru", "BANG")
SOON = "https://in.bookmyshow.com/events/soon-show/ET00000001"
LATER = "https://in.bookmyshow.com/events/later-show/ET00000002"


def event_html(url: str, start: datetime, url_in_jsonld: str | None = None) -> str:
    item = {
        "@type": "Event",
        "name": "Show",
        "URL": url_in_jsonld or url,
        "startDate": start.isoformat(),
        "offers": [{"name": "Gold", "price": "499", "priceCurrency": "INR", "inventoryLevel": "50"}],
    }
    return f'<script type="application/ld+json">{json.dumps([item])}</script>'


class FakeSource:
    """`pages` maps a city slug -> set of event URLs, and an event URL -> html.
    Either value may be an exception to raise. Records the event URLs fetched."""

    def __init__(self, pages: dict):
        self.pages = pages
        self.event_calls: list[str] = []

    def _get(self, key: str):
        value = self.pages[key]
        if isinstance(value, Exception):
            raise value
        return value

    def list_event_urls(self, city: City) -> set[str]:
        return set(self._get(city.slug))

    def fetch_event_page(self, url: str) -> str:
        self.event_calls.append(url)
        return self._get(url)


def standard_pages() -> dict:
    return {
        CITY_A.slug: {SOON, LATER},
        CITY_B.slug: {SOON},
        SOON: event_html(SOON, NOW + timedelta(hours=10)),
        LATER: event_html(LATER, NOW + timedelta(days=5)),
    }


def do_run(factory, source, now=NOW, **kwargs) -> RunSummary:
    return run(source, factory, lambda: now, cities=[CITY_A, CITY_B], **kwargs)


def snapshots(factory):
    with factory() as session:
        return session.execute(select(EventSnapshot).order_by(EventSnapshot.id)).scalars().all()


def test_first_run_initial(db_session_factory):
    source = FakeSource(standard_pages())
    summary = do_run(db_session_factory, source)

    assert (summary.status, summary.urls_found, summary.urls_scraped) == ("succeeded", 2, 2)
    assert (summary.urls_skipped, summary.urls_failed) == (0, 0)
    assert source.event_calls == sorted([SOON, LATER])
    rows = snapshots(db_session_factory)
    assert {r.event_url for r in rows} == {SOON, LATER}
    assert {r.load_state for r in rows} == {"initial"}
    with db_session_factory() as session:
        stored = session.get(ScrapeRun, summary.run_id)
        assert (stored.status, stored.urls_found, stored.urls_scraped) == ("succeeded", 2, 2)
        assert stored.finished_at == NOW


def test_second_run_final_then_idempotent(db_session_factory):
    do_run(db_session_factory, FakeSource(standard_pages()))

    second = do_run(db_session_factory, FakeSource(standard_pages()), now=NOW + timedelta(hours=1))
    assert (second.urls_scraped, second.urls_skipped) == (1, 1)
    finals = [r for r in snapshots(db_session_factory) if r.load_state == "final"]
    assert [r.event_url for r in finals] == [SOON]

    source = FakeSource(standard_pages())
    third = do_run(db_session_factory, source, now=NOW + timedelta(hours=1))
    assert (third.urls_scraped, third.urls_skipped) == (0, 2)
    assert source.event_calls == []
    assert len(snapshots(db_session_factory)) == 3


def test_snapshot_stored_under_fetched_url(db_session_factory):
    pages = standard_pages()
    pages[LATER] = event_html(LATER, NOW + timedelta(days=5), url_in_jsonld=LATER + "/?utm=x")
    do_run(db_session_factory, FakeSource(pages))

    assert {r.event_url for r in snapshots(db_session_factory)} == {SOON, LATER}


def test_bad_event_page_counted(db_session_factory):
    pages = standard_pages()
    pages[LATER] = "<html></html>"
    summary = do_run(db_session_factory, FakeSource(pages))

    assert (summary.status, summary.urls_scraped, summary.urls_failed, summary.urls_no_data) == ("succeeded", 1, 0, 1)
    assert [r.event_url for r in snapshots(db_session_factory)] == [SOON]
    with db_session_factory() as session:
        assert session.get(ScrapeRun, summary.run_id).urls_no_data == 1


def test_no_data_url_retried_next_run(db_session_factory):
    pages = standard_pages()
    pages[LATER] = "<html></html>"
    do_run(db_session_factory, FakeSource(pages))

    source = FakeSource(standard_pages())  # the page has event data now
    do_run(db_session_factory, source, now=NOW + timedelta(minutes=5))
    assert LATER in source.event_calls
    assert {(r.event_url, r.load_state) for r in snapshots(db_session_factory) if r.event_url == LATER} == {
        (LATER, "initial")
    }


def test_event_fetch_error_counted(db_session_factory):
    pages = standard_pages()
    pages[SOON] = FetchError("HTTP 500")
    summary = do_run(db_session_factory, FakeSource(pages))

    assert (summary.status, summary.urls_scraped, summary.urls_failed) == ("succeeded", 1, 1)
    assert [r.event_url for r in snapshots(db_session_factory)] == [LATER]


def test_one_city_failing_is_tolerated(db_session_factory):
    pages = standard_pages()
    pages[CITY_B.slug] = FetchError("HTTP 500")
    summary = do_run(db_session_factory, FakeSource(pages))

    assert (summary.status, summary.urls_found, summary.urls_scraped) == ("succeeded", 2, 2)


def test_all_listings_fail(db_session_factory):
    pages = standard_pages()
    pages[CITY_A.slug] = pages[CITY_B.slug] = FetchError("HTTP 500")
    source = FakeSource(pages)
    summary = do_run(db_session_factory, source)

    assert summary.status == "failed"
    assert source.event_calls == []
    assert exit_code_for(summary) == 1
    with db_session_factory() as session:
        stored = session.get(ScrapeRun, summary.run_id)
        assert stored.status == "failed" and stored.error


def test_unexpected_error_marks_run_failed(db_session_factory):
    class Broken(FakeSource):
        def fetch_event_page(self, url):
            raise RuntimeError("bug")

    with pytest.raises(RuntimeError):
        do_run(db_session_factory, Broken(standard_pages()))
    with db_session_factory() as session:
        stored = session.execute(select(ScrapeRun)).scalar_one()
        assert stored.status == "failed" and "bug" in stored.error


def test_max_events_cap(db_session_factory):
    source = FakeSource(standard_pages())
    summary = do_run(db_session_factory, source, max_events=1)

    assert summary.urls_scraped == 1
    assert len(source.event_calls) == 1
    assert summary.urls_found == summary.urls_scraped + summary.urls_skipped + summary.urls_failed


def test_exit_code_for_succeeded():
    assert exit_code_for(RunSummary(1, "succeeded", 5, 3, 1, 1)) == 0


def test_main_returns_1_on_config_error(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.delenv("DATABASE_URL", raising=False)
    run_module.get_settings.cache_clear()
    try:
        assert main() == 1
    finally:
        run_module.get_settings.cache_clear()


def test_main_keeps_httpx_request_logging_quiet(monkeypatch, tmp_path):
    """httpx logs each request URL at INFO; a proxied client's URL can carry credentials."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    run_module.get_settings.cache_clear()
    try:
        main()
    finally:
        run_module.get_settings.cache_clear()
    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
    assert logging.getLogger("httpcore").getEffectiveLevel() >= logging.WARNING


class FakeSettings:
    database_url = "postgresql+psycopg://u:p@localhost:1/none"
    proxy_url = None
    request_interval_seconds = 1.0
    max_listing_pages = 50
    max_events = 3


@pytest.fixture
def migrations(monkeypatch):
    """Records upgrade_database calls instead of touching a database."""
    calls = []
    monkeypatch.setattr(run_module, "upgrade_database", lambda url: calls.append(url))
    return calls


def test_main_runs_and_maps_status(monkeypatch, migrations):
    captured = {}

    def fake_run(source, session_factory, now, max_events=None):
        captured["source"] = source
        captured["max_events"] = max_events
        captured["now"] = now()
        return RunSummary(7, "failed", 0, 0, 0, 0)

    monkeypatch.setattr(run_module, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(run_module, "run", fake_run)
    assert main() == 1
    assert captured["max_events"] == 3
    assert captured["now"].tzinfo is not None
    assert hasattr(captured["source"], "list_event_urls")


def test_main_logs_never_contain_proxy_credentials(monkeypatch, caplog, migrations):
    class ProxySettings(FakeSettings):
        proxy_url = "http://user:s3cret@proxy.example:8080"

    monkeypatch.setattr(run_module, "get_settings", lambda: ProxySettings())
    monkeypatch.setattr(run_module, "run", lambda *a, **k: RunSummary(1, "succeeded", 1, 1, 0, 0))
    with caplog.at_level(logging.INFO):
        assert main() == 0
    assert "proxy=on" in caplog.text
    assert "s3cret" not in caplog.text


def multi_date_html(url: str, *starts: datetime) -> str:
    items = [
        {"@type": "Event", "name": "Show", "URL": url, "startDate": s.isoformat(),
         "offers": [{"name": "Gold", "price": "499", "priceCurrency": "INR", "inventoryLevel": "50"}]}
        for s in starts
    ]
    return f'<script type="application/ld+json">{json.dumps(items)}</script>'


def test_each_date_of_a_multi_date_event_gets_its_own_final(db_session_factory):
    day_a, day_b = NOW + timedelta(days=2), NOW + timedelta(days=5)
    pages = {CITY_A.slug: {SOON}, CITY_B.slug: set(), SOON: multi_date_html(SOON, day_a, day_b)}

    do_run(db_session_factory, FakeSource(pages), now=NOW)  # initial for both dates
    do_run(db_session_factory, FakeSource(pages), now=day_a - timedelta(hours=6))  # final for A only
    source = FakeSource(pages)
    do_run(db_session_factory, source, now=day_b - timedelta(hours=6))  # final for B

    assert source.event_calls == [SOON]
    finals = sorted(r.start_at for r in snapshots(db_session_factory) if r.load_state == "final")
    assert finals == [day_a, day_b]


def test_db_rejected_values_fail_only_that_url(db_session_factory):
    pages = standard_pages()
    # Parses fine, but overflows numeric(12,2) in Postgres.
    pages[LATER] = pages[LATER].replace('"price": "499"', '"price": "1e15"')
    summary = do_run(db_session_factory, FakeSource(pages))

    assert (summary.status, summary.urls_scraped, summary.urls_failed) == ("succeeded", 1, 1)
    assert [r.event_url for r in snapshots(db_session_factory)] == [SOON]


def test_no_event_links_anywhere_is_failed(db_session_factory):
    """A blocked scraper (captcha or empty page served with HTTP 200) must not look like success."""
    pages = {CITY_A.slug: set(), CITY_B.slug: set()}
    summary = do_run(db_session_factory, FakeSource(pages))

    assert summary.status == "failed"
    assert exit_code_for(summary) == 1
    with db_session_factory() as session:
        assert "no event links" in session.get(ScrapeRun, summary.run_id).error


def test_every_event_page_failing_fails_the_run(db_session_factory):
    """A block on event pages only (listings still answer) must not look like a healthy run."""
    pages = standard_pages()
    pages[SOON] = pages[LATER] = FetchError("event page is a Cloudflare challenge")
    summary = do_run(db_session_factory, FakeSource(pages))

    assert (summary.status, summary.urls_scraped, summary.urls_failed) == ("failed", 0, 2)
    assert exit_code_for(summary) == 1
    with db_session_factory() as session:
        stored = session.get(ScrapeRun, summary.run_id)
        assert stored.status == "failed" and "every event page" in stored.error
        assert stored.urls_failed == 2


def test_only_no_data_pages_is_still_succeeded(db_session_factory):
    pages = standard_pages()
    pages[SOON] = pages[LATER] = "<html></html>"
    summary = do_run(db_session_factory, FakeSource(pages))
    assert (summary.status, summary.urls_scraped, summary.urls_no_data) == ("succeeded", 0, 2)


def test_run_stops_after_consecutive_failures(db_session_factory, monkeypatch):
    """A network that keeps timing out must not keep the cron busy for hours."""
    monkeypatch.setattr(run_module, "MAX_CONSECUTIVE_FAILURES", 3)
    urls = [f"https://in.bookmyshow.com/events/x/ET{i:03d}" for i in range(10)]
    pages = {CITY_A.slug: set(urls), CITY_B.slug: set()}
    pages.update({url: FetchError("timed out") for url in urls})
    source = FakeSource(pages)
    summary = do_run(db_session_factory, source)

    assert len(source.event_calls) == 3
    assert (summary.status, summary.urls_failed) == ("failed", 3)
    assert summary.urls_found == summary.urls_scraped + summary.urls_skipped + summary.urls_failed + summary.urls_no_data
    with db_session_factory() as session:
        assert "consecutive" in session.get(ScrapeRun, summary.run_id).error


def test_a_success_resets_the_failure_streak(db_session_factory, monkeypatch):
    monkeypatch.setattr(run_module, "MAX_CONSECUTIVE_FAILURES", 2)
    a, b, c = (f"https://in.bookmyshow.com/events/x/ET{i}" for i in "123")
    pages = {CITY_A.slug: {a, b, c}, CITY_B.slug: set(),
             a: FetchError("timed out"), b: event_html(b, NOW + timedelta(days=2)), c: FetchError("timed out")}
    summary = do_run(db_session_factory, FakeSource(pages))
    assert (summary.status, summary.urls_scraped, summary.urls_failed) == ("succeeded", 1, 2)


def test_main_migrates_before_scraping(monkeypatch, migrations):
    order = []
    monkeypatch.setattr(run_module, "upgrade_database", lambda url: order.append(("migrate", url)))
    monkeypatch.setattr(run_module, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(
        run_module, "run",
        lambda *a, **k: order.append(("run", None)) or RunSummary(1, "succeeded", 1, 1, 0, 0),
    )
    assert main() == 0
    assert order == [("migrate", FakeSettings.database_url), ("run", None)]


def test_main_does_not_scrape_when_migration_fails(monkeypatch):
    def broken_migration(url):
        raise RuntimeError("database unreachable")

    ran = []
    monkeypatch.setattr(run_module, "upgrade_database", broken_migration)
    monkeypatch.setattr(run_module, "get_settings", lambda: FakeSettings())
    monkeypatch.setattr(run_module, "run", lambda *a, **k: ran.append(1))
    assert main() == 1
    assert ran == []
