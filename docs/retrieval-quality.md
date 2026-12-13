# Retrieval quality gate (M3)

**Result: pass**

- Archive: `data/zim/wikipedia_en_medicine_maxi_2026-10.zim`
- UUID: `f0902c7c-81ad-0490-6f91-fecc14810992`
- Snapshot: 2026-10-10
- Generated: 2026-12-13 01:15 UTC
- Questions: 50

| Metric | Result | Target | Status |
| --- | --- | --- | --- |
| Hit@1 | 90.0% | - | ok |
| Hit@3 | 100.0% | >=80% | ok |
| Refusal accuracy | 100.0% | >=80% | ok |
| Latency p50 | 303 ms | - | ok |
| Latency p95 | 536 ms | <800 ms | ok |
| Latency max | 715 ms | - | ok |

## Method

Each question runs through the production retriever with a SQLite article
cache. A hit means the resolved target article contributes one of the top
three ranked units. Questions are medical topics chosen before tuning; the
refusal set is out-of-domain and must not produce a citation.
