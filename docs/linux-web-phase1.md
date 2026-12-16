# Phase 1 — Linux + Web UI: Implementation Plan

Build the grounded Wikipedia Q&A engine as a local Linux service with a web
chat interface. This is the reference implementation for the design in
`grounded-wikipedia-qa.md`. Android is a later phase; the web UI and HTTP API
are built so they can be reused inside a WebView.

---

## 1. Scope

**In scope**

- Local Linux server, single process, no internet required at runtime.
- Reads an installed English Wikipedia ZIM archive (text, images, diagrams,
  tables, formulas).
- Chat-style web UI: ask a question, get verbatim cited spans with links.
- Reader view: open any article at the cited section, including media.
- Refusal path when nothing relevant is found.
- CLI, packaging, tests, and an evaluation harness.

**Out of scope (Phase 1)**

- Any LLM, generation, embeddings, or training.
- Android application.
- Authentication, multi-user, remote access.
- Content download/update management.
- Maps, education modules, and online AI modules.

---

## 2. Architecture

```
┌───────────────────────────── Linux host ─────────────────────────────┐
│                                                                      │
│  Browser ──HTTP──> FastAPI (127.0.0.1:8080)                          │
│                      ├── /api/ask        retrieval + answer assembly │
│                      ├── /article/*      reader page (HTML rewrite)  │
│                      ├── /api/article/*  parsed article JSON         │
│                      ├── /api/asset/*    images, CSS, media stream   │
│                      └── /               SPA (React build)           │
│                                                                      │
│  FastAPI ──> ZimService ──> libzim Archive (mmap, read-only)         │
│              ├── Searcher (Xapian index inside the ZIM)              │
│              ├── EntryReader (HTML, images, metadata)                │
│              └── UnitExtractor (sections, anchors, sentences,        │
│                                 tables, figures, formulas)           │
│                                                                      │
│  SQLite cache ── extracted units + score calibration (immutable key: │
│                   zim_uuid + entry_path)                             │
└──────────────────────────────────────────────────────────────────────┘
```

**Why this shape**

- `libzim` already contains the full-text index (Xapian), so there is no
  100 GB preprocessing step in Phase 1.
- The answer path contains no model, which preserves the golden rule by
  construction.
- The API is the stable contract; the Android phase will point a WebView at the
  same frontend and API.

---

## 3. Tech stack

| Layer | Choice | Reason |
| --- | --- | --- |
| Language | Python 3.12 | Official `libzim` bindings, fastest path to a working reader |
| HTTP | FastAPI + Uvicorn | Typed API, OpenAPI schema, async streaming |
| ZIM access | `libzim` (python-libzim) | Reading, search, metadata, random access |
| HTML parsing | `selectolax` | Fast, tolerant of real-world Wikipedia HTML |
| Sentence split | `syntok` | Fast, no model download |
| Cache | SQLite (stdlib `sqlite3`) | Zero-ops, file-based, easy to invalidate |
| Frontend | React + TypeScript + Vite + Tailwind | Reusable later in Android WebView |
| Data fetching | TanStack Query | Caching, loading/error states |
| Tests | pytest + httpx | Unit and API-level tests |
| Packaging | `uv`/`pipx`, optional Dockerfile | One-command install |
| License | **GPL-3.0-or-later** | `libzim` is GPLv3; the app must be compatible |

**Spike before committing:** M0's archive gate is the spike. Phase 1 runs against
`wikipedia_en_medicine_maxi` (~1.9 GB), which is dense enough to exercise real
markup, images, tables, and formulas. The gate verifies that `libzim` opens it
cheaply, returns search snippets, and serves media. Do not start M1 until it
passes. Scale validation on the full `wikipedia_en_all_maxi` (~119 GiB) moves to
M9, before v0.1.

---

## 4. Milestones and Tasks

Estimates are ideal engineer-days for one developer familiar with Python and
React. Total ≈ 48 days (9–10 weeks), excluding archive download wall-clock.

### M0 — Foundations and archive gate (3 d + download time)

- [ ] **T0.1** Create repo, `pyproject.toml`, `uv` lockfile, `ruff`, `mypy`,
      pytest config.
- [ ] **T0.2** Add **GPL-3.0-or-later** license (confirmed: required by
      `libzim`), README with scope and non-goals, and the golden-rule summary.
