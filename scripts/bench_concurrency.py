"""Concurrency benchmark for :class:`grounded_wiki.zim.ZimService`.

Answers ISSUE-011 with numbers instead of opinion: one archive handle guarded by
an ``RLock`` (the policy in ``zim.py``) under 1 and 4 concurrent workers, plus a
four-handle variant for comparison.

Two things are measured separately:

* the **serve** step (what a request actually does): search, read HTML, or read
  and chunk an asset;
* **verification**, done outside the timed window. Every result is fingerprinted
  (size plus a hash of the head bytes) and compared with a single-threaded
  baseline, and full asset bytes are re-checked once at the end. A throughput
  number must not be able to hide truncated or corrupted output.

Usage:
    uv run python scripts/bench_concurrency.py data/zim/<archive>.zim
    uv run python scripts/bench_concurrency.py <archive> --json docs/concurrency.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from grounded_wiki.zim import ZimService

if TYPE_CHECKING:
    from collections.abc import Sequence

SEARCH_QUERIES = ("aspirin", "hypertension", "insulin resistance", "malaria", "aspirin dose")
ASSET_PATHS = (
    "_assets_/d1f33b1cb42dc60ec0e42c6954875701/Acetylsalicylic_acid.jpg",
    "_assets_/d1f33b1cb42dc60ec0e42c6954875701/Aspirin-B-3D-balls.png",
    "_assets_/d1f33b1cb42dc60ec0e42c6954875701/Volume_rendered_CT_scan_of_abdominal_and_pelvic_blood_vessels_(smaller).gif",
)
ARTICLE_PATHS = ("Aspirin", "Ibuprofen", "Hypertension", "Malaria", "Insulin_resistance")

HEAD_BYTES = 4096


@dataclass(frozen=True)
class Operation:
    """One unit of work with a stable identity for verification."""

    kind: str
    target: str

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.target}"


@dataclass(frozen=True)
class Served:
    """Fingerprint of a served result, cheap enough to compute inside timing."""

    size: int
    digest: str


@dataclass
class Metrics:
    workers: int
    handles: int
    operations: int
    seconds: float
    throughput_per_second: float
    p50_ms: float
    p95_ms: float
    p99_ms: float
    max_ms: float
    mismatches: int
    errors: list[str] = field(default_factory=list)


def workload(size: int) -> list[Operation]:
    """Deterministic mix: 40% search, 30% article, 30% asset."""
    operations: list[Operation] = []
    for index in range(size):
        bucket = index % 10
        if bucket < 4:
            operations.append(Operation("search", SEARCH_QUERIES[index % len(SEARCH_QUERIES)]))
        elif bucket < 7:
            operations.append(Operation("article", ARTICLE_PATHS[index % len(ARTICLE_PATHS)]))
        else:
            operations.append(Operation("asset", ASSET_PATHS[index % len(ASSET_PATHS)]))
    return operations


def serve(service: ZimService, operation: Operation) -> Served:
    """Do the work a request does and return a cheap fingerprint of the result."""
    if operation.kind == "search":
        page = service.search(operation.target, limit=5)
        payload = "|".join(f"{hit.path}:{hit.title}" for hit in page.hits)
        return Served(
            size=page.estimated_matches,
            digest=hashlib.blake2b(payload.encode(), digest_size=8).hexdigest(),
        )
    data = service.read(operation.target)
    head = bytes(data.content[:HEAD_BYTES])
    if operation.kind == "asset":
        total = sum(len(chunk) for chunk in service.iter_chunks(data))
        return Served(size=total, digest=hashlib.blake2b(head, digest_size=8).hexdigest())
    return Served(size=data.size, digest=hashlib.blake2b(head, digest_size=8).hexdigest())


def verify_full_content(service: ZimService, operations: Sequence[Operation]) -> list[str]:
    """Hash every asset and article in full once, outside the timed window."""
    problems: list[str] = []
    seen: set[str] = set()
    for operation in operations:
        if operation.kind == "search" or operation.key in seen:
            continue
        seen.add(operation.key)
        data = service.read(operation.target)
        digest = hashlib.blake2b(bytes(data.content), digest_size=8).hexdigest()
        again = service.read(operation.target)
        if hashlib.blake2b(bytes(again.content), digest_size=8).hexdigest() != digest:
            problems.append(f"{operation.target}: content changed between reads")
        if data.size != len(data.content):
            problems.append(f"{operation.target}: size {data.size} != buffer {len(data.content)}")
    return problems


def run(
    services: Sequence[ZimService],
    operations: Sequence[Operation],
    workers: int,
    baseline: dict[str, Served],
) -> Metrics:
    from concurrent.futures import ThreadPoolExecutor

    def task(pair: tuple[int, Operation]) -> tuple[float, Served | None, str | None, str]:
        index, operation = pair
        service = services[index % len(services)]
        started = time.perf_counter()
        try:
            served = serve(service, operation)
        except Exception as exc:  # noqa: BLE001 - recorded, not raised
            return (time.perf_counter() - started) * 1000.0, None, str(exc), operation.key
        return (time.perf_counter() - started) * 1000.0, served, None, operation.key

    started = time.perf_counter()
    latencies: list[float] = []
    mismatches = 0
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = pool.map(task, enumerate(operations))
        for elapsed_ms, served, error, key in results:
            if error is not None:
                errors.append(f"{key}: {error}")
                continue
            if served != baseline[key]:
                mismatches += 1
            latencies.append(elapsed_ms)
    seconds = time.perf_counter() - started
    latencies.sort()

    def percentile(p: float) -> float:
        if not latencies:
            return 0.0
        index = min(int(round(p * (len(latencies) - 1))), len(latencies) - 1)
        return round(latencies[index], 2)

    return Metrics(
        workers=workers,
        handles=len(services),
        operations=len(operations),
        seconds=round(seconds, 3),
        throughput_per_second=round(len(operations) / seconds, 2) if seconds else 0.0,
        p50_ms=percentile(0.50),
        p95_ms=percentile(0.95),
        p99_ms=percentile(0.99),
        max_ms=round(latencies[-1], 2) if latencies else 0.0,
        mismatches=mismatches,
        errors=errors,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--json", type=Path, help="write the report here")
    parser.add_argument("--scale", type=float, default=1.0, help="workload multiplier")
    args = parser.parse_args()

    operations = workload(int(1200 * args.scale))
    single = ZimService.open(args.archive)
    try:
        baseline = {operation.key: serve(single, operation) for operation in operations}
        runs = [run([single], operations, workers=1, baseline=baseline)]
        runs.append(run([single], operations, workers=4, baseline=baseline))
    finally:
        single.close()

    pool = [ZimService.open(args.archive) for _ in range(4)]
    try:
        pool_runs = [run(pool, operations, workers=4, baseline=baseline)]
    finally:
        for service in pool:
            service.close()

    service = ZimService.open(args.archive)
    try:
        integrity = verify_full_content(service, operations)
        cache = service.cache_stats
        info = service.info
    finally:
        service.close()

    report = {
        "archive": {
            "title": info.title,
            "uuid": info.uuid,
            "snapshot_date": info.snapshot_date,
            "file_size": info.file_size,
        },
        "policy": "single Archive handle + re-entrant reader lock",
        "workload": dict(Counter(operation.kind for operation in operations)),
        "runs": [asdict(entry) for entry in [*runs, *pool_runs]],
        "integrity_problems": integrity,
        "cache": cache,
    }
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2) + "\n")

    header = (
        f"{'workers':>7} {'handles':>7} {'ops':>6} {'seconds':>8} {'ops/s':>8} "
        f"{'p50':>7} {'p95':>7} {'p99':>7} {'bad':>4} {'err':>4}"
    )
    print(header)
    for entry in report["runs"]:
        print(
            f"{entry['workers']:>7} {entry['handles']:>7} {entry['operations']:>6} "
            f"{entry['seconds']:>8.2f} {entry['throughput_per_second']:>8.1f} "
            f"{entry['p50_ms']:>7.2f} {entry['p95_ms']:>7.2f} {entry['p99_ms']:>7.2f} "
            f"{entry['mismatches']:>4} {len(entry['errors']):>4}"
        )
    print(f"integrity problems: {len(integrity)}")
    print(f"cache: {cache}")
    return 0 if not integrity and not any(entry["errors"] for entry in report["runs"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
