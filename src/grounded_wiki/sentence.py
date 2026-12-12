"""Sentence spans for extracted prose units.

Sentence splitting happens **inside a unit**, never across units, so every
sentence is still a slice of the article's canonical text. Offsets point into
that text; callers never have to re-join fragments.

``syntok`` handles abbreviations, decimals, and citation-like punctuation well.
Two guards are added on top:

* a sentence that ends with unbalanced ``()``, ``[]``, or ``""`` is merged with
  the next one, because parentheses and quoted titles may contain full stops;
* if the segmenter raises on hostile input, the whole unit becomes one sentence
  rather than losing text.
"""

from __future__ import annotations

import re

import syntok.segmenter as syntok  # type: ignore[import-untyped]

_OPEN_PARENS = "([{"
_CLOSE_PARENS = ")]}"

# Titles and abbreviations syntok may treat as sentence ends. Merging is safer
# than splitting a name in half; a real sentence ending in one of these is rare.
_ABBREVIATION_END = re.compile(
    r"(?:^|[\s(\"'])(?:Prof|Mr|Mrs|Ms|Dr|St|Jr|Sr|vs|etc|al|Fig|No|Rev|approx|cf|ca|resp)\.$"
)


def _scan(text: str) -> tuple[int, bool]:
    """Return ``(paren_depth, inside_double_quote)`` at the end of *text*."""
    depth = 0
    quoted = False
    for char in text:
        if char in _OPEN_PARENS:
            depth += 1
        elif char in _CLOSE_PARENS:
            depth = max(depth - 1, 0)
        elif char == '"':
            quoted = not quoted
        elif char == "\u201c":
            quoted = True
        elif char == "\u201d":
            quoted = False
    return depth, quoted


def _raw_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    try:
        paragraphs = syntok.process(text)
        for paragraph in paragraphs:
            for sentence in paragraph:
                tokens = list(sentence)
                if not tokens:
                    continue
                start = tokens[0].offset
                end = tokens[-1].offset + len(tokens[-1].value)
                if end > start:
                    spans.append((start, end))
    except Exception:
        # Never lose a unit because the segmenter could not parse it.
        return [(0, len(text))] if text else []
    return spans


def split_sentences(text: str) -> tuple[tuple[int, int], ...]:
    """Split *text* into non-overlapping spans ``(start, end)``.

    Spans are ordered, contiguous apart from whitespace, and cover all
    non-whitespace content. A sentence never ends inside an open parenthesis or
    an open double quote.
    """
    if not text:
        return ()
    spans = _raw_spans(text)
    if not spans:
        return ((0, len(text)),) if text.strip() else ()

    merged: list[tuple[int, int]] = []
    index = 0
    while index < len(spans):
        start, end = spans[index]
        while _continues(text[start:end]) and index + 1 < len(spans):
            index += 1
            end = spans[index][1]
        merged.append((start, end))
        index += 1
    return tuple(merged)


def _continues(fragment: str) -> bool:
    """True when the fragment cannot be a sentence on its own."""
    depth, quoted = _scan(fragment)
    return depth > 0 or quoted or bool(_ABBREVIATION_END.search(fragment))


def sentence_texts(text: str) -> tuple[str, ...]:
    """Convenience wrapper returning the slices themselves."""
    return tuple(text[start:end] for start, end in split_sentences(text))
