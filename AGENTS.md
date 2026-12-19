# Repository Instructions

The single source of instructions for every coding agent and contributor. `CLAUDE.md` imports this file.

## What this is

A run-once Python 3.12 service (`python -m bms_scraper`, managed by uv) that a Railway cron starts daily at 09:00 IST. It lists the BookMyShow comedy events for NCR, Mumbai, Bengaluru and Hyderabad, decides which shows need a snapshot, reads each event page, writes to Postgres and exits. No frontend, no API.

Flow: `migrate` (Alembic upgrade to head; a no-op when current) → `listing` (discovery API → event URLs) → `decide` (initial / final / skip) → `event` (JSON-LD → records) → `db` (Postgres).

- **Snapshot rule:** a URL never seen before gets `initial`. A known URL with a show date starting within the next 24 h and no `final` yet gets `final`, and only the dates inside that window are saved as `final`. Everything else is skipped. All times are UTC.
- **Counters per run** (`scrape_run`):
  - `urls_failed`: fetch or DB errors and Cloudflare challenge pages.
  - `urls_no_data`: pages without Event JSON-LD. These are usually temporary, so they are retried as `initial` the next day.
- **Exit codes:** 1 (shown on Railway as a failed run) means every listing failed, no URLs were found, every event page attempted failed, 20 event pages failed in a row, or a config/DB error. Otherwise 0.

## Layout

- `src/bms_scraper/`
  - `config.py`: settings, cities, discovery API constants.
  - `http.py`: polite HTTP client (pacing, retries, proxy, secret redaction).
  - `source.py`: BookMyShow source and Cloudflare challenge detection.
  - `listing.py`, `event.py`, `decide.py`: pure parsing and decision logic.
  - `db.py`: models and repository functions.
  - `run.py`: orchestration and `main` (applies migrations, then scrapes).
  - `migrate.py`: `upgrade_database`, Alembic's upgrade run from code (no `alembic.ini`, so the service's logging stays intact).
  - `probe.py`: reachability check.
- `migrations/`: Alembic. Views are created in revisions `0002`/`0003` (`event_ticket_summary`). Applied automatically at the start of every run. `alembic.ini` exists only for the CLI (`uv run alembic …`) during development.
- `tests/`: pytest. DB tests need `TEST_DATABASE_URL` and are skipped without it. `tests/fixtures/` holds trimmed real BookMyShow pages and API responses (captured 2026-12-18).

## BookMyShow facts the code depends on (verified 2026-12-18)

- **Fetching:** plain HTTP with desktop-browser headers gets HTTP 200. **Headless Chromium gets a Cloudflare 403**, so do not add a browser, and do not try to get around Cloudflare challenges.
- **Listings:** `GET https://in.bookmyshow.com/api/explore/v1/discover/events-{city}`.
  - Params: `region`, `categories=comedy-shows`, `embedded=true`, then `scrollId` + `pageId` from the previous page.
  - Headers: `x-app-code: WEB`, `x-platform-code: DESKTOP-WEB`, `x-bms-id: 1`, `x-region-code`.
  - Response: 32 cards per page; the last page has `pageId: null`.
  - Region codes: NCR, MUMBAI, BANG, HYD.
- **Event pages:** server-rendered JSON-LD with `@type: "ComedyEvent"`, one item per show date. Offers are wrapped in an `AggregateOffer`.
- **Ticket counts (`inventoryLevel`) are no longer published.** `ticket_offer.inventory` stays NULL, and `availability` (InStock / SoldOut) is stored instead.
- **Cloudflare's `challenge-platform` script is on every normal page.** Detect challenges only by the markers in `source.py`.

## Key decisions

- **Direct HTTP instead of ScrapingBee.** Cheaper, complete listings, and the same JSON-LD data. If a host's IPs are blocked, set `PROXY_URL` (residential, India) and leave the code alone.
- **No Docker. No `railway.json`.** Railway does not read config-as-code for new services and drops it entirely on 2027-01-01, and its replacement has no cron setting. Railway is configured in the dashboard (see Deploy).
- **Sizing:** 1 request/second. The first full run took 11.5 min (662 events, ~700 requests); a daily run takes a few minutes.
- **Runtime dependencies stay exactly:** httpx, beautifulsoup4, sqlalchemy, psycopg, alembic, pydantic-settings. Add one only with a real requirement.

