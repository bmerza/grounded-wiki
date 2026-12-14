from __future__ import annotations

from pathlib import Path

import pytest

from grounded_wiki.config import DEFAULT_HOST, DEFAULT_PORT, Settings


def test_explicit_settings_win(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GROUNDED_WIKI_ZIM", "/from/env.zim")
    monkeypatch.setenv("GROUNDED_WIKI_PORT", "9999")
    settings = Settings.resolve(
        zim=str(tmp_path / "explicit.zim"),
        port=1234,
        host="0.0.0.0",
        cache_dir=str(tmp_path / "cache"),
    )
    assert settings.zim_path == tmp_path / "explicit.zim"
    assert settings.port == 1234
    assert settings.host == "0.0.0.0"
    assert settings.cache_dir == tmp_path / "cache"


def test_environment_fallback(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GROUNDED_WIKI_ZIM", str(tmp_path / "env.zim"))
    monkeypatch.setenv("GROUNDED_WIKI_CACHE", str(tmp_path / "env-cache"))
    monkeypatch.setenv("GROUNDED_WIKI_HOST", "192.0.2.10")
    monkeypatch.setenv("GROUNDED_WIKI_PORT", "9000")

    settings = Settings.resolve()

    assert settings.zim_path == tmp_path / "env.zim"
    assert settings.cache_dir == tmp_path / "env-cache"
    assert settings.host == "192.0.2.10"
    assert settings.port == 9000


def test_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in (
        "GROUNDED_WIKI_CACHE",
        "GROUNDED_WIKI_HOST",
        "GROUNDED_WIKI_PORT",
        "GROUNDED_WIKI_THRESHOLD",
    ):
        monkeypatch.delenv(name, raising=False)
    settings = Settings.resolve(zim=str(tmp_path / "a.zim"))
    assert settings.host == DEFAULT_HOST
    assert settings.host == "127.0.0.1"
    assert settings.port == DEFAULT_PORT
    assert settings.cache_dir == Path("data/cache")
    assert settings.require_index is True
    assert settings.threshold is None


def test_threshold_from_flag_and_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GROUNDED_WIKI_THRESHOLD", "0.4")
    assert Settings.resolve(zim=str(tmp_path / "a.zim")).threshold == 0.4
    assert Settings.resolve(zim=str(tmp_path / "a.zim"), threshold=0.8).threshold == 0.8


@pytest.mark.parametrize("raw", ["high", "-0.2", "1.2"])
def test_bad_threshold_from_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, raw: str
) -> None:
    monkeypatch.setenv("GROUNDED_WIKI_ZIM", str(tmp_path / "a.zim"))
    monkeypatch.setenv("GROUNDED_WIKI_THRESHOLD", raw)
    with pytest.raises(ValueError, match="THRESHOLD|between 0 and 1"):
        Settings.resolve()


def test_missing_archive_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROUNDED_WIKI_ZIM", raising=False)
    with pytest.raises(ValueError, match="GROUNDED_WIKI_ZIM"):
        Settings.resolve()


@pytest.mark.parametrize("raw", ["0", "65536", "-1", "eighty"])
def test_bad_port_from_environment(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("GROUNDED_WIKI_ZIM", "/tmp/a.zim")
    monkeypatch.setenv("GROUNDED_WIKI_PORT", raw)
    with pytest.raises(ValueError):
        Settings.resolve()


def test_allow_no_index_flag_is_threaded(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings.resolve(zim="/tmp/a.zim", require_index=False)
    assert settings.require_index is False
