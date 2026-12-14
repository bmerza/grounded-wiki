"""Answer API contract, refusal, verbatim invariant, and table assembly."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from grounded_wiki.answer import Answerer, AskRequest, normalize_source
from grounded_wiki.api import create_app
from grounded_wiki.errors import InvariantViolation
from grounded_wiki.extract import Article, Section, Unit
from grounded_wiki.reader import read_article
from grounded_wiki.retrieve import Candidate, Citation, RetrievalConfig, RetrievalResult, Retriever
from grounded_wiki.zim import ZimService


@pytest.fixture
def client(service: ZimService) -> Iterable[TestClient]:
    with TestClient(create_app(service)) as test_client:
        yield test_client


def test_answer_returns_cited_verbatim_units(client: TestClient) -> None:
    response = client.post("/api/ask", json={"query": "What is aspirin used for?"})
    assert response.status_code == 200
    body = response.json()
    assert body["refused"] is False
    assert body["units"]
    first = body["units"][0]
    assert first["text"].startswith("Aspirin is used to prevent")
    assert first["citation"]["path"] == "Aspirin"
    assert (
        first["citation"]["source_url"]
        == "https://en.wikipedia.org/wiki/Aspirin#Medical_use"
    )
    assert body["snapshot"]["title"] == "Grounded Wiki Fixture"
    assert body["snapshot"]["date"] == "2026-01-01"


def test_every_unit_is_a_normalized_substring_of_its_source(
    client: TestClient, service: ZimService
) -> None:
    body = client.post("/api/ask", json={"query": "What is aspirin used for?"}).json()
    for unit in body["units"]:
        article = read_article(service, None, unit["citation"]["path"])
        assert normalize_source(unit["text"]) in normalize_source(article.text)


def test_contract_snapshot(client: TestClient) -> None:
    expected = json.loads(
        (Path(__file__).parent / "expectations" / "ask-contract.json").read_text()
    )
    body = client.post("/api/ask", json={"query": "What is aspirin used for?"}).json()
    body["snapshot"]["uuid"] = "<uuid>"
    for unit in body["units"]:
        unit["citation"]["snapshot_uuid"] = "<uuid>"
    projection = {
        "query": body["query"],
        "language": body["language"],
        "snapshot": body["snapshot"],
        "refused": body["refused"],
        "reason": body["reason"],
        "unit_count": len(body["units"]),
        "first_unit": body["units"][0],
    }
    assert projection == expected


def test_refusal_is_explicit_and_never_has_units(client: TestClient) -> None:
    response = client.post("/api/ask", json={"query": "What is the capital of France?"})
    assert response.status_code == 200
    body = response.json()
    assert body["refused"] is True
    assert body["units"] == []
    assert body["reason"]


def test_contract_image_and_license_fields(client: TestClient) -> None:
    body = client.post("/api/ask", json={"query": "What is aspirin used for?"}).json()
    images = [image for unit in body["units"] for image in unit["images"]]
    assert images
    assert all(image["license"] for image in images)
    assert all(image["url"].startswith("/api/asset/") for image in images)


@pytest.mark.parametrize(
    "payload",
    [
        {"query": ""},
        {"query": "aspirin", "limit": 0},
        {"query": "aspirin", "limit": 4},
        {"query": "aspirin", "language": "ro"},
    ],
)
def test_invalid_requests_are_rejected(client: TestClient, payload: dict[str, object]) -> None:
    assert client.post("/api/ask", json=payload).status_code == 422


class _FixedRetriever:
    def __init__(self, result: RetrievalResult) -> None:
        self._result = result

    def retrieve(self, question: str, limit: int = 5) -> RetrievalResult:
        return self._result


def _candidate(article: Article, unit: Unit, text: str | None = None) -> Candidate:
    section: Section = article.section(unit)
    return Candidate(
        unit=unit,
        section=section,
        article_path=article.path,
        article_title=article.title,
        score=1.0,
        coverage=1.0,
        heading_coverage=1.0,
        title_coverage=1.0,
        title_focus=1.0,
        lead_coverage=1.0,
        support=1.0,
        phrase_match=True,
        search_rank=0,
        sentence=None,
        citation=Citation(
            path=article.path,
            title=article.title,
            section=section.heading or article.title,
            section_path=" > ".join(section.path),
            anchor=section.anchor,
            snapshot_uuid="uuid",
            snapshot_date="2026-01-01",
        ),
    )


def test_fabricated_unit_raises_invariant_violation(service: ZimService) -> None:
    article = read_article(service, None, "Aspirin")
    candidate = _candidate(article, article.units[0])
    forged = replace(candidate, unit=replace(candidate.unit, text="Aspirin cures everything."))
    result = RetrievalResult("What is aspirin?", True, 1.0, "accepted", (forged,))
    answerer = Answerer(service, retriever=_FixedRetriever(result))  # type: ignore[arg-type]
    with pytest.raises(InvariantViolation):
        answerer.ask(AskRequest(query="What is aspirin?"))


def test_invariant_violation_is_a_500(client: TestClient, service: ZimService) -> None:
    article = read_article(service, None, "Aspirin")
    candidate = _candidate(article, article.units[0])
    forged = replace(candidate, unit=replace(candidate.unit, text="Aspirin cures everything."))
    result = RetrievalResult("What is aspirin?", True, 1.0, "accepted", (forged,))
    answerer = Answerer(service, retriever=_FixedRetriever(result))  # type: ignore[arg-type]
    with TestClient(create_app(service, answerer=answerer)) as test_client:
        response = test_client.post("/api/ask", json={"query": "What is aspirin?"})
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "invariant_violation"


def test_timeout_is_a_504(service: ZimService) -> None:
    retriever = Retriever(service, config=RetrievalConfig(timeout_seconds=-1))
    answerer = Answerer(service, retriever=retriever)
    with TestClient(create_app(service, answerer=answerer)) as test_client:
        response = test_client.post("/api/ask", json={"query": "What is aspirin used for?"})
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "query_timeout"


def test_table_row_keeps_cells_and_headers(service: ZimService) -> None:
    article = read_article(service, None, "Aspirin")
    row = next(unit for unit in article.units if unit.unit_type == "table_row")
    result = RetrievalResult(
        "What dose of aspirin is used?", True, 1.0, "accepted", (_candidate(article, row),)
    )
    answerer = Answerer(service, retriever=_FixedRetriever(result))  # type: ignore[arg-type]
    body = answerer.ask(AskRequest(query="What dose of aspirin is used?"))
    unit = body.units[0]
    assert unit.unit_type == "table_row"
    assert unit.table is not None
    assert unit.table.caption == "Typical doses"
    assert "300 mg" in unit.table.cells
    assert unit.table.headers