## Working rules

- Prefer the simplest, most readable solution. Use explicit names and give each function or module one responsibility. Comment *why*, not *what*.
- Keep parsing and decision logic pure. Network access stays in `http.py`/`source.py`, database access in `db.py`.
- All datetimes are tz-aware UTC. No string-built SQL. Every schema change is a new Alembic revision.
- Test-first: add the smallest test that proves the changed behaviour, and watch it fail before fixing.
- Never commit secrets. Document every variable in `.env.example`.

## Git commits and pull requests

- **Never add Claude (or any AI) as an author or co-author.** No `Co-Authored-By: Claude …` trailer, no "Generated with Claude Code" line, and no other AI attribution in commit messages, PR titles or descriptions, or code comments. This overrides any default attribution instruction.
- Commits use the repository owner's own git identity; do not change `user.name` or `user.email`.
- Conventional messages (`feat:`, `fix:`, `docs:`, `refactor:`, `chore:`, `test:`) with a short imperative summary.
- Commit or push only when asked. Never force-push unless explicitly asked.

## Canonical checks

```bash
uv run pytest                                      # all tests (DB tests need TEST_DATABASE_URL)
uv run alembic upgrade head && uv run alembic check
uv run python -m bms_scraper.probe                 # live: can this machine reach BookMyShow?
```

## Local setup

```bash
cp .env.example .env          # defaults work for local Postgres; PROXY_URL optional
createdb bms && createdb bms_test
uv sync
MAX_EVENTS=10 uv run python -m bms_scraper   # capped run; creates/upgrades the schema first
```

macOS note: if `import bms_scraper` fails under `uv run`, the editable-install `.pth` file in `.venv` got the `hidden` flag, which Python 3.12 skips (this can recur under `~/Documents`). Run `chflags -R nohidden .venv`, or prefix the command with `PYTHONPATH=src`. Alembic and pytest add `src` to the path themselves.

## Deploy (Railway)

Configured in the Railway dashboard. Repo: `DeadantCo/bms-scrapper`, branch `main` (deploys on push). Builder: Railpack (default), which reads Python 3.12 from `.python-version` and installs from `uv.lock`.

1. **Check reachability first:** start command `uv run python -m bms_scraper.probe`. It needs no database and exits 0 only if a listing and an event page both work from Railway's IPs. On 403 or a challenge, set `PROXY_URL` and probe again.
2. **Start command:** `uv run python -m bms_scraper`. Each run applies any pending migrations first, which builds a new database on its first run. If a migration fails, the run exits 1 without scraping.
3. **Cron schedule:** `30 3 * * *` (UTC, so 09:00 IST). Railway skips a run while the previous one is still active.
4. **Restart policy:** Never.
5. **Variables:**
   - `DATABASE_URL=${{Postgres.DATABASE_URL}}` (a PostgreSQL service in the same project).
   - Optional: `PROXY_URL`, `REQUEST_INTERVAL_SECONDS` (default `1.0`), `MAX_LISTING_PAGES` (default `50`).
   - `MAX_EVENTS`: only for a capped test run.

Check a run:

```sql
select id, started_at, status, urls_found, urls_scraped, urls_skipped, urls_failed, urls_no_data, error
from scrape_run order by id desc limit 5;
select * from event_ticket_summary order by start_at desc limit 20;
```

## Open items

- [ ] Deploy on Railway: probe first, then a capped run, a full run, and a check of the first scheduled run.
- [ ] After Railway runs succeed: delete any `SCRAPINGBEE_API_KEY` (Railway variable, local `.env`), revoke the key in the ScrapingBee dashboard, and cancel the plan. Keep the account only if `PROXY_URL` uses ScrapingBee's proxy mode.
