"""Abuse and edge-case handling: malformed input must fail cleanly."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from fastapi.testclient import TestClient


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"query": 1},
        {"query": None},
        {"query": ""},
        {"query": "x" * 501},
        {"query": "a", "limit": 0},
        {"query": "a", "limit": 99},
        {"query": "a", "language": "ro"},
        {"query": "\x00"},
        {"query": "aspirin\x00dose"},
    ],
)
def test_bad_requests_are_rejected(client: TestClient, payload: dict[str, object]) -> None:
    response = client.post("/api/ask", json=payload)
    assert response.status_code == 422
    body = response.json()
    assert "detail" in body


def test_oversized_but_valid_question_returns_controlled_response(client: TestClient) -> None:
    # 500 chars is the max; this stays within the contract and must not crash.
    query = "What is aspirin used for? " + ("aspirin " * 55)
    query = query[:500]
    response = client.post("/api/ask", json={"query": query})
    assert response.status_code == 200
    body = response.json()
    assert isinstance(body["refused"], bool)
    assert isinstance(body["units"], list)


def test_pathological_repetition_does_not_crash(client: TestClient) -> None:
    query = "What is " + ("aspirin " * 200) + "?"
    # Over max length -> schema rejection, not a server error.
    response = client.post("/api/ask", json={"query": query})
    assert response.status_code == 422


def test_disambiguation_and_redirect_are_safe(client: TestClient) -> None:
    for query in ("What is burn?", "What are the symptoms of depression?"):
        response = client.post("/api/ask", json={"query": query})
        assert response.status_code == 200
        body = response.json()
        # Either a grounded answer or an explicit refusal; never a crash/500.
        assert isinstance(body["refused"], bool)
        if not body["refused"]:
            assert body["units"]
            for unit in body["units"]:
                assert unit["citation"]["url"].startswith("/article/")


def test_search_limit_is_bounded(client: TestClient) -> None:
    assert client.get("/api/search", params={"q": "aspirin", "limit": 0}).status_code == 422
    assert client.get("/api/search", params={"q": "aspirin", "limit": 999}).status_code == 422
    ok = client.get("/api/search", params={"q": "aspirin", "limit": 5})
    assert ok.status_code == 200
    assert len(ok.json()["hits"]) <= 5
