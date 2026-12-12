"""SQLite article cache: round-trip, invalidation, and corruption recovery."""

from __future__ import annotations

from pathlib import Path

import pytest

from grounded_wiki.cache import ArticleCache
from grounded_wiki.extract import Article, parse_article
from support import ASPIRIN_HTML

UUID = "f0902c7c-81ad-0490-6f91-fecc14810992"


@pytest.fixture
def article() -> Article:
    return parse_article(ASPIRIN_HTML, path="Aspirin")


@pytest.fixture
def cache(tmp_path: Path) -> ArticleCache:
    opened = ArticleCache(tmp_path / "units.sqlite3", UUID)
    yield opened
    opened.close()


def test_round_trip_is_exact(cache: ArticleCache, article: Article) -> None:
    assert cache.get("Aspirin") is None
    cache.put(article)
    restored = cache.get("Aspirin")
    assert restored == article
    assert restored is not None
    assert restored.text[restored.units[1].start : restored.units[1].end] == restored.units[1].text
    assert restored.units[1].media[0].caption == "Structure of aspirin."
    assert restored.units[-1].formulas[0].tex == "E=mc^2"


def test_replace_does_not_duplicate_rows(cache: ArticleCache, article: Article) -> None:
    cache.put(article)
    cache.put(article)
    stats = cache.stats
    assert stats["articles"] == 1
    assert stats["units"] == len(article.units)
    assert "corrupt" not in stats


def test_uuid_change_invalidates(cache: ArticleCache, article: Article, tmp_path: Path) -> None:
    cache.put(article)
    cache.close()
    other = ArticleCache(tmp_path / "units.sqlite3", "different-uuid")
    try:
        assert other.get("Aspirin") is None
        assert other.stats["articles"] == 0
    finally:
        other.close()


def test_rebuild_clears(cache: ArticleCache, article: Article) -> None:
    cache.put(article)
    cache.clear()
    assert cache.get("Aspirin") is None
    assert cache.stats["units"] == 0


def test_corrupt_database_is_rebuilt_not_fatal(tmp_path: Path, article: Article) -> None:
    path = tmp_path / "units.sqlite3"
    path.write_bytes(b"this is not an sqlite database at all" * 20)
    cache = ArticleCache(path, UUID)
    try:
        assert cache.get("Aspirin") is None
        cache.put(article)
        assert cache.get("Aspirin") == article
    finally:
        cache.close()


def test_broken_table_recovers_on_read(cache: ArticleCache, article: Article) -> None:
    cache.put(article)
    cache._conn.execute("DROP TABLE units")  # simulate half-written/corrupt data
    assert cache.get("Aspirin") is None
    cache.put(article)
    assert cache.get("Aspirin") == article


def test_closed_cache_refuses_work(tmp_path: Path) -> None:
    cache = ArticleCache(tmp_path / "units.sqlite3", UUID)
    cache.close()
    with pytest.raises(RuntimeError, match="closed"):
        cache.get("Aspirin")
