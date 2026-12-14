"""Structured access logging and request correlation."""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

from grounded_wiki.logconfig import ACCESS_LOGGER, JsonFormatter

if TYPE_CHECKING:
    from fastapi.testclient import TestClient


def test_response_carries_a_request_id(client: TestClient) -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.headers["X-Request-ID"]
    assert response.headers["Server-Timing"].startswith("app;dur=")


def test_client_supplied_request_id_is_echoed(client: TestClient) -> None:
    response = client.get("/api/health", headers={"X-Request-ID": "abc123"})
    assert response.headers["X-Request-ID"] == "abc123"


def test_access_log_has_fields_and_no_question_text(
    client: TestClient, caplog
) -> None:
    caplog.set_level(logging.INFO, logger=ACCESS_LOGGER)
    marker = "zebraquestiontoken"
    response = client.post("/api/ask", json={"query": f"What is aspirin used for? {marker}"})
    assert response.status_code == 200

    records = [record for record in caplog.records if record.name == ACCESS_LOGGER]
    assert records
    record = records[-1]
    assert record.getMessage() == "request"
    assert record.method == "POST"  # type: ignore[attr-defined]
    assert record.path == "/api/ask"  # type: ignore[attr-defined]
    assert record.status == 200  # type: ignore[attr-defined]
    assert isinstance(record.duration_ms, float)  # type: ignore[attr-defined]
    assert record.request_id  # type: ignore[attr-defined]

    # Questions and article text never reach the log at info level.
    assert marker not in caplog.text


def test_json_formatter_emits_one_object() -> None:
    record = logging.LogRecord(
        name=ACCESS_LOGGER,
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="request",
        args=(),
        exc_info=None,
    )
    record.request_id = "rid"
    record.path = "/api/ask"
    record.status = 200
    exact = json.loads(JsonFormatter().format(record))
    assert exact["level"] == "info"
    assert exact["message"] == "request"
    assert exact["request_id"] == "rid"
    assert exact["path"] == "/api/ask"
    assert exact["status"] == 200
