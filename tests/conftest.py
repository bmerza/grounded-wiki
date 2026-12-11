"""Shared fixtures backed by the generated ZIM in :mod:`support`."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from grounded_wiki.zim import ZimService
from support import build_fixture

if TYPE_CHECKING:
    from collections.abc import Iterator

    from fastapi.testclient import TestClient


@pytest.fixture(scope="session")
def zim_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_fixture(tmp_path_factory.mktemp("zim") / "fixture.zim")


@pytest.fixture(scope="session")
def zim_path_without_index(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_fixture(tmp_path_factory.mktemp("zim-noindex") / "noindex.zim", indexing=False)


@pytest.fixture
def service(zim_path: Path) -> Iterator[ZimService]:
    opened = ZimService.open(zim_path)
    yield opened
    opened.close()


@pytest.fixture
def client(service: ZimService) -> Iterator[TestClient]:
    from fastapi.testclient import TestClient

    from grounded_wiki.api import create_app

    with TestClient(create_app(service)) as test_client:
        yield test_client
