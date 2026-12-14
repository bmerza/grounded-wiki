#!/usr/bin/env python3
"""Golden-set evaluation: answers, invariant, link integrity, and metrics.

This is the M7 quality gate. It runs the full answer path (not just retrieval),
then independently re-reads every cited source and proves four things for every
answer that is produced:

1. every displayed unit still exists in the snapshot with the same index;
2. every displayed text is a verbatim (whitespace-normalized) slice of it;
3. every citation resolves to an existing article path and heading anchor;
4. the reader URL points at that article, unit, and anchor.

It also reports answer/refusal rates, section accuracy, p50/p95 latency, and
peak RSS. Any invariant or link violation makes the run fail: those are hard
errors, not quality regressions.

Usage:
    uv run python scripts/eval_golden.py \
        --zim data/zim/wikipedia_en_medicine_maxi_2026-10.zim \
        --json docs/golden-eval.json \
        --markdown docs/golden-eval.md
"""

from __future__ import annotations

import argparse
import json
import math
import resource
import statistics
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from grounded_wiki.answer import (  # noqa: E402 - path set above
    Answerer,
    AskRequest,
    AskResponse,
    normalize_source,
)
from grounded_wiki.cache import ArticleCache  # noqa: E402
from grounded_wiki.errors import GroundedWikiError, InvariantViolation  # noqa: E402
from grounded_wiki.extract import Article, Unit  # noqa: E402
from grounded_wiki.reader import read_article  # noqa: E402
from grounded_wiki.zim import ZimService  # noqa: E402

ANSWER_TARGET = 0.90
SECTION_TARGET = 0.80
P95_TARGET_MS = 900.0
REFUSAL_TARGET = 0.95


@dataclass
class QuestionRow:
    question: str
    target_path: str
    target_section: str
    answered: bool
    refused: bool
    section_hit: bool
    citations: list[str]
    units: int
    latency_ms: float
    error: str | None = None


@dataclass
class RefusalRow:
    question: str
    refused: bool
    reason: str
    nearby: list[str]


@dataclass
class AdversarialRow:
    question: str
    kind: str
    expect: str
    answered: bool
    target_path: str | None
    section_hit: bool
    citations: list[str]
    error: str | None = None


@dataclass
class Violation:
    question: str
    kind: str
    detail: str


@dataclass
class Report:
    archive: str = ""
    uuid: str = ""
    snapshot: str = ""
    generated: str = ""
    questions: int = 0
    answered: int = 0
    section_hits: int = 0
    answer_rate: float = 0.0
    section_accuracy: float = 0.0
    refusals: int = 0
    refusal_accuracy: float = 0.0
    adversarial: int = 0
    adversarial_correct: int = 0
    invariant_checks: int = 0
    link_checks: int = 0
    violations: list[Violation] = field(default_factory=list)
    p50_ms: float = 0.0
    p95_ms: float = 0.0
    max_ms: float = 0.0
    peak_rss_mb: float = 0.0
    rows: list[QuestionRow] = field(default_factory=list)
    refusal_rows: list[RefusalRow] = field(default_factory=list)
    adversarial_rows: list[AdversarialRow] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def citation_validity(self) -> float:
        return 1.0 if self.link_checks and not self.violations else 0.0

    @property
    def passed(self) -> bool:
        return (
            not self.errors
            and not self.violations
            and self.answer_rate >= ANSWER_TARGET
            and self.section_accuracy >= SECTION_TARGET
            and self.refusal_accuracy >= REFUSAL_TARGET
            and self.p95_ms < P95_TARGET_MS
            and self.citation_validity >= 1.0
        )


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(fraction * len(ordered)) - 1)
    return ordered[index]


def _peak_rss_mb() -> float:
    # macOS reports bytes, Linux kilobytes.
    raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    divisor = 1024**2 if sys.platform == "darwin" else 1024
    return round(raw / divisor, 1)


