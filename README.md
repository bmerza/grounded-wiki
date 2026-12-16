# Grounded Wiki

Grounded Wiki is an offline, citation-only question-answering app for Wikipedia ZIM archives.

It answers with **verbatim source spans** (paragraphs, list items, table rows, captions, formula context) and a citation link to the exact article/section inside the same local archive snapshot. If support is not strong enough, it refuses instead of guessing.

**Author:** Bogdan Merza  
**License:** GPL-3.0-or-later (required because the app uses `libzim`)

## Screenshots

| Chat answer (verbatim + citation) | Home |
| --- | --- |
| ![Grounded Wiki answer screen](docs/screenshots/answer.jpg) | ![Grounded Wiki home screen](docs/screenshots/home.jpg) |

## What it does

- Runs fully offline against a local `.zim` Wikipedia archive.
- Returns 1–3 verbatim units for a question, or an explicit refusal.
- Every answer unit carries a citation (`article`, `section`, anchor, snapshot UUID/date, reader URL).
- Re-verifies displayed text against the parsed source before returning it (invariant check).
- Opens the cited article in a safe local reader view and highlights the cited unit.
- Serves archive images/media locally; no remote asset fetch is required at runtime.
- Logs requests as structured JSON without query strings or article text.

## What it does not do

- No LLM/model-generated answer text.
- No paraphrase or summary in the answer path.
- No online search.
- No cloud dependency after the ZIM file is downloaded.
- No automatic upload of ZIM archives (archives are large and user-provided).

## Where to download ZIM archives (not included)

ZIM archives are **not** stored in this repository. Download them from the official Kiwix/Wikipedia ZIM sources:

- Wikipedia ZIM directory: <https://download.kiwix.org/zim/wikipedia/>
- Kiwix library: <https://library.kiwix.org/>

Recommended starting point for development/smoke tests:

- `wikipedia_en_medicine_maxi_*.zim` (small, includes images) — example used by this repo's docs.

For full English Wikipedia (large):

- `wikipedia_en_all_maxi_*.zim` (very large; ~119 GB for the 2026-08 build used in validation)

After download, verify checksum (see `docs/archive.md`) and place the file under `data/zim/` (or any local path).

```bash
mkdir -p data/zim
# download a .zim from https://download.kiwix.org/zim/wikipedia/
# then verify:
shasum -a 256 data/zim/<archive>.zim
```

The helper script can download + verify a checksum:

```bash
scripts/fetch-zim.sh "<zim-url>" "<expected-sha256>"
```

## Quick start

Requirements:

