"""Read, parse, and cache one article; shared by the API, retrieval, and reader."""

from __future__ import annotations

import posixpath
import re
from typing import TYPE_CHECKING
from urllib.parse import unquote

from grounded_wiki.errors import EntryUnreadable, UnsupportedMediaType
from grounded_wiki.extract import Article, parse_article

if TYPE_CHECKING:
    from grounded_wiki.cache import ArticleCache
    from grounded_wiki.zim import EntryData, ZimService

META_REFRESH_LIMIT = 3
_META_REFRESH = re.compile(
    r"""<meta[^>]+http-equiv\s*=\s*["']?refresh["']?[^>]*content\s*=\s*(?:"([^"]*)"|'([^']*)')""",
    re.IGNORECASE,
)


def meta_refresh_target(raw: bytes | str) -> str | None:
    """Return the URL from a ``<meta http-equiv=refresh>`` stub, if any.

    Some mwoffliner entries are not ZIM redirects: they are tiny HTML pages that
    only point elsewhere. Following them here keeps retrieval and the reader on
    the real article instead of an empty page.
    """
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
    match = _META_REFRESH.search(text)
    if not match:
        return None
    value = match.group(1) if match.group(1) is not None else match.group(2)
    parts = re.split(r"[;\s]+url\s*=\s*", value or "", maxsplit=1, flags=re.IGNORECASE)
    if len(parts) != 2:
        return None
    target = parts[1].strip().strip("'\"")
    return target or None


def resolve_refresh(current_path: str, target: str) -> str:
    """Resolve a meta-refresh target against the article that contains it."""
    path = target.split("#", 1)[0].strip()
    if not path or path.startswith(("http://", "https://", "//")):
        return current_path
    path = unquote(path.lstrip("./"))
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(current_path), path))
    return joined.lstrip("./")


def read_article(
    service: ZimService,
    cache: ArticleCache | None,
    path: str,
) -> Article:
    """Return the parsed article at ``path``, following redirects.

    ZIM redirect entries and meta-refresh stubs are both followed, so callers
    always receive a citable article when one exists.

    Raises:
        EntryNotFound: no such entry.
        InvalidPath: malformed path.
        RedirectLoop: cyclic redirect chain.
        UnsupportedMediaType: the entry exists but is not HTML.
    """
    entry = service.read(path)
    article = article_from_entry(cache, entry)
    for _ in range(META_REFRESH_LIMIT):
        if article.units:
            break
        target = meta_refresh_target(bytes(entry.content))
        if target is None:
            break
        resolved = resolve_refresh(entry.path, target)
        if not resolved or resolved == entry.path:
            break
        entry = service.read(resolved)
        article = article_from_entry(cache, entry)
    return article


def article_from_entry(cache: ArticleCache | None, entry: EntryData) -> Article:
    """Parse an already-read entry, using and filling the article cache."""
    if "html" not in entry.mimetype:
        raise UnsupportedMediaType(
            f"entry {entry.path!r} is {entry.mimetype}, not an article",
        )
    if cache is not None:
        cached = cache.get(entry.path)
        if cached is not None:
            return cached
    try:
        article = parse_article(bytes(entry.content), path=entry.path)
    except ValueError as exc:
        raise EntryUnreadable(
            f"entry {entry.path!r} cannot be parsed",
            detail=str(exc),
        ) from exc
    if cache is not None:
        cache.put(article)
    return article
