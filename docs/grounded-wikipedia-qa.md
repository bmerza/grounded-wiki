# Grounded Wikipedia Q&A — Level A (Quote Mode)

Design note for an offline, on-device question-answering feature over English
Wikipedia (ZIM). Scope: chat-style questions, answers with citations, no
hallucination guarantee by construction.

Wikipedia articles are not plain text. They contain diagrams, photographs,
tables, and rendered formulas, and an answer that drops them can be incomplete
or misleading. This design treats media as part of the answer.

---

## 1. The Golden Rule

> **No displayed unit — sentence, table row, caption, formula, or image — may
> exist outside the cited source.**

Every unit shown in an answer must be traceable to a specific Wikipedia article
and, where applicable, a specific section. Text spans are shown verbatim.
Images, diagrams, and formulas are shown as stored in the source, not
regenerated or described.

This is not a quality guideline. It is the invariant the whole system is built
around. If a unit cannot be matched to a source location, it is not shown.

Corollaries:

- The answer is assembled, not generated. Nothing is paraphrased, rephrased, or
  "summarized" by a model.
- Titles, section names, and links come from index metadata extracted at build
  time — never from a model's memory.
- Images and diagrams are displayed from the source archive, with their
  original caption and license information.
- A span that depends on a figure must carry that figure, or the answer is
  incomplete. "As shown in the figure" without the figure is not a valid answer.
- If no sufficiently relevant unit exists, the system says so. Refusal is a
  valid, expected answer.

---

## 2. Why Level A

Three possible levels were considered:

| Level | Who writes the answer | Hallucination guarantee | Cost |
| --- | --- | --- | --- |
| **A. Quote mode** | Nobody — verbatim source units are displayed | **Zero, by construction** | Lowest |
| **B. Extractive** | A model only *selects and orders* existing sentences, each validated as a substring of a candidate | Near zero, machine-checkable | Medium |
| **C. Generative** | A model rewrites freely from retrieved context | Reduced, but never zero | Highest |

**Level A was chosen** for the following reasons:

1. **The guarantee is structural, not statistical.** Levels B and C reduce
   hallucination; only A makes it impossible. There is no model that could
   invent text, because no model is in the answer path.
2. **It matches the actual requirement.** The product promise is "answers with
   sources", not "an AI that knows everything". Quote mode delivers exactly
   that promise.
3. **Media is preserved exactly.** A generated answer would have to *describe*
   a diagram, a photograph, or a formula — and describing an image from
   parametric memory is a hallucination vector. Quote mode shows the real
   asset with its real caption.
4. **Attribution is exact.** Wikipedia text is CC BY-SA. A verbatim span with a
   visible article and section link is the cleanest possible attribution.
   Model-generated text raises derivative-work questions that quote mode avoids.
5. **It runs on any phone.** No LLM weights, no GPU, no extra RAM beyond the
   ZIM file and an index. Answer latency is search latency: roughly 100–400 ms.
6. **It is auditable.** Any answer can be checked by opening the link. Users can
   verify, not trust.
7. **It is maintainable.** A new Wikipedia snapshot means a new index. There is
   no model to retrain, no drift, no prompt regression.
8. **Refusal is honest.** When recall fails, the system shows nearby articles
   instead of improvising. A system that says "I don't know" is more credible
   than one that guesses.

Level B remains an optional future layer: the model may only reorder and drop
candidate sentences, and a mechanical validator enforces that every surviving
sentence is a normalized substring of a cited candidate. Level C is a non-goal.

---

## 3. Worked Examples

### 3.1 How it looks in chat

**User asks:** "What dose of aspirin is taken during a heart attack?"

**Answer:**

> *According to Wikipedia:*
>
> "In patients with acute myocardial infarction, a 300 mg dose of aspirin is
> administered, chewed, as soon as possible."
> — **[1] Aspirin → Heart attack and stroke**
>
> "The maintenance dose after the acute event is 75–100 mg per day."
> — **[2] Antiplatelet drug → Dosing**
>
> *Sources: 2 articles · snapshot 2026-11*

Both spans are verbatim from the installed snapshot, and each carries a section
link. The quoted text above is illustrative; the real answer contains the exact
snapshot text, and the string is never stored in application code.

