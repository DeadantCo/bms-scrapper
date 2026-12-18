# BMS Scraper — Direct Fetching (drop ScrapingBee) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace ScrapingBee with our own HTTP fetching: read city listings from BookMyShow's JSON discovery API and event pages over plain HTTP. Then update the parser for what real pages contain today, and deploy the daily Railway cron.

**Architecture:** The service shape stays the same: `python -m bms_scraper` runs once and exits, keeping the pure parse/decide logic and the Postgres repository. One `PoliteClient` (httpx) takes over from `ScrapingBeeFetcher` and does pacing, retries and an optional proxy. A `BmsSource` sits on top of it and exposes `list_event_urls(city)` (paging the discovery API) and `fetch_event_page(url)`. `run()` depends on that protocol, so tests use a fake. A small `probe` command checks whether BookMyShow answers from a given machine, such as Railway, before the cron is switched on.

**Tech Stack:** Python 3.12, uv, httpx, BeautifulSoup4, SQLAlchemy 2 + psycopg 3, Alembic, pydantic-settings, pytest. Hosting: Railway (cron service + Postgres).

**Spec:** This file. The user asked to "recreate the ScrapingBee functionality ourselves". The requirements below come from that request, the earlier service requirements (git history of this file, commit `35aab25`), and the spike evidence under **Findings**.

---

## Status

The earlier plan's Tasks 0–8 are **done** (13 commits, 72 tests green): the skeleton, settings, Postgres schema and migrations `0001`/`0002`, the JSON-LD parser, link extraction, the initial/final/skip decision, the ScrapingBee fetcher, the repository and `event_ticket_summary` view, run orchestration, and the three fixes from the final review. Not done: the real smoke run and the Railway deploy. This plan replaces both and comes before them. See **To-Do** below for the order. ScrapingBee code is removed first (Task 1); accounts and secrets last (Task 8).

## Findings (spike, 2026-12-18, from a residential connection in India)

Spike scripts are in the session scratchpad and are not part of the repo. Every claim below was observed, not assumed.

| # | Finding | Consequence |
|---|---|---|
| F1 | A plain `httpx` GET with a desktop-browser `User-Agent` returns **200** from Cloudflare for listing and event pages (30/30 event pages sampled). | No JS rendering and no proxy are needed, *from this network*. |
| F2 | **Headless Chromium (Playwright) gets 403 "Attention Required! \| Cloudflare".** | Do **not** use a headless browser, and do not try to disguise one. Plain HTTP is the path. |
| F3 | Listings come from `GET https://in.bookmyshow.com/api/explore/v1/discover/events-{slug}` with params `region={CODE}&categories=comedy-shows&embedded=true` (plus `scrollId`, `pageId` after page 1) and headers `x-app-code: WEB`, `x-platform-code: DESKTOP-WEB`, `x-region-code: {CODE}`, `x-bms-id: 1`. Without `x-app-code` → HTTP 500 `"Null Value Returned for Field: x-app-code"`. | The listing is JSON, not scrolled HTML. |
| F4 | The response's `data.listings[].cards[].ctaUrl` holds the event URLs, with 32 cards per page. The next request passes the response's `scrollId` and `pageId`. The last page returns `pageId: null, scrollId: null`. `xDCToken` was always empty. | Pagination is deterministic. Counts seen: Mumbai 232 (8 requests), NCR 304 (10), Bengaluru 206 (7), Hyderabad 99 (4); **664 distinct URLs** across the four cities. |
| F5 | The listing **HTML** carries 32 comedy cards plus ~10 `/events/` links to non-comedy promos (banners/header). The notebook kept every `/events/` href, so it also scraped those promos. | Cards-only gives a cleaner (comedy-only) set. This is a deliberate behaviour change. |
| F6 | Region codes come from `GET /api/explore/v1/discover/regions`: NCR → `NCR`, Mumbai → `MUMBAI`, Bengaluru → `BANG`, Hyderabad → `HYD`. | Hard-code the four codes in config. |
| F7 | Event pages are server-rendered with JSON-LD, but the item is **`@type: "ComedyEvent"`**, not `"Event"`. | The current parser raises `NoEventData` on **every** real page, ScrapingBee or not. Must fix. |
| F8 | `offers` is an **`AggregateOffer`** (`lowPrice`, `highPrice`, `offerCount`) wrapping an `offers` list of `Offer {name, price: "1299.00", priceCurrency, availability, validFrom, validThrough}`. | The parser must unwrap it; otherwise every ticket becomes one nameless offer. |
| F9 | **No `inventoryLevel` anywhere** on the sampled pages. Offers carry only `availability` (`https://schema.org/InStock` / `SoldOut`). | Ticket counts are no longer published, so `inventory` stays NULL. Store `availability` instead (see Decision D3). |
| F10 | A date-specific page lists one `ComedyEvent` per date (up to 31 seen). `performer` is a list of `Person`. `location` is a single `Place`. `doorTime` is camelCase. | Matches the existing per-occurrence model. |
| F11 | 2/30 pages had **no** Event JSON-LD (e.g. one event across two venues, `venue_code "JGTP\|BPBW"`). | These count as `no_data`, not `failed`, so they don't hide real failures. |
| F12 | 30 event pages at 1 request/second took 35 s. | A first full run (~664 pages) takes ~15 min. Daily runs are much smaller (only new URLs and finals). |

