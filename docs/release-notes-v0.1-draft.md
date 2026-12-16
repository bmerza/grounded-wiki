# Grounded Wiki v0.1 (draft release notes)

**Date:** 2026-12-16  
**Author / copyright:** Bogdan Merza  
**License:** GPL-3.0-or-later (required by libzim)

Grounded Wiki is an offline, citation-only question-answering app over a local
Wikipedia ZIM archive. It does not generate answer text. Every displayed answer
is verbatim source text with a citation link to the article/section in the same
archive snapshot.

## What v0.1 delivers

- Linux + web UI (FastAPI backend, React/Vite frontend).
- Local ZIM access via libzim; no network required after the archive is present.
- `POST /api/ask` returns 1–3 verbatim units or an explicit refusal.
- Citations link to `/article/{path}?unit=N#anchor`; reader highlights the cited unit.
- Images/media are served from local archive assets; no remote asset fetch.
- Structured JSON access logs with request IDs; query strings/article text are not logged.
- Doctor command (`--check`) for archive/index/disk/cache/port readiness.
- Dockerfile (CPU-only, local) and systemd deployment template.

## Measured quality (medicine archive)

Archive: `wikipedia_en_medicine_maxi_2026-10` (1.9 GB).

- Answer rate: 100.0% (>=90% target)
- Section accuracy: 99.6% (>=80% target)
- Refusal accuracy: 100.0% (>=95% target)
- Citation validity: 100.0%
- Invariant violations: 0
- Latency: p50 237 ms / p95 528 ms

See `docs/golden-eval.md` and `docs/retrieval-tuning.md`.

## Full-archive validation (M9)

Archive: `wikipedia_en_all_maxi_2026-08` (119 GB, 30,142,521 entries, 21,673,012 articles,
full-text index; SHA-256 verified by operator).

- 83 mixed questions: 82 answered, 1 refused, p50 1637 ms / p95 2478 ms / max 3193 ms.
- 4 parallel clients (40 queries): p50 577 ms / p95 896 ms / max 955 ms.
- 50-request burst, 8 workers: 50/50 HTTP 200, no errors.
- Cold/warm (30 medicine questions, fresh process+cache): cold p50 326 ms / p95 555 ms;
  warm p50 91 ms / p95 149 ms.
- RSS ~271 MB after 40 warm queries (well below 1 GB).

See `docs/performance.md`.

## Known limits / decisions

- **No answer generation.** If support is insufficient, the system refuses.
- **Section relevance footnote:** a citation may land in a relevant article/section but
  not the exact subsection the user expected (example: Schizophrenia `Causes` vs
  generator-labeled `Risk factors`). This is acceptable for v0.1; the UI/docs note it.
- **Refusal threshold default is 0.55** (raised from 0.45 during M7 tuning; kept by
  product decision because it improved section precision without regressing the golden set).
- **Full-archive sequential p95** is above the 800 ms stretch target on mixed cold-ish
  queries because Xapian search dominates on 21M articles (measured 2478 ms p95); warm
  p50 91 ms and 4-parallel p95 896 ms. Accepted for v0.1 by product decision (2026-12-16);
  tracked as a v0.2 performance item (narrower search/prewarm/process pool), not a
  grounding defect.
- **Per-image license metadata is not exposed by the ZIM**; UI shows `unknown` unless
  metadata is available. Article text is CC BY-SA; snapshot date/UUID are shown.
- **English only**. No maps, no training, no Android packaging in v0.1.
- **ZIM updates are full re-downloads** (no diff). Cache is keyed by archive UUID.

## Refusal philosophy

Grounded Wiki prefers a correct refusal over a plausible but unsupported answer.
An answer is shown only when the selected unit is a verbatim source span from the
local archive and passes the invariant checks. If the archive does not support the
question, the API returns an explicit refusal with nearby articles when available.

## Upgrade / operations notes

- Keep one archive version at a time. The cache DB is invalidated by archive UUID.
- Use `--check` before first serve and after archive replacement.
- Do not expose the service publicly without an explicit reverse-proxy/auth decision.

## Packaging notes

- Supported v0.1 packaging paths: source checkout (with `npm --prefix web run build`)
  and the local CPU-only `Dockerfile` (builds `web/dist` in-image).
- The Python wheel/sdist (`uv build`) ships the Python package + license metadata but
  does **not** bundle `web/dist`; wheel-only installs need `web/dist` provided separately
  or should use source/Docker. Release tagging/publishing is owner-managed.

## Not in v0.1

- Android app packaging.
- Full-archive prewarm index/warmup command (possible v0.2).
- Non-English archives.
- Model-generated summaries.
