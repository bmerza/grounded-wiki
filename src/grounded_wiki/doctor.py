"""Pre-flight checks for ``grounded-wiki --check``.

The doctor answers the operator's first question: will this start? It checks the
archive that was already opened, free disk for the cache, that the cache
directory is writable, and that the bind port is available. Checks are pure
functions returning :class:`Check` so they can be tested without a server.

Article text is never part of a check result.
"""

from __future__ import annotations

import shutil
import socket
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from grounded_wiki.cache import ArticleCache
from grounded_wiki.config import Settings
from grounded_wiki.zim import ZimService

# Below these levels the cache can still be created, but a full parse of a
# medicine archive can exhaust the disk mid-run. Warn early; fail only when the
# database cannot even be written.
LOW_DISK_BYTES = 1 * 1024**3
CRITICAL_DISK_BYTES = 100 * 1024**2


@dataclass(frozen=True)
class Check:
    """One doctor result. ``warning`` means it does not fail ``--check``."""

    name: str
    ok: bool
    detail: str
    warning: bool = False


def run_doctor(
    settings: Settings, service: ZimService, *, strict_port: bool = False
) -> list[Check]:
    """Run every check that does not require starting the HTTP server."""
    info = service.info
    return [
        Check(
            "archive",
            True,
            f"{info.path} ({_size(info.file_size)})",
        ),
        Check(
            "index",
            info.has_fulltext_index,
            (
                f"fulltext={info.has_fulltext_index} title={info.has_title_index}"
                if info.has_fulltext_index
                else "no full-text index: search and answer stay off"
            ),
            warning=not settings.require_index,
        ),
        check_disk(settings.cache_dir),
        check_cache(settings.cache_dir, info.uuid),
        check_port(settings.host, settings.port, strict=strict_port),
    ]


def check_disk(cache_dir: Path) -> Check:
    """Free space on the filesystem that will hold the SQLite cache."""
    target = _existing_ancestor(cache_dir)
    try:
        usage = shutil.disk_usage(target)
    except OSError as exc:
        return Check("disk", False, f"cannot read free space for {target}: {exc}")
    free = usage.free
    detail = f"{_size(free)} free on {target}"
    if free < CRITICAL_DISK_BYTES:
        return Check("disk", False, f"{detail} (< {_size(CRITICAL_DISK_BYTES)})")
    if free < LOW_DISK_BYTES:
        return Check("disk", False, f"{detail} (< {_size(LOW_DISK_BYTES)})", warning=True)
    return Check("disk", True, detail)


def check_cache(cache_dir: Path, archive_uuid: str) -> Check:
    """Create and close the cache database, proving the directory is writable."""
    database = cache_dir / "articles.sqlite3"
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache = ArticleCache(database, archive_uuid)
    except (OSError, sqlite3.Error) as exc:
        return Check("cache", False, f"cannot open {database}: {exc}")
    try:
        stats = cache.stats
        return Check("cache", True, f"{stats['articles']} articles in {database}")
    finally:
        cache.close()


def check_port(host: str, port: int, *, strict: bool = False) -> Check:
    """Prove the bind address is usable.

    A busy default port is a warning: the operator can pass ``--port``. An
    explicitly requested port that is busy is a failure, because the start they
    asked for will not happen.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, port))
            sock.listen(1)
    except OSError as exc:
        return Check(
            "port",
            False,
            f"{host}:{port} unavailable: {exc}",
            warning=not strict,
        )
    return Check("port", True, f"{host}:{port} free")


def _existing_ancestor(path: Path) -> Path:
    current = path
    while not current.exists() and current != current.parent:
        current = current.parent
    return current


def _size(value: int) -> str:
    if value >= 1024**3:
        return f"{value / 1024**3:.1f} GB"
    if value >= 1024**2:
        return f"{value / 1024**2:.0f} MB"
    return f"{value} B"
