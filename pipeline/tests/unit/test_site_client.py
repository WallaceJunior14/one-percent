import httpx
import pytest

from one_percent.history.site import SiteClient, SiteError

BASE = "https://example.github.io/one-percent/"


def _client(handler: httpx.MockTransport, clock: float = 1000.0) -> SiteClient:
    return SiteClient(BASE, httpx.Client(transport=handler), clock=lambda: clock)


def test_fetches_bytes_with_a_cache_busting_parameter() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b'{"date":"2026-12-03"}')

    assert _client(httpx.MockTransport(handler)).get("latest.json") == b'{"date":"2026-12-03"}'

    [request] = seen
    assert request.url.path == "/one-percent/latest.json"
    assert request.url.params["cb"] == "1000"
    assert "no-cache" in request.headers["cache-control"]


def test_missing_file_is_none() -> None:
    client = _client(httpx.MockTransport(lambda request: httpx.Response(404)))

    assert client.get("daily/2026-12-01.json") is None


def test_other_errors_are_reported_without_the_address() -> None:
    client = _client(httpx.MockTransport(lambda request: httpx.Response(503)))

    with pytest.raises(SiteError, match="503") as error:
        client.get("latest.json")
    assert "example.github.io" not in str(error.value)


def test_base_url_without_trailing_slash_still_resolves_under_the_path() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, content=b"{}")

    client = SiteClient(BASE.rstrip("/"), httpx.Client(transport=httpx.MockTransport(handler)))
    client.get("latest.json")

    assert seen == ["/one-percent/latest.json"]


def test_rejects_oversized_responses() -> None:
    client = _client(
        httpx.MockTransport(lambda request: httpx.Response(200, content=b"x" * 6_000_000))
    )

    with pytest.raises(SiteError, match="grande"):
        client.get("latest.json")
