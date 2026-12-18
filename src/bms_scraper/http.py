"""A polite HTTP client for BookMyShow: pacing, retries with backoff, optional proxy."""

import json
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit

import httpx

TIMEOUT_SECONDS = 30

# BookMyShow's Cloudflare front answers plain requests that look like a desktop browser.
BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-IN,en;q=0.9",
}


class FetchError(Exception):
    """A request failed for good. The message never contains proxy credentials."""


class PoliteClient:
    def __init__(
        self,
        *,
        client: httpx.Client | None = None,
        proxy_url: str | None = None,
        min_interval_seconds: float = 1.0,
        max_attempts: int = 3,
        backoff_seconds: Sequence[float] = (10, 30),
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client or httpx.Client(
            timeout=TIMEOUT_SECONDS, follow_redirects=True, proxy=proxy_url, headers=BROWSER_HEADERS
        )
        self._secrets = _secrets_in(proxy_url)
        self._min_interval = min_interval_seconds
        self._max_attempts = max_attempts
        self._backoff_seconds = backoff_seconds
        self._sleep = sleep
        self._clock = clock
        self._last_request_at: float | None = None

    def get_text(
        self,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> str:
        return self._get(url, params, headers).text

    def get_json(
        self,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        body = self._get(url, params, headers).text
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            snippet = self._redact(" ".join(body[:120].split()))
            raise FetchError(f"{url} returned non-JSON (Cloudflare challenge?): {snippet}") from None

    def _get(
        self, url: str, params: Mapping[str, str] | None, headers: Mapping[str, str] | None
    ) -> httpx.Response:
        problem = ""
        for attempt in range(self._max_attempts):
            self._wait_for_turn()
            try:
                response = self._client.get(url, params=params, headers=headers)
            except httpx.HTTPError as exc:
                problem = f"{type(exc).__name__}: {self._redact(str(exc))}"
                retry_after = None
            else:
                if response.is_success:
                    return response
                problem = f"HTTP {response.status_code}: {self._redact(' '.join(response.text[:200].split()))}"
                if not _is_retryable(response.status_code):
                    break
                retry_after = _retry_after_seconds(response)
            if attempt + 1 < self._max_attempts:
                backoff = self._backoff_seconds[min(attempt, len(self._backoff_seconds) - 1)]
                self._sleep(max(backoff, retry_after or 0))
        raise FetchError(f"GET {url} failed: {problem}")

    def _wait_for_turn(self) -> None:
        now = self._clock()
        if self._last_request_at is not None:
            wait = self._min_interval - (now - self._last_request_at)
            if wait > 0:
                self._sleep(wait)
                now += wait
        self._last_request_at = now

    def _redact(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "***")
        return text


def _secrets_in(proxy_url: str | None) -> list[str]:
    """The proxy URL and its password: either may show up in httpx error messages."""
    if not proxy_url:
        return []
    password = urlsplit(proxy_url).password
    return [proxy_url] + ([password] if password else [])


def _is_retryable(status_code: int) -> bool:
    return status_code == 429 or status_code >= 500


def _retry_after_seconds(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After", "")
    return float(value) if value.strip().isdigit() else None