**Unverified and decisive:** whether BookMyShow/Cloudflare answers the same way from **Railway's datacenter IPs**. ScrapingBee's `premium_proxy` (residential IPs) existed for this. Task 5 settles it before anything else is deployed.

## Data: what we get and what we lose without ScrapingBee

ScrapingBee did three things for us: it **rendered JavaScript**, it **scrolled** the listing for 30 s, and it routed requests through **residential (premium) IPs**. The event data itself always came from the page's JSON-LD, which BookMyShow renders **on the server** (F7). A plain GET receives the same JSON-LD a browser would. Rendering JavaScript adds nothing that the parser reads.

**Event data (one row per show date)**

| Field | With ScrapingBee (notebook) | Direct (this plan) | Notes |
|---|---|---|---|
| name, url, description | ✅ | ✅ | |
| door time | ✅ (`doortime`) | ✅ (`doorTime`) | The page renamed the key; the parser reads both. |
| start / end date | ✅ | ✅ | Now with a `+05:30` offset, converted to UTC. |
| event status | ✅ | ✅ | |
| venue, city, country | ✅ | ✅ | Postal code, street address and latitude/longitude are also on the page. They are kept in `raw_location`, not in their own columns. |
| performers | ✅ | ✅ | |
| ticket type, price, currency | ✅ | ✅ | Unwrapped from `AggregateOffer` (F8). |
| **tickets left (`inventoryLevel`)** | ✅ (in the notebook era) | ❌ **not on the page** | See "Losses" below. |
| ticket availability (InStock / SoldOut) | ignored | ✅ **new column** | The replacement signal for inventory (D3). |
| sale window (`validFrom`/`validThrough`), price range (`lowPrice`/`highPrice`/`offerCount`) | in raw JSON | ✅ in `raw_offers` | No dedicated columns (YAGNI). |
| duration, languages, age rating | in raw JSON | on the page, **not stored** | Add columns later only if someone needs them. |

**Listing (which events we find)**

| | With ScrapingBee | Direct |
|---|---|---|
| Coverage | Whatever loaded during 30 s of scrolling, so possibly truncated on long lists | **Complete**: the API is paged to the last page (664 distinct URLs on 2026-12-18) |
| Non-comedy promo links (banners, header) | Included by accident (~10 per city) | **Excluded** (cards only, D4) |
| Card metadata (genre, category, event code, "₹ 999 onwards") | Not used | Available in the API response, **not stored** (YAGNI) |

**Gains:** a complete listing; comedy only; no per-request credit cost; faster (~1 s per page instead of 30 s+ of rendering for each listing); fewer moving parts; data that can be tested against real fixtures.

**Losses and risks**
1. **Inventory counts (F9).** They are missing from the server-rendered page today. Rendering JavaScript does not normally add JSON-LD fields, so ScrapingBee would most likely miss them too. **This is unverified.** Task 0, the side-by-side check, was dropped (see To-Do), so this stays an assumption.
2. **IP reputation.** ScrapingBee's residential IPs got around blocks; Railway's datacenter IPs may be blocked (unverified). Mitigation: the Task 5 probe on Railway, then `PROXY_URL` (D2).
3. **Pages without JSON-LD (F11, ~7%)**, e.g. one event across several venues. Whether ScrapingBee's rendered page had JSON-LD for these is unknown (not checked; Task 0 dropped). Either way they are counted as `urls_no_data` and retried daily.
4. **No CAPTCHA/challenge handling.** If Cloudflare starts challenging plain requests, runs fail loudly (all cities fail → exit 1) instead of silently returning partial data. The fix then is `PROXY_URL`, not code.