- [ ] **T0.3** CI: lint, typecheck, unit tests on push. CI must never download
      a production archive; it uses the small fixture only.
- [ ] **T0.4** Provision the development host: ≥20 GB free disk for the phase-1
      archive (1.9 GB) plus cache and headroom, and a canonical archive path
      (`data/zim/` in the repo, `/srv/grounded-wiki/zim/` on the Linux host).
- [ ] **T0.5** Download `wikipedia_en_medicine_maxi` (~1.9 GB) into the
      canonical path and verify its published checksum. Record file size,
      snapshot date, and SHA-256 in `docs/archive.md`.
- [ ] **T0.6** **Archive gate** (blocking): open the archive read-only, measure
      time-to-open and RSS, run five representative searches and confirm
      snippets are returned, confirm a full-text index is present, stream the
      largest available image asset in chunks, and parse 20 random articles while
      counting extraction errors. If the archive has no asset ≥5 MB (this
      variant recompresses media to WebP), record that and repeat the 5 MB check
      on the release archive in M9. Commit the numbers to
      `docs/archive-gate-<snapshot>.md`.
- [ ] **T0.7** Add one small ZIM fixture (hundreds of MB) for tests and CI, plus
      a documented procedure for regenerating it.

**Acceptance:** `uv run pytest` and `uv run ruff check` pass; the full archive
opens on the reference host; the gate report exists and is committed. **If the
gate fails — no index, open time or RSS out of budget, images unreadable — stop
and revise the architecture before starting M1.**


---

### M1 — ZIM access layer (4 d)

- [x] **T1.1** `ZimService`: open archive read-only, expose `uuid`, title,
      language, snapshot date, article count.
- [x] **T1.2** Path registry: resolve article path ↔ title, detect redirects,
      reject paths outside the archive.
- [x] **T1.3** Entry reader: fetch item bytes, detect MIME type, stream large
      entries in chunks.
- [x] **T1.4** Asset endpoint `/api/asset/{path}` with MIME whitelist, traversal
      protection, `ETag`/`Cache-Control`, and range support for large media.
- [x] **T1.5** Thread-safety policy: one archive handle plus a reader lock, or
      per-request handles; benchmark both.
- [x] **T1.6** Unit tests with the small fixture: read article, read image,
      reject `../` paths, missing entries.

**Acceptance:** serving an article image and the largest available asset works
without loading the whole entry into application memory beyond that entry;
traversal attempts return 404.

---

### M2 — Content extraction (6 d)

- [x] **T2.1** Parse article HTML into sections using heading tags; capture the
      real `id` attribute for each heading as the anchor.
- [x] **T2.2** Build `section_path` (e.g. `Medical use > Heart attack and
      stroke`) and a stable `unit_id`.
- [x] **T2.3** Unit extraction: paragraphs, list items, table rows (with
      headers), figure captions, formula nodes.
- [x] **T2.4** Sentence segmentation per unit; keep original text spans with
      character offsets so the verbatim check is exact.
- [x] **T2.5** Figure association: nearest preceding figure in the same section
      when a paragraph references a figure; always attach infobox/lead image to
      the lead unit.
- [x] **T2.6** Formula handling: keep MathML/SVG asset, alt text, and LaTeX when
      present.
- [x] **T2.7** Filter noise: navigation boxes, "References", "External links",
      edit links, disambiguation pages.
- [x] **T2.8** Cache extracted units in SQLite keyed by `zim_uuid + entry_path`;
      invalidate on archive UUID change.
- [x] **T2.9** Property tests: every extracted unit's text is a substring of the
      normalized source HTML text.

**Acceptance:** for 50 sample articles, extraction covers ≥95% of visible
paragraph text, every heading anchor matches the source `id`, and no unit
crosses a section boundary. Result: **pass** — 50 articles, 529 anchored
sections, 1,716 units, 99.7% paragraph coverage, zero anchor/offset/substring
failures. Report: [`docs/extraction-quality.md`](extraction-quality.md).

---

### M3 — Retrieval and ranking (5 d)

- [x] **T3.1** Query normalization: lowercase, strip punctuation, expand a small
      acronym dictionary (e.g. `MI` → `myocardial infarction`), optional
      spelling tolerance.
- [x] **T3.2** Call `libzim` search, take top N articles, fetch and extract
      units.
- [x] **T3.3** Unit scoring: BM25 signal from the search result, query-term
      coverage, proximity, section-heading match, lead-paragraph boost.
