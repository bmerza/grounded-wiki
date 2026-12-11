"""Mapping of URLs found in article HTML to ZIM entry paths.

mwoffliner rewrites assets to relative paths under ``./_assets_/<hash>/<file>``
and percent-encodes them one step further than the stored entry. A file whose
entry path contains ``%2C`` appears in HTML as ``%252C``, so **exactly one**
``unquote`` is correct: none leaves the lookup broken, two breaks it
differently. This was measured on ``wikipedia_en_medicine_maxi_2026-10``; see
``docs/archive-gate-2026-10.md``.
"""

from __future__ import annotations

from urllib.parse import unquote


def asset_path(src: str) -> str:
    """Return the ZIM entry path for an HTML ``src`` attribute.

    Raises:
        ValueError: if ``src`` is empty or resolves to an empty path.
    """
    if not src:
        raise ValueError("empty asset src")
    path = src
    while path.startswith("./"):
        path = path[2:]
    path = path.lstrip("/")
    if not path:
        raise ValueError(f"asset src resolves to an empty path: {src!r}")
    return unquote(path)