## Decisions (confirm or change before starting)

- **D1 — Plain HTTP only, no headless browser.** Evidence: F1, F2. Going around Cloudflare challenges (TLS fingerprint spoofing, challenge solvers) is out of scope.
- **D2 — If Railway is blocked:** set `PROXY_URL` to an HTTP proxy with Indian/residential exit IPs. ScrapingBee's own *proxy mode* works here, and so does any residential proxy vendor. No code change; the same client routes through it. Fallback order: (a) Railway region closest to India; (b) `PROXY_URL`; (c) run the cron on a machine in India.
- **D3 — Inventory is gone (F9).** Store per-ticket `availability` and keep the `inventory` column (NULL from now on). The view gets `ticket_availability`. Getting real seat counts would mean calling the booking/seat-layout flow. That is a separate, more invasive project and **not** in this plan. ⚠️ This changes what the dataset can answer ("how fast did it sell?" becomes "when did each ticket type sell out?").
- **D4 — Listing = discovery API cards only (F3–F5).** This drops the non-comedy promo links the notebook picked up by accident.
- **D5 — Remove ScrapingBee completely, in two stages.** Code and config go in Task 1. The API key, Railway variable and account go in Task 8, only after Railway runs succeed without it. D2 covers the blocked case without a second code path. Exception: if `PROXY_URL` ends up being ScrapingBee's proxy mode, keep the account and drop only the code.
- **D6 — Be polite:** at most 1 request/second (`REQUEST_INTERVAL_SECONDS`, default `1.0`), honour `Retry-After` on 429, keep the 3 attempts with 10 s / 30 s backoff, and send a desktop-browser `User-Agent` with `Accept-Language: en-IN`.

## Requirements

1. **R1 Listing:** for each of the four cities, page the discovery API (F3, F4) until `pageId` is null, a page adds no new URLs, or `MAX_LISTING_PAGES` (default 50) is reached. Collect the canonical `ctaUrl` of every card.
2. **R2 Event page:** one plain GET per URL to be scraped (same decide rule as today). Parse JSON-LD items whose `@type` is `"Event"` or ends in `"Event"` (or is a list containing one), unwrap `AggregateOffer`, read `availability`, and use `json.loads(strict=False)`.
3. **R3 Storage:** add `ticket_offer.availability text null` and `scrape_run.urls_no_data int not null default 0`. Add `ticket_availability` to `event_ticket_summary`.
4. **R4 Failure accounting:** a listing city that fails → logged, run continues. All cities fail **or** yield zero URLs → run `failed`, exit 1 (unchanged). An event page with no Event JSON-LD → `urls_no_data`. Transport/HTTP failure or a DB-rejected value → `urls_failed`.
5. **R5 Reachability probe:** `python -m bms_scraper.probe` fetches discovery page 1 for one city and the first event page from it, prints HTTP status, card count and the parsed record count, and exits 0 only if both worked.
6. **R6 Secrets:** `PROXY_URL` may contain credentials. It never appears in logs, errors or `scrape_run.error`.
7. **R7 Everything else is unchanged:** UTC handling, the initial/final/skip rule with per-occurrence finals, per-URL commits, idempotent re-runs, migrations run at start, exit codes.

## Global Constraints

- Python `>=3.12`, uv, `uv.lock` committed. Runtime dependencies stay exactly: `httpx`, `beautifulsoup4`, `sqlalchemy>=2`, `psycopg[binary]>=3`, `alembic`, `pydantic-settings`. **No** Playwright/Selenium/curl_cffi.
- Settings (env / `.env`): `DATABASE_URL` (required), `PROXY_URL` (optional), `REQUEST_INTERVAL_SECONDS` (float, default `1.0`), `MAX_LISTING_PAGES` (int, default `50`), `MAX_EVENTS` (optional, blank = none). `SCRAPINGBEE_API_KEY` is removed.
- Discovery API constants (F3, F6) live in one place, `config.py`: base `https://in.bookmyshow.com/api/explore/v1/discover`, headers `x-app-code: WEB`, `x-platform-code: DESKTOP-WEB`, `x-bms-id: 1`, `x-region-code: <code>`, and `City(slug, region_code)` × 4 as in F6.
- All datetimes are tz-aware UTC. No string-built SQL. Every DB change goes through a new Alembic revision (`0003`); `alembic check` stays clean.
- Exit codes: 0 when a run finishes (even with some failed/no-data URLs); 1 when the run did nothing useful or hit a config/DB error.

