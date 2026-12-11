from __future__ import annotations

from pathlib import Path

from grounded_wiki.zim import ZimService


def test_cache_counts_bytes(zim_path: Path) -> None:
    service = ZimService.open(zim_path)
    try:
        service.read("Aspirin")
        stats = service.cache_stats
        assert stats["entries"] == 1
        assert stats["bytes"] == service.read("Aspirin").size
    finally:
        service.close()


def test_cache_evicts_when_byte_budget_is_small(zim_path: Path) -> None:
    service = ZimService.open(zim_path, html_cache_entries=10, html_cache_bytes=1)
    try:
        # Both articles exceed a 1-byte budget, so neither may be retained.
        service.read("Aspirin")
        service.read("Ibuprofen")
        assert service.cache_stats["entries"] == 0
        assert service.cache_stats["bytes"] == 0
    finally:
        service.close()


def test_cache_keeps_at_most_budget_bytes(zim_path: Path) -> None:
    service = ZimService.open(zim_path)
    try:
        aspirin = service.read("Aspirin")
        ibuprofen = service.read("Ibuprofen")
        budget = max(aspirin.size, ibuprofen.size)
    finally:
        service.close()

    service = ZimService.open(zim_path, html_cache_entries=10, html_cache_bytes=budget)
    try:
        service.read("Aspirin")
        service.read("Ibuprofen")
        stats = service.cache_stats
        # The budget fits one entry; the oldest is evicted, the newest stays.
        assert stats["entries"] == 1
        assert stats["bytes"] <= budget
        assert stats["bytes"] == ibuprofen.size
    finally:
        service.close()


def test_uncacheable_entry_is_served_but_not_retained(zim_path: Path) -> None:
    service = ZimService.open(zim_path, html_cache_bytes=1)
    try:
        first = service.read("Aspirin")
        second = service.read("Aspirin")
        assert first.size == second.size > 1
        assert service.cache_stats["entries"] == 0
        assert service.cache_stats["misses"] == 2
    finally:
        service.close()
