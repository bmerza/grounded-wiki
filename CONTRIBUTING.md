# Contributing

Thanks for contributing to Grounded Wiki.

## Ground rules

- Keep the core invariant: **displayed answer text must be verbatim source text with a citation**.
- Do not add model-generated answer prose to the answer path.
- Prefer small, testable changes.
- Do not commit ZIM archives, caches, local `.env` files, or generated `dist/` artifacts.

## Development setup

```bash
uv sync
npm --prefix web install
npm --prefix web run build
```

Download a ZIM archive locally (not committed). See `docs/archive.md`.

## Checks

Run before opening a PR:

```bash
uv run ruff check .
uv run mypy
uv run pytest -q
npm --prefix web run typecheck
npm --prefix web run build
```

## Pull requests

- Describe the problem and the user-visible behavior change.
- Include tests for bug fixes and retrieval/answer behavior changes.
- If ranking/refusal behavior changes, update evaluation docs/metrics.
- If UI changes, include screenshots.

## Reporting bugs

Please include:

- archive name (not the file itself),
- question/input,
- expected vs actual behavior,
- `/api/health` output (without private paths if sensitive),
- logs (JSON lines; they should not contain query/article text).

## Security

See [SECURITY.md](SECURITY.md). Do not open public issues for sensitive vulnerabilities.
