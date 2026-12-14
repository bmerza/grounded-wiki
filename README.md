# Grounded Wiki

Offline question answering over an English Wikipedia ZIM archive, with answers
that are **verbatim source spans** and links back to the exact article section.

No LLM, no generation, no paraphrase: if a sentence cannot be matched to a cited
source, it is not shown.

**Status:** M5 — web chat UI. `POST /api/ask` returns 1–3 verbatim units with
citations; the React UI renders quotes, media, tables, formulas, and refusals.
The article reader (M6) is next.

## Documents

| Document | Purpose |
| --- | --- |
| [docs/grounded-wikipedia-qa.md](docs/grounded-wikipedia-qa.md) | Golden rule, Level A rationale, examples, limits, media handling |
| [docs/linux-web-phase1.md](docs/linux-web-phase1.md) | Phase 1 plan, milestones, risks, timeline |
| [docs/issues-m0-m2.md](docs/issues-m0-m2.md) | Tracker-ready issues for M0–M2 |
| [docs/archive.md](docs/archive.md) | Active ZIM archive metadata and verification |
| [docs/archive-gate-2026-10.md](docs/archive-gate-2026-10.md) | M0 archive gate report and measurements |
| [docs/performance.md](docs/performance.md) | Concurrency policy, benchmark numbers, memory bounds |

## Requirements

- Python 3.12 (see `.python-version`)
- [uv](https://docs.astral.sh/uv/)
- A Kiwix ZIM archive (see [docs/archive.md](docs/archive.md))

## Setup

```bash
uv sync
npm --prefix web install
npm --prefix web run build
```

## Run

```bash
uv run grounded-wiki --zim data/zim/wikipedia_en_medicine_maxi_2026-10.zim
```

Opens on `http://127.0.0.1:8080` with the chat UI when `web/dist` exists
(`--web-dist` overrides the path). Without a build, the server runs API-only at
`/api/*`. `--check` prints archive metadata and exits. The archive can also come
from `GROUNDED_WIKI_ZIM`; config precedence is flag, environment, default.

Frontend development: `npm --prefix web run dev` serves Vite on port 5173 and
proxies `/api` to the Python server on port 8080.

| Endpoint | Purpose |
| --- | --- |
| `POST /api/ask` | Citation-only answer: 1–3 verbatim units, or an explicit refusal |
| `GET /api/health` | Archive metadata, index availability, cache stats |
| `GET /api/search?q=…&limit=10` | Full-text search with plain-text snippets |
| `GET /api/article/{path}` | Parsed article JSON (units, sections, media) |
| `GET /article/{path}?unit=N#anchor` | Reader page: rewritten archive HTML, cited unit highlighted |
| `GET /search?q=…` | Reader search: redirects to the first article hit |
| `GET /api/asset/{path}` | Images, CSS, fonts from the archive, with `ETag` and `Range` |

Both listen on loopback by default. `--host 0.0.0.0` exposes the service on the
network and is the operator's decision, not a default.

## Project layout

```
src/grounded_wiki/   Python package
tests/               unit and contract tests
web/                 React + Vite chat UI, built into web/dist
scripts/             helper scripts (ZIM fetch, fixtures)
data/zim/            ZIM archives (git-ignored)
data/cache/          SQLite unit cache (git-ignored)
docs/                design notes and plans
```

## Archive

The archive is not part of the repository. Download it with:

```bash
scripts/fetch-zim.sh <url> <sha256>
```

Current phase-1 archive, its size, hashes, and verification status are recorded
in [docs/archive.md](docs/archive.md). Health checks:

```bash
uv run python scripts/archive_gate.py data/zim/<archive>.zim
```

## License

GPL-3.0-or-later, required because the app links against `libzim`.
