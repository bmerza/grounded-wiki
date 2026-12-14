"""Query analysis, ranking, refusal, and selection rules."""

from __future__ import annotations

import pytest

from grounded_wiki.errors import QueryTimeout
from grounded_wiki.extract import Section, Unit
from grounded_wiki.retrieve import (
    Candidate,
    Citation,
    RetrievalConfig,
    Retriever,
    _select,
    _title_focus,
    _tokenize,
    analyze_query,
)


@pytest.fixture
def retriever(service):  # type: ignore[no-untyped-def]
    return Retriever(service)


def test_analysis_drops_scaffolding_and_expands_side_effects() -> None:
    query = analyze_query("What are the side effects of aspirin?")
    assert query.terms == ("side effect", "aspirin")
    concepts = query.concepts
    assert (("aspirin",),) in concepts
    assert (
        ("side", "effect"),
        ("adverse", "effect"),
        ("adverse", "reaction"),
        ("side", "effect"),
    ) in concepts


def test_analysis_expands_acronyms_and_lay_phrases() -> None:
    assert (
        ("mi",),
        ("myocardial", "infarction"),
    ) in analyze_query("MI symptoms").concepts
    heart = analyze_query("heart attack warning signs")
    assert (
        ("heart", "attack"),
        ("myocardial", "infarction"),
    ) in heart.concepts
    pressure = analyze_query("high blood pressure treatment")
    assert (
        ("high", "blood", "pressure"),
        ("hypertension",),
    ) in pressure.concepts


def test_analysis_maps_treated_to_treatment() -> None:
    query = analyze_query("How is it treated?")
    assert (("treated",), ("treatment",), ("management",)) in query.concepts


def test_title_focus_requires_the_whole_concept() -> None:
    query = analyze_query("How is breast cancer treated?")
    assert _title_focus(_tokenize("Breast cancer"), query) == 1.0
    # Generic "Cancer" shares a word but not the two-token concept.
    assert _title_focus(_tokenize("Cancer"), query) == 0.0
    # An unrelated title that merely contains one question word scores below
    # the gate.
    assert (
        _title_focus(_tokenize("Roman lead poisoning theory"), analyze_query("Roman Empire")) < 0.5
    )


def test_empty_question_is_refused_without_search(retriever: Retriever) -> None:
    result = retriever.retrieve("What is it?")
    assert not result.accepted
    assert result.reason == "empty_query"
    assert result.candidates == ()


def test_fixture_question_prefers_matching_section(retriever: Retriever) -> None:
    result = retriever.retrieve("What is aspirin used for?")
    assert result.accepted, result.reason
    best = result.candidates[0]
    assert best.article_path == "Aspirin"
    assert best.unit.text.startswith("Aspirin is used to prevent")
    assert best.coverage == 1.0
    assert best.citation.anchor == "Medical_use"
    assert best.citation.url == "/article/Aspirin?unit=2#Medical_use"
    assert best.citation.snapshot_uuid


def test_section_question_links_to_real_anchor(retriever: Retriever) -> None:
    result = retriever.retrieve("How is aspirin used to prevent heart attacks and strokes?")
    assert result.accepted, result.reason
    best = result.candidates[0]
    assert best.unit.section == 2
    assert best.citation.anchor == "Heart_attack_and_stroke"
    assert best.citation.section_path == "Medical use > Heart attack and stroke"
    assert best.citation.url.endswith("#Heart_attack_and_stroke")


def test_unrelated_question_is_refused(retriever: Retriever) -> None:
    result = retriever.retrieve("What is the capital of France?")
    assert not result.accepted
    assert result.candidates == ()
    assert result.reason in {"no_results", "no_matching_units", "low_coverage"}


def test_disambiguation_page_is_never_cited(retriever: Retriever) -> None:
    result = retriever.retrieve("Burn a 2019 film")
    assert not result.accepted
    assert all(candidate.article_path != "Burn_(disambiguation)" for candidate in result.candidates)


def test_config_floors_can_force_refusal(service) -> None:  # type: ignore[no-untyped-def]
    strict = Retriever(service, config=RetrievalConfig(min_coverage=1.01))
    result = strict.retrieve("What is aspirin used for?")
    assert not result.accepted
    assert result.reason == "low_coverage"
    assert result.nearby


def test_timeout_raises_query_timeout(service) -> None:  # type: ignore[no-untyped-def]
    strict = Retriever(service, config=RetrievalConfig(timeout_seconds=-1))
    with pytest.raises(QueryTimeout):
        strict.retrieve("What is aspirin used for?")


def _candidate(text: str, path: str = "A", index: int = 0, score: float = 1.0) -> Candidate:
    unit = Unit(
        index=index,
        unit_type="paragraph",
        text=text,
        section=0,
        start=0,
        end=len(text),
    )
    section = Section(index=0, level=0, heading="", anchor=None, path=(), parent=None)
    citation = Citation(
        path=path,
        title=path,
        section=path,
        section_path="",
        anchor=None,
        snapshot_uuid="uuid",
        snapshot_date="2026-10-10",
    )
    return Candidate(
        unit=unit,
        section=section,
        article_path=path,
        article_title=path,
        score=score,
        coverage=1.0,
        heading_coverage=0.0,
        title_coverage=1.0,
        title_focus=1.0,
        lead_coverage=1.0,
        support=1.0,
        phrase_match=False,
        search_rank=0,
        sentence=None,
        citation=citation,
    )


def test_selection_dedups_and_caps_per_article() -> None:
    candidates = [
        _candidate("Aspirin reduces pain.", index=0),
        _candidate("Aspirin reduces pain!", index=1),
        _candidate("Aspirin reduces fever.", index=2),
        _candidate("Aspirin reduces swelling.", index=3),
        _candidate("Ibuprofen reduces pain.", path="B", index=4),
    ]
    selected = _select(candidates, limit=5, max_per_article=2)
    assert [candidate.article_path for candidate in selected] == ["A", "A", "B"]
    assert [candidate.unit.text for candidate in selected] == [
        "Aspirin reduces pain.",
        "Aspirin reduces fever.",
        "Ibuprofen reduces pain.",
    ]


def test_near_duplicate_units_are_collapsed() -> None:
    candidates = [
        _candidate(
            "Common side effects include heartburn, nausea, and abdominal pain.",
            index=0,
        ),
        _candidate(
            "Common side effects include heartburn, nausea, and stomach pain.",
            index=1,
        ),
        _candidate("Serious side effects include stomach bleeding.", index=2),
    ]
    selected = _select(candidates, limit=3, max_per_article=3, similarity=0.5)
    assert [candidate.unit.text for candidate in selected] == [
        "Common side effects include heartburn, nausea, and abdominal pain.",
        "Serious side effects include stomach bleeding.",
    ]


def test_limit_is_respected() -> None:
    candidates = [_candidate(f"Fact {index}.", index=index) for index in range(10)]
    assert len(_select(candidates, limit=3, max_per_article=10)) == 3