def _check_answer(
    response: AskResponse,
    articles: dict[str, Article],
    service: ZimService,
    question: str,
    violations: list[Violation],
) -> tuple[int, int]:
    """Independently verify units, citations, and reader URLs.

    Returns ``(unit_checks, link_checks)``. Anything wrong is appended as a
    violation; the caller fails the whole run if that list is non-empty.
    """
    unit_checks = 0
    link_checks = 0
    for unit in response.units:
        citation = unit.citation
        source = articles.get(citation.path)
        if source is None:
            try:
                source = read_article(service, None, citation.path)
            except GroundedWikiError as exc:
                violations.append(
                    Violation(question, "citation-path", f"{citation.path}: {exc.message}")
                )
                continue
            articles[citation.path] = source
        link_checks += 1
        if source.title != citation.article:
            violations.append(
                Violation(
                    question,
                    "citation-title",
                    f"{citation.path}: title {source.title!r} != {citation.article!r}",
                )
            )
        anchors = {section.anchor for section in source.sections if section.anchor}
        if citation.anchor is not None and citation.anchor not in anchors:
            violations.append(
                Violation(
                    question,
                    "citation-anchor",
                    f"{citation.path}: missing anchor {citation.anchor!r}",
                )
            )
        expected_url = f"/article/{citation.path}"
        actual_path = unquote(unit.citation.url.split("?", 1)[0])
        if actual_path != expected_url:
            violations.append(
                Violation(
                    question,
                    "citation-url",
                    f"{citation.url!r} does not point at {expected_url!r}",
                )
            )

        unit_checks += 1
        matches = [item for item in source.units if item.index == citation_unit_index(unit)]
        if not matches:
            violations.append(
                Violation(
                    question,
                    "unit-missing",
                    f"{citation.path}: no unit at index {citation_unit_index(unit)}",
                )
            )
            continue
        original = matches[0]
        if original.text != unit.text:
            violations.append(
                Violation(
                    question,
                    "unit-text",
                    f"{citation.path}#{original.index}: displayed text differs from source",
                )
            )
        source_text = normalize_source(source.text)
        if normalize_source(unit.text) not in source_text:
            violations.append(
                Violation(
                    question,
                    "unit-substring",
                    f"{citation.path}#{original.index}: text is not in the source",
                )
            )
        if unit.table is not None:
            for cell in unit.table.cells:
                if cell and normalize_source(cell) not in source_text:
                    violations.append(
                        Violation(
                            question,
                            "cell-substring",
                            f"{citation.path}#{original.index}: cell not in source",
                        )
                    )
    return unit_checks, link_checks


def citation_unit_index(unit: Any) -> int:
    """Read the unit index from the citation URL, the contract's source of truth."""
    url = unit.citation.url
    if "unit=" not in url:
        return -1
    fragment = url.split("unit=", 1)[1]
    number = fragment.split("#", 1)[0].split("&", 1)[0]
    try:
        return int(number)
    except ValueError:
        return -1


def _section_hit(response: AskResponse, path: str, section: str) -> bool:
    for unit in response.units:
        citation = unit.citation
        if citation.path != path:
            continue
        if citation.section == section or section in citation.section_path.split(" > "):
            return True
    return False


def _answer(
    answerer: Answerer,
    question: str,
    articles: dict[str, Article],
    service: ZimService,
    violations: list[Violation],
) -> tuple[AskResponse, float, int, int, str | None]:
    started = time.perf_counter()
    try:
        response = answerer.ask(AskRequest(query=question))
    except InvariantViolation as exc:
        violations.append(Violation(question, "invariant", exc.message))
        return AskResponse(
            query=question,
            snapshot=_snapshot(service),
            refused=True,
            reason=exc.message,
        ), (time.perf_counter() - started) * 1000, 0, 0, exc.message
    except GroundedWikiError as exc:
        return AskResponse(
            query=question,
            snapshot=_snapshot(service),
            refused=True,
            reason=exc.message,
        ), (time.perf_counter() - started) * 1000, 0, 0, exc.message
    elapsed = (time.perf_counter() - started) * 1000
    unit_checks, link_checks = _check_answer(
        response, articles, service, question, violations
    )
    return response, elapsed, unit_checks, link_checks, None


def _snapshot(service: ZimService) -> Any:
    from grounded_wiki.answer import Snapshot

    return Snapshot(
        archive=service.info.flavour,
        title=service.info.title,
        date=service.info.snapshot_date,
        uuid=service.info.uuid,
    )