## Review Focus

1. **Railway or a proxy returns a Cloudflare challenge page with HTTP 200 instead of 403** → listing JSON fails to decode. That city counts as failed (a `FetchError` with a short reason, never a crash), and if every city fails the run fails. → test in Task 3.
2. **Discovery pagination that never ends** (same `scrollId`/`pageId` echoed back, or cards repeating) → stops on "no new URLs" or `MAX_LISTING_PAGES` and keeps what it has. → tests in Task 3.
3. **`PROXY_URL` with `user:pass@`** shows up in an httpx error → redacted in the `FetchError` text and the logs. → test in Task 1.
4. **Event page whose only JSON-LD is `WebSite`/`Organization`** (F11) → `urls_no_data += 1`, no rows written, and the next run tries it again as `initial`. → tests in Task 2 and Task 4.
5. **Ticket offer with `"price": "0.00"` or no `availability`** → price `Decimal("0.00")`, availability NULL, snapshot kept. → test in Task 2.

---

## To-Do

Status 2026-12-18: Tasks 1–6 done (120 tests; full local run 11 min, 662 events, 0 failures). Final review: 3 Important findings fixed. Tasks 7–8 need the user.

- [x] **Task 1:** Remove ScrapingBee and swap in a plain-HTTP client (`PoliteClient` + `BmsSource`). The service keeps working: listing HTML page 1 + event pages over plain HTTP.
- [x] **Task 2:** Parser handles real BookMyShow pages (`ComedyEvent`, `AggregateOffer`, availability)
- [x] **Task 3:** Listing via the discovery API (complete, comedy-only)
- [x] **Task 4:** Schema `0003`: store availability, count `urls_no_data`
- [x] **Task 5:** Reachability probe (`python -m bms_scraper.probe`)
- [x] **Task 6:** Local end-to-end run against real BookMyShow
- [ ] **Task 7:** Railway deployment + cron (**user**: GitHub repo, Railway project)
- [ ] **Task 8:** Retire the ScrapingBee key, variable and account (**user** actions)
- ~~Task 0: ScrapingBee parity check~~. **Dropped:** the user chose to remove ScrapingBee first, so the side-by-side comparison will not run. Losses 1 and 3 under "Data" remain unverified, and the expectation (identical JSON-LD, no inventory either way) is recorded as an assumption.

## File Structure (changes only)

```
src/bms_scraper/
├── config.py      # City, CITIES, DISCOVERY_* constants; Settings: database_url, proxy_url, request_interval_seconds, max_listing_pages, max_events
├── http.py        # CREATE (T1): FetchError, PoliteClient (pacing, retry, Retry-After, proxy, redaction)
├── source.py      # CREATE (T1): Source protocol + BmsSource(client)
├── listing.py     # T3: parse_discovery_page() + list_city_events(); keep canonical_event_url; delete extract_event_links
├── event.py       # T2: Event subtypes, AggregateOffer, availability, strict=False
├── records.py     # T2: TicketOffer.availability
├── db.py          # T4: availability + urls_no_data
├── run.py         # T1: Source + CITIES; T4: no-data accounting
├── probe.py       # CREATE (T5)
└── fetcher.py     # DELETE (T1)
migrations/versions/0003_availability_no_data.py   # CREATE (T4)
```

---

### Task 1: Remove ScrapingBee; plain-HTTP client and source

**Files:**
- Create: `src/bms_scraper/http.py`, `src/bms_scraper/source.py`, `tests/test_http.py`, `tests/test_source.py`
- Modify: `src/bms_scraper/config.py`, `src/bms_scraper/run.py`, `tests/test_run.py`, `tests/test_config.py`, `.env.example`, `AGENTS.md`, `DECISIONS.md`
- Delete: `src/bms_scraper/fetcher.py`, `tests/test_fetcher.py`

