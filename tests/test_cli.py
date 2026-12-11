from __future__ import annotations

from pathlib import Path

from grounded_wiki.__main__ import main


def test_check_prints_archive_and_exits_zero(zim_path: Path, capsys) -> None:
    assert main(["--zim", str(zim_path), "--check"]) == 0
    out = capsys.readouterr().out
    assert "Grounded Wiki Fixture" in out
    assert "uuid:" in out
    assert "check: ok" in out


def test_missing_archive_is_actionable(tmp_path: Path, capsys) -> None:
    missing = tmp_path / "missing.zim"
    assert main(["--zim", str(missing), "--check"]) == 1
    captured = capsys.readouterr()
    assert "not found" in captured.err
    assert "fetch-zim.sh" in captured.err
    assert "Traceback" not in captured.err


def test_no_archive_configured(capsys, monkeypatch) -> None:
    monkeypatch.delenv("GROUNDED_WIKI_ZIM", raising=False)
    assert main(["--check"]) == 2
    assert "GROUNDED_WIKI_ZIM" in capsys.readouterr().err


def test_index_is_required_by_default(zim_path_without_index: Path, capsys) -> None:
    assert main(["--zim", str(zim_path_without_index), "--check"]) == 1
    assert "no full-text index" in capsys.readouterr().err


def test_allow_no_index_starts(zim_path_without_index: Path, capsys) -> None:
    assert main(["--zim", str(zim_path_without_index), "--check", "--allow-no-index"]) == 0
    out = capsys.readouterr().out
    assert "fulltext=False" in out


def test_bad_port_argument_exits_two(zim_path: Path) -> None:
    assert main(["--zim", str(zim_path), "--port", "99999", "--check"]) == 2