### 3.2 How the answer is assembled

**User asks:** "What dose of aspirin is taken during a heart attack?"

**Pipeline:**

1. Normalize the query: lowercase, expand "MI" → "myocardial infarction".
2. Search the index (libzim/Xapian or SQLite FTS5) → top 10–20 articles.
3. Split candidate sections into units: sentences, list items, table rows,
   figure captions, formulas.
4. Score with BM25 + query-term coverage + proximity + a lead-paragraph boost.
5. Deduplicate units that appear in several articles.
6. Select the 1–3 highest-scoring units and attach any figure they depend on.
7. Render them verbatim with citations.

**Links:**

- Offline: `zim://wikipedia_en_all_maxi/A/Aspirin#Heart_attack_and_stroke`
- Optional online mapping:
  `https://en.wikipedia.org/wiki/Aspirin#Heart_attack_and_stroke`

The section anchor is the real `id` attribute extracted from the ZIM HTML at
index time. It is never derived by slugifying the heading text — articles with
duplicate section names would produce dead links.

### 3.3 A question answered by a lead paragraph and a figure

**User asks:** "What is aspirin?"

**Rendered answer:**

> "«verbatim lead paragraph of the Aspirin article»"
> — **[1] Aspirin**
>
> ![Aspirin chemical structure](«image path from ZIM»)
> *«verbatim caption»* — image from **[1]**, «license and attribution as stored
> with the file»

Here the lead-paragraph boost matters: the first paragraph is the canonical
short answer for definitional questions. The figure is included because the
article's lead depends on it; a definition of a chemical compound without its
structure is a weaker answer. The caption is never rewritten — it is the
article's caption in the snapshot language.

### 3.4 A question answered by a table

**User asks:** "What are the typical aspirin doses by indication?"

**Rendered answer:**

> "«verbatim table excerpt from the Aspirin article, section 'Dosage', with the
> rows that match the query»"
> — **[1] Aspirin → Dosage**

Tables are first-class units, not decoration. A table row is quoted as-is,
including headers needed to read it. The system may show a subset of rows
relevant to the question, but it may not reformat values or compute new ones.

### 3.5 A question with no good answer

**User asks:** "Which country in Europe has the largest population density right now?"

**Rendered answer:**

> "I couldn't find a passage that answers this. Closest articles:"
>
> - **[1] List of European countries by population density**
> - **[2] Area and population of European countries**

No synthesis is attempted. The user gets the raw source to draw the conclusion
from, with a link. This is a deliberate outcome, not a failure.

---

## 4. Media Handling

### 4.1 Why this cannot be text-only

`wikipedia_en_all_nopic` removes images. That includes more than photographs:

- diagrams and anatomical illustrations
- chemical structures and reaction schemes
- charts, plots, and timelines
- maps embedded in articles
- **rendered formulas** — Wikipedia math is served as images or SVG; without
  them, equations vanish or render as broken placeholders

For medicine, chemistry, engineering, and mathematics articles, a text-only
build produces answers that are technically verbatim but factually incomplete.

### 4.2 ZIM variant trade-off

| Variant | Approx. size | Media | Rendered math | Verdict |
| --- | --- | --- | --- | --- |
| `wikipedia_en_all_maxi` | ~100–130 GB | all images and diagrams | intact | Correct choice if storage allows |
| `wikipedia_en_all_nopic` | ~50–55 GB | stripped | broken or missing | Only acceptable for a text-first product with explicit caveats |

There is no variant that keeps diagrams but drops photographs at reasonable
cost without a custom build. A custom media-subset build is possible but adds a
maintenance pipeline and is out of scope for the first release.

### 4.3 What the index stores per unit

At build time, each unit carries its provenance:

- `article_path`, `article_title`
- `section_id`, `section_path`
- `unit_type`: `paragraph` | `list_item` | `table_row` | `caption` | `formula`
- `text` for text units
- `image_path`, `image_alt`, `image_caption`, `image_license` for media
- `formula_source` (LaTeX/MathML) when present
- `snapshot_date`

