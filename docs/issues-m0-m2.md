# Issue List — Phase 1, Milestones M0–M2

Ready-to-paste tracker issues for the Linux + Web UI build. Titles below are the
issue titles; each block is the issue body.

Companion documents:

- `grounded-wikipedia-qa.md` — product rules and limits
- `linux-web-phase1.md` — full plan, milestones, risks

---

## Label set

| Label | Meaning |
| --- | --- |
| `phase:linux` | Phase 1 work |
| `area:infra` | repo, CI, packaging, host |
| `area:zim` | archive access and streaming |
| `area:extraction` | HTML → units |
| `area:data` | cache and persistence |
| `type:task` | normal implementation work |
| `type:gate` | blocking checkpoint, must close before dependents start |
| `prio:p0` | blocking |
| `prio:p1` | normal |

Milestones: `M0 Foundations`, `M1 Zim Access`, `M2 Extraction`.
Global definition of done: tests added, docs updated, no regression of the
verbatim invariant, and no new runtime network dependency.

---

# M0 — Foundations and Archive Gate

## ISSUE-001 — Bootstrap the repository and tooling

**Labels:** `phase:linux`, `area:infra`, `type:task`, `prio:p0`
**Estimate:** 0.5 d
**Depends on:** —

**Context**
Start the project with a reproducible Python toolchain so later issues do not
each invent their own setup.

**Tasks**
- Create repo layout: `src/grounded_wiki/`, `tests/`, `docs/`, `web/`.
- Add `pyproject.toml` with pinned Python 3.12, `uv` lockfile, `ruff` (lint +
  format), `mypy`, `pytest`, `pytest-cov`.
- Add `Makefile` or `justfile` targets: `setup`, `lint`, `typecheck`, `test`,
  `run`.
- Add `.gitignore`, `.editorconfig`, pre-commit hook running ruff.

**Acceptance**
- `uv sync` succeeds from clean checkout.
- `uv run ruff check .`, `uv run mypy src`, `uv run pytest` all pass on the
  skeleton.
- No application code yet beyond an importable package.

---

## ISSUE-002 — Add GPL-3.0 license, README, and scope docs

**Labels:** `phase:linux`, `area:infra`, `type:task`, `prio:p0`
**Estimate:** 0.5 d
**Depends on:** ISSUE-001

**Context**
`libzim` is GPL-3.0, so the combined work must be GPL-3.0-or-later. This must be
explicit from the first commit, not retrofitted.

**Tasks**
- Add `LICENSE` with GPL-3.0-or-later text and SPDX headers where practical.
- README: what it is, what it is not (no LLM, no generation), install, run,
  where to get a ZIM, attribution obligations.
- Add `docs/golden-rule.md` summarizing the verbatim invariant and linking the
  design note.
- Add `docs/attribution.md`: CC BY-SA for text, per-file licenses for media,
  non-free media caveat.

**Acceptance**
- License and README present; README states GPL-3.0-or-later and the reason.
- A new reader can explain the golden rule after reading `docs/golden-rule.md`.

---

## ISSUE-003 — CI pipeline using the small fixture only

**Labels:** `phase:linux`, `area:infra`, `type:task`, `prio:p0`
**Estimate:** 0.5 d
**Depends on:** ISSUE-001, ISSUE-006

**Context**
The full archive is ~130 GB and must never be pulled by CI.

**Tasks**
- Add GitHub Actions (or equivalent) workflow: setup Python + uv, cache deps,
  run lint, typecheck, tests.
- Download/cache only the small ZIM fixture, keyed by checksum.
- Fail the build on any test that attempts a network call at runtime.

**Acceptance**
- CI is green on the skeleton.
- Workflow log shows the small fixture only; no reference to the full archive.

---

## ISSUE-004 — Provision the reference host and the 130 GB archive

**Labels:** `phase:linux`, `area:infra`, `type:task`, `prio:p0`
**Estimate:** 1 d + download wall-clock
**Depends on:** —

**Context**
The full English `wikipedia_en_all_maxi` archive is the primary dataset from M0
onward. Everything is validated against it, not against a toy file.

**Tasks**
- Verify host capacity: ≥200 GB free disk, 16 GB RAM recommended, stable
  network during download.
- Create the canonical path `/srv/grounded-wiki/zim/` with correct ownership and
  read-only permissions for the service user.
- Download `wikipedia_en_all_maxi` (~130 GB) from the official Kiwix source.
- Verify the published checksum; record size, snapshot date, and SHA-256.
- Document the exact source URL, retrieval date, and verification command.