def run(zim: Path, questions_path: Path, limit: int, cache_dir: Path | None) -> Report:
    payload = json.loads(questions_path.read_text())
    service = ZimService.open(zim)
    if cache_dir is None:
        cache_dir = Path(tempfile.mkdtemp(prefix="grounded-wiki-eval-"))
    else:
        cache_dir.mkdir(parents=True, exist_ok=True)
    cache = ArticleCache(cache_dir / "articles.sqlite3", service.info.uuid)
    answerer = Answerer(service, cache)
    report = Report(
        archive=str(zim),
        uuid=service.info.uuid,
        snapshot=service.info.snapshot_date,
        generated=datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
    )
    articles: dict[str, Article] = {}
    latencies: list[float] = []
    try:
        for entry in payload["questions"]:
            question = entry["question"]
            try:
                target = service.resolve_title(entry["article"])
            except GroundedWikiError as exc:
                report.errors.append(f"{question!r}: cannot resolve target: {exc.message}")
                continue
            response, elapsed, unit_checks, link_checks, error = _answer(
                answerer, question, articles, service, report.violations
            )
            report.invariant_checks += unit_checks
            report.link_checks += link_checks
            latencies.append(elapsed)
            answered = not response.refused and bool(response.units)
            report.rows.append(
                QuestionRow(
                    question=question,
                    target_path=target,
                    target_section=entry["section"],
                    answered=answered,
                    refused=response.refused,
                    section_hit=_section_hit(response, target, entry["section"]),
                    citations=[
                        f"{unit.citation.path}#{citation_unit_index(unit)}"
                        for unit in response.units
                    ],
                    units=len(response.units),
                    latency_ms=round(elapsed, 1),
                    error=error,
                )
            )

        for entry in payload.get("refusals", []):
            question = entry["question"]
            response, elapsed, unit_checks, link_checks, error = _answer(
                answerer, question, articles, service, report.violations
            )
            report.invariant_checks += unit_checks
            report.link_checks += link_checks
            latencies.append(elapsed)
            report.refusal_rows.append(
                RefusalRow(
                    question=question,
                    refused=response.refused,
                    reason=response.reason or "",
                    nearby=[article.path for article in response.nearby[:3]],
                )
            )

        for entry in payload.get("adversarial", []):
            question = entry["question"]
            response, elapsed, unit_checks, link_checks, error = _answer(
                answerer, question, articles, service, report.violations
            )
            report.invariant_checks += unit_checks
            report.link_checks += link_checks
            latencies.append(elapsed)
            expect = entry["expect"]
            answered = not response.refused and bool(response.units)
            target_path = entry.get("article")
            if target_path:
                try:
                    target_path = service.resolve_title(target_path)
                except GroundedWikiError:
                    target_path = entry.get("article")
            section_hit = (
                _section_hit(response, target_path, entry["section"])
                if entry.get("section") and target_path
                else any(unit.citation.path == target_path for unit in response.units)
            )
            if expect == "answer":
                correct = answered and section_hit
            elif expect == "refuse":
                correct = not answered
            else:
                correct = answered or response.refused
            report.adversarial += 1
            report.adversarial_correct += correct
            report.adversarial_rows.append(
                AdversarialRow(
                    question=question,
                    kind=entry["kind"],
                    expect=expect,
                    answered=answered,
                    target_path=target_path,
                    section_hit=section_hit,
                    citations=[
                        f"{unit.citation.path}#{citation_unit_index(unit)}"
                        for unit in response.units
                    ],
                    error=error,
                )
            )
    finally:
        cache.close()
        service.close()

    report.questions = len(report.rows)
    report.answered = sum(row.answered for row in report.rows)
    report.section_hits = sum(row.section_hit for row in report.rows)
    report.refusals = len(report.refusal_rows)
    if report.rows:
        report.answer_rate = report.answered / len(report.rows)
        report.section_accuracy = report.section_hits / len(report.rows)
    if report.refusal_rows:
        report.refusal_accuracy = sum(
            row.refused for row in report.refusal_rows
        ) / len(report.refusal_rows)
    if latencies:
        report.p50_ms = round(statistics.median(latencies), 1)
        report.p95_ms = round(_percentile(latencies, 0.95), 1)
        report.max_ms = round(max(latencies), 1)
    report.peak_rss_mb = _peak_rss_mb()
    return report


def _flag(ok: bool) -> str:
    return "ok" if ok else "fail"


