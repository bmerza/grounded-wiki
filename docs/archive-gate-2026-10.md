# Archive Gate — `wikipedia_en_medicine_maxi_2026-10`

Result of the blocking M0 checkpoint (issue 005 / T0.6) against the phase-1
archive. Reproduce with:

```bash
uv run python scripts/archive_gate.py \
  data/zim/wikipedia_en_medicine_maxi_2026-10.zim \
  --json docs/archive-gate-2026-10.json
```

Host: macOS 27.2.1, arm64, Python 3.12.16, python-libzim 4.1.0.
Machine-readable output: `docs/archive-gate-2026-10.json`.

## Verdict

**Pass, with one documented deviation.**

Everything the gate exists to prove holds: the archive opens in milliseconds,
search works with snippets, a full-text index is present, parsing real articles
produces units, and asset reads are cheap. The deviation is the size of the
media test: this archive contains no image or video anywhere near 5 MB, so the
"stream a >5 MB entry" requirement cannot be exercised here. It moves to M9,
against the release archive.

## Measurements

| Check | Budget | Measured | Result |
| --- | --- | --- | --- |
| Time to open | < 5 s | **0.012 s** (12–14 ms across runs) | pass |
| RSS after open | < 1 GB | **30.5 MiB** | pass |
| Full-text index | present | **present** | pass |
| Title index | — | present | pass |
| Internal checksum | valid | valid | pass |
| Searches returning results | 5 / 5 | **5 / 5** | pass |
| Search latency | — | 11–24 ms per query | pass |
| Snippets | non-empty | ~500–540 chars each, 5 per query | pass |
| Largest asset streamed | ≥ 5 MB | **1.92 MB**, 8 chunks × 256 KiB | **deviation** |
| RSS delta while streaming | small | **0.0 MiB** | pass |
| 20 sampled articles parsed | 0 failures | 20 ok, 0 redirects, **0 errors** | pass |

## Archive facts

| Field | Value |
| --- | --- |
| Size | 1,864,210,320 bytes (1.86 GB / 1.74 GiB) |
| UUID | `f0902c7c-81ad-0490-6f91-fecc14810992` |
| Snapshot | 2026-10-10 |
| Title | WikiMed Medical Encyclopedia |
| Flavour | `maxi` |
| Scraper | mwoffliner 2.1.1 |
| Tags | `medical;wikipedia;_pictures:yes;_videos:no;_ftindex:yes` |
| Entries | 476,201 |
| Articles | 371,615 |
| Media | 104,515 |
| Main entry | `mainPage` |

## Search results

| Query | Estimated matches | Top result |
| --- | --- | --- |
| `aspirin` | 1,634 | `Aspirin` |
| `hypertension` | 4,200 | — |
| `insulin resistance` | 1,000 | — |
| `randomized controlled trial` | 5,000 | `Randomized_controlled_trial` |
| `malaria` | 1,871 | `World_Malaria_Day` |

Each query returned five results with HTML-`<b>`-marked snippets. Note that
`snippet` contains markup, not plain text: it must be sanitized before display
and must never be treated as a quotable unit.

## Parse sample

Deterministic sample: entries at every 37th position of `iter_by_path()`, offset
from the seed. 20 HTML entries: 20 usable, 0 redirects, 0 extraction errors.
Across them: 337 `<p>`, 225 headings, 242 tables, 155 figures/images. Real
markup density is sufficient for M2 extraction work.

## Findings that change the implementation

### 1. Assets are not entries in the usual sense

Media paths look like `_assets_/<content-hash>/<file>` — not `I/...` as in older
ZIMs. `iter_by_path()` and `iter_efficient()` enumerate **user entries only**
(articles), so assets cannot be listed. The only way to discover them is to
parse article HTML and collect `src` attributes. Consequences:

- The asset endpoint resolves paths; it never enumerates the media namespace.
- Any tooling that assumes it can walk all media must be dropped.
- `media_count` from `libzim` is the only aggregate number available.

### 2. `src` is one step more encoded than the stored path

A file named `Acetylation_of_salicylic_acid%2C_mechanism.png` appears in HTML as
`...%252C...`. Resolution requires **exactly one** `unquote`:

| Candidate | `has_entry_by_path` |
| --- | --- |
| raw `%252C` | false |
| one `unquote` → `%2C` | **true** |
| two `unquote` → `,` | false |

So the pipeline is: strip leading `./`, `unquote` once, then look up. Decoding
twice breaks the path. This belongs in the path registry (issue 008) and in the
traversal tests for the asset endpoint (issue 010).

### 3. The 5 MB media requirement is untestable on this variant

Media is recompressed to WebP; `_videos:no`. The largest asset reachable from a
deterministic 2,000-article sample is 1.92 MB. The largest seen while sampling
400 random articles was 0.83 MB. Therefore:

- The gate streams the largest available asset and records
  `threshold_met: false`.
- The ≥5 MB streaming check moves to M9 on `wikipedia_en_all_maxi`.
- Do not lower the threshold requirement itself; this is a property of the
  development archive, not of the design.

### 4. Asset reads are effectively free

`Item.content` returns a `memoryview`. Chunked slicing with
`view[offset:offset+CHUNK]` is zero-copy, and a clean-process measurement showed
**no measurable RSS delta** for a 1.92 MB asset. Memory cost is bounded by the
single entry being served (and the page cache), not by archive size or total
media volume — which is exactly the behaviour the 130 GB archive needs.

### 5. `libzim` API notes

- `has_fulltext_index`, `has_title_index`, `has_checksum`, and `uuid` are
  **properties**, not methods.
- `has_checksum` reports whether the checksum in the file is present/valid; it
  is not a SHA-256 of the file. File integrity still comes from
  `scripts/fetch-zim.sh`.
- `Search.get_estimated_matches()` and `Search.get_results(start, count)` use
  snake_case; `SearchResult` exposes `path`, `title`, `snippet`.
- Article paths have no namespace prefix (`Aspirin`, not `A/Aspirin`):
  `has_new_namespace_scheme` is true. Citations should use the bare path.
- `selectolax` 1.0 removed the `selectolax.parser` Modest backend; use
  `from selectolax.lexbor import LexborHTMLParser`.

## Follow-ups

- Issue 008: encode the one-`unquote` rule and the `_assets_` layout in the path
  registry, with tests for `%252C`.
- Issue 010: reject traversal before decoding more than once; whitelist MIME
  types; serve from `memoryview` in 256 KiB chunks.
- Issue 012: anchors come from real `id` attributes; this archive is new-scheme,
  so paths are bare titles.
- M9: repeat the gate on `wikipedia_en_all_maxi`, including a genuine ≥5 MB
  asset and the time-to-open/RSS budget on a 119 GiB file.
