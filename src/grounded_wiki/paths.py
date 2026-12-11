"""Path handling for ZIM entries.

Two different encodings meet here and must not be confused:

* URLs written into article HTML (``./_assets_/...``) are relative and
  percent-encoded **one step more** than the stored entry path. A file whose
  entry path contains ``%2C`` appears in HTML as ``%252C``, so exactly one
  ``unquote`` is correct (see :func:`asset_path`).
* Paths arriving over HTTP are already decoded once by the web framework. They
  must **not** be decoded again; they are validated instead
  (see :func:`entry_path`).
"""

from __future__ import annotations

from urllib.parse import unquote

from grounded_wiki.errors import InvalidPath

MAX_PATH_LENGTH = 1024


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


def entry_path(raw: str) -> str:
    """Validate an entry path received over HTTP.

    The framework has already percent-decoded the value, so no decoding happens
    here. Dot segments, empty segments, control characters, and over-long paths
    are rejected rather than normalised: a request that looks like traversal is
    a client bug or an attack, not something to guess about.

    Raises:
        InvalidPath: if the path is empty or malformed.
    """
    if not raw:
        raise InvalidPath("empty path")
    path = raw.lstrip("/")
    if not path:
        raise InvalidPath("path resolves to the archive root")
    if len(path) > MAX_PATH_LENGTH:
        raise InvalidPath(f"path longer than {MAX_PATH_LENGTH} characters")
    if "\\" in path:
        raise InvalidPath("backslashes are not valid in entry paths")
    for char in path:
        if ord(char) < 32 or ord(char) == 127:
            raise InvalidPath("control characters are not valid in entry paths")
    for segment in path.split("/"):
        if segment == "":
            raise InvalidPath("empty path segment")
        if segment in {".", ".."}:
            raise InvalidPath("dot segments are not valid in entry paths")
    return path


def citation_path(path: str, anchor: str | None = None) -> str:
    """Build the canonical citation reference for an article section.

    Anchors are taken verbatim from the source ``id`` attribute; they are never
    slugified or re-derived from heading text.
    """
    base = "/wiki/" + path
    if anchor:
        return f"{base}#{anchor}"
    return base
