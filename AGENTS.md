# Repository Instructions

## Stack

- A run-once Python 3.12 service (`python -m bms_scraper`), managed by uv. No frontend, no API.
- Scraping: BookMyShow fetched directly over plain HTTP (httpx, ~1 request/second, optional `PROXY_URL`).
  No headless browser: Cloudflare blocks it (see `DECISIONS.md`). JSON-LD parsed with BeautifulSoup4.
- Database: PostgreSQL through SQLAlchemy 2 and psycopg 3.
- Migrations: Alembic (`migrations/`).
- Hosting: Railway cron service + Railway Postgres.

## Layout

- `src/bms_scraper/` — `config.py` (settings), `listing.py` / `event.py` / `decide.py` (pure parsing and decision logic),
  `http.py` (polite HTTP client), `source.py` (BookMyShow source), `db.py` (models + repository),
  `run.py` (orchestration, `main`).
- `tests/` — pytest. DB tests need `TEST_DATABASE_URL` and are skipped without it.
- `BMS_Scraper.ipynb` — the original notebook, kept unchanged as a reference.

## Working rules

- Read `CODE_PHILOSOPHY.md` before implementing changes.
- Read `DECISIONS.md` before changing architecture or dependencies.
- Keep code simple, readable, and straightforward.
- Keep parsing and decision logic pure; network and database access stay in `http.py`/`source.py` and `db.py`.
- All datetimes are tz-aware UTC.
- Add the smallest test that proves changed behavior.
- Do not add infrastructure or dependencies without an application requirement.
- Record major architectural decisions in `DECISIONS.md`.
- Never commit secrets. Document required variables in `.env.example`.

## Canonical checks

Run these commands before claiming completion:

```bash
uv run pytest
uv run python -c "import bms_scraper"
```

Run Alembic checks when PostgreSQL is available:

```bash
uv run alembic upgrade head && uv run alembic check
```

## Local setup

```bash
cp .env.example .env          # defaults work for local Postgres; PROXY_URL optional
createdb bms && createdb bms_test
uv sync && uv run alembic upgrade head
```

macOS note: if `import bms_scraper` fails under `uv run`, the editable-install `.pth` file in `.venv`
got the `hidden` flag, which Python 3.12 skips (this can recur under `~/Documents`). Run
`chflags -R nohidden .venv`, or prefix the command with `PYTHONPATH=src`. Alembic and pytest add
`src` to the path themselves, so they are not affected.

## Deploy (Railway)

Railway's config-as-code file (`railway.json`) is not read for new services and stops being read for
any service on 2027-01-01, and its replacement (`.railway/railway.ts`) does not document cron
schedules. So the service is configured in the Railway dashboard:

- **First, check reachability:** deploy once with start command `uv run python -m bms_scraper.probe`.
  It needs no database and exits 0 only if a city listing and an event page both work from Railway's
  IPs. If it fails (403 / Cloudflare challenge), set `PROXY_URL` and probe again before going further.
- **Source:** this GitHub repo, branch `main` (deploys on push). Builder: Railpack (default). It
  reads Python 3.12 from `.python-version` and installs from `pyproject.toml` / `uv.lock`.
- **Start command:** `uv run alembic upgrade head && uv run python -m bms_scraper`
  (`upgrade head` is a no-op when the schema is current, so each run is idempotent).
- **Cron schedule:** `30 3 * * *` (Railway cron is UTC → 09:00 IST). Railway skips a run if the
  previous one is still active.
- **Restart policy:** Never.
- **Variables:** `DATABASE_URL=${{Postgres.DATABASE_URL}}`. Optional: `PROXY_URL` (only if BookMyShow
  blocks Railway's IPs), `REQUEST_INTERVAL_SECONDS` (default `1.0`).
  `MAX_EVENTS` unset (set it to e.g. `3` only for a capped test run).
- **Database:** a PostgreSQL service in the same Railway project.

Run manually: trigger the cron service from the dashboard ("Run now" / redeploy).

Check a run:

```sql
select id, started_at, status, urls_found, urls_scraped, urls_skipped, urls_failed, error
from scrape_run order by id desc limit 5;
select * from event_ticket_summary order by start_at desc limit 20;
```

Exit code 1 (shown as a failed cron run) means every listing page failed, or a config/DB error.
