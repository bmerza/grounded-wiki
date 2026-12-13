#!/usr/bin/env python3
"""Retrieval gate: 50 medical questions, refusal set, and latency.

Reports article hit@1/hit@3, refusal accuracy, and p50/p95 latency. The hit is
article-level: a question counts when its target article contributes a selected
candidate. That is the number retrieval can control before answer assembly.

Usage:
    uv run python scripts/bench_retrieval.py \
        --zim data/zim/wikipedia_en_medicine_maxi_2026-10.zim \
        --json docs/retrieval-quality.json \
        --markdown docs/retrieval-quality.md
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from grounded_wiki.cache import ArticleCache  # noqa: E402 - path set above
from grounded_wiki.errors import GroundedWikiError  # noqa: E402
from grounded_wiki.retrieve import Retriever  # noqa: E402
from grounded_wiki.zim import ZimService  # noqa: E402

HIT_TARGET = 0.80
P95_TARGET_MS = 800.0
REFUSAL_TARGET = 0.80


@dataclass
class QuestionResult:
    question: str
    target: str
    accepted: bool
    reason: str
    confidence: float
    hit1: bool
    hit3: bool
    latency_ms: float
    articles: list[str] = field(default_factory=list)


@dataclass
class RefusalResult:
    question: str
    refused: bool
    reason: str
    confidence: float
    top_articles: list[str] = field(default_factory=list)


@dataclass
class Report:
    archive: str = ""
    uuid: str = ""
    snapshot: str = ""
    questions: int = 0
    refusals: int = 0
    hit1: float = 0.0
    hit3: float = 0.0
    refusal_accuracy: float = 0.0
    p50_ms: float = 0.0
    p95_ms: float = 0.0
    max_ms: float = 0.0
    rows: list[QuestionResult] = field(default_factory=list)
    refusal_rows: list[RefusalResult] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return (
            not self.errors
            and self.hit3 >= HIT_TARGET
            and self.p95_ms < P95_TARGET_MS
            and self.refusal_accuracy >= REFUSAL_TARGET
        )


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(fraction * len(ordered)) - 1)
    return ordered[index]


def run(
    zim: Path,
    questions_path: Path,
    limit: int,
    cache_dir: Path | None,
) -> Report:
    payload = json.loads(questions_path.read_text())
    service = ZimService.open(zim)
    if cache_dir is None:
        cache_dir = Path(tempfile.mkdtemp(prefix="grounded-wiki-bench-"))
    cache = ArticleCache(cache_dir / "articles.sqlite3", service.info.uuid)
    retriever = Retriever(service, cache)
    report = Report(
        archive=str(zim),
        uuid=service.info.uuid,
        snapshot=service.info.snapshot_date,
    )
    try:
        for entry in payload["questions"]:
            question = entry["question"]
            try:
                target = service.resolve_title(entry["article"])
            except GroundedWikiError as exc:
                report.errors.append(f"{question!r}: cannot resolve target: {exc.message}")
                continue
            started = time.perf_counter()
            result = retriever.retrieve(question, limit=limit)
            elapsed = (time.perf_counter() - started) * 1000
            articles = list(result.articles)
            report.rows.append(
                QuestionResult(
                    question=question,
                    target=target,
                    accepted=result.accepted,
                    reason=result.reason,
                    confidence=result.confidence,
                    hit1=target in articles[:1],
                    hit3=target in articles[:3],
                    latency_ms=round(elapsed, 1),
                    articles=articles[:5],
                )
            )
        for entry in payload.get("refusals", []):
            question = entry["question"]
            result = retriever.retrieve(question, limit=limit)
            report.refusal_rows.append(
                RefusalResult(
                    question=question,
                    refused=not result.accepted,
                    reason=result.reason,
                    confidence=result.confidence,
                    top_articles=list(result.articles[:3]),
                )
            )
    finally:
        cache.close()
        service.close()

    report.questions = len(report.rows)
    report.refusals = len(report.refusal_rows)
    if report.rows:
        report.hit1 = sum(row.hit1 for row in report.rows) / len(report.rows)
        report.hit3 = sum(row.hit3 for row in report.rows) / len(report.rows)
    if report.refusal_rows:
        report.refusal_accuracy = sum(row.refused for row in report.refusal_rows) / len(
            report.refusal_rows
        )
    latencies = [row.latency_ms for row in report.rows]
    if latencies:
        report.p50_ms = statistics.median(latencies)
        report.p95_ms = percentile(latencies, 0.95)
        report.max_ms = max(latencies)
    return report


def markdown(report: Report) -> str:
    status = "pass" if report.passed else "FAIL"
    misses = [row for row in report.rows if not row.hit3]
    false_accepts = [row for row in report.refusal_rows if not row.refused]
    lines = [
        "# Retrieval quality gate (M3)",
        "",
        f"**Result: {status}**",
        "",
        f"- Archive: `{report.archive}`",
        f"- UUID: `{report.uuid}`",
        f"- Snapshot: {report.snapshot or 'unknown'}",
        f"- Generated: {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}",
        f"- Questions: {report.questions}",
        "",
        "| Metric | Result | Target | Status |",
        "| --- | --- | --- | --- |",
        f"| Hit@1 | {report.hit1:.1%} | - | {_flag(report.hit1 > 0)} |",
        f"| Hit@3 | {report.hit3:.1%} | >={HIT_TARGET:.0%} | {_flag(report.hit3 >= HIT_TARGET)} |",
        f"| Refusal accuracy | {report.refusal_accuracy:.1%} | >={REFUSAL_TARGET:.0%} | "
        f"{_flag(report.refusal_accuracy >= REFUSAL_TARGET)} |",
        f"| Latency p50 | {report.p50_ms:.0f} ms | - | ok |",
        f"| Latency p95 | {report.p95_ms:.0f} ms | <{P95_TARGET_MS:.0f} ms | "
        f"{_flag(report.p95_ms < P95_TARGET_MS)} |",
        f"| Latency max | {report.max_ms:.0f} ms | - | ok |",
        "",
        "## Method",
        "",
        "Each question runs through the production retriever with a SQLite article",
        "cache. A hit means the resolved target article contributes one of the top",
        "three ranked units. Questions are medical topics chosen before tuning; the",
        "refusal set is out-of-domain and must not produce a citation.",
        "",
    ]
    if report.errors:
        lines += ["## Errors", ""]
        lines += [f"- {error}" for error in report.errors]
        lines.append("")
    if misses:
        lines += [
            "## Misses",
            "",
            "| Question | Target | Accepted | Top articles |",
            "| --- | --- | --- | --- |",
        ]
        for row in misses:
            lines.append(
                f"| {row.question} | `{row.target}` | {row.accepted} ({row.reason}) | "
                f"{', '.join(f'`{path}`' for path in row.articles[:3])} |"
            )
        lines.append("")
    if false_accepts:
        lines += ["## False accepts (out-of-domain)", ""]
        for row in false_accepts:
            lines.append(
                f"- {row.question} ({row.reason}, {row.confidence:.3f}): "
                f"{', '.join(f'`{path}`' for path in row.top_articles)}"
            )
        lines.append("")
    return "\n".join(lines)


def _flag(ok: bool) -> str:
    return "ok" if ok else "fail"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--zim", required=True, type=Path)
    parser.add_argument(
        "--questions",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "bench" / "medicine-questions.json",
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
