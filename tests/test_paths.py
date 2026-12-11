from __future__ import annotations

from urllib.parse import unquote

import pytest

from grounded_wiki.paths import asset_path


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
