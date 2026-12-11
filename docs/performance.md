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

## Consequences for the design

- No per-request handle pooling; one process, one handle.
- HTML cache is bounded by both entry count and bytes
  (64 entries / 32 MiB by default) so memory does not scale with article size.
- The asset endpoint streams 256 KiB chunks from a `memoryview`; memory is
  bounded by the single entry being served.
- Multi-process scaling, if ever needed, is a deployment change: run N workers
  with `--zim` each, which is why the archive path is a flag.