- [x] **T3.4** Deduplicate near-identical units across articles (normalized text
      hash + shingle similarity).
- [x] **T3.5** Diversity rule: at most two units per article unless the question
      names a single concept.
- [x] **T3.6** Refusal threshold in config; return nearby articles when below.
- [x] **T3.7** Benchmark harness: 50 questions, report p50/p95 latency and
      top-1/top-3 article hit rate.

**Acceptance:** p95 retrieval < 800 ms on the small ZIM; hit rate on the
development question set ≥ 80% before tuning.

---

### M4 — Answer API (3 d)

- [x] **T4.1** Define the JSON contract (see Section 5) with Pydantic models and
      publish OpenAPI.
- [x] **T4.2** `POST /api/ask`: assemble 1–3 cited units, attach images and
      captions, include snapshot date and per-source license metadata.
- [x] **T4.3** Enforce the golden rule server-side: reject any unit whose text
      is not a normalized substring of its source.
- [x] **T4.4** Refusal response with nearby article suggestions.
- [x] **T4.5** Error model: no archive, corrupt entry, unreadable image, timeout.
- [x] **T4.6** Tests: contract snapshot, refusal path, invariant violation
      returns 500 and logs the offending unit.

**Acceptance:** every response validates against the contract and passes the
substring invariant; refusal is explicit, never an empty 200.

---

### M5 — Web UI: chat (8 d)

- [x] **T5.1** Vite + React + Tailwind scaffold; build served by FastAPI at `/`.
- [x] **T5.2** Chat shell: input, submit, streaming-style loading state, history
      in `localStorage`, clear conversation.
- [x] **T5.3** Answer card: verbatim spans inside quotes, superscript citations,
      source chips with article and section.
- [x] **T5.4** Inline media: figure with caption and license line, tap to open
      full size.
- [x] **T5.5** Table rendering: header plus matching rows, no reformatting.
- [x] **T5.6** Formula rendering: MathML or source SVG; label reconstructions.
- [x] **T5.7** Refusal card: "I couldn't find a passage", list of nearby
      articles with links.
- [x] **T5.8** Snapshot banner: archive title, date, language, article count.
- [x] **T5.9** Empty/error states, keyboard shortcuts, mobile-responsive layout.
- [x] **T5.10** Accessibility pass: focus order, ARIA labels, contrast, no
      layout shift when images load.

**Acceptance:** the Section 3.1 example renders exactly as specified in
`grounded-wikipedia-qa.md`, including the citation links and the source footer.

---

### M6 — Reader view (4 d)

- [x] **T6.1** `/article/{path}` serves ZIM HTML with rewritten asset and link
      URLs, scripts stripped, and a sandboxed CSP.
- [x] **T6.2** Anchor navigation: scroll to the cited `id`, highlight the cited
      span and figure.
- [x] **T6.3** In-reader navigation: search box, back to chat, previous/next
      section, dark mode.
- [x] **T6.4** Cache rewritten HTML per article with LRU; invalidate on archive
      change.
- [x] **T6.5** Tests: link rewriting does not escape the archive; anchor scroll
      works for 20 sample citations.

**Acceptance:** clicking any citation lands on the exact section and highlights
the quoted span; images inside the article load.

---

### M7 — Quality and evaluation (5 d)

- [x] **T7.1** Build a golden set of 200–300 real questions with expected
      article(s) and section(s). — `scripts/build_golden_set.py`,
      `bench/golden-questions.json` (250 questions, 250 articles, 20 refusals).
- [x] **T7.2** Automated invariant suite: for every answer in the eval run,
      assert every displayed unit is a verbatim substring of its cited source.
      — `scripts/eval_golden.py`, re-reads each article independently.
- [x] **T7.3** Link integrity suite: every citation resolves to an existing
      article path and heading anchor.
- [x] **T7.4** Metrics report: answer rate, refusal rate, section accuracy,
      citation validity, p50/p95 latency, peak RSS. — `docs/golden-eval.md`.
- [x] **T7.5** Tune the refusal threshold and boosting weights against the
      golden set; record results in the repo. — `docs/retrieval-tuning.md`.
- [x] **T7.6** Adversarial cases: questions about images only, tables, formulas,
      disambiguation titles, redirects.

**Acceptance:** zero invariant violations, 100% citation link validity, refusal
behavior reviewed on all adversarial cases.