**Acceptance**
- Archive present at the canonical path and readable by the service user.
- Checksum matches the published value.
- `docs/archive.md` contains size, date, SHA-256, source URL, and host specs.

---

## ISSUE-005 — Archive gate report (blocking)

**Labels:** `phase:linux`, `area:zim`, `type:gate`, `prio:p0`
**Estimate:** 1 d
**Depends on:** ISSUE-004

**Context**
This is the go/no-go checkpoint. If the archive cannot be opened cheaply, cannot
be searched, or cannot serve media, the architecture changes before any feature
work starts.

**Tasks**
- Open the archive read-only with `libzim`; measure time-to-open and RSS.
- Run five representative searches; confirm non-empty results and snippets.
- Confirm a full-text index is present; record what happens if it is not.
- Stream one image entry larger than 5 MB in chunks; measure peak memory.
- Parse 20 random articles; count extraction/decoding errors.
- Record all numbers and commands in `docs/archive.md`.

**Acceptance**
- Time-to-open and RSS within the plan budget (open < 5 s, RSS < 1 GB).
- Five searches return results with snippets.
- A >5 MB image streams without loading the whole entry into RAM.
- The 20-article parse reports its error count explicitly.
- **Blocker:** M1 issues do not start until this issue is closed.

---

## ISSUE-006 — Small ZIM fixture for tests and CI

**Labels:** `phase:linux`, `area:infra`, `type:task`, `prio:p1`
**Estimate:** 0.5 d
**Depends on:** ISSUE-004

**Context**
Tests need a deterministic, small archive that exercises real Wikipedia markup:
paragraphs, lists, tables, figures, formulas, redirects, and disambiguation.

**Tasks**
- Choose a small public ZIM (hundreds of MB) with rich markup.
- Pin its checksum and record the source.
- Store it outside git; provide `scripts/fetch-fixture.sh` and a cache path
  convention for CI.
- Document which articles the tests rely on, including one with a figure and one
  with a table.

**Acceptance**
- `scripts/fetch-fixture.sh` reproduces the fixture from scratch.
- At least one test article contains a figure, one a table, one a formula.
- CI can run the full suite using only this fixture.

---

# M1 — ZIM Access Layer

## ISSUE-007 — ZimService lifecycle and metadata

**Labels:** `phase:linux`, `area:zim`, `type:task`, `prio:p0`
**Estimate:** 1 d
**Depends on:** ISSUE-005

**Tasks**
- Implement `ZimService` wrapping `libzim.reader.Archive` in read-only mode.
- Expose archive title, language, snapshot date, article count, and UUID.
- Load config from CLI/env: archive path, cache dir, host, port, threshold.
- Fail fast with actionable messages: missing file, unreadable, corrupt,
  missing index.

**Acceptance**
- Service starts against the full archive and the fixture.
- `/api/health` reports archive metadata and whether the index is available.
- Corrupt/missing archive produces a clear error, not a traceback.

---

## ISSUE-008 — Path registry, redirects, and normalization

**Labels:** `phase:linux`, `area:zim`, `type:task`, `prio:p0`
**Estimate:** 1 d
**Depends on:** ISSUE-007

**Tasks**
- Resolve article path ↔ display title, including namespace prefixes.
- Detect and follow redirects with a loop limit.
- URL-decode and normalize paths consistently; reject empty and root paths.
- Document the path format used in citations. This archive uses the new
  namespace scheme: bare paths (`Aspirin`), no `A/` prefix.

**Acceptance**
- Redirect chains resolve to the final article.
- Unit tests cover percent-encoding, redirect loops, and missing entries.

---

## ISSUE-009 — Entry reader and chunked streaming

**Labels:** `phase:linux`, `area:zim`, `type:task`, `prio:p0`
**Estimate:** 1 d
**Depends on:** ISSUE-007

**Tasks**
- Read entry bytes via `libzim`; detect MIME from entry metadata or extension.
- Implement chunked iteration so large media never fully materializes.
- Add small in-memory LRU for hot HTML entries; configurable size cap.
- Add unit tests for HTML, image, and missing entry.

**Acceptance**
- Reading an image does not exceed a documented memory ceiling. Measured: memory
  is bounded by the single entry being served, because `Item.content` is a
  `memoryview` and chunks are zero-copy. The 5 MB case moves to M9 (this archive
  contains no asset that large).
