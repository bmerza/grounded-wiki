"""HTTP API over :class:`grounded_wiki.zim.ZimService`.

Deliberately small: phase 1 exposes health and immutable archive assets. The
answer endpoint arrives with retrieval in M3, and this API shape is what the
future Android WebView will reuse unchanged.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from grounded_wiki import __version__
from grounded_wiki.answer import Answerer, AskRequest, AskResponse
from grounded_wiki.errors import (
    EntryNotFound,
    GroundedWikiError,
    RangeNotSatisfiable,
    UnsupportedMediaType,
)
from grounded_wiki.reader import read_article
from grounded_wiki.zim import EntryData, ZimService

if TYPE_CHECKING:
    from collections.abc import Iterator

    from grounded_wiki.cache import ArticleCache

ASSET_CHUNK_SIZE = 256 * 1024
IMMUTABLE = "public, max-age=31536000, immutable"

# Only passive, same-origin asset types leave the archive. HTML is served by the
# article endpoint (M2), never as an "asset", so it is not on this list.
ASSET_MEDIA_TYPES = frozenset(
    {
        "image/png",
        "image/jpeg",
        "image/webp",
        "image/gif",
        "image/svg+xml",
        "image/avif",
        "text/css",
        "font/woff",
        "font/woff2",
        "font/ttf",
        "font/otf",
        "application/font-woff",
        "application/vnd.ms-fontobject",
    }
)


def create_app(
    service: ZimService,
    *,
    cache: ArticleCache | None = None,
    chunk_size: int = ASSET_CHUNK_SIZE,
    answerer: Answerer | None = None,
    web_dist: Path | None = None,
) -> FastAPI:
    """Build the FastAPI application around an open archive."""
    app = FastAPI(
        title="Grounded Wiki",
        version=__version__,
        description="Citation-only question answering over an offline Wikipedia ZIM.",
    )
    app.state.zim = service
    app.state.article_cache = cache
    if answerer is None:
        answerer = Answerer(service, cache)

    @app.exception_handler(GroundedWikiError)
    async def handle_domain_error(_: Request, exc: GroundedWikiError) -> JSONResponse:
        body: dict[str, object] = {"error": {"code": exc.code, "message": exc.message}}
        if exc.detail:
            error = body["error"]
            assert isinstance(error, dict)
            error["detail"] = exc.detail
        return JSONResponse(body, status_code=exc.status_code)

    if web_dist is None:

        @app.get("/")
        async def root() -> dict[str, str]:
            return {
                "service": "grounded-wiki",
                "version": __version__,
                "health": "/api/health",
            }

    @app.get("/api/health")
    async def health() -> dict[str, object]:
        info = service.info
        return {
            "status": "ok",
            "version": __version__,
            "archive": {
                "path": info.path,
                "file_size": info.file_size,
                "title": info.title,
                "language": info.language,
                "snapshot_date": info.snapshot_date,
                "flavour": info.flavour,
                "tags": info.tags,
                "uuid": info.uuid,
                "entry_count": info.entry_count,
                "article_count": info.article_count,
                "media_count": info.media_count,
            },
            "index": {
                "fulltext": info.has_fulltext_index,
                "title": info.has_title_index,
            },
            "cache": service.cache_stats,
            "article_cache": cache.stats if cache is not None else None,
        }

    @app.get("/api/search")
    async def search(
        q: str = Query(min_length=1, max_length=200),
        limit: int = Query(default=10, ge=1, le=50),
    ) -> dict[str, object]:
        page = service.search(q, limit=limit)
        return {
            "query": page.query,
            "estimated_matches": page.estimated_matches,
            "hits": [
                {"path": hit.path, "title": hit.title, "snippet": hit.snippet} for hit in page.hits
            ],
        }

    @app.post("/api/ask", response_model=AskResponse)
    async def ask(request: AskRequest) -> AskResponse:
        return answerer.ask(request)

    @app.get("/api/article/{path:path}")
    async def article(path: str) -> dict[str, object]:
        parsed = read_article(service, cache, path)
        payload = asdict(parsed)
        payload["snapshot"] = {
            "uuid": service.info.uuid,
            "date": service.info.snapshot_date,
        }
        payload["url"] = "/api/article/" + quote(parsed.path, safe="/")
        return payload

    @app.get("/api/asset/{path:path}")
    async def asset(request: Request, path: str) -> Response:
        data = service.read(path)
        if data.mimetype not in ASSET_MEDIA_TYPES:
            raise UnsupportedMediaType(
                f"entry {data.path!r} is {data.mimetype}, which is not served as an asset",
            )
        etag = _etag(service.info.uuid, data)
        headers = {
            "ETag": etag,
            "Cache-Control": IMMUTABLE,
            "Accept-Ranges": "bytes",
        }
        if _matches_etag(request.headers.get("if-none-match"), etag):
            return Response(status_code=304, headers=headers)

        byte_range = request.headers.get("range")
        if byte_range is None:
            headers["Content-Length"] = str(data.size)
            return StreamingResponse(
                _stream(data, chunk_size),
                media_type=data.mimetype,
                headers=headers,
            )

        try:
            start, end = parse_range(byte_range, data.size)
        except RangeNotSatisfiable:
            headers["Content-Range"] = f"bytes */{data.size}"
            return JSONResponse(
                {
                    "error": {
                        "code": "range_not_satisfiable",
                        "message": f"range {byte_range!r} is not satisfiable for {data.size} bytes",
                    }
                },
                status_code=416,
                headers=headers,
            )
        length = end - start + 1
        headers["Content-Range"] = f"bytes {start}-{end}/{data.size}"
        headers["Content-Length"] = str(length)
        return StreamingResponse(
            _stream_range(data, start, end, chunk_size),
            status_code=206,
            media_type=data.mimetype,
            headers=headers,
        )

    if web_dist is not None and (web_dist / "index.html").is_file():
        assets = web_dist / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/", include_in_schema=False)
        async def ui_index() -> FileResponse:
            return FileResponse(web_dist / "index.html")

        @app.get("/{path:path}", include_in_schema=False)
        async def ui_fallback(path: str) -> FileResponse:
            if path.startswith("api/"):
                raise EntryNotFound(f"unknown API path {path!r}")
            candidate = (web_dist / path).resolve()
            if candidate.is_file() and web_dist.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(web_dist / "index.html")

    return app


def _stream(data: EntryData, chunk_size: int) -> Iterator[memoryview]:
    for offset in range(0, data.size, chunk_size):
        yield data.content[offset : offset + chunk_size]


def _stream_range(data: EntryData, start: int, end: int, chunk_size: int) -> Iterator[memoryview]:
    offset = start
    while offset <= end:
        stop = min(offset + chunk_size, end + 1)
        yield data.content[offset:stop]
        offset = stop


def _etag(archive_uuid: str, data: EntryData) -> str:
    # The archive is immutable for a given UUID, so path + size is stable content
    # identity; no need to hash bytes on every request. blake2b is used instead of
    # hash() because PYTHONHASHSEED would make ETags change on every restart.
    digest = hashlib.blake2b(data.path.encode("utf-8"), digest_size=6).hexdigest()
    return f'"{archive_uuid}-{digest}-{data.size:x}"'


def _matches_etag(header: str | None, etag: str) -> bool:
    if not header:
        return False
    candidates = [part.strip() for part in header.split(",")]
    return etag in candidates or "*" in candidates


def parse_range(header: str, size: int) -> tuple[int, int]:
    """Parse a single ``Range: bytes=...`` header into an inclusive interval.

    Only single ranges are supported; multipart ranges are rejected because the
    response would need a multipart body and no client in this project needs it.

    Raises:
        RangeNotSatisfiable: for malformed, multi-range, or out-of-bounds values.
    """
    if size <= 0:
        raise RangeNotSatisfiable("empty entry has no byte ranges")
    unit, _, spec = header.partition("=")
    if unit.strip().lower() != "bytes" or not spec:
        raise RangeNotSatisfiable(f"unsupported range unit in {header!r}")
    if "," in spec:
        raise RangeNotSatisfiable("multiple ranges are not supported")
    first, sep, last = spec.strip().partition("-")
    if not sep:
        raise RangeNotSatisfiable(f"malformed range {header!r}")

    if first == "":
        if last == "":
            raise RangeNotSatisfiable(f"malformed range {header!r}")
        try:
            suffix = int(last)
        except ValueError as exc:
            raise RangeNotSatisfiable(f"malformed range {header!r}") from exc
        if suffix <= 0:
            raise RangeNotSatisfiable(f"malformed range {header!r}")
        start = max(size - suffix, 0)
        return start, size - 1

    try:
        start = int(first)
        end = int(last) if last else size - 1
    except ValueError as exc:
        raise RangeNotSatisfiable(f"malformed range {header!r}") from exc
    if start < 0 or end < start or start >= size:
        raise RangeNotSatisfiable(f"range {header!r} is outside 0..{size - 1}")
    return start, min(end, size - 1)
