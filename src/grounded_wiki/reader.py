"""Read, parse, and cache one article; shared by the API and retrieval."""

from __future__ import annotations

from typing import TYPE_CHECKING

from grounded_wiki.errors import EntryUnreadable, UnsupportedMediaType
from grounded_wiki.extract import Article, parse_article

if TYPE_CHECKING:
    from grounded_wiki.cache import ArticleCache
    from grounded_wiki.zim import ZimService


def read_article(
    service: ZimService,
    cache: ArticleCache | None,
    path: str,
) -> Article:
    """Return the parsed article at ``path``, following redirects.

    Raises:
        EntryNotFound: no such entry.
        InvalidPath: malformed path.
        RedirectLoop: cyclic redirect chain.
        UnsupportedMediaType: the entry exists but is not HTML.
    """
    entry = service.read(path)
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
