# Architectural Decisions

Keep this file as an append-only record of decisions that materially affect architecture, dependencies, data ownership, external services, security, or deployment. Do not record routine implementation details.

## Initial decision — Keep Docker conditional

**Status:** Accepted

**Context:** Containers add operational and maintenance cost when the application and its environment do not require them.

**Decision:** Do not add Docker by default. Add it only when explicitly requested, required by deployment, or required for the agreed reproducible local environment.

**Consequences:** Developers provide PostgreSQL separately unless a later decision documents why containerization is necessary.

## 2026-12-18 — Headless cron service on Railway, Postgres, no Docker

**Status:** Accepted

**Context:** The scraper was a Jupyter notebook writing to Snowflake and run by hand. It needs to run unattended once a day.

**Decision:** Package it as a run-once Python process (`python -m bms_scraper`, Python 3.12, uv) with no web frontend or API. Railway starts it on a cron schedule; it writes to a Railway Postgres database through SQLAlchemy 2 + psycopg 3, with the schema managed by Alembic. Railway builds from `pyproject.toml` / `uv.lock`, without a Dockerfile.

**Consequences:** No server to keep alive and no Snowflake dependency. Postgres starts empty (no history backfill). Failed runs show up as failed cron runs on Railway and as `scrape_run` rows.

## 2026-12-18 — ScrapingBee via raw HTTP (httpx) instead of the SDK

**Status:** Superseded by "Fetch BookMyShow directly over HTTP"

**Context:** The notebook used the `scrapingbee` SDK. The service needs retries with backoff and tests that do not hit the network.

**Decision:** Call the ScrapingBee HTTP API directly with httpx, keeping the notebook's request parameters.

**Consequences:** Tests use `httpx.MockTransport`. One fewer dependency. ScrapingBee API changes must be followed by hand.

## 2026-12-18 — Railway service configured in the dashboard, not in railway.json

**Status:** Accepted

**Context:** Railway's config-as-code (`railway.json`) is deprecated: new services cannot opt in, and existing files stop being read on 2027-01-01. Its replacement (`.railway/railway.ts`) does not document a cron schedule or restart policy.

**Decision:** Set the start command, cron schedule (`30 3 * * *` UTC), restart policy (Never) and variables in the Railway dashboard, and document them in `AGENTS.md` (Deploy). Builder: Railpack (default), Python from `.python-version`.

**Consequences:** Deploy settings are not versioned in the repo. Revisit when Railway's infrastructure-as-code supports cron schedules.

## 2026-12-18 — Fetch BookMyShow directly over HTTP; ScrapingBee removed

**Status:** Accepted

**Context:** ScrapingBee rendered JavaScript, scrolled listings and routed requests through residential IPs, at a per-request cost. A spike on 2026-12-18 from a residential connection in India showed: plain HTTP requests with desktop-browser headers get HTTP 200 from BookMyShow's Cloudflare front for listings and event pages; headless Chromium gets a 403 challenge; event data is server-rendered JSON-LD, so JavaScript rendering adds nothing; listings come from a paged JSON discovery API (`/api/explore/v1/discover/events-{city}`), which returns every event instead of what loads in 30 s of scrolling.

**Decision:** Fetch directly with httpx (`PoliteClient`): ~1 request/second, 3 attempts with 10 s / 30 s backoff, `Retry-After` honoured, optional `PROXY_URL`. No headless browser, and no Cloudflare-challenge circumvention. If a host's IPs are blocked (possible on Railway), set `PROXY_URL` to a residential proxy; the code does not change. The ScrapingBee code and setting are removed. The key, the Railway variable and the account are retired separately (plan Task 8).

**Consequences:** No per-request cost; complete, comedy-only listings. Ticket counts (`inventoryLevel`) no longer appear on event pages, so `ticket_offer.inventory` stays NULL and per-ticket `availability` (InStock/SoldOut) is stored instead. The side-by-side ScrapingBee comparison was not run (the user chose to remove ScrapingBee first), so it remains an assumption that ScrapingBee would not have returned inventory either. Running from datacenter IPs is unverified until the reachability probe runs on Railway.

## 2026-12-18 — First direct runs (local, residential connection in India)

**Status:** Accepted (measurements, for sizing the Railway cron)

**Context:** The first full runs after removing ScrapingBee, at 1 request/second against local Postgres.

**Decision:** Keep 1 request/second and the daily schedule; no parallel fetching needed.

**Consequences:**
- **Full first run:** 11 min 25 s. 662 events found across the 4 cities (NCR 304, Mumbai 230, Bengaluru 205, Hyderabad 98), 595 scraped, 0 failed, 62 without event data. ~700 requests in total (29 listing API pages + event pages). 1,144 show-date snapshots and 2,539 ticket offers saved; every offer has a price and an availability, and 18 were already SoldOut. 0 ticket counts (not published).
- **Immediate re-run:** 4 min 52 s. 199 `final` snapshots (shows within 24 h), 63 `initial` (61 of them the previous no-data pages, which now had data), 1 no-data, 0 duplicate finals. Missing JSON-LD is mostly transient on BookMyShow's side, and the next-run retry recovers it.
- A daily run is expected to take a few minutes: new events, finals due within 24 h, and no-data retries.

## Decision template

Copy this section for a new major decision.

```markdown
## YYYY-MM-DD — Decision title

**Status:** Proposed | Accepted | Superseded

**Context:** What forces this decision?

**Decision:** What are we choosing?

**Consequences:** What becomes easier, harder, or constrained?
```
