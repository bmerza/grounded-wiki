from __future__ import annotations

from urllib.parse import unquote

import pytest

from grounded_wiki.errors import InvalidPath
from grounded_wiki.paths import asset_path, citation_path, entry_path


def test_asset_path_strips_relative_prefix() -> None:
    assert asset_path("./_assets_/abc/Figure.png") == "_assets_/abc/Figure.png"


def test_asset_path_decodes_exactly_one_level() -> None:
    src = "./_assets_/abc/Acetylation_of_salicylic_acid%252C_mechanism.png"
    stored = "_assets_/abc/Acetylation_of_salicylic_acid%2C_mechanism.png"

    assert asset_path(src) == stored
    # Guard against "fixes" that decode twice: that path does not exist.
    assert unquote(asset_path(src)) != stored


def test_asset_path_keeps_plain_paths_untouched() -> None:
    assert asset_path("Aspirin") == "Aspirin"


def test_asset_path_rejects_empty_input() -> None:
    with pytest.raises(ValueError):
        asset_path("")
    with pytest.raises(ValueError):
        asset_path("./")


def test_asset_path_strips_leading_slashes() -> None:
    assert asset_path("/_assets_/abc/x.png") == "_assets_/abc/x.png"


def test_entry_path_accepts_normal_paths() -> None:
    assert entry_path("Aspirin") == "Aspirin"
    assert entry_path("/_assets_/abc/Figure.png") == "_assets_/abc/Figure.png"
    assert entry_path("_assets_/abc/encoded%2C_name.png") == "_assets_/abc/encoded%2C_name.png"


def test_entry_path_does_not_decode_again() -> None:
    # The framework already decoded once; decoding again would break names that
    # legitimately contain a percent sign.
    assert entry_path("encoded%2C_name") == "encoded%2C_name"


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "/",
        "//",
        "..",
        "../etc/passwd",
        "a/../b",
        "a/./b",
        "a//b",
        "a\\b",
        "a\x00b",
        "a\nb",
        "x" * 1025,
    ],
)
def test_entry_path_rejects_bad_input(raw: str) -> None:
    with pytest.raises(InvalidPath):
        entry_path(raw)


def test_citation_path_uses_anchor_verbatim() -> None:
    assert citation_path("Aspirin", "Heart_attack_and_stroke") == (
        "/wiki/Aspirin#Heart_attack_and_stroke"
    )
    assert citation_path("Aspirin") == "/wiki/Aspirin"
