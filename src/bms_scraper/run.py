"""One scrape run: city listings → decide → event pages → Postgres."""

import logging
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from sqlalchemy.exc import InterfaceError, OperationalError, StatementError
from sqlalchemy.orm import Session, sessionmaker

from bms_scraper.config import CITIES, City, get_settings
from bms_scraper.db import finish_run, load_known, make_engine, make_session_factory, save_snapshots, start_run
from bms_scraper.decide import decide_load_state, in_final_window
from bms_scraper.event import NoEventData, parse_events
from bms_scraper.http import FetchError, PoliteClient
from bms_scraper.migrate import upgrade_database
from bms_scraper.source import BmsSource, Source

log = logging.getLogger("bms_scraper")

# Each failing page can cost ~2 minutes (3 timeouts + backoff). Stop instead of running for hours.
MAX_CONSECUTIVE_FAILURES = 20


@dataclass
class RunSummary:
    run_id: int
    status: str
    urls_found: int
    urls_scraped: int
    urls_skipped: int
    urls_failed: int
    urls_no_data: int = 0


def run(
    source: Source,
    session_factory: sessionmaker[Session],
    now: Callable[[], datetime],
    cities: Sequence[City] = CITIES,
    max_events: int | None = None,
) -> RunSummary:
    with session_factory() as session:
        run_id = start_run(session, now())
        session.commit()
        try:
            return _scrape(session, run_id, source, now, cities, max_events)
        except Exception as exc:
            # Leave a record of the crash instead of a run stuck in "running".
            session.rollback()
            finish_run(
                session, run_id, status="failed", now=now(),
                urls_found=0, urls_scraped=0, urls_skipped=0, urls_failed=0,
                error=f"{type(exc).__name__}: {exc}"[:1000],
            )
            session.commit()
            raise


def _scrape(
    session: Session,
    run_id: int,
    source: Source,
    now: Callable[[], datetime],
    cities: Sequence[City],
    max_events: int | None,
) -> RunSummary:
    urls: set[str] = set()
    failed_cities = 0
    for city in cities:
        try:
            links = source.list_event_urls(city)
        except FetchError as exc:
            failed_cities += 1
            log.error("listing %s failed: %s", city.slug, exc)
            continue
        if links:
            log.info("listing %s: %d event links", city.slug, len(links))
        else:
            log.warning("listing %s: no event links (blocked, or page layout changed?)", city.slug)
        urls |= links

    if not urls:
        # Every listing failed, or none had a single event link: either way the run did nothing useful.
        error = "every listing page failed" if failed_cities == len(cities) else "no event links on any listing page"
        finish_run(
            session, run_id, status="failed", now=now(),
            urls_found=0, urls_scraped=0, urls_skipped=0, urls_failed=0, error=error,
        )
        session.commit()
        return RunSummary(run_id, "failed", 0, 0, 0, 0)

    ordered = sorted(urls)
    known = load_known(session)
    scraped = skipped = failed = no_data = 0
    failure_streak = 0
    aborted: str | None = None
    for index, url in enumerate(ordered):
        if max_events is not None and scraped >= max_events:
            log.info("MAX_EVENTS=%d reached; %d URLs left unvisited", max_events, len(ordered) - index)
            skipped += len(ordered) - index
            break
        load_state = decide_load_state(url, known, now())
        if load_state is None:
            skipped += 1
            log.info("skip %s", url)
            continue
        try:
            records = parse_events(source.fetch_event_page(url), url)
            # Store under the URL the snapshot rule is keyed on, whatever the JSON-LD says.
            records = [replace(record, event_url=url) for record in records]
            scraped_at = now()
            if load_state == "final":
                # Only the occurrences about to start are final; the page's later dates
                # stay "initial" so they get their own final snapshot when their turn comes.
                finals = [r for r in records if in_final_window(r.start_at, scraped_at)]
                others = [r for r in records if not in_final_window(r.start_at, scraped_at)]
                save_snapshots(session, run_id, finals, "final", scraped_at)
                save_snapshots(session, run_id, others, "initial", scraped_at)
            else:
                save_snapshots(session, run_id, records, load_state, scraped_at)
            session.commit()
        except NoEventData:
            session.rollback()
            # Nothing saved, so the URL stays unknown and is tried again (as initial) next run.
            failure_streak = 0
            no_data += 1
            log.info("no event data %s", url)
            continue
        except (FetchError, StatementError) as exc:
            session.rollback()
            # A lost connection is not this page's fault: abort the run instead of failing every URL.
            if isinstance(exc, (OperationalError, InterfaceError)):
                raise
            failed += 1
            failure_streak += 1
            log.warning("failed %s: %s", url, _first_line(exc))
            if failure_streak >= MAX_CONSECUTIVE_FAILURES:
                aborted = f"stopped after {failure_streak} consecutive event-page failures"
                skipped += len(ordered) - index - 1
                log.error("%s; %d URLs left unvisited", aborted, len(ordered) - index - 1)
                break
            continue
        failure_streak = 0
        scraped += 1
        log.info("%s %s: %d occurrences", load_state, url, len(records))

    # Every event page we tried failed: blocked (or broken), even if the listings still answer.
    status, error = "succeeded", None
    if aborted:
        status, error = "failed", aborted
    elif scraped == 0 and failed > 0:
        status, error = "failed", f"every event page attempted failed ({failed})"
    finish_run(
        session, run_id, status=status, now=now(),
        urls_found=len(ordered), urls_scraped=scraped, urls_skipped=skipped, urls_failed=failed,
        urls_no_data=no_data, error=error,
    )
    session.commit()
    return RunSummary(run_id, status, len(ordered), scraped, skipped, failed, no_data)


def _first_line(exc: Exception) -> str:
    return str(exc).splitlines()[0] if str(exc) else type(exc).__name__


def exit_code_for(summary: RunSummary) -> int:
    return 1 if summary.status == "failed" else 0


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, stream=sys.stdout, format="%(asctime)s %(levelname)s %(message)s"
    )
    # httpx logs every request at INFO; through a proxy those lines can carry its credentials.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    try:
        settings = get_settings()
        upgrade_database(settings.database_url)
        engine = make_engine(settings.database_url)
        log.info("starting run: proxy=%s, %.1fs between requests",
                 "on" if settings.proxy_url else "off", settings.request_interval_seconds)
        client = PoliteClient(
            proxy_url=settings.proxy_url, min_interval_seconds=settings.request_interval_seconds
        )
        summary = run(
            BmsSource(client, max_listing_pages=settings.max_listing_pages),
            make_session_factory(engine),
            lambda: datetime.now(UTC),
            max_events=settings.max_events,
        )
    except Exception:
        log.exception("run aborted")
        return 1

    log.info(
        "run %d %s: found=%d scraped=%d skipped=%d failed=%d no_data=%d",
        summary.run_id, summary.status, summary.urls_found,
        summary.urls_scraped, summary.urls_skipped, summary.urls_failed, summary.urls_no_data,
    )
    return exit_code_for(summary)