**Interfaces:**
- Produces (`http.py`):
```python
class FetchError(Exception): ...   # message never contains PROXY_URL credentials

class PoliteClient:
    def __init__(self, *, client: httpx.Client | None = None, proxy_url: str | None = None,
                 min_interval_seconds: float = 1.0, max_attempts: int = 3,
                 backoff_seconds: Sequence[float] = (10, 30),
                 sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic): ...
    def get_text(self, url: str, *, params: Mapping[str, str] | None = None,
                 headers: Mapping[str, str] | None = None) -> str: ...
    def get_json(self, url: str, *, params=None, headers=None) -> Any: ...   # FetchError if body is not JSON
```
  - Default `httpx.Client(timeout=30, follow_redirects=True, proxy=proxy_url, headers=BROWSER_HEADERS)`. `BROWSER_HEADERS` = desktop Chrome `User-Agent`, `Accept-Language: en-IN,en;q=0.9`.
  - Pacing: before each request, sleep `min_interval_seconds - (clock() - last_request_at)` if positive.
  - Retries: transport errors, 429 and 5xx, up to `max_attempts`, with backoff `backoff_seconds[i]` (the last value is reused). On 429 with a numeric `Retry-After`, sleep `max(Retry-After, backoff)`. Other 4xx → `FetchError` immediately.
  - `get_json` on a non-JSON body (a challenge page served with 200) → `FetchError` containing `non-JSON` and the first 120 characters of the body.
- Produces (`config.py`): `@dataclass(frozen=True) class City: slug: str; region_code: str`, with property `listing_url` = `https://in.bookmyshow.com/explore/events-{slug}?categories=comedy-shows`. `CITIES` = `national-capital-region-ncr/NCR`, `mumbai/MUMBAI`, `bengaluru/BANG`, `hyderabad/HYD` (in that order). `CITY_URLS` is removed. `Settings`: `database_url: str`, `proxy_url: str | None = None`, `request_interval_seconds: float = 1.0`, `max_events: int | None = None`, with blank → None for optional fields.
- Produces (`source.py`):
```python
class Source(Protocol):
    def list_event_urls(self, city: City) -> set[str]: ...    # raises FetchError
    def fetch_event_page(self, url: str) -> str: ...           # raises FetchError

class BmsSource:
    def __init__(self, client: PoliteClient): ...
```
  In this task, `list_event_urls` = `extract_event_links(client.get_text(city.listing_url))` (first page of the HTML, F1). Task 3 swaps in the API.
- Produces (`run.py`): `run(source: Source, session_factory, now, cities: Sequence[City] = CITIES, max_events=None) -> RunSummary`. `main()` builds `BmsSource(PoliteClient(proxy_url=…, min_interval_seconds=…))` and logs `proxy=on|off`, never the URL. It keeps raising the httpx/httpcore loggers to WARNING (re-worded: proxy credentials).

- [ ] **Step 1: Failing tests**
  - `test_http.py`: `test_get_text_returns_body_and_sends_browser_headers`, `test_paces_requests` (fixed clock → second call sleeps `1.0`; clock +5 s → no sleep), `test_retries_5xx_then_succeeds` (`min_interval_seconds=0`, 500, 500, 200 → sleeps `[10, 30]`), `test_backoff_reuses_last_value`, `test_429_honours_retry_after` (45), `test_403_not_retried`, `test_get_json_rejects_html`, `test_proxy_credentials_redacted` (`http://user:s3cret@proxy:8080` inside a `ConnectError` → `"s3cret"` absent).
  - `test_source.py`: `test_list_event_urls_reads_listing_html` (MockTransport serves `fixtures/listing.html` for `city.listing_url` → its 3 canonical URLs), `test_fetch_event_page_returns_html`.
  - `test_run.py`: `FakeFetcher` → `FakeSource(listings: dict[str, set[str] | Exception]` keyed by city slug, `pages: dict[str, str | Exception])`, with `do_run` passing two `City`s. Every existing scenario is kept. The main() tests drop `SCRAPINGBEE_API_KEY`. Add `test_main_logs_never_contain_proxy_credentials`.
  - `test_config.py`: no ScrapingBee env; `PROXY_URL=""` → None; `REQUEST_INTERVAL_SECONDS=2.5` → 2.5; `CITIES` slugs/codes and `listing_url`.