- Python 3.12
- [uv](https://docs.astral.sh/uv/)
- Node.js (only to build the web UI)

```bash
uv sync
npm --prefix web install
npm --prefix web run build

uv run grounded-wiki --check --zim data/zim/<archive>.zim
uv run grounded-wiki --zim data/zim/<archive>.zim --host 127.0.0.1 --port 8080
```

Open <http://127.0.0.1:8080>.

Useful options:

| Flag | Purpose |
| --- | --- |
| `--check` | Doctor: archive/index/disk/cache/port readiness |
| `--cache-dir PATH` | SQLite cache location (default `data/cache`) |
| `--threshold FLOAT` | Refusal floor `0..1` (default `0.55`) |
| `--host` / `--port` | Bind address/port (default `127.0.0.1:8080`) |
| `--rebuild-cache` | Rebuild cached parses for this archive UUID |
| `--allow-no-index` | API/reader only when full-text index is missing |
| `--log-level` | `debug|info|warning|error|critical` |

Config precedence: CLI flag > environment variable > default.
Environment variables: `GROUNDED_WIKI_ZIM`, `GROUNDED_WIKI_CACHE`, `GROUNDED_WIKI_HOST`, `GROUNDED_WIKI_PORT`, `GROUNDED_WIKI_THRESHOLD`.

## Why this architecture is optimal for this problem

The problem is not "generate a nice answer". The problem is: **answer from a large offline Wikipedia corpus with zero hallucination and verifiable provenance**.

This architecture is optimized for that constraint:

1. **Verbatim-answer path (no generation).** The API returns source units copied from parsed archive content, then re-checks them against the source before sending. This makes hallucinated answer text structurally impossible in the normal response path.
2. **Offline-first data format (ZIM).** ZIM gives compressed random access to a huge corpus plus built-in metadata/indexes. It avoids importing Wikipedia into a custom database and keeps the source snapshot immutable.
3. **Transparent lexical retrieval.** Search uses the archive's full-text index (Xapian via libzim) plus explainable ranking features (concept coverage, title/section match, section-intent, exact title, media/formula intent). This is inspectable and does not require GPU/embedding services.
4. **Source-of-truth discipline.** The ZIM is the source of truth. SQLite is only a rebuildable cache keyed by archive UUID.
5. **Safe verification UI.** The reader rewrites archive HTML to local assets, strips active scripts/event handlers, applies CSP, and highlights the cited unit so users can verify context.
6. **Operationally simple.** One Python process + static web assets + local archive file. Works on a laptop or Linux host; same API shape can be reused by a future Android/WebView client.
7. **Privacy by default.** Access logs contain request IDs/paths/status/duration, not query strings or article text.

### Trade-offs (intentional)

- **Recall is lower than an LLM chat** when wording is unusual; the system refuses rather than inventing.
- **Large-archive search is CPU/index-bound** (measured on full English Wikipedia). Correctness is preserved; performance tuning is a separate concern.
- **Medical/full-archive behavior differs** because distractor volume differs; evaluation is reported per archive.

## Architecture

Detailed diagrams: [`docs/architecture.md`](docs/architecture.md)

```mermaid
flowchart LR
    U[User browser] -->|question| API[FastAPI /api/ask]
    API --> RET[Retriever]
    RET --> ZIM[(ZIM archive\nlibzim + Xapian)]
    RET --> CACHE[(SQLite cache\nby archive UUID)]
    CACHE --> EXT[Extractor / normalizer]
    ZIM --> EXT
    RET --> ANS[Answer assembler\nverbatim + citations]
    ANS --> VER[Invariant verifier\nre-read source]
    VER --> API
    API -->|JSON answer/refusal| U
    U -->|open citation| RDR[/article reader/]
    RDR --> SAFE[HTML rewrite + CSP]
    SAFE --> ZIM
```

## API (v1)

| Endpoint | Purpose |
| --- | --- |
| `POST /api/ask` | Ask a question; returns verbatim cited units or explicit refusal |
| `GET /api/health` | Archive metadata, index/cache stats |
| `GET /api/search?q=...` | Search titles/snippets (debug/UX support) |
| `GET /api/article/{path}` | Parsed article JSON |
| `GET /article/{path}?unit=N#anchor` | Safe reader view with highlighted cited unit |
| `GET /api/asset/{path}` | Local archive asset (image/css/font/media) |

Example:

```bash
curl -s http://127.0.0.1:8080/api/ask \
  -H 'content-type: application/json' \
  -d '{"query":"What is aspirin used for?"}' | jq .
```

## Evaluation / status

Current measured status is documented, not claimed:

- Medicine golden set (`docs/golden-eval.md`): 100% answer rate, 99.6% section accuracy, 100% refusal accuracy, 100% citation validity, 0 invariant violations.
- Full archive validation (`docs/performance.md`): RSS ~271 MB, no crash in burst test; warm/parallel good; sequential mixed p95 is search-bound on 21M articles (accepted for v0.1, documented).
- Full-archive drift check (`docs/golden-eval-full.md`): medicine-oriented golden set run against full Wikipedia as a drift check (not a release gate).

## Repository layout

```text
src/grounded_wiki/   backend (ZIM, extract, retrieve, answer, API, reader)
web/                 React + Vite UI
tests/               pytest suite
scripts/             fetch/bench/eval helpers
docs/                architecture, plans, evaluation, operations
deploy/              systemd unit + env example
data/zim/            local ZIM files (gitignored, not committed)
data/cache/          local SQLite cache (gitignored)
```

## Development

```bash
uv run ruff check .
uv run mypy
uv run pytest -q
npm --prefix web run typecheck
npm --prefix web run build
```

## Docker (local)

```bash
docker build -t grounded-wiki .
docker run --rm -p 8080:8080 \
  -v /path/to/zim:/data:ro \
  -v grounded-wiki-cache:/cache \
  grounded-wiki --zim /data/<archive>.zim --cache-dir /cache --host 0.0.0.0 --port 8080
```

The Docker image builds the web UI inside the image. The Python wheel does not bundle `web/dist`.

## Security / privacy notes

- Treat archive HTML/content as untrusted; reader uses sanitization + CSP.
- Do not expose the service publicly without an explicit auth/reverse-proxy decision.
- Logs intentionally exclude query strings and article bodies.
- ZIM files and caches are local data and are gitignored.

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md). Please also read [`SECURITY.md`](SECURITY.md) for reporting security issues.

## License

Grounded Wiki — Copyright (c) 2026 Bogdan Merza.

Licensed under **GPL-3.0-or-later**. See [`LICENSE`](LICENSE).