---

### M8 — Packaging and operations (3 d)

- [x] **T8.1** CLI: `grounded-wiki --zim PATH --host 127.0.0.1 --port 8080
      --cache-dir PATH --threshold FLOAT`. — also `--log-level`.
- [x] **T8.2** `--check` doctor: archive present and readable, index available,
      disk space, cache writable, port free. — `src/grounded_wiki/doctor.py`.
- [x] **T8.3** `systemd` unit example and a Dockerfile (optional, CPU-only).
      — `deploy/grounded-wiki.service`, `deploy/grounded-wiki.env.example`,
      `Dockerfile`, `.dockerignore`.
- [x] **T8.4** Logging: structured, request ID, no article contents in logs at
      info level. — `src/grounded_wiki/logconfig.py`, access middleware,
      `X-Request-ID`, `Server-Timing`.
- [x] **T8.5** README: install, first run, where to get a ZIM, troubleshooting,
      attribution requirements.

**Acceptance:** fresh machine install → answer served in under 5 minutes,
offline.

---

### M9 — Performance and scale (4 d)

- [x] **T9.1** Verify memory stays proportional to the working set, not archive
      size (mmap), with the full 130 GB ZIM. — measured on
      `wikipedia_en_all_maxi_2026-08` (119 GB): RSS ~271 MB after 40 warm
      queries.
- [x] **T9.2** Concurrency: serialise `libzim` access safely; measure throughput
      with 4 parallel clients. — 4 parallel clients, 40 mixed queries:
      p50 577 ms / p95 896 ms; 50-request burst (8 workers): 0 errors.
- [x] **T9.3** Cache warm-up: pre-extract the most-queried articles; measure
      cold vs warm latency. — cold p50 326 ms / p95 555 ms; warm p50 91 ms /
      p95 149 ms (30 medicine questions, fresh process+cache, full archive).
- [x] **T9.4** Abuse checks: pathological queries, 100 concurrent requests,
      huge images, malformed table markup. — `tests/test_abuse.py`; 100-request
      burst on medicine archive returned 200/422 only, no 500/crash.
- [x] **T9.5** Document the hardware baseline (CPU, RAM, disk) and results. —
      `docs/performance.md`.

**Acceptance (medicine archive):** met on the measured machine.
**Acceptance (full 119 GB archive):** RSS < 1 GB met (271 MB). Sequential mixed
p95 is 2478 ms (large-archive search cost); 4 parallel clients p95 896 ms.
No crash under burst. Further speed work (process pool / prewarm / narrower
search) is a v0.2 performance item, not a correctness issue.

---

### M10 — v0.1 release (3 d)

- [x] **T10.1** Freeze API v1; build wheel; Dockerfile prepared (local image).
      Tag/publish left to the owner's release flow (no remote configured).
- [x] **T10.2** Verify license obligations: GPL-3.0 source availability, CC BY-SA
      attribution strings shown in UI, per-file media licenses surfaced.
      Copyright notices name Bogdan Merza.
- [x] **T10.3** Smoke test prepared as tabletop/manual checklist (`docs/tabletop-smoke.md`);
      operator-validated on target environment.
- [x] **T10.4** Publish release notes, known limits, and the refusal philosophy. —
      `docs/release-notes-v0.1-draft.md`.

**Acceptance:** documented tabletop path; operator performs final VM smoke.

---

## 5. API contract (v1)

`POST /api/ask`

```json
{
  "query": "What dose of aspirin is taken during a heart attack?",
  "language": "en",
  "limit": 3
}
```

Response:

```json
{
  "query": "What dose of aspirin is taken during a heart attack?",
  "language": "en",
  "snapshot": {
    "archive": "wikipedia_en_medicine_maxi",
    "title": "Wikipedia (English)",
    "date": "2026-10-10",
    "uuid": "f0902c7c-81ad-0490-6f91-fecc14810992"
  },
  "refused": false,
  "reason": null,
  "units": [
    {
      "unit_type": "paragraph",
      "text": "…verbatim…",
      "citation": {
        "article": "Aspirin",
        "section": "Heart attack and stroke",
        "section_path": "Medical use > Heart attack and stroke",
        "path": "Aspirin",
        "anchor": "Heart_attack_and_stroke",
        "url": "/article/Aspirin?unit=7#Heart_attack_and_stroke",
        "source_url": "https://en.wikipedia.org/wiki/Aspirin#Heart_attack_and_stroke",
        "snapshot_uuid": "…",
        "snapshot_date": "2026-10-10"
      },
      "images": [
        {
          "path": "_assets_/…",
          "url": "/api/asset/_assets_/…",
          "kind": "image",
          "caption": "…verbatim, empty if the source has none…",
          "alt": "…verbatim…",
          "license": "unknown",
          "attribution": ""
        }
      ],
      "formulas": [],
      "table": null
    }
  ],
  "nearby": []
}
```

