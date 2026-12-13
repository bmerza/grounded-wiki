"""Article endpoint: extraction payload, redirects, and cache use."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient

from grounded_wiki.api import create_app
from grounded_wiki.cache import ArticleCache

if TYPE_CHECKING:
    from collections.abc import Iterator

    from grounded_wiki.zim import ZimService


@pytest.fixture
def cached_client(service: ZimService, tmp_path: Path) -> Iterator[tuple[TestClient, ArticleCache]]:
    cache = ArticleCache(tmp_path / "articles.sqlite3", service.info.uuid)
    with TestClient(create_app(service, cache=cache)) as client:
        yield client, cache
    cache.close()


def test_article_returns_units_and_sections(
    cached_client: tuple[TestClient, ArticleCache],
) -> None:
    client, _ = cached_client
    response = client.get("/api/article/Aspirin")
    assert response.status_code == 200
    body = response.json()
    assert body["path"] == "Aspirin"
    assert body["title"] == "Aspirin"
    assert body["snapshot"]["uuid"]
    assert body["url"] == "/api/article/Aspirin"
    assert [section["anchor"] for section in body["sections"]][1:3] == [
        "Medical_use",
        "Heart_attack_and_stroke",
    ]
    assert body["units"][0]["text"].startswith("Aspirin is a medication")
    assert body["units"][0]["media"][0]["path"] == "_assets_/abc/Lead.png"
    table = next(unit for unit in body["units"] if unit["unit_type"] == "table_row")
    assert table["cells"] == ["Pain", "300 mg", "600 mg"]
    assert table["headers"][0] == ["Use", "Dose", "Dose"]
    assert table["citable"] is True
    formula = next(unit for unit in body["units"] if unit["unit_type"] == "formula")
    assert formula["formulas"][0]["tex"] == "E=mc^2"


def test_article_follows_redirect(cached_client: tuple[TestClient, ArticleCache]) -> None:
    client, _ = cached_client
    body = client.get("/api/article/Redirected").json()
    assert body["path"] == "Aspirin"
    assert body["url"] == "/api/article/Aspirin"


def test_article_rejects_assets(cached_client: tuple[TestClient, ArticleCache]) -> None:
    client, _ = cached_client
    response = client.get("/api/article/_assets_/abc/Figure.png")
    assert response.status_code == 415


def test_article_missing_is_404(cached_client: tuple[TestClient, ArticleCache]) -> None:
    client, _ = cached_client
    assert client.get("/api/article/No_such_article").status_code == 404


def test_second_request_uses_cache(
    cached_client: tuple[TestClient, ArticleCache], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, cache = cached_client
    first = client.get("/api/article/Aspirin").json()
    assert cache.get("Aspirin") is not None

    def explode(*args: object, **kwargs: object) -> None:
        raise AssertionError("article was re-parsed despite a warm cache")

    monkeypatch.setattr("grounded_wiki.reader.parse_article", explode)
    second = client.get("/api/article/Aspirin").json()
    assert second == first


def test_health_reports_article_cache(cached_client: tuple[TestClient, ArticleCache]) -> None:
    client, _ = cached_client
    assert client.get("/api/health").json()["article_cache"]["articles"] == 0
    client.get("/api/article/Aspirin")
    assert client.get("/api/health").json()["article_cache"]["articles"] == 1
