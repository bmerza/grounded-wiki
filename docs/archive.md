# Archive Registry

Single source of truth for the ZIM archives in use.

## Active (phase 1, development)

| Field | Value |
| --- | --- |
| File | `wikipedia_en_medicine_maxi_2026-10.zim` |
| Variant | `maxi` (text + images) |
| Source | https://lb.download.kiwix.org/zim/wikipedia/wikipedia_en_medicine_maxi_2026-10.zim |
| Size | 1,864,210,320 bytes (1.86 GB / 1.74 GiB) |
| Published | 2026-10-10 |
| SHA-256 | `9a1570f2f346aa18694ee520e0483f19b7447f69e0970e2f727c53ccf0dcc7d6` |
| MD5 | `799b12e06311c53d7ae9a0e3201f0eb1` |
| Local path | `data/zim/wikipedia_en_medicine_maxi_2026-10.zim` |
| ZIM UUID | `f0902c7c-81ad-0490-6f91-fecc14810992` |
| Verified | **2026-12-11**, SHA-256 matches `fetch-zim.sh` output |
| Gate | [archive-gate-2026-10.md](archive-gate-2026-10.md) — pass, one deviation |

Why this archive: small enough to iterate quickly, dense enough to exercise
figures, tables, and formulas. It is a development archive, not the release
corpus.

## Planned (release corpus)

| Field | Value |
| --- | --- |
| File | `wikipedia_en_all_maxi_2026-08.zim` |
| Size | 127,418,087,648 bytes (127.4 GB / 118.7 GiB) |
| SHA-256 | `34162d18b9f96f494eac48a73a309c72e0bc95d85f76be405d0f5de795854aa6` |
| Status | deferred to M9 (scale validation) |

Space required during a no-downtime swap: new + old archive + cache and
headroom, roughly **300 GB minimum, 350 GB recommended**. The 200 GB figure in
the phase-1 plan is not sufficient for that operation.

## Download

```bash
cd grounded-wiki
scripts/fetch-zim.sh \
  "https://lb.download.kiwix.org/zim/wikipedia/wikipedia_en_medicine_maxi_2026-10.zim" \
  "9a1570f2f346aa18694ee520e0483f19b7447f69e0970e2f727c53ccf0dcc7d6"
```

## Verification

```bash
cd data/zim
shasum -a 256 wikipedia_en_medicine_maxi_2026-10.zim
```

Expected: `9a1570f2f346aa18694ee520e0483f19b7447f69e0970e2f727c53ccf0dcc7d6`

## Gate measurements

Completed 2026-12-11 against the phase-1 archive. Full report:
[archive-gate-2026-10.md](archive-gate-2026-10.md); machine-readable output:
`archive-gate-2026-10.json`.

| Check | Measured |
| --- | --- |
| Time to open | 0.012 s |
| RSS after open | 30.5 MiB |
| Full-text index | present |
| Searches with snippets | 5 / 5, 11–24 ms each |
| Largest asset streamed | 1.92 MB in 8 chunks, 0.0 MiB RSS delta |
| 20-article parse | 20 ok, 0 redirects, 0 errors |

Two findings change the implementation in M1:

- Assets live at `_assets_/<hash>/<file>` and are **not enumerable** via
  `iter_by_path()`; they are discovered from article HTML.
- HTML `src` values need **exactly one** `unquote` to match the stored path
  (`%252C` → `%2C`); decoding twice breaks the lookup.

The ≥5 MB media check is deferred to M9 because this variant recompresses images
to WebP and contains no asset that large.
