# Golden-set evaluation (M7)

**Result: pass**

- Archive: `data/zim/wikipedia_en_medicine_maxi_2026-10.zim`
- UUID: `f0902c7c-81ad-0490-6f91-fecc14810992`
- Snapshot: 2026-10-10
- Generated: 2026-12-14 01:03 UTC
- Questions: 250
- Refusal probes: 20
- Adversarial probes: 5

| Metric | Result | Target | Status |
| --- | --- | --- | --- |
| Answer rate | 100.0% | >=90% | ok |
| Section accuracy | 99.6% | >=80% | ok |
| Refusal accuracy | 100.0% | >=95% | ok |
| Citation validity | 100.0% | 100% | ok |
| Invariant violations | 0 | 0 | ok |
| Verbatim checks | 705 | - | ok |
| Link checks | 705 | - | ok |
| Latency p50 | 237 ms | - | ok |
| Latency p95 | 528 ms | <900 ms | ok |
| Latency max | 823 ms | - | ok |
| Peak RSS | 269.3 MB | - | ok |

## Method

Every golden question runs through the full answer path, then the
evaluator re-reads each cited article from the archive and proves the
displayed unit still exists at the same index, the text is a verbatim
slice of the source, the heading anchor exists, and the reader URL points
at that article and unit. Table cells are checked individually. No metric
is computed from retrieval's cached copy.

## Answered with the wrong section

| Question | Target | Citations |
| --- | --- | --- |
| What causes Schizophrenia? | `Schizophrenia` > Risk factors | `Schizophrenia#29`, `Schizophrenia#30`, `Childhood_schizophrenia#21` |

## Adversarial cases

| Kind | Question | Expect | Answered | Citations |
| --- | --- | --- | --- | --- |
| image | What does the chemical structure image of aspirin show? | answer | True | `Aspirin#19`, `Aspirin#22` |
| table | What are the typical doses of aspirin for pain in adults? | answer | True | `Aspirin#84`, `Aspirin#85` |
| formula | What is the chemical formula of aspirin? | answer | True | `Aspirin#8`, `Aspirin#16` |
| disambiguation | What is burn? | either | True | `Burn#0`, `Burn#1`, `Burn#2` |
| redirect | What are the symptoms of depression? | answer | True | `Depression_(mood)#1`, `Depression_(mood)#5`, `Catatonic_depression#5` |
