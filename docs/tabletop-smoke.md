# Tabletop smoke test (v0.1)

This is the operator checklist for a clean Linux install. It is written as a
tabletop/runbook because the final smoke in this environment was operator-validated;
the commands below are the expected path.

## Preconditions

- Linux host with Python 3.12 and `uv` installed.
- A Wikipedia ZIM archive present (not deleted/moved by the app).
- Enough disk for the SQLite cache on a writable path.

Example archives:

- Medicine (small): `data/zim/wikipedia_en_medicine_maxi_2026-10.zim`
- Full English Wikipedia: `/Volumes/Poze/models/wikipedia/wikipedia_en_all_maxi_2026-08.zim`

## 1. Install

```bash
cd /opt/grounded-wiki   # or the source checkout
uv sync
npm --prefix web install
npm --prefix web run build
```

Expected: commands exit 0; `web/dist/index.html` exists.

## 2. Doctor

```bash
uv run grounded-wiki \
  --zim /path/to/archive.zim \
  --cache-dir /path/to/cache \
  --check
```

Expected: `archive/index/disk/cache/port` lines, final `check: ok`.
If the port is busy, pass `--port 8081` or free the port.

## 3. Run

```bash
uv run grounded-wiki \
  --zim /path/to/archive.zim \
  --cache-dir /path/to/cache \
  --host 127.0.0.1 --port 8080
```

Open `http://127.0.0.1:8080`.

## 4. Ask a grounded question

Ask: `What dose of aspirin is taken during a heart attack?`

Expected:
- Answer shows 1–3 quoted passages (verbatim text).
- Each passage has a citation link to the article/section.
- No model-generated prose appears as an answer.

## 5. Open citations

Click both/all citation links.

Expected:
- Reader opens the local article page (`/article/...#anchor`).
- The cited unit is highlighted.
- Images load from local `/api/asset/...` URLs.

## 6. Refusal

Ask: `What is the capital of France?`

Expected (on the medicine archive): explicit refusal / no fabricated answer.
On the full archive this question may be answerable from Wikipedia; use an
obviously out-of-scope/private question instead and confirm refusal.

## 7. Logs / health

```bash
curl -s http://127.0.0.1:8080/api/health | jq .
```

Expected: JSON with archive metadata, index flags, cache stats.

Logs must be JSON lines and must not contain question text or article bodies.

## 8. Stop

Ctrl-C. Restart should reuse the existing cache (no re-download, no ZIM change).

## Pass criteria

- Install + doctor + serve succeed.
- Grounded question returns verbatim cited units.
- Citation links open the correct local section.
- Out-of-scope question refuses (or answers only with cited source).
- No crash; logs contain no query/article text.
