"""Command line entry point.

Examples:
    grounded-wiki --check --zim data/zim/wikipedia_en_medicine_maxi_2026-10.zim
    grounded-wiki --zim data/zim/wikipedia_en_medicine_maxi_2026-10.zim
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from grounded_wiki import __version__
from grounded_wiki.config import DEFAULT_HOST, DEFAULT_PORT, Settings
from grounded_wiki.errors import GroundedWikiError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="grounded-wiki",
        description="Grounded, citation-only Q&A over an offline Wikipedia ZIM.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--zim", metavar="PATH", help="path to the ZIM archive")
    parser.add_argument(
        "--cache-dir",
        metavar="PATH",
        help="directory for the SQLite article cache (default: data/cache)",
    )
    parser.add_argument(
        "--rebuild-cache",
        action="store_true",
        help="discard cached parses for this archive before serving",
    )
    parser.add_argument("--host", default=None, help=f"bind address (default: {DEFAULT_HOST})")
    parser.add_argument(
        "--port", type=int, default=None, help=f"bind port (default: {DEFAULT_PORT})"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="open the archive, print its metadata, and exit",
    )
    parser.add_argument(
        "--allow-no-index",
        action="store_true",
        help="start even if the archive has no full-text index (search stays off)",
    )
    parser.add_argument(
        "--html-cache",
        type=int,
        default=64,
        metavar="N",
        help="number of parsed HTML entries to keep in memory (default: 64)",
    )
    parser.add_argument(
        "--web-dist",
        metavar="PATH",
        help="built frontend directory (default: web/dist when present)",
    )
    return parser


def _default_web_dist() -> Path:
    candidates = [
        Path.cwd() / "web" / "dist",
        Path(__file__).resolve().parents[2] / "web" / "dist",
    ]
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return candidates[-1]


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        settings = Settings.resolve(
            zim=args.zim,
            cache_dir=args.cache_dir,
            host=args.host,
            port=args.port,
            require_index=not args.allow_no_index,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    from grounded_wiki.zim import ZimService

    try:
        service = ZimService.open(
            settings.zim_path,
            require_index=settings.require_index,
            html_cache_entries=args.html_cache,
        )
    except GroundedWikiError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        if exc.detail:
            print(f"  {exc.detail}", file=sys.stderr)
        return 1

    info = service.info
    print(f"archive: {info.path}")
    print(f"  title:    {info.title or '<untitled>'}")
    print(f"  snapshot: {info.snapshot_date or '<unknown>'}  language: {info.language or '?'}")
    print(
        f"  entries:  {info.entry_count:,}  "
        f"articles: {info.article_count:,}  media: {info.media_count:,}"
    )
    print(f"  index:    fulltext={info.has_fulltext_index}  title={info.has_title_index}")
    print(f"  uuid:     {info.uuid}")

    if args.check:
        service.close()
        print("check: ok")
        return 0

    import sqlite3

    import uvicorn

    from grounded_wiki.api import create_app
    from grounded_wiki.cache import ArticleCache

    web_dist: Path | None = Path(args.web_dist) if args.web_dist else _default_web_dist()
    if web_dist is not None and not (web_dist / "index.html").is_file():
        print(f"warning: web UI not found at {web_dist}; API-only mode", file=sys.stderr)
        web_dist = None

    try:
        cache = ArticleCache(settings.cache_dir / "articles.sqlite3", info.uuid)
    except (OSError, sqlite3.Error) as exc:
        print(f"error: cannot open article cache: {exc}", file=sys.stderr)
        service.close()
        return 1
    if args.rebuild_cache:
        cache.clear()
        print("cache: rebuilt")
    else:
        stats = cache.stats
        print(f"cache: {stats['articles']} articles, {stats['units']} units")

    app = create_app(service, cache=cache, web_dist=web_dist)
    print(f"serving on http://{settings.host}:{settings.port}")
    try:
        uvicorn.run(app, host=settings.host, port=settings.port, log_level="info")
    finally:
        cache.close()
        service.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
