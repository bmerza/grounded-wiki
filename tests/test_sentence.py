"""Sentence segmentation: tricky golden cases and exact offsets."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from grounded_wiki.sentence import sentence_texts, split_sentences

GOLDEN = Path(__file__).parent / "expectations" / "sentences.json"


@pytest.mark.parametrize(
    ("text", "expected"),
    [(case["text"], case["sentences"]) for case in json.loads(GOLDEN.read_text())],
)
def test_golden_sentences(text: str, expected: list[str]) -> None:
    assert list(sentence_texts(text)) == expected


def test_offsets_round_trip() -> None:
    text = "First sentence. Second (with a period. Inside.) one! Third?"
    spans = split_sentences(text)
    assert [text[start:end] for start, end in spans] == list(sentence_texts(text))
    assert " ".join(text[start:end] for start, end in spans).split() == text.split()


def test_no_empty_sentences() -> None:
    for text in ("", "   ", "\n", "One."):
        assert all(part.strip() for part in sentence_texts(text))


def test_abbreviation_at_end_of_real_sentence_still_merges() -> None:
    # Intentionally conservative: a sentence-final "Prof." is rare and merging
    # is less harmful than splitting "Prof. Smith" in half.
    assert sentence_texts("He is a Prof. That is all.") == ("He is a Prof. That is all.",)


def test_parenthetical_with_question_mark_is_not_split() -> None:
    text = "The trial (was it blinded? It was.) ended early."
    assert sentence_texts(text) == (text,)


def test_quote_spanning_period_is_merged() -> None:
    text = 'She wrote, "Dose first. Then observe." He agreed.'
    assert sentence_texts(text) == ('She wrote, "Dose first. Then observe."', "He agreed.")
