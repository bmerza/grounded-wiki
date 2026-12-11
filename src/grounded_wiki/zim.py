"""Read-only access to a ZIM archive.

The service owns one :class:`libzim.reader.Archive` handle and serialises access
to it with a re-entrant lock. `libzim` is a C++ library behind a thin Python
wrapper and its handles are not documented as safe for concurrent use, so the
lock is the conservative choice. Reads release the lock quickly: entry bytes are
memory-mapped or cached, and streaming happens on a ``memoryview`` copy-on-write
slice, not under the lock.

Nothing in this module writes to the archive. The only mutable state is the
small HTML cache, which is bounded by entry count.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from libzim.reader import Archive
from libzim.search import Query, Searcher
from selectolax.lexbor import LexborHTMLParser

from grounded_wiki.errors import (
    ArchiveHasNoIndex,
    ArchiveUnavailable,
    EntryNotFound,
    InvalidPath,
    RedirectLoop,
)
from grounded_wiki.paths import entry_path

if TYPE_CHECKING:
    from collections.abc import Iterator

REDIRECT_LIMIT = 8
DEFAULT_HTML_CACHE_ENTRIES = 64
DEFAULT_HTML_CACHE_BYTES = 32 * 1024 * 1024


@dataclass(frozen=True)
class ArchiveInfo:
    """Immutable facts about the open archive, suitable for `/api/health`."""

    path: str
    file_size: int
    title: str
    language: str
    snapshot_date: str
    flavour: str
    tags: str
    uuid: str
    entry_count: int
    article_count: int
    media_count: int
    has_fulltext_index: bool
    has_title_index: bool
    has_main_entry: bool


@dataclass(frozen=True)
class EntryData:
    """One readable entry: its bytes and the metadata needed to serve them."""

    path: str
    title: str
    mimetype: str
    size: int
    content: memoryview


@dataclass(frozen=True)
class SearchHit:
    path: str
    title: str
    snippet: str


@dataclass(frozen=True)
class SearchPage:
    query: str
    estimated_matches: int
    hits: tuple[SearchHit, ...]


class _LruBytes:
    """Bounded LRU cache of decoded HTML, with hit/miss counters.

    Bounded by both entry count and total bytes: article sizes in the real
    archive range from a few KB to nearly 1 MB, so an entry cap alone would let
    64 articles occupy tens of megabytes. A single entry larger than the byte
    budget is not cached at all.

    Only HTML entries are cached, and only as ``bytes``: keeping a `libzim`
    memoryview alive would pin whole decompressed clusters for an unbounded set
    of entries.
    """

    def __init__(self, max_entries: int, max_bytes: int = DEFAULT_HTML_CACHE_BYTES) -> None:
        if max_entries < 0:
            raise ValueError("max_entries must be >= 0")
        if max_bytes < 0:
            raise ValueError("max_bytes must be >= 0")
        self._max_entries = max_entries
        self._max_bytes = max_bytes
        self._data: OrderedDict[str, bytes] = OrderedDict()
        self._bytes = 0
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> bytes | None:
        value = self._data.get(key)
        if value is None:
            self.misses += 1
            return None
        self._data.move_to_end(key)
        self.hits += 1
        return value

    def put(self, key: str, value: bytes) -> None:
        if self._max_entries == 0 or self._max_bytes == 0:
            return
        if len(value) > self._max_bytes:
            # Caching it would evict everything else and still not fit.
            return
        previous = self._data.pop(key, None)
        if previous is not None:
            self._bytes -= len(previous)
        self._data[key] = value
        self._bytes += len(value)
        while len(self._data) > self._max_entries or self._bytes > self._max_bytes:
            _, evicted = self._data.popitem(last=False)
            self._bytes -= len(evicted)

    def clear(self) -> None:
        self._data.clear()
        self._bytes = 0
        self.hits = 0
        self.misses = 0

    def __len__(self) -> int:
        return len(self._data)

    @property
    def size_bytes(self) -> int:
        return self._bytes


def follow_redirects(entry: Any, limit: int = REDIRECT_LIMIT) -> Any:
    """Return the final non-redirect entry, or raise :class:`RedirectLoop`.

    Kept separate from :class:`ZimService` so the limit and loop detection can be
    tested without a hand-crafted archive.
    """
    seen: set[str] = set()
    current = entry
    for _ in range(limit):
        if not current.is_redirect:
            return current
        if current.path in seen:
            raise RedirectLoop(
                f"redirect loop detected at {current.path!r}",
                detail="The archive contains a cyclic redirect chain.",
            )
        seen.add(current.path)
        current = current.get_redirect_entry()
    raise RedirectLoop(
        f"redirect chain longer than {limit} steps starting at {entry.path!r}",
    )


class ZimService:
    """Owns the archive handle and the policies around reading from it."""

    def __init__(
        self,
        archive: Archive,
        path: Path,
        *,
        html_cache_entries: int = DEFAULT_HTML_CACHE_ENTRIES,
        html_cache_bytes: int = DEFAULT_HTML_CACHE_BYTES,
    ) -> None:
        self._archive: Archive | None = archive
        self._path = path
        self._lock = threading.RLock()
        self._html = _LruBytes(html_cache_entries, html_cache_bytes)
        self._info = self._read_info(archive, path)

    @classmethod
    def open(
        cls,
        path: Path | str,
        *,
        require_index: bool = True,
        html_cache_entries: int = DEFAULT_HTML_CACHE_ENTRIES,
        html_cache_bytes: int = DEFAULT_HTML_CACHE_BYTES,
    ) -> ZimService:
        """Open an archive, failing with an actionable error.

        Raises:
            ArchiveUnavailable: missing, unreadable, empty, or not a ZIM.
            ArchiveHasNoIndex: no full-text index and ``require_index`` is set.
        """
        resolved = Path(path).expanduser()
        if not resolved.exists():
            raise ArchiveUnavailable(
                f"archive not found: {resolved}",
                detail=(
                    "Download it with scripts/fetch-zim.sh; see docs/archive.md "
                    "for the URL and checksum."
                ),
            )
        if not resolved.is_file():
            raise ArchiveUnavailable(f"archive path is not a file: {resolved}")
        if resolved.stat().st_size == 0:
            raise ArchiveUnavailable(f"archive is empty: {resolved}")

        try:
            archive = Archive(str(resolved))
            info = cls._read_info(archive, resolved)
        except ArchiveUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001 - report, do not leak a traceback
            raise ArchiveUnavailable(
                f"cannot open archive {resolved}: {exc}",
                detail="The file may be corrupt, truncated, or not a ZIM archive.",
            ) from exc

        if require_index and not info.has_fulltext_index:
            raise ArchiveHasNoIndex(
                f"archive has no full-text index: {resolved}",
                detail=(
                    "Pick a ZIM built with _ftindex:yes, or start with "
                    "--allow-no-index to browse without search."
                ),
            )
        return cls(
            archive,
            resolved,
            html_cache_entries=html_cache_entries,
            html_cache_bytes=html_cache_bytes,
        )

    @staticmethod
    def _read_info(archive: Archive, path: Path) -> ArchiveInfo:
        def meta(key: str) -> str:
            try:
                return bytes(archive.get_metadata(key)).decode("utf-8", "replace")
            except Exception:  # noqa: BLE001 - absent metadata is normal
                return ""

        return ArchiveInfo(
            path=str(path),
            file_size=path.stat().st_size,
            title=meta("Title"),
            language=meta("Language"),
            snapshot_date=meta("Date"),
            flavour=meta("Flavour"),
            tags=meta("Tags"),
            uuid=str(archive.uuid),
            entry_count=archive.entry_count,
            article_count=archive.article_count,
            media_count=archive.media_count,
            has_fulltext_index=bool(archive.has_fulltext_index),
            has_title_index=bool(archive.has_title_index),
            has_main_entry=bool(archive.has_main_entry),
        )

    @property
    def info(self) -> ArchiveInfo:
        return self._info

    @property
    def path(self) -> Path:
        return self._path

    @property
    def cache_stats(self) -> dict[str, int]:
        return {
            "entries": len(self._html),
            "bytes": self._html.size_bytes,
            "hits": self._html.hits,
            "misses": self._html.misses,
        }

    def close(self) -> None:
        """Drop the handle so the mmap can be released."""
        with self._lock:
            self._archive = None
            self._html.clear()

    def _handle(self) -> Archive:
        archive = self._archive
        if archive is None:
            raise ArchiveUnavailable("archive is closed")
        return archive

    def entry(self, raw_path: str) -> Any:
        """Resolve a path to its final, non-redirect entry.

        Raises:
            InvalidPath: malformed request path.
            EntryNotFound: no such entry.
            RedirectLoop: cyclic or over-long redirect chain.
        """
        normalized = entry_path(raw_path)
        with self._lock:
            try:
                entry = self._handle().get_entry_by_path(normalized)
            except KeyError as exc:
                raise EntryNotFound(
                    f"no entry for path {normalized!r}",
                    detail="The article may not exist in this archive snapshot.",
                ) from exc
            return follow_redirects(entry)

    def resolve_title(self, title: str) -> str:
        """Resolve a display title to the final article's entry path.

        Titles are what search results and the UI carry; paths are what the
        archive and citations use. They are usually equal in a new-scheme ZIM but
        not always (spaces, punctuation, redirects).

        Raises:
            InvalidPath: empty title.
            EntryNotFound: no entry carries that title.
            RedirectLoop: cyclic or over-long redirect chain.
        """
        text = title.strip()
        if not text:
            raise InvalidPath("empty title")
        with self._lock:
            archive = self._handle()
            try:
                entry = archive.get_entry_by_title(text)
            except KeyError:
                # Redirect entries are not always in the title index; their
                # title is their path in mwoffliner output, so try that too.
                try:
                    entry = archive.get_entry_by_path(entry_path(text))
                except (KeyError, InvalidPath) as exc:
                    raise EntryNotFound(
                        f"no entry titled {text!r}",
                        detail="Titles are exact; use /api/search to find one.",
                    ) from exc
            return str(follow_redirects(entry).path)

    def read(self, raw_path: str) -> EntryData:
        """Read an entry's bytes.

        HTML is cached as ``bytes``; everything else is returned as the
        zero-copy ``memoryview`` that `libzim` exposes.
        """
        entry = self.entry(raw_path)
        path = entry.path
        is_html = False
        with self._lock:
            try:
                item = entry.get_item()
                mimetype = item.mimetype
                is_html = "html" in mimetype
                if is_html:
                    cached = self._html.get(path)
                    if cached is not None:
                        return EntryData(
                            path, entry.title, mimetype, len(cached), memoryview(cached)
                        )
                content = item.content
                payload = bytes(content) if is_html else content
            except KeyError as exc:
                raise EntryNotFound(f"no content for entry {path!r}") from exc
        if is_html:
            assert isinstance(payload, bytes)
            self._html.put(path, payload)
            return EntryData(path, entry.title, mimetype, len(payload), memoryview(payload))
        assert not isinstance(payload, bytes)
        # Use the buffer length, not item.size: Content-Length must describe the
        # bytes actually streamed, or clients see truncated/garbled responses.
        return EntryData(path, entry.title, mimetype, len(payload), payload)

    def iter_chunks(self, data: EntryData, chunk_size: int = 256 * 1024) -> Iterator[memoryview]:
        """Yield ``chunk_size`` views over the entry without copying it."""
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        view = data.content
        for offset in range(0, len(view), chunk_size):
            yield view[offset : offset + chunk_size]

    def search(self, query: str, limit: int = 10) -> SearchPage:
        """Run a full-text search and return plain-text snippets."""
        text = query.strip()
        if not text:
            raise ValueError("query must not be empty")
        if limit <= 0:
            raise ValueError("limit must be positive")
        with self._lock:
            archive = self._handle()
            if not archive.has_fulltext_index:
                raise ArchiveHasNoIndex(
                    "archive has no full-text index",
                    detail="Search is unavailable for this archive.",
                )
            search = Searcher(archive).search(Query().set_query(text))
            estimated = search.get_estimated_matches()
            results = search.get_results(0, limit)
            hits = tuple(
                SearchHit(
                    path=result.path,
                    title=result.title,
                    snippet=_plain_text(result.snippet),
                )
                for result in results
            )
        return SearchPage(query=text, estimated_matches=estimated, hits=hits)


def _plain_text(fragment: str) -> str:
    """Strip the ``<b>`` highlighting that Xapian puts in snippets."""
    if not fragment:
        return ""
    return LexborHTMLParser(fragment).text(separator=" ", strip=True)