Refusal:

```json
{
  "query": "…",
  "snapshot": { "…": "…" },
  "refused": true,
  "reason": "off_topic",
  "units": [],
  "nearby": [
    { "title": "…", "path": "…", "url": "/article/…", "snippet": "…" }
  ]
}
```

Implemented before M4: `GET /api/health`, `GET /api/search?q=…&limit=…`,
`GET /api/asset/{path}` (MIME whitelist, `ETag`, `Range`). `POST /api/ask` is
the M4 deliverable; this contract is frozen before M7 starts.

Rules:

- `units[].text` must be a normalized substring of the source at
  `citation.path` + `anchor`. Enforced in code, not by convention.
- Every unit has a citation; every image has a license field and either a
  caption or alt text taken verbatim from the source.
- No field is ever filled from model output.
- Table rows keep `cells` and `headers`; the `text` field remains the verbatim
  row text and is the field checked by the invariant.

---

## 6. Test and quality gates

| Gate | Requirement |
| --- | --- |
| Invariant | 0 non-verbatim units in 300-answer eval run |
| Links | 100% of citations resolve to an existing path and anchor |
| Contract | OpenAPI schema unchanged or version-bumped |
| Latency | p95 < 800 ms retrieval on reference hardware |
| Memory | RSS < 1 GB with the full archive open |
| Offline | Runtime works with networking disabled |
| License | GPL-3.0 files present, attribution rendered in UI |

CI runs unit and contract tests on every push; the golden-set eval runs nightly
against the small fixture and before every release against the full archive.

---

## 7. Risks and mitigations

| Risk | Impact | Mitigation |
| --- | --- | --- |
| ZIM lacks a full-text index | Search unavailable | Validate at startup; refuse to start with a clear message |
| Section anchors duplicated or missing | Broken deep links | Use source `id`; verify at extraction; drop citation if no anchor |
| Table extraction loses header context | Misleading answer | Store header cells with each row; render headers with the excerpt |
| Math rendered as image only | Unreadable formulas | Detect math nodes; prefer MathML; label SVG fallback |
| Release archive availability (119 GiB) | Blocks scale validation, not feature work | Phase 1 runs on `wikipedia_en_medicine_maxi` (1.9 GB); the release archive is provisioned in M9 with checksum and ≥350 GB free; CI uses the small fixture |
| `libzim` access not thread-safe | Race conditions | Single handle behind a reader lock; 4-way benchmark and full-content integrity check (docs/performance.md) |
| Untrusted HTML in reader | XSS | Sandboxed iframe, CSP, script stripping, asset MIME whitelist |
| Media licensing | Legal exposure | Per-file attribution; do not bundle ZIM inside the package |
| Low recall on paraphrased questions | Refusals look bad | Normalization, synonyms, threshold calibration on the golden set |

---

## 8. Timeline

| Week | Milestones |
| --- | --- |
| 1 | M0, M1 |
| 2–3 | M2 |
| 3–4 | M3, M4 |
| 4–6 | M5 |
| 6–7 | M6 |
| 7–8 | M7 |
| 8 | M8 |
| 9 | M9 |
| 9–10 | M10 |

Dependencies: M2 blocks M3; M3 blocks M4; M4 blocks M5; M5 and M6 can overlap
after the API contract is frozen. M7 can start as soon as M3 produces answers.

---

## 9. Definition of done (Phase 1)

- Fresh Linux machine installs with one command and runs fully offline.
- Asking "What dose of aspirin is taken during a heart attack?" returns the two
  cited spans from the worked example, with working section links.
- Asking a question with no support returns an explicit refusal with nearby
  articles.
- Diagrams, tables, and formulas in cited content render correctly.
- The invariant suite reports zero violations, and link integrity is 100%.
- The API and frontend are reusable without modification inside a WebView,
  which is the starting point for the Android phase.
