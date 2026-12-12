#!/usr/bin/env python3
"""Extraction quality gate over a deterministic sample of ZIM articles.

Checks the claims that matter before retrieval is allowed to trust extraction:

* every non-formula unit's text is a substring of the normalized article;
* every unit's recorded offsets slice the article text exactly;
* every section anchor is the source heading's real ``id``;
* duplicate heading text has distinct anchors;
* sections without ids are flagged, not given an invented slug;
* skipped sections contribute no units;
* visible prose-paragraph coverage is at least 95%.

Usage:
    uv run python scripts/check_extraction.py \
        --zim data/zim/wikipedia_en_medicine_maxi_2026-10.zim \
        --samples 50 \
        --json docs/extraction-quality.json \
        --markdown docs/extraction-quality.md
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from libzim.reader import Archive
from selectolax.lexbor import LexborHTMLParser

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from grounded_wiki.extract import (  # noqa: E402 - path set above
    _collect,
    _is_noise,
    normalize_ws,
    parse_article,
)

STRIDE = 37
COVERAGE_THRESHOLD = 0.95
MEANINGFUL = re.compile(r"[A-Za-z]")


@dataclass
class Report:
    archive: str = ""
    uuid: str = ""
    snapshot: str = ""
    samples_requested: int = 0
    seed: int = 0
    articles: int = 0
    errors: list[str] = field(default_factory=list)
    sections: int = 0
    anchored_sections: int = 0
    missing_anchors: int = 0
    anchor_mismatches: int = 0
    duplicate_heading_groups: int = 0
    duplicate_anchor_collisions: int = 0
    units: int = 0
    units_by_type: Counter[str] = field(default_factory=Counter)
    citable_units: int = 0
    non_citable_units: int = 0
    sentences: int = 0
    units_in_skipped_sections: int = 0
    offset_mismatches: int = 0
    substring_failures: int = 0
    substring_examples: list[str] = field(default_factory=list)
    eligible_paragraphs: int = 0
    paragraph_units: int = 0
    paragraph_coverage: float = 0.0
    media: int = 0
    captioned_media: int = 0
    formula_units: int = 0

    @property
    def passed(self) -> bool:
        return (
            not self.errors
            and self.anchor_mismatches == 0
            and self.missing_anchors == 0
            and self.duplicate_anchor_collisions == 0
            and self.units_in_skipped_sections == 0
            and self.offset_mismatches == 0
            and self.substring_failures == 0
            and self.paragraph_coverage >= COVERAGE_THRESHOLD
        )


def _source_headings(root: object) -> list[tuple[str, str | None]]:
    headings: list[tuple[str, str | None]] = []
    for heading in root.css("h2, h3, h4, h5, h6"):  # type: ignore[attr-defined]
        text = normalize_ws(heading.text() or "")
        if text:
            headings.append((text, heading.attributes.get("id")))
    return headings


def _eligible_paragraphs(root: object) -> int:
    count = 0
    for paragraph in root.css("p"):  # type: ignore[attr-defined]
        text = _collect(paragraph)[0]
        if not text or not MEANINGFUL.search(text):
            continue
        node = paragraph
        blocked = False
        while node is not None and node is not root:
            if _is_noise(node) or node.tag in {"table", "figure", "blockquote"}:
                blocked = True
                break
            node = node.parent
        if not blocked:
            count += 1
    return count


def sample_articles(archive: Archive, count: int, seed: int) -> list[tuple[str, bytes]]:
    sampled: list[tuple[str, bytes]] = []
    offset = seed % STRIDE
    for index, entry in enumerate(archive.iter_by_path()):
        if len(sampled) >= count:
            break
        if index % STRIDE != offset:
            continue
        try:
            item = entry.get_item()
        except Exception:  # noqa: BLE001 - redirects and stubs are expected
            continue
        if "html" not in item.mimetype:
            continue
        content = bytes(item.content)
        if len(content) < 500:
            continue
        sampled.append((entry.path, content))
    return sampled


def evaluate(path: Path, count: int, seed: int) -> Report:
    archive = Archive(str(path))
    report = Report(
        archive=str(path),
        uuid=str(archive.uuid),
        snapshot=archive.get_metadata("Date").decode("utf-8", "replace"),
        samples_requested=count,
        seed=seed,
    )
    sources = sample_articles(archive, count, seed)
    report.articles = len(sources)

    for article_path, html in sources:
        try:
            article = parse_article(html, path=article_path)
            document = LexborHTMLParser(html.decode("utf-8", "replace"))
            root = document.css_first(".mw-parser-output") or document.body
            if root is None:
                raise ValueError("no parseable body")
        except Exception as exc:  # noqa: BLE001 - report, do not abort the gate
            report.errors.append(f"{article_path}: {exc}")
            continue

        source_headings = _source_headings(root)
        parsed = [(section.heading, section.anchor) for section in article.sections[1:]]
        report.sections += len(parsed)
        if source_headings != parsed:
            report.anchor_mismatches += 1
            if len(report.errors) < 10:
                report.errors.append(
                    f"{article_path}: heading/anchor mismatch "
                    f"({len(source_headings)} source vs {len(parsed)} parsed)"
                )
        report.anchored_sections += sum(1 for _, anchor in parsed if anchor)
        report.missing_anchors += sum(1 for _, anchor in parsed if anchor is None)

        groups: dict[str, list[str | None]] = defaultdict(list)
        for heading, anchor in parsed:
            groups[heading].append(anchor)
        for anchors in groups.values():
            if len(anchors) > 1:
                report.duplicate_heading_groups += 1
                if None in anchors or len(set(anchors)) != len(anchors):
                    report.duplicate_anchor_collisions += 1

        normalized_source = _collect(root)[0]
        skipped = {section.index for section in article.sections if section.skipped}
        for unit in article.units:
            report.units += 1
            report.units_by_type[unit.unit_type] += 1
            if unit.citable:
                report.citable_units += 1
            else:
                report.non_citable_units += 1
            report.sentences += len(unit.sentences)
            report.media += len(unit.media)
            report.captioned_media += sum(1 for media in unit.media if media.has_caption)
            if unit.unit_type == "formula":
                report.formula_units += 1
            if unit.section in skipped:
                report.units_in_skipped_sections += 1
            if article.text[unit.start : unit.end] != unit.text:
                report.offset_mismatches += 1
            # Formula text comes from MathML/TeX, which prose flattening skips.
            if unit.unit_type != "formula" and unit.text not in normalized_source:
                report.substring_failures += 1
                if len(report.substring_examples) < 5:
                    report.substring_examples.append(f"{article_path}: {unit.text[:80]!r}")

        report.eligible_paragraphs += _eligible_paragraphs(root)
        report.paragraph_units += sum(1 for unit in article.units if unit.unit_type == "paragraph")

    if report.eligible_paragraphs:
        report.paragraph_coverage = report.paragraph_units / report.eligible_paragraphs
    return report


def _verdict(ok: bool) -> str:
    return "ok" if ok else "fail"


def markdown(report: Report) -> str:
    status = "pass" if report.passed else "FAIL"
    rows: list[tuple[str, str, str, str]] = [
        ("Articles parsed", f"{report.articles}", "50 requested", ""),
        ("Section anchors", f"{report.anchored_sections}", "", ""),
        ("Missing heading ids (flagged)", f"{report.missing_anchors}", "", ""),
        (
            "Anchor mismatches",
            f"{report.anchor_mismatches}",
            "0",
            _verdict(not report.anchor_mismatches),
        ),
        (
            "Duplicate heading groups",
            f"{report.duplicate_heading_groups}",
            "distinct anchors",
            _verdict(not report.duplicate_anchor_collisions),
        ),
        ("Units", f"{report.units}", "", ""),
        ("Citable units", f"{report.citable_units}", "", ""),
        ("Non-citable (math/no-id)", f"{report.non_citable_units}", "", ""),
        ("Sentences", f"{report.sentences}", "", ""),
        (
            "Units in skipped sections",
            f"{report.units_in_skipped_sections}",
            "0",
            _verdict(not report.units_in_skipped_sections),
        ),
        (
            "Offset mismatches",
            f"{report.offset_mismatches}",
            "0",
            _verdict(not report.offset_mismatches),
        ),
        (
            "Substring failures",
            f"{report.substring_failures}",
            "0",
            _verdict(not report.substring_failures),
        ),
        (
            "Paragraph coverage",
            f"{report.paragraph_coverage:.1%}",
            f">={COVERAGE_THRESHOLD:.0%}",
            _verdict(report.paragraph_coverage >= COVERAGE_THRESHOLD),
        ),
        ("Media references", f"{report.media} ({report.captioned_media} captioned)", "", ""),
        ("Formula units", f"{report.formula_units}", "", ""),
    ]
    lines = [
        "# Extraction quality gate (ISSUE-019)",
        "",
        f"**Result: {status}**",
        "",
        f"- Archive: `{report.archive}`",
        f"- UUID: `{report.uuid}`",
        f"- Snapshot: {report.snapshot or 'unknown'}",
        f"- Sample: {report.articles} articles (stride {STRIDE}, seed {report.seed})",
        f"- Generated: {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        "| Metric | Result | Threshold | Status |",
        "| --- | --- | --- | --- |",
    ]
    for name, value, threshold, flag in rows:
        lines.append(f"| {name} | {value} | {threshold} | {flag} |")
    lines += [
        "",
        "## Method",
        "",
        "Articles are sampled deterministically from `iter_by_path()` by stride, so the",
        "sample is reproducible without storing an article list. Each article is parsed",
        "by the production extractor, then independently re-read from HTML for heading",
        "ids and normalized source text.",
        "",
        "The substring property covers paragraphs, list items, captions, blockquotes,",
        "and table rows. Formula units are exempt because their text comes from the",
        "MathML annotation or fallback alt text, which prose flattening intentionally",
        "omits; formulas are never presented as sentences.",
        "",
        "Table rows store the verbatim row text for the invariant and the expanded",
        "cell grid (rowspan/colspan applied) for rendering.",
        "",
    ]
    if report.errors:
        lines += ["## Errors", ""]
        lines += [f"- {error}" for error in report.errors]
        lines.append("")
    if report.substring_examples:
        lines += ["## Substring failures", ""]
        lines += [f"- {example}" for example in report.substring_examples]
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--zim", required=True, type=Path)
    parser.add_argument("--samples", type=int, default=50)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--json", type=Path, dest="json_path")
    parser.add_argument("--markdown", type=Path, dest="markdown_path")
    args = parser.parse_args(argv)

    report = evaluate(args.zim, args.samples, args.seed)
    payload = asdict(report)
    payload["units_by_type"] = dict(report.units_by_type)
    payload["passed"] = report.passed
    rendered = json.dumps(payload, indent=2) + "\n"
    rendered_markdown = markdown(report)

    if args.json_path:
        args.json_path.parent.mkdir(parents=True, exist_ok=True)
        args.json_path.write_text(rendered)
    else:
        print(rendered, end="")
    if args.markdown_path:
        args.markdown_path.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_path.write_text(rendered_markdown)
    elif args.json_path:
        print(rendered_markdown)
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
