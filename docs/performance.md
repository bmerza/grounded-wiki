# Concurrency Policy and Benchmark

Chosen policy: **one `libzim` archive handle, guarded by a re-entrant reader
lock**. Per-request handles were benchmarked and rejected on evidence, not
taste. Recorded for ISSUE-011.

Reproduce:

```bash
uv run python scripts/bench_concurrency.py \
  data/zim/wikipedia_en_medicine_maxi_2026-10.zim \
  --json docs/concurrency-2026-10.json
```

Host: macOS 27.2.1, arm64, Python 3.12.16, python-libzim 4.1.0.
Archive: `wikipedia_en_medicine_maxi_2026-10`, UUID `f0902c7c-…`.

## Workload

1,200 deterministic operations: 40% full-text search (5 results), 30% HTML
article read, 30% asset read plus full chunk iteration. The mix matches phase 1
traffic, where each answer triggers one search and a few article/asset reads.

## Results

| Workers | Handles | ops/s | p50 | p95 | p99 | Corrupted | Errors |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 1 | **153.9** | 0.05 ms | 22.5 ms | 22.7 ms | 0 | 0 |
| 4 | 1 | **171.9** | 16.8 ms | 57.9 ms | 88.7 ms | 0 | 0 |
| 4 | 4 | 152.7 | 24.7 ms | 65.2 ms | 75.7 ms | 0 | 0 |

Full-content re-read and hash of every distinct entry: **0 integrity problems**.
The 4-handle run was 11% *slower* than the locked single handle.

## Reading the numbers

- **Search is the cost, and it is serialised by the GIL.** A search takes
  ~22 ms inside `libzim`'s C++ Xapian layer; Python-side work adds little. Four
  threads gain ~12% throughput, because the C++ call is effectively a critical
  section regardless of how many `Archive` objects exist.
- **Four handles buy nothing and cost memory.** Each open handle adds ~28 MiB
  RSS (124 MiB vs 96 MiB). Since throughput does not improve, the lock wins:
  same speed, less memory, one code path.
- **Tail latency grows under concurrency**, as expected for a serialised
  resource: p95 goes from 22 ms to 58 ms at 4-way. For a local single-user web
  UI this is invisible. If phase 2 needs multi-user throughput, the answer is a
  process pool with one archive per process, not threads — that also removes the
  GIL, at the cost of ~30 MiB per process.
- **The lock is not a throughput limiter; the search call is.** ~170 ops/s is two
  orders of magnitude above what a single user can generate.

## Why the lock exists at all

`libzim` documents neither thread safety nor the lifetime of the `memoryview`
returned by `Item.content`. A stress test of 320 concurrent full reads across 8
threads produced no corruption, but that is evidence about one version, not a
guarantee. The lock makes correctness independent of the binding's internals.
Reads hold it briefly: bytes are copied out or a `memoryview` is taken, and
chunked streaming happens outside the critical section.

## Full-archive validation (M9, 2026-12-16)

Archive: `/Volumes/Poze/models/wikipedia/wikipedia_en_all_maxi_2026-08.zim`
(`Wikipedia`, 2026-08-25, `eng`, uuid `50e94998-c1ec-b5e7-ec34-499f1d907c30`,
119 GB, 30,142,521 entries, 21,673,012 articles, 8,469,385 media, fulltext+title
index). SHA-256 was verified by the operator before this run (not re-verified by
this script). The archive was not modified.

Hardware/baseline: macOS (Apple Silicon, 16 GB RAM), archive on local mounted
volume (`/Volumes/Poze`), cache on the same volume
(`/Volumes/Poze/models/wikipedia/grounded-wiki-cache`, 1.1 TB free reported by
`--check`). Python 3.12.16, libzim 4.1.0.

Command used:

```bash
uv run grounded-wiki \
  --zim /Volumes/Poze/models/wikipedia/wikipedia_en_all_maxi_2026-08.zim \
  --cache-dir /Volumes/Poze/models/wikipedia/grounded-wiki-cache \
  --host 127.0.0.1 --port 8115 --log-level warning
```

Workload: 83 mixed questions (50 medicine benchmark + 30 sampled golden
questions + 8 general/full-wiki questions). Measured via local HTTP `/api/ask`.

| Scenario | n | p50 | p95 | max | Notes |
| --- | ---: | ---: | ---: | ---: | --- |
| Sequential, mixed (cold-ish cache state) | 83 | 1637 ms | 2478 ms | 3193 ms | 82 answered, 1 refused |
| 4 parallel clients, same 40 queries | 40 | 577 ms | 896 ms | 955 ms | no errors |
| Burst, 8 workers, 50 requests | 50 | 1186 ms | 1567 ms | 1731 ms | wall 7756 ms, 50/50 HTTP 200 |
| Cold process + fresh cache, 30 medicine questions | 30 | 326 ms | 555 ms | 678 ms |  |
| Warm process + warm cache, same 30 | 30 | 91 ms | 149 ms | 177 ms |  |

Sample full-archive answers (all grounded, no refusal): "What is aspirin used
for?" 67 ms; "What causes tuberculosis?" 1088 ms; "What is the capital of
France?" 208 ms; "How does a diesel engine work?" 245 ms; "Who was Napoleon
Bonaparte?" 96 ms.

Memory: RSS ~271 MB after 40 warm queries (process tree sampled via `ps`).

Abuse/robustness (covered by automated tests and live probes): malformed payloads
return 422; empty/NUL/control-char queries return 422; oversize query returns
422; 100-request medicine-archive burst returned only 200 responses and no 500s.
Huge-image and malformed-table cases are bounded by archive-reader behavior and
the extraction/asset tests; no crash observed.

Golden-set evaluation on the full archive was run with the same 250-question
medicine-oriented golden set (`scripts/eval_golden.py`, cache at
`/Volumes/Poze/models/wikipedia/grounded-wiki-eval-full-cache`, report
`docs/golden-eval-full.md`). Result: answer rate 90.8%, section accuracy 89.2%,
citation validity 100%, invariant violations 0; but refusal accuracy 70.0% because
the medicine-only "out-of-domain" probes (France, Tokyo, Hamlet, speed of light,
closest planet, yen) are answerable from the full Wikipedia (so the system answered
correctly; the probe set is medicine-calibrated). Latency p50 5858 ms / p95 10495 ms
and some queries hit the 10 s retrieval timeout — consistent with full-archive
search cost. This is a **drift check, not a release gate** for the full archive.
The medicine-archive golden metrics remain the calibrated quality gate.

Decision / note (accepted by Bogdan Merza, 2026-12-16): RSS and crash-safety
acceptance are met. Sequential mixed p95 on the 119 GB archive is above the 800 ms
stretch target because full-archive Xapian search dominates; parallel/burst and
warm-cache latencies are well below it for warmed working sets. **Accepted for
v0.1** as a known performance characteristic; recorded as a v0.2 performance item
(narrower search, prewarm, or process pool) — not a correctness or grounding defect.

## Consequences for the design

- No per-request handle pooling; one process, one handle.
- HTML cache is bounded by both entry count and bytes
  (64 entries / 32 MiB by default) so memory does not scale with article size.
- The asset endpoint streams 256 KiB chunks from a `memoryview`; memory is
  bounded by the single entry being served.
- Multi-process scaling, if ever needed, is a deployment change: run N workers
  with `--zim` each, which is why the archive path is a flag.
