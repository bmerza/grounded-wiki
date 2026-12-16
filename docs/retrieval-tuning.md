# Retrieval tuning (M7)

This note records how the ranking and refusal thresholds were tuned against the
golden set, which features moved the metrics, and the final configuration that
produced `docs/golden-eval.json`. The evaluator is the source of truth: every
number below is reproducible with

```sh
uv run python scripts/build_golden_set.py   # regenerates bench/golden-questions.json
uv run python scripts/eval_golden.py \
  --zim data/zim/wikipedia_en_medicine_maxi_2026-10.zim \
  --json docs/golden-eval.json --markdown docs/golden-eval.md
```

## Final result

| Metric | Result | Target |
| --- | --- | --- |
| Answer rate | 100.0% | >= 90% |
| Section accuracy | 99.6% | >= 80% |
| Refusal accuracy | 100.0% | >= 95% |
| Citation validity | 100.0% | 100% |
| Invariant violations | 0 | 0 |
| Latency p50 / p95 | 237 ms / 528 ms | p95 < 900 ms |
| Peak RSS | 269 MB | - |

The single "wrong section" in the report is `What causes Schizophrenia?`, where
the answer cites the article's `Causes` section instead of the `Risk factors`
section the generator picked. `Causes` is a defensible, same-article answer; the
golden label is a generation artifact. **Product decision (2026-12-16, Bogdan
Merza):** keep this as acceptable for v0.1 and show a footnote in documentation
and release notes: when a citation lands in a relevant section, it may still not
be the exact subsection the user cared about.

## Starting point

The first full evaluation (before tuning) scored section accuracy 57.2% with an
answer rate of 98.8%. The dominant failure was answering from the article lead or
a generic `Overview` paragraph instead of the section that matches the question
shape, and answering from a sibling article ("Abdominal angina" for "Angina").

## Levers that moved the metrics

1. **Section intent.** Question shape is read from the raw question (`used for`,
   `side effects`, `signs/symptoms`, `causes`, `diagnosis`, `treatment`,
   `prevention`, `prognosis`, ...) and matched against headings, because the
   question words are often stopwords by the time tokens reach the scorer.
   Intent applies only to prose units. This was the largest single gain.
2. **Title is context for every section.** Body coverage includes title tokens,
   so a section that says "Symptoms include ..." scores as if it named the
   disease. Without this, a related article that repeats the disease name wins.
3. **Subject title focus and exact-title bonus.** The subject concept must cover
   at least half of the title (`min_support=0.50`), and a title fully covered by
   the subject earns an extra bonus. This drops sibling pages with a shared
   adjective ("Abdominal angina", "Ludwig's angina") below the exact article.

   Note: the title is tokenized without a disambiguator, so `Depression (mood)`
   is treated as `Depression`; otherwise the most obvious article loses to
   narrow subtypes.
4. **Subject anchor.** The concept that names the thing asked about — after
   "of"/"for", otherwise the first subject concept — must appear in the title.
   This is what refuses "What is the chemical symbol for gold?" (no page about
   gold in a medical archive) instead of quoting "Chemical nomenclature".
5. **Refusal floor.** `min_score` was raised from 0.45 to 0.55 and
   `min_coverage` stays 0.6. Golden questions bottomed out at score 0.60 with
   coverage >= 0.67, while off-topic questions scored well below, so this
   separates the two populations without refusing real questions.
6. **Media and formula intent.** A question naming an image/figure/photo, or a
   formula, gets a bonus for units that carry media or the formula row. This
   makes the adversarial image/table/formula cases resolve to the unit that
   actually contains the artifact.

## Deliberate extraction change

The formula adversarial case exposed that infobox rows were dropped entirely.
A curated subset of factual infobox rows (`INFOBOX_LABELS`: formula, routes of
administration, metabolism, half-life, excretion, bioavailability, ATC code,
legal status, pregnancy category, addiction liability) is now emitted as
`table_row` units with the infobox cells kept verbatim. The rest of the infobox
(pronunciation, trade names, licensing links) is still excluded, so branding and
navigation never become answer material.

## Final weights

`src/grounded_wiki/retrieve.py::RetrievalConfig`

| Feature | Weight |
| --- | --- |
| body coverage (body + title + heading concepts) | 0.45 |
| heading coverage (heading concepts only) | 0.15 |
| exact content phrase | 0.12 |
| lead bonus | 0.04 |
| title focus | 0.18 |
| exact title (focus >= 1.0) | 0.25 |
| lead coverage | 0.06 |
| search rank | 0.04 |
| section intent | 0.18 |
| media intent | 0.20 |
| formula intent | 0.25 |

Thresholds: `min_coverage=0.6`, `min_score=0.55`, `min_support=0.50`,
`dedup_similarity=0.80`, `timeout_seconds=10`.

The weights are configuration, not constants sprinkled through the scorer, so an
evaluation run can record exactly which ranking produced a metric and a future
archive can be re-tuned without touching the algorithm.
