#!/usr/bin/env python3
"""Archive gate: read-only health checks for a ZIM archive.

Implements the blocking M0 checkpoint from docs/linux-web-phase1.md:

* open time and resident memory after opening
* archive metadata and entry counts
* presence of a full-text index
* five representative searches with snippets
* streaming of one image entry larger than 5 MB, in chunks
* extraction smoke test on 20 random articles

Usage:
    uv run python scripts/archive_gate.py data/zim/<archive>.zim
    uv run python scripts/archive_gate.py --json report.json <archive>
"""

from __future__ import annotations

import argparse
import json
import os
import resource
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from libzim.reader import Archive
from libzim.search import Query, Searcher
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from grounded_wiki.paths import asset_path

SEARCH_QUERIES = [
    "aspirin",
    "hypertension",
    "insulin resistance",
    "randomized controlled trial",
    "malaria",
]

CHUNK = 256 * 1024
LARGE_IMAGE_THRESHOLD = 5 * 1024 * 1024
# Assets are not "user entries": they cannot be enumerated, only looked up.
# Sample articles by stride for a deterministic, alphabet-spread scan.
ASSET_SAMPLE_STRIDE = 97
ASSET_SAMPLE_ARTICLES = 2_000


def peak_rss_mb() -> float:
    """Peak RSS in MiB. ru_maxrss is bytes on macOS and KiB on Linux."""
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if sys.platform == "darwin":
        return value / (1024 * 1024)
    return value / 1024


def current_rss_mb() -> float:
    """Current RSS in MiB, so a delta means something after a high-water mark."""
    try:
        out = subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())])
    except (OSError, subprocess.SubprocessError):
        return peak_rss_mb()
    return int(out.strip()) / 1024


@dataclass
class SearchReport:
    query: str
    estimated: int
    results: list[dict[str, str]] = field(default_factory=list)


@dataclass
class ImageReport:
    path: str
    mimetype: str
    size_bytes: int
    chunks: int
    seconds: float
    rss_delta_mb: float
    threshold_met: bool


@dataclass
class ParseReport:
    sampled: int = 0
    ok: int = 0
    redirects: int = 0
    errors: list[str] = field(default_factory=list)
    paragraphs: int = 0
    headings: int = 0
    tables: int = 0
    figures: int = 0


def find_largest_image(archive: Archive) -> tuple[str, str, int] | None:
    """Largest image reachable from a deterministic sample of articles."""
    best: tuple[str, str, int] | None = None
    seen: set[str] = set()
    articles = 0
    for index, entry in enumerate(archive.iter_by_path()):
        if index % ASSET_SAMPLE_STRIDE:
            continue
        if articles >= ASSET_SAMPLE_ARTICLES:
            break
        try:
            item = entry.get_item()
            if "html" not in item.mimetype:
                continue
            html = bytes(item.content).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - sampling must not abort the gate
            continue
        articles += 1
        tree = HTMLParser(html)
        for node in tree.css("img, video, source"):
            src = node.attrs.get("src") or node.attrs.get("data-src")
            if not src:
                continue
            path = asset_path(src)
            if path in seen:
                continue
            seen.add(path)
            if not archive.has_entry_by_path(path):
                continue
            try:
                asset = archive.get_entry_by_path(path).get_item()
            except Exception:  # noqa: BLE001
                continue
            if best is None or asset.size > best[2]:
                best = (path, asset.mimetype, asset.size)
    return best


def stream_image(archive: Archive, path: str) -> ImageReport:
    entry = archive.get_entry_by_path(path)
    before = current_rss_mb()
    started = time.perf_counter()
    item = entry.get_item()
    total = 0
    chunks = 0
    view = item.content
    for offset in range(0, item.size, CHUNK):
        piece = view[offset : offset + CHUNK]
        total += len(piece)
        chunks += 1
    elapsed = time.perf_counter() - started
    return ImageReport(
        path=path,
        mimetype=item.mimetype,
        size_bytes=total,
        chunks=chunks,
        seconds=round(elapsed, 3),
        rss_delta_mb=round(current_rss_mb() - before, 1),
        threshold_met=total >= LARGE_IMAGE_THRESHOLD,
    )