- LRU hit/miss counters exposed for debugging.

---

## ISSUE-010 — Asset endpoint with security controls

**Labels:** `phase:linux`, `area:zim`, `type:task`, `prio:p0`
**Estimate:** 1 d
**Depends on:** ISSUE-009

**Tasks**
- `GET /api/asset/{path}` serving images, CSS, and fonts from the archive.
- MIME whitelist; reject anything outside it.
- Path traversal protection and explicit 404 for missing entries.
- `ETag`/`Cache-Control`; support `Range` for large media.
- Bind to loopback by default; document how to change host.

**Acceptance**
- Traversal attempts (`../`, encoded variants) return 404.
- Browser caches assets; range request returns 206 with correct bytes.
- No archive file outside the requested entry is ever read.

---

## ISSUE-011 — Concurrency policy and benchmark

**Labels:** `phase:linux`, `area:zim`, `type:task`, `prio:p1`
**Estimate:** 0.5 d
**Depends on:** ISSUE-009

**Context**
`libzim` handles are not guaranteed safe for concurrent reads; the answer path
must not corrupt state under load.

**Tasks**
- Implement and document one policy: single handle + reader lock, or per-request
  handles.
- Add a benchmark with 4 parallel clients issuing searches and entry reads.
- Record throughput and p95 latency in `docs/performance.md`.

**Acceptance**
- No errors or corrupted output under 4-way concurrency.
- Chosen policy is documented with numbers, not opinion.

---

# M2 — Content Extraction

## ISSUE-012 — Section parsing with real heading anchors

**Labels:** `phase:linux`, `area:extraction`, `type:task`, `prio:p0`
**Estimate:** 1 d
**Depends on:** ISSUE-009

**Tasks**
- Parse article HTML with `selectolax`; build a section tree from heading tags.
- Capture the **real** `id` attribute of each heading as the anchor.
- Build `section_path` (e.g. `Medical use > Heart attack and stroke`).
- Handle duplicate/missing IDs: mark the section unanchored rather than inventing
  a slug.

**Acceptance**
- For 50 sample articles, every anchor matches the source `id`.
- Duplicate heading text produces distinct, correct anchors.
- Sections without IDs are flagged and excluded from citation candidates.

---

## ISSUE-013 — Unit extraction: paragraphs, lists, tables, captions

**Labels:** `phase:linux`, `area:extraction`, `type:task`, `prio:p0`
**Estimate:** 2 d
**Depends on:** ISSUE-012

**Tasks**
- Extract units with `unit_type`: `paragraph`, `list_item`, `table_row`,
  `caption`.
- Tables: keep header cells with each row; preserve cell order; record the
  caption.
- Lists: one unit per item, with the list's lead-in sentence as context.
- Preserve character offsets into normalized source text for the verbatim check.
- Skip empty/whitespace-only units.

**Acceptance**
- Every unit's text is a substring of its source at the recorded offsets.
- A table row renders readably with its headers.
- Unit counts for three fixture articles match a reviewed expectation file.

---

## ISSUE-014 — Sentence segmentation with offsets

**Labels:** `phase:linux`, `area:extraction`, `type:task`, `prio:p0`
**Estimate:** 1 d
**Depends on:** ISSUE-013

**Tasks**
- Integrate `syntok`; handle abbreviations, decimals, and citations markers.
- Never split inside a parenthetical or a quoted title.
- Keep span offsets so retrieval can return exact substrings, not re-joined
  fragments.

**Acceptance**
- Golden file of 50 tricky sentences splits correctly.
- Offsets round-trip: slicing the source at the offsets yields the sentence.
- No sentence crosses a unit boundary.

---

## ISSUE-015 — Figure association rules

**Labels:** `phase:linux`, `area:extraction`, `type:task`, `prio:p0`
**Estimate:** 1 d
**Depends on:** ISSUE-013

**Tasks**
- Collect `figure`, `img`, and infobox media with captions and alt text.
- Attach the nearest preceding figure when a paragraph references a figure
  ("as shown", "see diagram", "figure").
- Always attach the lead/infobox image to the lead unit when present.
- Store license/attribution metadata per file; mark non-free files explicitly.

**Acceptance**
- Fixture article with a figure yields the correct association.
- No unit gets a figure from a different section.
- Media without captions are flagged so the UI can avoid implying interpretation.

---

## ISSUE-016 — Formula handling

**Labels:** `phase:linux`, `area:extraction`, `type:task`, `prio:p1`
**Estimate:** 1 d
**Depends on:** ISSUE-013