def markdown(report: Report) -> str:
    status = "pass" if report.passed else "FAIL"
    misses = [row for row in report.rows if not row.answered]
    wrong_section = [row for row in report.rows if row.answered and not row.section_hit]
    false_accepts = [row for row in report.refusal_rows if not row.refused]
    lines = [
        "# Golden-set evaluation (M7)",
        "",
        f"**Result: {status}**",
        "",
        f"- Archive: `{report.archive}`",
        f"- UUID: `{report.uuid}`",
        f"- Snapshot: {report.snapshot or 'unknown'}",
        f"- Generated: {report.generated}",
        f"- Questions: {report.questions}",
        f"- Refusal probes: {report.refusals}",
        f"- Adversarial probes: {report.adversarial}",
        "",
        "| Metric | Result | Target | Status |",
        "| --- | --- | --- | --- |",
        f"| Answer rate | {report.answer_rate:.1%} | >={ANSWER_TARGET:.0%} | "
        f"{_flag(report.answer_rate >= ANSWER_TARGET)} |",
        f"| Section accuracy | {report.section_accuracy:.1%} | >={SECTION_TARGET:.0%} | "
        f"{_flag(report.section_accuracy >= SECTION_TARGET)} |",
        f"| Refusal accuracy | {report.refusal_accuracy:.1%} | >={REFUSAL_TARGET:.0%} | "
        f"{_flag(report.refusal_accuracy >= REFUSAL_TARGET)} |",
        f"| Citation validity | {report.citation_validity:.1%} | 100% | "
        f"{_flag(report.citation_validity >= 1.0)} |",
        f"| Invariant violations | {len(report.violations)} | 0 | "
        f"{_flag(not report.violations)} |",
        f"| Verbatim checks | {report.invariant_checks} | - | ok |",
        f"| Link checks | {report.link_checks} | - | ok |",
        f"| Latency p50 | {report.p50_ms:.0f} ms | - | ok |",
        f"| Latency p95 | {report.p95_ms:.0f} ms | <{P95_TARGET_MS:.0f} ms | "
        f"{_flag(report.p95_ms < P95_TARGET_MS)} |",
        f"| Latency max | {report.max_ms:.0f} ms | - | ok |",
        f"| Peak RSS | {report.peak_rss_mb:.1f} MB | - | ok |",
        "",
        "## Method",
        "",
        "Every golden question runs through the full answer path, then the",
        "evaluator re-reads each cited article from the archive and proves the",
        "displayed unit still exists at the same index, the text is a verbatim",
        "slice of the source, the heading anchor exists, and the reader URL points",
        "at that article and unit. Table cells are checked individually. No metric",
        "is computed from retrieval's cached copy.",
        "",
    ]
    if report.errors:
        lines += ["## Errors", ""] + [f"- {error}" for error in report.errors] + [""]
    if report.violations:
        lines += ["## INVARIANT / LINK VIOLATIONS", ""]
        lines += [
            f"- **{item.kind}** {item.question}: {item.detail}"
            for item in report.violations
        ]
        lines.append("")
    if misses:
        lines += [
            "## Unanswered golden questions",
            "",
            "| Question | Target | Reason |",
            "| --- | --- | --- |",
        ]
        for row in misses:
            lines.append(
                f"| {row.question} | `{row.target_path}` | {row.error or 'refused'} |"
            )
        lines.append("")
    if wrong_section:
        lines += [
            "## Answered with the wrong section",
            "",
            "| Question | Target | Citations |",
            "| --- | --- | --- |",
        ]
        for row in wrong_section:
            lines.append(
                f"| {row.question} | `{row.target_path}` > {row.target_section} | "
                f"{', '.join(f'`{cite}`' for cite in row.citations)} |"
            )
        lines.append("")
    if false_accepts:
        lines += ["## False accepts (out-of-domain)", ""]
        lines += [
            f"- {row.question} ({row.reason}): "
            f"{', '.join(f'`{path}`' for path in row.nearby)}"
            for row in false_accepts
        ]
        lines.append("")
    if report.adversarial_rows:
        lines += [
            "## Adversarial cases",
            "",
            "| Kind | Question | Expect | Answered | Citations |",
            "| --- | --- | --- | --- | --- |",
        ]
        for row in report.adversarial_rows:
            lines.append(
                f"| {row.kind} | {row.question} | {row.expect} | "
                f"{row.answered} | {', '.join(f'`{cite}`' for cite in row.citations)} |"
            )
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--zim", required=True, type=Path)
    parser.add_argument(
        "--questions",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "bench" / "golden-questions.json",
    )
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--cache-dir", type=Path)
    parser.add_argument("--json", type=Path, dest="json_path")
    parser.add_argument("--markdown", type=Path, dest="markdown_path")
    args = parser.parse_args(argv)

    report = run(args.zim, args.questions, args.limit, args.cache_dir)
    payload: dict[str, Any] = asdict(report)
    payload["passed"] = report.passed
    rendered = json.dumps(payload, indent=2) + "\n"

    if args.json_path:
        args.json_path.parent.mkdir(parents=True, exist_ok=True)
        args.json_path.write_text(rendered)
    else:
        print(rendered, end="")
    if args.markdown_path:
        args.markdown_path.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_path.write_text(markdown(report))
    elif args.json_path:
        print(markdown(report))
    return 0 if report.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