- [ ] **Step 2:** `uv run pytest -q` → FAIL (ImportError on `bms_scraper.http`).
- [ ] **Step 3:** Implement. Delete `fetcher.py` and `test_fetcher.py`.
- [ ] **Step 4: ScrapingBee cleanup.** `.env.example`: drop `SCRAPINGBEE_API_KEY`, add `PROXY_URL=` and `REQUEST_INTERVAL_SECONDS=1.0`. `AGENTS.md`: Stack, Layout, Local setup and Deploy variables. `DECISIONS.md`: set the old ScrapingBee entry's `**Status:**` to `Superseded by "Fetch BookMyShow directly over HTTP"`, and append that entry (D1–D6, F1–F12 summary, inventory loss, Task 0 dropped).
- [ ] **Step 5: Verify.** `uv run pytest -q` → all pass. `git grep -n -i scrapingbee -- ':!BMS_Scraper.ipynb' ':!plan.md' ':!DECISIONS.md'` → no output. `uv lock --check` → ok.
- [ ] **Step 6:** Commit: `refactor: remove ScrapingBee; fetch BookMyShow over plain HTTP`.

---

### Task 2: Parser handles real BookMyShow pages

**Files:**
- Modify: `src/bms_scraper/records.py`, `src/bms_scraper/event.py`
- Create: `tests/fixtures/event_real_single.html`, `event_real_multi.html`, `event_real_no_ld.html`
- Test: `tests/test_event.py`

**Interfaces:**
- Produces: `TicketOffer(ticket_type, price, currency, inventory, availability: str | None = None)`. `availability` is the last path segment of the schema.org URL (`"InStock"`, `"SoldOut"`) or the raw string. `parse_events` is unchanged.

- [ ] **Step 1: Fixtures.** Fetch 3 real pages with plain httpx: single-date, multi-date (`…/halki-halki-fati-by-vikas-kush-sharma/ET00407605`), and one with no Event JSON-LD. Keep only `<html><head>` and its `application/ld+json` scripts, plus a top comment with the source URL and fetch date.
- [ ] **Step 2: Failing tests**
  - `test_real_single_page`: 1 record; `start_at` equals the page's `startDate` in UTC; `door_time`, `venue_name` and `city` set; `performers` non-empty; `len(offers) == offerCount`; every offer has `ticket_type`, `Decimal` price, `currency == "INR"`, `availability in {"InStock", "SoldOut"}`, `inventory is None`.
  - `test_real_multi_page`: record count equals the number of `ComedyEvent` items, with distinct `start_at`s.
  - `test_real_no_ld_page_raises`: `NoEventData`.
  - `test_event_subtypes_accepted`: `@type` over `"Event"`, `"ComedyEvent"`, `"MusicEvent"`, `["Event", "Thing"]` → 1 record each; `"BreadcrumbList"` → `NoEventData`.
  - `test_aggregate_offer_unwrapped`: `AggregateOffer` with 2 inner `Offer`s → 2 `TicketOffer`s.
  - `test_zero_price_and_missing_availability`: `"0.00"` → `Decimal("0.00")`, availability None.
  - `test_raw_control_chars_tolerated`: a literal newline inside `description` parses.
- [ ] **Step 3:** Run → FAIL. Implement (`_is_event_type`; if the offer dict has an `offers` key, use the inner list; `json.loads(strict=False)`). Run `uv run pytest -q` → PASS.
- [ ] **Step 4:** Commit: `feat: parse real BookMyShow ComedyEvent pages`.

---

### Task 3: Listing via the discovery API

**Files:**
- Modify: `src/bms_scraper/config.py`, `src/bms_scraper/listing.py`, `src/bms_scraper/source.py`, `src/bms_scraper/run.py` (`main` passes `max_listing_pages`)
- Create: `tests/fixtures/discovery_page1.json`, `tests/fixtures/discovery_last.json`
- Delete: `tests/fixtures/listing.html`, `extract_event_links` and its tests
- Test: `tests/test_listing.py`, `tests/test_source.py`, `tests/test_config.py`

**Interfaces:**
- Consumes: `PoliteClient.get_json`, `FetchError`, `City` (Task 1).
- Produces:
  - `config.py`: `DISCOVERY_BASE_URL = "https://in.bookmyshow.com/api/explore/v1/discover"`, `DISCOVERY_HEADERS = {"x-app-code": "WEB", "x-platform-code": "DESKTOP-WEB", "x-bms-id": "1"}`, `CATEGORY = "comedy-shows"`, and `Settings.max_listing_pages: int = 50`.
  - `listing.py`:
```python
@dataclass(frozen=True)
class DiscoveryPage:
    urls: list[str]          # canonical, card order, de-duplicated
    scroll_id: str | None
    page_id: str | None      # None ⇒ last page

def parse_discovery_page(payload: dict) -> DiscoveryPage   # with or without a top-level "data" wrapper
def list_city_events(client: PoliteClient, city: City, *, max_pages: int = 50) -> set[str]
```
  - Request: `GET {DISCOVERY_BASE_URL}/events-{city.slug}` with params `region`, `categories`, `embedded=true` (+ `scrollId`, `pageId`), and headers `DISCOVERY_HEADERS | {"x-region-code": city.region_code}`. Stops when `page_id is None`, a page adds no new URL, or `max_pages` is reached. A `FetchError` on page 1 propagates; on later pages it is logged and the URLs so far are returned.
  - `BmsSource(client, *, max_listing_pages: int = 50).list_event_urls` → `list_city_events`.

- [ ] **Step 1: Fixtures.** Two real API responses trimmed to 3 cards each, keeping `listings[].cards[].ctaUrl`, `scrollId` and `pageId`. `discovery_last.json` has `pageId: null`.
- [ ] **Step 2: Failing tests:** `test_parse_discovery_page`, `test_parse_accepts_data_wrapper`, `test_list_city_events_pages_until_last` (second request carries `scrollId`/`pageId` and `x-region-code: MUMBAI`), `test_list_city_events_stops_when_no_new_urls`, `test_list_city_events_max_pages`, `test_later_page_failure_keeps_earlier_urls`, `test_challenge_page_on_first_page_raises`, and in `test_source.py` `test_list_event_urls_uses_discovery_api`.
- [ ] **Step 3:** Run → FAIL. Implement and delete the HTML listing code/fixture. Run `uv run pytest -q` → PASS.
- [ ] **Step 4:** Commit: `feat: list city events through the discovery API`.

---

### Task 4: Schema `0003`: availability and no-data accounting

**Files:**
- Create: `migrations/versions/0003_availability_no_data.py`
- Modify: `src/bms_scraper/db.py`, `src/bms_scraper/run.py`, `tests/test_db.py`, `tests/test_summary_view.py`, `tests/test_run.py`, `tests/helpers.py`

**Interfaces:**
- Consumes: `TicketOffer.availability` (Task 2).
- Produces: column `ticket_offer.availability text null`; column `scrape_run.urls_no_data integer not null server_default 0`; `event_ticket_summary` recreated with `o.availability AS ticket_availability` after `ticket_inventory` (the downgrade restores the `0002` view and drops both columns). `finish_run(..., urls_no_data: int = 0, error=None)`. `RunSummary` gains `urls_no_data: int = 0` as its last field. `NoEventData` now counts as `urls_no_data`, not `urls_failed`.

- [ ] **Step 1: Failing tests:** `save_snapshots` stores `availability`; `finish_run(urls_no_data=3)` is persisted; `test_summary_exposes_availability`; in `test_run.py`, `test_bad_event_page_counted` → `urls_no_data == 1, urls_failed == 0`, plus `test_no_data_url_retried_next_run`.
- [ ] **Step 2:** Run → FAIL. Implement.
- [ ] **Step 3:** `uv run alembic upgrade head`; `uv run alembic downgrade 0002 && uv run alembic upgrade head`; `uv run alembic check` → "No new upgrade operations detected". `uv run pytest -q` → PASS.
- [ ] **Step 4:** Commit: `feat: store ticket availability and count pages without event data`.

---

### Task 5: Reachability probe

**Files:**
- Create: `src/bms_scraper/probe.py`, `tests/test_probe.py`
- Modify: `AGENTS.md` (Deploy: run the probe first)

**Interfaces:**
- Consumes: `BmsSource`, `PoliteClient`, `parse_events`, `CITIES`. It does **not** use `get_settings()`, because the probe must run without `DATABASE_URL`. It uses its own `ProbeSettings(BaseSettings)` with `proxy_url` and `request_interval_seconds`.
- Produces: `probe(source: Source, city: City = CITIES[1]) -> bool` and `main() -> int`. `python -m bms_scraper.probe` works. It prints `listing mumbai: OK 232 urls` / `FAIL <reason>`, then `event <url>: OK n occurrences, m offers` / `FAIL` / `NO_DATA`; on NO_DATA it tries up to 3 URLs. Exit 0 only if listing and event are both OK.