**Tasks**
- Detect math nodes: MathML, SVG, and image-based formulas with LaTeX alt text.
- Store `formula_source` (MathML or LaTeX) plus asset path.
- Define fallback order: MathML → source SVG → rendered LaTeX → alt text.
- Make formulas eligible as answer units only when the question matches their
  textual context.

**Acceptance**
- Fixture formula renders through the documented fallback chain.
- No formula is presented as a sentence.
- Missing assets degrade to alt text, never to a broken image.

---

## ISSUE-017 — Noise filtering

**Labels:** `phase:linux`, `area:extraction`, `type:task`, `prio:p1`
**Estimate:** 1 d
**Depends on:** ISSUE-013

**Tasks**
- Drop navigation boxes, edit links, "References", "External links", "See also",
  and maintenance banners.
- Flag disambiguation pages; do not cite them as answers.
- Keep hatnotes only when textually useful.

**Acceptance**
- Noise units absent from extraction output on 20 sample articles.
- Disambiguation pages are detected and returned only as `nearby`, never as
  cited units.

---

## ISSUE-018 — SQLite unit cache with invalidation

**Labels:** `phase:linux`, `area:data`, `type:task`, `prio:p0`
**Estimate:** 1 d
**Depends on:** ISSUE-013

**Tasks**
- Schema: `articles(zim_uuid, path, title, parsed_at)`,
  `units(id, zim_uuid, path, unit_type, section_path, anchor, text, offsets,
  media_json, license_json)`.
- Key everything by `zim_uuid + path`; ZIMs are immutable.
- Invalidate the whole cache when the archive UUID changes.
- Provide `--rebuild-cache` and a safe concurrent-read strategy.

**Acceptance**
- Second query for the same article avoids re-parsing (measurable).
- Swapping the ZIM produces a clean cache with no stale rows.
- Cache corruption is detected and rebuilt, not fatal.

---

## ISSUE-019 — Extraction quality report and property tests

**Labels:** `phase:linux`, `area:extraction`, `type:gate`, `prio:p0`
**Estimate:** 1 d
**Depends on:** ISSUE-013, ISSUE-014, ISSUE-015

**Tasks**
- Property test: for every extracted unit, normalized text is a substring of
  normalized source HTML text.
- Coverage report over 50 articles: visible paragraph coverage ≥95%, zero
  cross-section units, zero invented anchors.
- Commit a reviewed expectation file for three fixture articles.
- Publish the report to `docs/extraction-quality.md`.

**Acceptance**
- 100% of units pass the substring property.
- Coverage and anchor metrics meet the thresholds above.
- The gate report is linked from the plan and reviewed before M3 starts.

---

## Board summary

| ID | Title | Est. | Depends on | Labels |
| --- | --- | --- | --- | --- |
| 001 | Bootstrap repo and tooling | 0.5 | — | infra, p0 |
| 002 | License, README, scope docs | 0.5 | 001 | infra, p0 |
| 003 | CI with fixture only | 0.5 | 001, 006 | infra, p0 |
| 004 | Provision host + 130 GB archive | 1+ | — | infra, p0 |
| 005 | **Archive gate (blocking)** | 1 | 004 | zim, gate, p0 |
| 006 | Small ZIM fixture | 0.5 | 004 | infra, p1 |
| 007 | ZimService lifecycle and metadata | 1 | 005 | zim, p0 |
| 008 | Path registry and redirects | 1 | 007 | zim, p0 |
| 009 | Entry reader and streaming | 1 | 007 | zim, p0 |
| 010 | Asset endpoint security | 1 | 009 | zim, p0 |
| 011 | Concurrency policy and benchmark | 0.5 | 009 | zim, p1 |
| 012 | Section parsing and anchors | 1 | 009 | extraction, p0 |
| 013 | Unit extraction | 2 | 012 | extraction, p0 |
| 014 | Sentence segmentation with offsets | 1 | 013 | extraction, p0 |
| 015 | Figure association | 1 | 013 | extraction, p0 |
| 016 | Formula handling | 1 | 013 | extraction, p1 |
| 017 | Noise filtering | 1 | 013 | extraction, p1 |
| 018 | SQLite unit cache | 1 | 013 | data, p0 |
| 019 | **Extraction quality gate** | 1 | 013–015 | extraction, gate, p0 |

Total ≈ 16.5 engineer-days plus archive download wall-clock.
