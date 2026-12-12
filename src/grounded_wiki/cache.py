"""SQLite cache for parsed articles, keyed by archive UUID and path.

ZIM archives are immutable per UUID, so a cached parse stays valid until the
archive is replaced. Metadata, sections, and units use real columns; only small
nested records (media, formulas, sentence spans) are stored as JSON in a column.

The cache is **not** the source of truth: a read failure is treated as a miss,
the database is discarded and rebuilt, and the caller re-parses the article.
That keeps a corrupted cache from taking the service down.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import threading
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from grounded_wiki.extract import Article, Formula, Media, Section, Sentence, Unit

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS articles (
    zim_uuid TEXT NOT NULL,
    path TEXT NOT NULL,
    title TEXT NOT NULL,
    is_disambiguation INTEGER NOT NULL,
    hatnotes TEXT NOT NULL,
    text TEXT NOT NULL,
    parsed_at TEXT NOT NULL,
    PRIMARY KEY (zim_uuid, path)
);

CREATE TABLE IF NOT EXISTS sections (
    zim_uuid TEXT NOT NULL,
    path TEXT NOT NULL,
    idx INTEGER NOT NULL,
    level INTEGER NOT NULL,
    heading TEXT NOT NULL,
    anchor TEXT,
    section_path TEXT NOT NULL,
    parent INTEGER,
    skipped INTEGER NOT NULL,
    PRIMARY KEY (zim_uuid, path, idx)
);

CREATE TABLE IF NOT EXISTS units (
    zim_uuid TEXT NOT NULL,
    path TEXT NOT NULL,
    idx INTEGER NOT NULL,
    unit_type TEXT NOT NULL,
    section INTEGER NOT NULL,
    text TEXT NOT NULL,
    start INTEGER NOT NULL,
    end INTEGER NOT NULL,
    cells TEXT NOT NULL,
    headers TEXT NOT NULL,
    context TEXT NOT NULL,
    media TEXT NOT NULL,
    formulas TEXT NOT NULL,
    sentences TEXT NOT NULL,
    has_inline_math INTEGER NOT NULL,
    citable INTEGER NOT NULL,
    PRIMARY KEY (zim_uuid, path, idx)
);
"""


