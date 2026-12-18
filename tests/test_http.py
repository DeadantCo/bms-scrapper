import httpx
import pytest

from bms_scraper.http import BROWSER_HEADERS, FetchError, PoliteClient

URL = "https://in.bookmyshow.com/events/x/ET001"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make_client(responses, *, sleeps=None, requests=None, clock=None, min_interval=0.0, **kwargs):
    """`responses`: httpx.Response or exceptions, served in order (the last one repeats)."""
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        if requests is not None:
            requests.append(request)
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return item

    sleep_log = sleeps if sleeps is not None else []
    return PoliteClient(
        client=httpx.Client(transport=httpx.MockTransport(handler), headers=BROWSER_HEADERS),
        min_interval_seconds=min_interval,
        sleep=sleep_log.append,
        clock=clock or Clock(),
        **kwargs,
    )


def test_get_text_returns_body_and_sends_browser_headers():
    requests = []
    client = make_client([httpx.Response(200, text="<html>ok</html>")], requests=requests)
    assert client.get_text(URL, params={"a": "1"}, headers={"x-extra": "y"}) == "<html>ok</html>"
    sent = requests[0]
    assert "Chrome" in sent.headers["user-agent"]
    assert sent.headers["accept-language"].startswith("en-IN")
    assert sent.headers["x-extra"] == "y"
    assert sent.url.params["a"] == "1"


def test_default_client_sets_browser_headers():
    client = PoliteClient()
    assert client._client.headers["user-agent"] == BROWSER_HEADERS["User-Agent"]


def test_paces_requests():
    sleeps, clock = [], Clock()
    client = make_client([httpx.Response(200, text="ok")], sleeps=sleeps, clock=clock, min_interval=1.0)
    client.get_text(URL)
    client.get_text(URL)  # clock did not move → must wait a full interval
    assert sleeps == [1.0]
    clock.now += 5
    client.get_text(URL)
    assert sleeps == [1.0]


def test_retries_5xx_then_succeeds():
    sleeps = []
    client = make_client(
        [httpx.Response(500), httpx.Response(500), httpx.Response(200, text="ok")], sleeps=sleeps
    )
    assert client.get_text(URL) == "ok"
    assert sleeps == [10, 30]


def test_retries_transport_errors():
    sleeps = []
    client = make_client([httpx.ConnectError("boom"), httpx.Response(200, text="ok")], sleeps=sleeps)
    assert client.get_text(URL) == "ok"
    assert sleeps == [10]


def test_backoff_reuses_last_value():
    sleeps, requests = [], []
    client = make_client([httpx.Response(503)], sleeps=sleeps, requests=requests, max_attempts=4)
    with pytest.raises(FetchError) as exc_info:
        client.get_text(URL)
    assert sleeps == [10, 30, 30]
    assert len(requests) == 4
    assert "503" in str(exc_info.value)


def test_429_honours_retry_after():
    sleeps = []
    client = make_client(
        [httpx.Response(429, headers={"Retry-After": "45"}), httpx.Response(200, text="ok")], sleeps=sleeps
    )
    assert client.get_text(URL) == "ok"
    assert sleeps == [45]


def test_403_not_retried():
    requests = []
    client = make_client([httpx.Response(403, text="Attention Required! | Cloudflare")], requests=requests)
    with pytest.raises(FetchError) as exc_info:
        client.get_text(URL)
    assert len(requests) == 1
    assert "403" in str(exc_info.value)


def test_get_json_parses_json():
    client = make_client([httpx.Response(200, json={"data": {"pageId": "1"}})])
    assert client.get_json(URL) == {"data": {"pageId": "1"}}


def test_get_json_rejects_html():
    client = make_client([httpx.Response(200, text="<html>Attention Required! | Cloudflare</html>")])
    with pytest.raises(FetchError) as exc_info:
        client.get_json(URL)
    assert "non-JSON" in str(exc_info.value)
    assert "Attention Required" in str(exc_info.value)


def test_proxy_credentials_redacted():
    proxy = "http://user:s3cret@proxy.example:8080"
    client = make_client([httpx.ConnectError(f"cannot connect via {proxy}")], proxy_url=proxy)
    with pytest.raises(FetchError) as exc_info:
        client.get_text(URL)
    assert "s3cret" not in str(exc_info.value)
