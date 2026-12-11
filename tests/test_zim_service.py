from __future__ import annotations

from dataclasses import dataclass

import pytest

from grounded_wiki.errors import (
    ArchiveHasNoIndex,
    ArchiveUnavailable,
    EntryNotFound,
    InvalidPath,
    RedirectLoop,
)
from grounded_wiki.zim import ZimService, follow_redirects
from support import CSS_BYTES, PNG_BYTES


def test_archive_info(service: ZimService) -> None:
    info = service.info
    assert info.title == "Grounded Wiki Fixture"
    assert info.language == "eng"
    assert info.snapshot_date == "2026-01-01"
    assert info.flavour == "maxi"
    assert info.has_fulltext_index is True
    assert info.has_title_index is True
    assert info.article_count >= 2
    assert info.media_count >= 2
    assert info.uuid
    assert info.file_size > 0


def test_redirect_resolves(service: ZimService) -> None:
    assert service.entry("Redirected").path == "Aspirin"


def test_redirect_chain_resolves(service: ZimService) -> None:
    assert service.entry("Chain").path == "Aspirin"


def test_read_html_is_cached(service: ZimService) -> None:
    first = service.read("Aspirin")
    second = service.read("Aspirin")
    assert first.mimetype == "text/html"
    assert first.size == second.size > 0
    assert service.cache_stats["hits"] == 1
    assert service.cache_stats["misses"] == 1


def test_read_asset_returns_bytes(service: ZimService) -> None:
    data = service.read("_assets_/abc/Figure.png")
    assert data.mimetype == "image/png"
    assert data.size == len(PNG_BYTES)
    assert bytes(data.content) == PNG_BYTES


def test_read_css(service: ZimService) -> None:
    data = service.read("_assets_/abc/style.css")
    assert data.mimetype == "text/css"
    assert bytes(data.content) == CSS_BYTES


def test_missing_entry(service: ZimService) -> None:
    with pytest.raises(EntryNotFound):
        service.entry("No_such_article")


def test_invalid_path(service: ZimService) -> None:
    with pytest.raises(InvalidPath):
        service.read("../etc/passwd")


def test_iter_chunks_covers_content(service: ZimService) -> None:
    data = service.read("_assets_/abc/Figure.png")
    chunks = list(service.iter_chunks(data, chunk_size=7))
    assert b"".join(bytes(chunk) for chunk in chunks) == PNG_BYTES
    assert all(len(chunk) <= 7 for chunk in chunks)


def test_search_returns_plain_snippets(service: ZimService) -> None:
    page = service.search("aspirin")
    assert page.estimated_matches >= 1
    assert page.hits
    assert page.hits[0].path == "Aspirin"
    assert "<b>" not in page.hits[0].snippet


def test_search_rejects_empty_query(service: ZimService) -> None:
    with pytest.raises(ValueError):
        service.search("   ")


def test_open_missing_archive(tmp_path) -> None:
    with pytest.raises(ArchiveUnavailable) as excinfo:
        ZimService.open(tmp_path / "nope.zim")
    assert "not found" in excinfo.value.message
    assert "fetch-zim.sh" in (excinfo.value.detail or "")


def test_open_non_zim_file(tmp_path) -> None:
    target = tmp_path / "garbage.zim"
    target.write_bytes(b"not a zim file at all")
    with pytest.raises(ArchiveUnavailable) as excinfo:
        ZimService.open(target)
    assert "cannot open" in excinfo.value.message


def test_open_requires_index(zim_path_without_index) -> None:
    with pytest.raises(ArchiveHasNoIndex):
        ZimService.open(zim_path_without_index, require_index=True)

    service = ZimService.open(zim_path_without_index, require_index=False)
    try:
        assert service.info.has_fulltext_index is False
    finally:
        service.close()


def test_closed_service_fails_clearly(zim_path) -> None:
    service = ZimService.open(zim_path)
    service.close()
    with pytest.raises(ArchiveUnavailable):
        service.entry("Aspirin")


@dataclass
class _FakeEntry:
    path: str
    is_redirect: bool
    target: _FakeEntry | None = None

    def get_redirect_entry(self) -> _FakeEntry:
        assert self.target is not None
        return self.target


def test_follow_redirects_detects_loop() -> None:
    first = _FakeEntry("A", True)
    second = _FakeEntry("B", True, first)
    first.target = second

    with pytest.raises(RedirectLoop):
        follow_redirects(first)


def test_follow_redirects_respects_limit() -> None:
    leaf = _FakeEntry("end", False)
    current = leaf
    for index in range(10):
        current = _FakeEntry(f"hop{index}", True, current)

    with pytest.raises(RedirectLoop):
        follow_redirects(current, limit=3)


def test_resolve_title_returns_path(service: ZimService) -> None:
    assert service.resolve_title("Aspirin") == "Aspirin"


def test_resolve_title_follows_redirect(service: ZimService) -> None:
    assert service.resolve_title("Redirected") == "Aspirin"


def test_resolve_title_rejects_unknown(service: ZimService) -> None:
    with pytest.raises(EntryNotFound):
        service.resolve_title("No Such Article")


def test_resolve_title_rejects_empty(service: ZimService) -> None:
    with pytest.raises(InvalidPath):
        service.resolve_title("   ")
