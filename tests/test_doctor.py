"""Doctor checks: disk, cache, port, and the ``--check`` report."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

from grounded_wiki.__main__ import main
from grounded_wiki.config import Settings
from grounded_wiki.doctor import check_cache, check_disk, check_port, run_doctor
from grounded_wiki.zim import ZimService


def test_cache_check_creates_and_opens_database(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    check = check_cache(cache_dir, "uuid-1")
    assert check.ok
    assert (cache_dir / "articles.sqlite3").is_file()


def test_disk_check_reports_free_space(tmp_path: Path) -> None:
    check = check_disk(tmp_path)
    assert check.ok
    assert "free on" in check.detail


def test_port_check_accepts_a_free_port() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    check = check_port("127.0.0.1", port)
    assert check.ok


def test_busy_explicit_port_fails_but_default_port_only_warns() -> None:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        strict = check_port("127.0.0.1", port, strict=True)
        relaxed = check_port("127.0.0.1", port)
    assert not strict.ok and not strict.warning
    assert not relaxed.ok and relaxed.warning


def test_run_doctor_covers_archive_index_cache_and_port(
    zim_path: Path, tmp_path: Path
) -> None:
    settings = Settings(
        zim_path=zim_path,
        cache_dir=tmp_path / "cache",
        host="127.0.0.1",
        port=0,
    )
    service = ZimService.open(zim_path)
    try:
        checks = run_doctor(settings, service)
    finally:
        service.close()
    names = [check.name for check in checks]
    assert names == ["archive", "index", "disk", "cache", "port"]
    assert all(check.ok for check in checks)


def test_threshold_flag_is_accepted(zim_path: Path, capsys) -> None:
    assert main(["--zim", str(zim_path), "--threshold", "0.7", "--check"]) == 0


def test_bad_threshold_exits_two(zim_path: Path, capsys) -> None:
    assert main(["--zim", str(zim_path), "--threshold", "1.5", "--check"]) == 2
    assert "between 0 and 1" in capsys.readouterr().err


@pytest.mark.parametrize("value", ["-0.1", "1.01"])
def test_threshold_range_is_validated(value: str, zim_path: Path, capsys) -> None:
    assert main(["--zim", str(zim_path), "--threshold", value, "--check"]) == 2
