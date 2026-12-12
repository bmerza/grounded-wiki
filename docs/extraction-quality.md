# Extraction quality gate (ISSUE-019)

**Result: pass**

- Archive: `data/zim/wikipedia_en_medicine_maxi_2026-10.zim`
- UUID: `f0902c7c-81ad-0490-6f91-fecc14810992`
- Snapshot: 2026-10-10
- Sample: 50 articles (stride 37, seed 0)
- Generated: 2026-12-12 00:45 UTC

| Metric | Result | Threshold | Status |
| --- | --- | --- | --- |
| Articles parsed | 50 | 50 requested |  |
| Section anchors | 529 |  |  |
| Missing heading ids (flagged) | 0 |  |  |
| Anchor mismatches | 0 | 0 | ok |
| Duplicate heading groups | 2 | distinct anchors | ok |
| Units | 1716 |  |  |
| Citable units | 1716 |  |  |
| Non-citable (math/no-id) | 0 |  |  |
| Sentences | 2842 |  |  |
| Units in skipped sections | 0 | 0 | ok |
| Offset mismatches | 0 | 0 | ok |
| Substring failures | 0 | 0 | ok |
| Paragraph coverage | 99.7% | >=95% | ok |
| Media references | 87 (43 captioned) |  |  |
| Formula units | 0 |  |  |

## Method

Articles are sampled deterministically from `iter_by_path()` by stride, so the
sample is reproducible without storing an article list. Each article is parsed
by the production extractor, then independently re-read from HTML for heading
ids and normalized source text.

The substring property covers paragraphs, list items, captions, blockquotes,
and table rows. Formula units are exempt because their text comes from the
MathML annotation or fallback alt text, which prose flattening intentionally
omits; formulas are never presented as sentences.

Table rows store the verbatim row text for the invariant and the expanded
cell grid (rowspan/colspan applied) for rendering.
