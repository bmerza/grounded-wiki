from __future__ import annotations

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from grounded_wiki.api import ASSET_MEDIA_TYPES, parse_range
from grounded_wiki.errors import RangeNotSatisfiable
from support import CSS_BYTES, PNG_BYTES

FIGURE = "/api/asset/_assets_/abc/Figure.png"


def test_health(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["archive"]["title"] == "Grounded Wiki Fixture"
    assert body["archive"]["uuid"]
    assert body["index"] == {"fulltext": True, "title": True}
    assert body["cache"]["entries"] >= 0


def test_root_points_at_health(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["health"] == "/api/health"


def test_search_endpoint(client: TestClient) -> None:
    response = client.get("/api/search", params={"q": "aspirin", "limit": 5})
    assert response.status_code == 200
    body = response.json()
    assert body["estimated_matches"] >= 1
    assert body["hits"][0]["path"] == "Aspirin"
    assert "<b>" not in body["hits"][0]["snippet"]


def test_search_requires_query(client: TestClient) -> None:
    assert client.get("/api/search", params={"q": ""}).status_code == 422


def test_asset_served_with_headers(client: TestClient) -> None:
    response = client.get(FIGURE)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["accept-ranges"] == "bytes"
    assert "immutable" in response.headers["cache-control"]
    assert response.headers["etag"]
    assert int(response.headers["content-length"]) == len(PNG_BYTES)
    assert response.content == PNG_BYTES


def test_asset_css(client: TestClient) -> None:
    response = client.get("/api/asset/_assets_/abc/style.css")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/css")
    assert response.content == CSS_BYTES


def test_asset_etag_revalidation(client: TestClient) -> None:
    etag = client.get(FIGURE).headers["etag"]
    response = client.get(FIGURE, headers={"If-None-Match": etag})
    assert response.status_code == 304
    assert response.headers["etag"] == etag
    assert response.content == b""


def test_asset_range(client: TestClient) -> None:
    response = client.get(FIGURE, headers={"Range": "bytes=0-7"})
    assert response.status_code == 206
    assert response.headers["content-range"] == f"bytes 0-7/{len(PNG_BYTES)}"
    assert response.headers["content-length"] == "8"
    assert response.content == PNG_BYTES[:8]


def test_asset_suffix_range(client: TestClient) -> None:
    response = client.get(FIGURE, headers={"Range": "bytes=-4"})
    assert response.status_code == 206
    assert response.content == PNG_BYTES[-4:]
    assert (
        response.headers["content-range"]
        == f"bytes {len(PNG_BYTES) - 4}-{len(PNG_BYTES) - 1}/{len(PNG_BYTES)}"
    )


def test_asset_open_ended_range(client: TestClient) -> None:
    response = client.get(FIGURE, headers={"Range": "bytes=4-"})
    assert response.status_code == 206
    assert response.content == PNG_BYTES[4:]


def test_asset_invalid_range(client: TestClient) -> None:
    response = client.get(FIGURE, headers={"Range": "bytes=999999-"})
    assert response.status_code == 416
    assert response.headers["content-range"] == f"bytes */{len(PNG_BYTES)}"
    assert response.json()["error"]["code"] == "range_not_satisfiable"


def test_asset_multi_range_rejected(client: TestClient) -> None:
    response = client.get(FIGURE, headers={"Range": "bytes=0-1,4-5"})
    assert response.status_code == 416


def test_asset_missing(client: TestClient) -> None:
    response = client.get("/api/asset/_assets_/abc/absent.png")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "entry_not_found"


def test_asset_rejects_html(client: TestClient) -> None:
    response = client.get("/api/asset/_assets_/abc/page.html")
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_media_type"


def test_asset_double_encoded_path(service) -> None:
    """Article HTML writes %252C; a real server decodes it once to %2C.

    The synchronous ``TestClient`` (starlette 1.x) decodes twice, which is a
    transport artefact rather than server behaviour, so this test uses the async
    ASGI transport, which matches uvicorn.
    """
    from grounded_wiki.api import create_app

    app = create_app(service)

    async def fetch(url: str) -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get(url)

    encoded = asyncio.run(fetch("/api/asset/_assets_/abc/encoded%252C_name.png"))
    assert encoded.status_code == 200
    assert encoded.content == PNG_BYTES

    # Sending %2C would ask for "encoded,_name.png", which does not exist. That
    # is the correct outcome: the stored path contains a literal percent sign.
    decoded = asyncio.run(fetch("/api/asset/_assets_/abc/encoded%2C_name.png"))
    assert decoded.status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/api/asset/..%2F..%2Fetc%2Fpasswd",
        "/api/asset/%2e%2e/%2e%2e/etc/passwd",
        "/api/asset/_assets_/abc/../../../../etc/passwd",
        "/api/asset/_assets_%5C..%5C..%5Cwindows",
    ],
)
def test_asset_traversal_rejected(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code in {400, 404}
    assert response.content != b"root:x:0:0"


def test_asset_redirect_resolves(client: TestClient) -> None:
    response = client.get("/api/asset/Redirected")
    # Redirects resolve to Aspirin, which is HTML: not an asset.
    assert response.status_code == 415


def test_asset_media_whitelist_is_passive_only() -> None:
    assert "text/html" not in ASSET_MEDIA_TYPES
    assert "application/javascript" not in ASSET_MEDIA_TYPES
    assert "image/svg+xml" in ASSET_MEDIA_TYPES


def test_parse_range_cases() -> None:
    assert parse_range("bytes=0-0", 10) == (0, 0)
    assert parse_range("bytes=9-", 10) == (9, 9)
    assert parse_range("bytes=-10", 10) == (0, 9)
    assert parse_range("bytes=-99", 10) == (0, 9)
    assert parse_range("bytes=5-99", 10) == (5, 9)


@pytest.mark.parametrize(
    "header",
    ["bytes=", "bytes=abc-def", "bytes=5-4", "items=0-1", "bytes=0-1,2-3", "bytes=-"],
)
def test_parse_range_rejects_bad_input(header: str) -> None:
    with pytest.raises(RangeNotSatisfiable):
        parse_range(header, 10)