Figure association: when a paragraph contains a figure reference ("as shown
below", "see diagram"), attach the nearest preceding figure in the same section,
plus its caption. This is a deterministic build-time rule, recorded in the index
so the renderer does not guess at runtime.

### 4.4 Rendering rules

- Images and diagrams are loaded lazily from the ZIM via a content provider.
- The caption is displayed verbatim; it is part of the answer, not a tooltip.
- Tapping an image opens it full-screen with the article link and the license
  line.
- Formulas are displayed from the source asset or MathML. If only LaTeX source
  is available, render it locally and label the rendering as a reconstruction.
- A media unit that fails to decode is dropped and replaced with its caption
  and a link. A broken-image icon is not an acceptable answer.

### 4.5 Media licensing

Text is CC BY-SA; images are not necessarily. Many files are CC BY-SA or public
domain, but English Wikipedia also contains non-free files used under fair use.
Consequences:

- Show per-file attribution and license, sourced from the ZIM metadata.
- Do not bundle ZIM media inside the application package. Download the archive
  as user data at runtime.
- Treat redistribution of non-free files as a legal review item before any
  store submission.

---

## 5. Limits

### 5.1 Question classes

| Question type | Example | Supported |
| --- | --- | --- |
| Definition | "What is aspirin?" | Yes — lead paragraph plus figure |
| Factual lookup | "What dose is used for X?" | Yes — targeted section |
| Symptom / property lists | "What are the symptoms of Y?" | Yes — list or table units |
| Visual identification | "What does the structure of X look like?" | Yes — shows the actual image with caption |
| Figure interpretation | "Explain what this diagram shows" | No — can show the figure and caption, cannot reason about it |
| Multi-entity comparison | "Compare A and B" | Partially — one cited unit per entity, no merged conclusion |
| Aggregation / ranking | "Largest country in Europe" | No — shows the table row, does not compute |
| Multi-hop reasoning | "Who founded the city where X was born?" | No |
| Synthesis across 10+ articles | "Summarize the history of…" | No |

In short: **lookup questions work well; inference and interpretation questions
do not.**

### 5.2 Snapshot freshness

Answers are valid for the ZIM snapshot that is installed, not "as of today".
The UI must show the snapshot date next to the sources. There is no live
verification while offline.

### 5.3 Recall is bounded by the index

If the phrase used by the user does not appear in an article, the unit will not
be found. Mitigations: query normalization, a small synonym list, and spelling
tolerance. Indexing figure captions and alt text improves recall for
media-dependent questions but does not make the system omniscient.

### 5.4 Answer granularity

A single sentence can be misleading out of context. The renderer must show
enough of the surrounding span (whole sentence, plus the preceding sentence when
needed) to preserve meaning. A table row without its header is likewise a bug.

### 5.5 Media recall

Some answers live only in an image: a schematic, a photograph, a chart. If the
figure has no caption or meaningful alt text, the index has nothing to match
against and the question fails. This is an accepted limitation of a text-and-
metadata retrieval system. Do not compensate by having a model describe the
image.

### 5.6 Anchor and asset integrity

Every stored `article_path`, `heading_id`, and `image_path` must be verified at
build time. Broken links and missing assets are worse than no answer, because
they break the trust the whole design depends on.

### 5.7 Language

English Wikipedia only. One index, one language, no translation layer. Query
normalization targets English morphology and spelling; mixed-language questions
are out of scope.

---

## 6. Non-goals

- Training a model on Wikipedia (LoRA or otherwise) to "teach" it facts.
- Precomputing embeddings for every article.
- Free-form generation without a verification path.
- Describing, interpreting, or captioning images with a model.
- Answering questions that require arithmetic, ranking, or multi-hop inference.
- Presenting any unit that is not verbatim from a cited source location.

---

## 7. Implementation Invariants

A build or PR is only acceptable if all of these hold:

1. Every displayed sentence is a normalized substring of a cited source span.
2. Every displayed table row, formula, caption, or image is byte-identical to
   the source asset or text.
3. Every unit carries an article link and, when applicable, a section anchor
   extracted from the source HTML.
4. Every image carries its caption and license/attribution metadata.
5. There is a calibrated relevance threshold below which the system refuses and
   shows nearby articles instead.
6. The snapshot date is shown with the sources.
7. No model is in the answer path at Level A.
8. No answer text, title, caption, or description is assembled from model
   memory, slugs, or fallback strings.
