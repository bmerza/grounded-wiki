"""Static UI serving without changing the JSON API contract."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from grounded_wiki.api import create_app
from grounded_wiki.zim import ZimService


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    root = tmp_path / "dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<!doctype html><title>ui</title>")
    (root / "assets" / "app.js").write_text("console.log('ui')")
    (root / "favicon.svg").write_text("<svg/>")
    return root


@pytest.fixture
def ui_client(service: ZimService, dist: Path) -> Iterator[TestClient]:
    with TestClient(create_app(service, web_dist=dist)) as test_client:
        yield test_client


def test_root_serves_index(ui_client: TestClient) -> None:
    response = ui_client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "<title>ui</title>" in response.text


def test_hashed_assets_are_served(ui_client: TestClient) -> None:
    response = ui_client.get("/assets/app.js")
    assert response.status_code == 200
    assert "console.log" in response.text


def test_spa_fallback_serves_index(ui_client: TestClient) -> None:
    response = ui_client.get("/some/client/route")
    assert response.status_code == 200
    assert "<title>ui</title>" in response.text


def test_static_file_in_root(ui_client: TestClient) -> None:
    response = ui_client.get("/favicon.svg")
    assert response.status_code == 200
    assert response.text == "<svg/>"


def test_api_routes_still_json(ui_client: TestClient) -> None:
    health = ui_client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    missing = ui_client.get("/api/not-a-route")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "entry_not_found"


def test_api_root_without_ui(service: ZimService) -> None:
    with TestClient(create_app(service)) as client:
        response = client.get("/")
    assert response.json()["health"] == "/api/health"