class ArticleCache:
    """One SQLite database shared by the service, guarded by a re-entrant lock."""

    def __init__(self, path: Path, zim_uuid: str) -> None:
        self.path = path
        self.zim_uuid = zim_uuid
        self._lock = threading.RLock()
        self._closed = False
        try:
            self._conn = self._connect()
            self._prepare()
        except sqlite3.DatabaseError:
            self._unlink_files()
            self._conn = self._connect()
            self._prepare()

    # -- lifecycle --------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(
            self.path,
            check_same_thread=False,
            isolation_level=None,
            timeout=5.0,
        )
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def _prepare(self) -> None:
        with self._lock:
            try:
                self._conn.executescript(SCHEMA)
                self._conn.execute(
                    "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
                    (str(SCHEMA_VERSION),),
                )
                row = self._conn.execute("SELECT value FROM meta WHERE key = 'zim_uuid'").fetchone()
                if row is None or row[0] != self.zim_uuid:
                    self._clear_locked()
                    self._conn.execute(
                        "INSERT OR REPLACE INTO meta(key, value) VALUES('zim_uuid', ?)",
                        (self.zim_uuid,),
                    )
            except sqlite3.DatabaseError:
                self._recover_locked()

    def _unlink_files(self) -> None:
        for suffix in ("", "-wal", "-shm"):
            with contextlib.suppress(FileNotFoundError):
                Path(str(self.path) + suffix).unlink()

    def _discard_files(self) -> None:
        with contextlib.suppress(sqlite3.Error):
            self._conn.close()
        self._unlink_files()

    def _recover_locked(self) -> None:
        """Discard a corrupt database and start from an empty schema."""
        self._discard_files()
        self._conn = self._connect()
        self._conn.executescript(SCHEMA)
        self._conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )
        self._conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES('zim_uuid', ?)",
            (self.zim_uuid,),
        )

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                self._conn.close()

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("cache is closed")

    # -- reads and writes -------------------------------------------------

    def get(self, path: str) -> Article | None:
        with self._lock:
            self._ensure_open()
            try:
                return self._get_locked(path)
            except (sqlite3.DatabaseError, KeyError, TypeError, ValueError):
                self._recover_locked()
                return None

    def _get_locked(self, path: str) -> Article | None:
        row = self._conn.execute(
            """
            SELECT title, is_disambiguation, hatnotes, text
            FROM articles WHERE zim_uuid = ? AND path = ?
            """,
            (self.zim_uuid, path),
        ).fetchone()
        if row is None:
            return None
        sections = tuple(
            Section(
                index=index,
                level=level,
                heading=heading,
                anchor=anchor,
                path=tuple(json.loads(section_path)),
                parent=parent,
                skipped=bool(skipped),
            )
            for index, level, heading, anchor, section_path, parent, skipped in self._conn.execute(
                """
                SELECT idx, level, heading, anchor, section_path, parent, skipped
                FROM sections WHERE zim_uuid = ? AND path = ? ORDER BY idx
                """,
                (self.zim_uuid, path),
            )
        )
        units = tuple(
            Unit(
                index=index,
                unit_type=unit_type,
                text=text,
                section=section,
                start=start,
                end=end,
                cells=tuple(json.loads(cells)),
                headers=tuple(tuple(header) for header in json.loads(headers)),
                context=context,
                media=tuple(_media(item) for item in json.loads(media)),
                formulas=tuple(_formula(item) for item in json.loads(formulas)),
                sentences=tuple(_sentence(item) for item in json.loads(sentences)),
                has_inline_math=bool(has_inline_math),
                citable=bool(citable),
            )
            for (
                index,
                unit_type,
                section,
                text,
                start,
                end,
                cells,
                headers,
                context,
                media,
                formulas,
                sentences,
                has_inline_math,
                citable,
            ) in self._conn.execute(
                """
                SELECT idx, unit_type, section, text, start, end, cells, headers,
                       context, media, formulas, sentences, has_inline_math, citable
                FROM units WHERE zim_uuid = ? AND path = ? ORDER BY idx
                """,
                (self.zim_uuid, path),
            )
        )
        return Article(
            path=path,
            title=row[0],
            is_disambiguation=bool(row[1]),
            hatnotes=tuple(json.loads(row[2])),
            text=row[3],
            sections=sections,
            units=units,
        )

    def put(self, article: Article) -> None:
        with self._lock:
            self._ensure_open()
            try:
                self._put_locked(article)
            except sqlite3.DatabaseError:
                self._recover_locked()
                self._put_locked(article)

    def _put_locked(self, article: Article) -> None:
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with self._conn:
            self._conn.execute(
                "DELETE FROM units WHERE zim_uuid = ? AND path = ?",
                (self.zim_uuid, article.path),
            )
            self._conn.execute(
                "DELETE FROM sections WHERE zim_uuid = ? AND path = ?",
                (self.zim_uuid, article.path),
            )
            self._conn.execute(
                """
                INSERT OR REPLACE INTO articles
                    (zim_uuid, path, title, is_disambiguation, hatnotes, text, parsed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    self.zim_uuid,
                    article.path,
                    article.title,
                    int(article.is_disambiguation),
                    _json(article.hatnotes),
                    article.text,
                    now,
                ),
            )
            self._conn.executemany(
                """
                INSERT INTO sections
                    (zim_uuid, path, idx, level, heading, anchor, section_path, parent, skipped)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        self.zim_uuid,
                        article.path,
                        section.index,
                        section.level,
                        section.heading,
                        section.anchor,
                        _json(section.path),
                        section.parent,
                        int(section.skipped),
                    )
                    for section in article.sections
                ],
            )
            self._conn.executemany(
                """
                INSERT INTO units
                    (zim_uuid, path, idx, unit_type, section, text, start, end, cells,
                     headers, context, media, formulas, sentences, has_inline_math, citable)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        self.zim_uuid,
                        article.path,
                        unit.index,
                        unit.unit_type,
                        unit.section,
                        unit.text,
                        unit.start,
                        unit.end,
                        _json(unit.cells),
                        _json([list(header) for header in unit.headers]),
                        unit.context,
                        _json([asdict(media) for media in unit.media]),
                        _json([_formula_dict(formula) for formula in unit.formulas]),
                        _json([asdict(sentence) for sentence in unit.sentences]),
                        int(unit.has_inline_math),
                        int(unit.citable),
                    )
                    for unit in article.units
                ],
            )

    # -- maintenance ------------------------------------------------------

    def clear(self) -> None:
        with self._lock:
            self._ensure_open()
            self._clear_locked()

    def _clear_locked(self) -> None:
        for table in ("units", "sections", "articles"):
            self._conn.execute(f"DELETE FROM {table}")  # noqa: S608 - fixed table names

    @property
    def stats(self) -> dict[str, object]:
        with self._lock:
            self._ensure_open()
            try:
                articles = self._conn.execute(
                    "SELECT COUNT(*) FROM articles WHERE zim_uuid = ?", (self.zim_uuid,)
                ).fetchone()[0]
                units = self._conn.execute(
                    "SELECT COUNT(*) FROM units WHERE zim_uuid = ?", (self.zim_uuid,)
                ).fetchone()[0]
            except sqlite3.DatabaseError:
                return {"articles": 0, "units": 0, "bytes": 0, "corrupt": True}
        try:
            size = self.path.stat().st_size
        except FileNotFoundError:
            size = 0
        return {"articles": articles, "units": units, "bytes": size}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _formula_dict(formula: Formula) -> dict[str, Any]:
    return {
        "tex": formula.tex,
        "mathml": formula.mathml,
        "alt": formula.alt,
        "media": asdict(formula.media) if formula.media is not None else None,
    }


def _media(data: dict[str, Any]) -> Media:
    return Media(
        path=str(data["path"]),
        url=str(data["url"]),
        kind=str(data.get("kind", "image")),
        caption=str(data.get("caption", "")),
        alt=str(data.get("alt", "")),
        has_caption=bool(data.get("has_caption", False)),
        license=str(data.get("license", "unknown")),
        attribution=str(data.get("attribution", "")),
    )


def _formula(data: dict[str, Any]) -> Formula:
    media = data.get("media")
    return Formula(
        tex=str(data.get("tex", "")),
        mathml=str(data.get("mathml", "")),
        alt=str(data.get("alt", "")),
        media=_media(media) if isinstance(media, dict) else None,
    )


def _sentence(data: dict[str, Any]) -> Sentence:
    return Sentence(text=str(data["text"]), start=int(data["start"]), end=int(data["end"]))