- [ ] **Step 1: Failing tests:** `test_probe_ok`, `test_probe_listing_blocked`, `test_probe_skips_no_data_pages` (with `FakeSource`).
- [ ] **Step 2:** Run → FAIL. Implement. Run → PASS.
- [ ] **Step 3:** Live: `uv run python -m bms_scraper.probe` → exit 0 with real numbers.
- [ ] **Step 4:** Commit: `feat: reachability probe for BookMyShow`.

---

### Task 6: Local end-to-end run (real BookMyShow, local Postgres)

- [ ] **Step 1:** `uv run alembic upgrade head`.
- [ ] **Step 2:** `MAX_EVENTS=10 uv run python -m bms_scraper` → exit 0; all 4 cities logged with URL counts; `scraped=10`.
- [ ] **Step 3:** Check: the latest `scrape_run` row has `succeeded`, `urls_found` 600+, `urls_failed = 0`. `event_snapshot` has `count(*) = count(start_at) = count(city)`. `event_ticket_summary` shows ticket names, numeric prices and `InStock`/`SoldOut`.
- [ ] **Step 4:** Full run (no cap). Record wall time, found/scraped/failed/no_data in `DECISIONS.md`. Expected ~15 min, `urls_no_data` < 10 % of scraped.
- [ ] **Step 5:** Re-run immediately → only due `final`s and retried no-data URLs are scraped.
- [ ] **Step 6:** Commit: `docs: first full direct run numbers`.

---

### Task 7: Railway deployment and cron verification (user)

Needs the user: a GitHub repo and a Railway project. Settings go in the dashboard (`DECISIONS.md`: no `railway.json`).

- [ ] **Step 1:** Push `main` to a private GitHub repo. Railway: Deploy from GitHub repo + PostgreSQL. `DATABASE_URL=${{Postgres.DATABASE_URL}}`; leave `PROXY_URL` unset; pick the region closest to India.
- [ ] **Step 2:** Start command `uv run python -m bms_scraper.probe` → deploy → both lines `OK` → step 4, otherwise step 3.
- [ ] **Step 3 (blocked only):** set `PROXY_URL` (D2), redeploy the probe until it passes, and record the vendor, country and cost in `DECISIONS.md`. If no proxy is acceptable, stop and ask the user.
- [ ] **Step 4:** Start command `uv run alembic upgrade head && uv run python -m bms_scraper`, cron `30 3 * * *`, restart Never. Trigger with `MAX_EVENTS=10` → exit 0; `scrape_run` shows `succeeded`.
- [ ] **Step 5:** Full manual run → exit 0, note the runtime.
- [ ] **Step 6:** After the next 03:30 UTC run: a new `succeeded` row and `final` snapshots for shows within 24 h.
- [ ] **Step 7:** Update the `AGENTS.md` Deploy section. Commit: `chore: railway cron deployment (direct fetching)`.

**Done when:** a scheduled Railway run exits 0, writes `status = 'succeeded'` with `urls_found > 0`, and `event_ticket_summary` returns current rows with prices and availability.

---

### Task 8: Retire ScrapingBee accounts and secrets (user), after Task 7

All user actions, confirmed one by one. Skip steps 3–4 if `PROXY_URL` uses ScrapingBee's proxy mode.

- [ ] **Step 1:** Railway: delete any `SCRAPINGBEE_API_KEY` variable; trigger once → still exit 0.
- [ ] **Step 2:** Local: remove the `SCRAPINGBEE_API_KEY` line and its comment from `.env` (untracked; the app already ignores it).
- [ ] **Step 3:** ScrapingBee dashboard: revoke or rotate the API key.
- [ ] **Step 4:** ScrapingBee billing: cancel or downgrade; note the saving in `DECISIONS.md`.
- [ ] **Step 5:** `git grep -n -i scrapingbee` hits only `BMS_Scraper.ipynb`, `plan.md` and `DECISIONS.md`. Commit: `docs: ScrapingBee retired`.

---

## Out of scope (YAGNI)

Headless browsers and Cloudflare-challenge circumvention (D1). Seat-level inventory from the booking flow (D3). Parallel fetching. Extra cities or categories. Parsing the screen-layout data of multi-venue pages that have no JSON-LD (F11): revisit only if `urls_no_data` turns out large. Alerting beyond Railway's failed-run status. A Snowflake backfill.
