"""Extraction contract: real anchors, verbatim units, honest flags."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from grounded_wiki.extract import (
    Article,
    _collect,
    normalize_ws,
    parse_article,
)
from support import ASPIRIN_HTML, DISAMBIGUATION_HTML, IBUPROFEN_HTML

EXPECTATIONS = Path(__file__).parent / "expectations" / "extraction.json"


@pytest.fixture(scope="module")
def aspirin() -> Article:
    return parse_article(ASPIRIN_HTML, path="Aspirin")


@pytest.fixture(scope="module")
def ibuprofen() -> Article:
    return parse_article(IBUPROFEN_HTML, path="Ibuprofen")


@pytest.fixture(scope="module")
def disambiguation() -> Article:
    return parse_article(DISAMBIGUATION_HTML, path="Burn_(disambiguation)")


def test_fixture_counts_match_reviewed_expectation(
    aspirin: Article, ibuprofen: Article, disambiguation: Article
) -> None:
    expected = json.loads(EXPECTATIONS.read_text())
    for key, article in (
        ("Aspirin", aspirin),
        ("Ibuprofen", ibuprofen),
        ("Burn_(disambiguation)", disambiguation),
    ):
        want = expected[key]
        counts: dict[str, int] = {}
        for unit in article.units:
            counts[unit.unit_type] = counts.get(unit.unit_type, 0) + 1
        assert len(article.sections) == want["sections"]
        assert counts == want["unit_types"]
        assert sum(1 for _ in article.citable_units()) == want["citable"]
        assert sum(len(unit.sentences) for unit in article.units) == want["sentences"]


def test_every_anchor_is_a_real_source_id(aspirin: Article) -> None:
    source_ids = set(re.findall(r'id="([^"]+)"', ASPIRIN_HTML.decode()))
    anchors = [section.anchor for section in aspirin.sections if section.anchor]
    assert anchors == [
        "Medical_use",
        "Heart_attack_and_stroke",
        "Dose",
        "History",
        "History_2",
        "Pharmacokinetics",
        "References",
        "Notes",
        "External_links",
    ]
    assert all(anchor in source_ids for anchor in anchors)


def test_duplicate_heading_text_has_distinct_anchors(aspirin: Article) -> None:
    histories = [section for section in aspirin.sections if section.heading == "History"]
    assert len(histories) == 2
    assert [section.anchor for section in histories] == ["History", "History_2"]
    assert len({section.anchor for section in histories}) == 2


def test_section_paths_and_parents(aspirin: Article) -> None:
    stroke = next(s for s in aspirin.sections if s.heading == "Heart attack and stroke")
    assert stroke.path == ("Medical use", "Heart attack and stroke")
    assert aspirin.sections[stroke.parent].heading == "Medical use"
    assert stroke.level == 3


def test_missing_heading_id_is_flagged_and_not_citable(aspirin: Article) -> None:
    synthesis = next(s for s in aspirin.sections if s.heading == "Synthesis")
    assert synthesis.anchor is None
    assert not synthesis.anchored
    assert not synthesis.citable
    units = [unit for unit in aspirin.units if unit.section == synthesis.index]
    assert len(units) == 1
    assert not units[0].citable
    assert units[0].text == "This section has no identifier in the source."


def test_skipped_sections_never_produce_units(aspirin: Article) -> None:
    skipped = {section.index for section in aspirin.sections if section.skipped}
    assert {aspirin.sections[i].heading for i in skipped} == {
        "References",
        "Notes",
        "External links",
    }
    assert all(unit.section not in skipped for unit in aspirin.units)
    text = " ".join(unit.text for unit in aspirin.units)
    for gone in ("Reference one", "Nested note", "An external link", "Navigation box"):
        assert gone not in text
    assert "Infobox fact" not in text


def test_nested_heading_inherits_skip(aspirin: Article) -> None:
    notes = next(s for s in aspirin.sections if s.heading == "Notes")
    assert notes.skipped
    assert notes.parent is not None
    assert aspirin.sections[notes.parent].heading == "References"


def test_units_are_slices_of_article_text(aspirin: Article) -> None:
    for unit in aspirin.units:
        assert aspirin.text[unit.start : unit.end] == unit.text
        assert unit.text == unit.text.strip()
    for unit in aspirin.units:
        for sentence in unit.sentences:
            assert aspirin.text[sentence.start : sentence.end] == sentence.text
            assert unit.start <= sentence.start < sentence.end <= unit.end


def test_units_exist_in_normalized_source(aspirin: Article) -> None:
    root_text = _collect(_root(ASPIRIN_HTML))[0]
    for unit in aspirin.units:
        # Formula text lives in the MathML annotation, which prose flattening
        # intentionally skips; everything else must be a source substring.
        if unit.unit_type != "formula":
            assert unit.text in root_text, unit.text


def _root(html: bytes):  # type: ignore[no-untyped-def]
    from selectolax.lexbor import LexborHTMLParser

    document = LexborHTMLParser(html.decode())
    root = document.css_first(".mw-parser-output")
    assert root is not None
    return root


def test_table_rows_keep_headers_spans_and_caption(aspirin: Article) -> None:
    row = next(unit for unit in aspirin.units if unit.unit_type == "table_row")
    assert row.cells == ("Pain", "300 mg", "600 mg")
    # The stored text is a verbatim slice of the row; cells are for rendering.
    assert row.text == "Pain 300 mg 600 mg"
    assert row.headers == (
        ("Use", "Dose", "Dose"),
        ("Use", "Low", "High"),
    )
    assert row.context == "Typical doses"
    # The full-width "Adults" group row is not a column header and not data.
    assert not any("Adults" in " ".join(header) for header in row.headers)


def test_caption_strips_reference_markers(aspirin: Article) -> None:
    caption = next(unit for unit in aspirin.units if unit.unit_type == "caption")
    assert caption.text == "Structure of aspirin."
    assert "[2]" not in caption.text
    assert caption.media[0].has_caption


def test_figure_reference_attaches_nearest_preceding_figure(aspirin: Article) -> None:
    paragraph = next(
        unit for unit in aspirin.units if unit.text.startswith("Aspirin is used to prevent")
    )
    assert paragraph.section == 1
    assert [media.path for media in paragraph.media] == ["_assets_/abc/Figure.png"]
    assert paragraph.media[0].alt == "Chemical structure"
    assert paragraph.media[0].caption == "Structure of aspirin."


def test_lead_image_comes_from_infobox(aspirin: Article) -> None:
    lead = aspirin.units[0]
    assert lead.section == 0
    assert [media.path for media in lead.media] == ["_assets_/abc/Lead.png"]
    assert not lead.media[0].has_caption


def test_media_without_caption_is_flagged(aspirin: Article) -> None:
    paragraph = next(
        unit for unit in aspirin.units if unit.text == "The concentration is measured."
    )
    uncaptioned = next(media for media in paragraph.media if media.alt == "A chart")
    assert not uncaptioned.has_caption
    assert uncaptioned.caption == ""


def test_formula_keeps_tex_mathml_and_asset(aspirin: Article) -> None:
    formula = next(unit for unit in aspirin.units if unit.unit_type == "formula")
    assert formula.text == "E=mc^2"
    assert formula.sentences == ()
    stored = formula.formulas[0]
    assert stored.tex == "E=mc^2"
    assert stored.format == "tex"
    assert "<math" in stored.mathml
    assert stored.media is not None
    assert stored.media.path == "_assets_/abc/Formula.svg"


def test_inline_math_unit_is_not_citable(aspirin: Article) -> None:
    paragraph = next(
        unit for unit in aspirin.units if unit.text == "The concentration is measured."
    )
    assert paragraph.has_inline_math
    assert not paragraph.citable
    assert paragraph.formulas[0].tex == "C"


def test_hatnotes_are_kept_as_metadata_not_units(aspirin: Article) -> None:
    assert aspirin.hatnotes == ("Not to be confused with Acetaminophen.",)
    assert all("Not to be confused" not in unit.text for unit in aspirin.units)


def test_lead_has_no_anchor_but_is_citable(aspirin: Article) -> None:
    lead = aspirin.sections[0]
    assert lead.anchor is None
    assert lead.citable
    assert lead.path == ()


def test_disambiguation_is_flagged(disambiguation: Article) -> None:
    assert disambiguation.is_disambiguation
    assert disambiguation.title == "Burn (disambiguation)"


def test_normalize_ws() -> None:
    assert normalize_ws("  a\u00a0 b\n c  ") == "a b c"