def parse_samples(archive: Archive, count: int, seed: int) -> ParseReport:
    """Parse a deterministic, alphabet-spread sample of article entries."""
    report = ParseReport()
    stride = 37
    offset = seed % stride
    for index, entry in enumerate(archive.iter_by_path()):
        if report.sampled >= count:
            break
        if index % stride != offset:
            continue
        try:
            item = entry.get_item()
        except Exception as exc:  # noqa: BLE001
            report.errors.append(f"{entry.path}: unreadable entry ({exc})")
            report.sampled += 1
            continue
        if "html" not in item.mimetype:
            continue
        try:
            html = bytes(item.content).decode("utf-8", "replace")
            tree = HTMLParser(html)
            body = tree.body
            if body is None:
                raise ValueError("no body")
            text = body.text(separator=" ", strip=True)
        except Exception as exc:  # noqa: BLE001 - gate wants the count, not a raise
            report.errors.append(f"{entry.path}: {exc}")
            report.sampled += 1
            continue
        report.sampled += 1
        if len(text) < 200:
            # Redirects and stubs are expected content, not extraction failures.
            report.redirects += 1
            continue
        report.ok += 1
        report.paragraphs += len(tree.css("p"))
        report.headings += len(tree.css("h1, h2, h3, h4"))
        report.tables += len(tree.css("table"))
        report.figures += len(tree.css("figure, img"))
    return report


def run(path: Path, samples: int, seed: int) -> dict[str, object]:
    size = path.stat().st_size
    started = time.perf_counter()
    archive = Archive(str(path))
    open_seconds = time.perf_counter() - started

    payload: dict[str, object] = {
        "archive": {
            "path": str(path),
            "size_bytes": size,
            "open_seconds": round(open_seconds, 3),
            "rss_after_open_mb": round(peak_rss_mb(), 1),
            "uuid": str(archive.uuid),
            "has_checksum": archive.has_checksum,
            "has_fulltext_index": archive.has_fulltext_index,
            "has_title_index": archive.has_title_index,
            "entry_count": archive.entry_count,
            "article_count": archive.article_count,
            "media_count": archive.media_count,
            "main_entry": archive.main_entry.path,
            "metadata": {},
        },
        "searches": [],
        "image": None,
        "parse": None,
    }

    meta = payload["archive"]["metadata"]
    assert isinstance(meta, dict)
    for key in ("Title", "Language", "Date", "Creator", "Publisher", "Scraper", "Flavour", "Tags"):
        try:
            meta[key] = archive.get_metadata(key).decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001
            meta[key] = f"<missing: {exc}>"

    searcher = Searcher(archive)
    for query in SEARCH_QUERIES:
        started = time.perf_counter()
        search = searcher.search(Query().set_query(query))
        results = search.get_results(0, 5)
        report = SearchReport(query=query, estimated=search.get_estimated_matches())
        for result in results:
            report.results.append(
                {
                    "path": result.path,
                    "title": result.title,
                    "snippet_chars": str(len(result.snippet)),
                    "snippet": result.snippet[:160],
                }
            )
        report_seconds = round(time.perf_counter() - started, 3)
        payload["searches"].append({**asdict(report), "seconds": report_seconds})

    image = find_largest_image(archive)
    if image is None:
        payload["image"] = {"found": False, "note": "no image assets reachable from the sample"}
    else:
        payload["image"] = {"found": True, **asdict(stream_image(archive, image[0]))}

    payload["parse"] = asdict(parse_samples(archive, samples, seed))
    payload["rss_peak_mb"] = round(peak_rss_mb(), 1)
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run archive health checks.")
    parser.add_argument("zim", type=Path, help="path to a .zim archive")
    parser.add_argument("--samples", type=int, default=20, help="articles to parse (default: 20)")
    parser.add_argument("--seed", type=int, default=20260101, help="sampling seed")
    parser.add_argument("--json", type=Path, help="write the full report as JSON")
    args = parser.parse_args(argv)

    if not args.zim.is_file():
        print(f"error: no such archive: {args.zim}", file=sys.stderr)
        return 2

    report = run(args.zim, args.samples, args.seed)
    text = json.dumps(report, indent=2)
    print(text)
    if args.json:
        args.json.write_text(text + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
