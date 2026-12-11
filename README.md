# Grounded Wiki

Offline question answering over an English Wikipedia ZIM archive, with answers
that are **verbatim source spans** and links back to the exact article section.

No LLM, no generation, no paraphrase: if a sentence cannot be matched to a cited
source, it is not shown.

**Status:** M0 — foundations and archive gate. The web UI and reader do not
exist yet.

## Documents

| Document | Purpose |
| --- | --- |
| [docs/grounded-wikipedia-qa.md](docs/grounded-wikipedia-qa.md) | Golden rule, Level A rationale, examples, limits, media handling |
| [docs/linux-web-phase1.md](docs/linux-web-phase1.md) | Phase 1 plan, milestones, risks, timeline |
| [docs/issues-m0-m2.md](docs/issues-m0-m2.md) | Tracker-ready issues for M0–M2 |
| [docs/archive.md](docs/archive.md) | Active ZIM archive metadata and verification |
| [docs/archive-gate-2026-10.md](docs/archive-gate-2026-10.md) | M0 archive gate report and measurements |

## Requirements

- Python 3.12 (see `.python-version`)
- [uv](https://docs.astral.sh/uv/)
- A Kiwix ZIM archive (see [docs/archive.md](docs/archive.md))

## Setup

```bash
uv sync
uv run pytest
```

## Project layout

```
src/grounded_wiki/   Python package
tests/               unit and contract tests
web/                 frontend (React + Vite), later phase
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
