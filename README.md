# Grounded Wiki

Offline question answering over an English Wikipedia ZIM archive, with answers
that are **verbatim source spans** and links back to the exact article section.

No LLM, no generation, no paraphrase: if a sentence cannot be matched to a cited
source, it is not shown.

**Status:** M8 — packaging and operations. The full answer path is evaluated
against a 250-question golden set: 100% answer rate, 99.6% section accuracy,
100% refusal accuracy, zero citation or invariant violations. The chat UI, the
safe article reader, and the structured access log are in place; performance and
scale (M9) and the v0.1 release (M10) remain.

## Documents

| Document | Purpose |
| --- | --- |
| [docs/grounded-wikipedia-qa.md](docs/grounded-wikipedia-qa.md) | Golden rule, Level A rationale, examples, limits, media handling |
| [docs/linux-web-phase1.md](docs/linux-web-phase1.md) | Phase 1 plan, milestones, risks, timeline |
| [docs/issues-m0-m2.md](docs/issues-m0-m2.md) | Tracker-ready issues for M0–M2 |
| [docs/archive.md](docs/archive.md) | Active ZIM archive metadata and verification |
| [docs/archive-gate-2026-10.md](docs/archive-gate-2026-10.md) | M0 archive gate report and measurements |
| [docs/performance.md](docs/performance.md) | Concurrency policy, benchmark numbers, memory bounds |
| [docs/golden-eval.md](docs/golden-eval.md) | Latest golden-set metrics and failure cases |
| [docs/retrieval-tuning.md](docs/retrieval-tuning.md) | Ranking features, thresholds, and tuning rationale |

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
`/api/*`. The archive can also come from `GROUNDED_WIKI_ZIM`; config precedence
is flag, environment, default.

Useful flags:

| Flag | Purpose |
| --- | --- |
| `--check` | Doctor: archive, index, disk, cache, and port; exits non-zero on a real failure |
| `--threshold FLOAT` | Refusal floor in `0..1` (default `0.55`); higher refuses more |
| `--host` / `--port` | Bind address (loopback by default) |
| `--cache-dir PATH` | SQLite unit cache (default `data/cache`) |
| `--rebuild-cache` | Discard cached parses for this archive before serving |
| `--log-level` | `debug`, `info` (default), `warning`, `error`, `critical` |
| `--allow-no-index` | Serve from an archive without a full-text index (search and answers off) |

`--check` prints one line per probe:

```
  archive  ok    /srv/grounded-wiki/zim/…zim (1.7 GB)
  index    ok    fulltext=True title=True
  disk     ok    412.3 GB free on /srv/grounded-wiki
  cache    ok    0 articles in /var/lib/grounded-wiki/cache/articles.sqlite3
  port     ok    127.0.0.1:8080 free
```

A busy *default* port is a warning, because `--port` can move the service; a busy
explicitly requested port is a failure.

### Logs

The service writes one JSON object per line to stderr. Access records carry a
request id, method, path, status, and duration — never the query string or article
text, so questions do not leak into logs at info level. Every HTTP response also
carries `X-Request-ID` and `Server-Timing`.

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

## Deploy

Two supported shapes, both offline at runtime.

### Docker (CPU only)

```bash
docker build -t grounded-wiki .
docker run --rm -p 8080:8080 \
  -v /srv/grounded-wiki/zim:/data:ro \
  -v grounded-wiki-cache:/data/cache \
  grounded-wiki
```

The archive is a mounted volume, never baked into the image. The image default is
`--host 0.0.0.0` *inside the container*; publish it only where you intend.

### systemd

`deploy/grounded-wiki.service` and `deploy/grounded-wiki.env.example` are a
starting point for a Linux host:

1. Install the project at `/opt/grounded-wiki` and run `uv sync` there.
2. Put the ZIM in `/srv/grounded-wiki/zim/` (read-only for the service).
3. Copy the unit to `/etc/systemd/system/`, the env file to
   `/etc/grounded-wiki.env`, then `systemctl daemon-reload && systemctl enable
   --now grounded-wiki`.
4. Verify with `curl http://127.0.0.1:8080/api/health` and
   `journalctl -u grounded-wiki -f` (JSON lines).

## Troubleshooting

| Symptom | Check |
| --- | --- |
| `no archive configured` | Pass `--zim PATH` or set `GROUNDED_WIKI_ZIM`. |
| `archive not found` | Path is wrong; `scripts/fetch-zim.sh` downloads an archive. |
| `no full-text index` | Use a `maxi` archive, or `--allow-no-index` for reader-only. |
| Every question refuses | Run `--check`; confirm the archive is the medical one, not a test fixture. |
| Port already in use | Pass `--port 8081`; `--check` reports a busy explicit port as a failure. |
| UI shows API-only | Build it: `npm --prefix web run build`, or pass `--web-dist`. |
| Answers cite the wrong section | Re-run `scripts/eval_golden.py`; see `docs/retrieval-tuning.md`. |

## Attribution

Article text is CC BY-SA from the configured Wikipedia snapshot; each citation
carries the snapshot date and archive UUID. Individual images may have their own
(non-free) licenses: the archive does not expose per-file license metadata, so the
UI labels them `unknown` and does not claim a license. Never redistribute ZIM
assets outside the archive.

## Project layout

```
src/grounded_wiki/   Python package
tests/               unit and contract tests
web/                 React + Vite chat UI, built into web/dist
scripts/             helper scripts (ZIM fetch, fixtures, evaluation)
deploy/              systemd unit and environment template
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
