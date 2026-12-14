"""Reader view: rewrite safety, citation highlight payload, search, cache."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from fastapi.testclient import TestClient
from libzim.writer import Creator
from selectolax.lexbor import LexborHTMLParser

from grounded_wiki.api import READER_CSP, create_app
from grounded_wiki.reader import read_article
from grounded_wiki.reader_view import Reader
from grounded_wiki.zim import ZimService
from support import PNG_BYTES, _StringItem

if TYPE_CHECKING:
    from collections.abc import Iterator

READER_HTML = b"""<!DOCTYPE html>
<html lang="en" class="skin-theme-clientpref-day">
<head>
<title>Reader test</title>
<link rel="stylesheet" href="./_assets_/style.css">
<link rel="stylesheet" href="https://example.com/remote.css">
<script src="./_assets_/evil.js"></script>
<style>.local { color: red; }</style>
</head>
<body>
<div class="mw-parser-output">
<p id="lead" onclick="alert(1)" style="background:url('./_assets_/pic.png')">
Lead sentence with <a href="./Ibuprofen">ibuprofen</a>
and <a href="https://example.org/x" rel="nofollow">an external site</a>.</p>
<h2 id="Details">Details</h2>
<style>.icon { background: url('./_assets_/pic.png'); }</style>
<p>Details sentence with <a href="#lead">a fragment</a> and
<a href="javascript:alert(1)">bad</a>.</p>
<img src="./_assets_/pic.png" srcset="./_assets_/pic.png 1x" onerror="x()"
 alt="A picture">
<form action="https://evil.example/submit"><input name="q"></form>
<iframe src="https://evil.example/frame"></iframe>
<div class="mwe-math-element"><math alttext="x"><semantics>
<annotation encoding="application/x-tex">x</annotation></semantics></math>
<img src="./_assets_/formula.svg" alt="x"></div>
</div>
<script>alert("archive")</script>
</body></html>
"""

# A stub that is not a ZIM redirect: it only carries a meta refresh.
STUB_HTML = b"""<html><head><title>Stub</title>
<meta http-equiv="refresh" content="0;URL='./Reader_test#Details'">
</head><body><a href="./Reader_test#Details">Stub</a></body></html>
"""

IBUPROFEN_HTML = b"""<html><body><div class="mw-parser-output">
<p>Ibuprofen is a nonsteroidal anti-inflammatory drug.</p>
</div></body></html>"""

LONG_HTML = (
    '<html><body><div class="mw-parser-output">'
    + "".join(
        f'<h2 id="S{index}">Section {index}</h2>'
        f"<p>Fact number {index} is unique to section {index}.</p>"
        for index in range(20)
    )
    + "</div></body></html>"
).encode()


def build_reader_fixture(path: Path) -> Path:
    creator = Creator(path)
    creator.config_indexing(True, "eng")
    with creator:
        creator.add_metadata("Title", "Grounded Wiki Reader Fixture")
        creator.add_metadata("Language", "eng")
        creator.add_metadata("Date", "2026-01-01")
        creator.add_metadata("Flavour", "maxi")
        creator.add_metadata("Tags", "wikipedia;_ftindex:yes")
        creator.add_item(_StringItem("Reader_test", "Reader test", "text/html", READER_HTML))
        creator.add_item(_StringItem("Ibuprofen", "Ibuprofen", "text/html", IBUPROFEN_HTML))
        creator.add_item(_StringItem("Stub", "Stub", "text/html", STUB_HTML))
        creator.add_item(_StringItem("Long_article", "Long article", "text/html", LONG_HTML))
        creator.add_item(
            _StringItem("_assets_/pic.png", "pic", "image/png", PNG_BYTES, front_article=False)
        )
        creator.add_item(
            _StringItem(
                "_assets_/style.css",
                "style",
                "text/css",
                b".local { color: blue; }\n",
                front_article=False,
            )
        )
        creator.add_item(
            _StringItem(
                "_assets_/formula.svg",
                "formula",
                "image/svg+xml",
                b'<svg xmlns="http://www.w3.org/2000/svg"></svg>\n',
                front_article=False,
            )
        )
        creator.set_mainpath("Reader_test")
    return path


@pytest.fixture(scope="module")
def reader_zim(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_reader_fixture(tmp_path_factory.mktemp("reader-zim") / "reader.zim")


@pytest.fixture
def reader_service(reader_zim: Path) -> Iterator[ZimService]:
    opened = ZimService.open(reader_zim)
    yield opened
    opened.close()


@pytest.fixture
def reader_client(reader_service: ZimService) -> Iterator[TestClient]:
    with TestClient(create_app(reader_service)) as client:
        yield client


def _details_unit(service: ZimService) -> tuple[int, str]:
    article = read_article(service, None, "Reader_test")
    unit = next(item for item in article.units if item.text.startswith("Details sentence"))
    return unit.index, article.section(unit).anchor or ""


def _cited(html: str) -> object:
    marker = 'id="gw-cited-data">'
    start = html.index(marker) + len(marker)
    end = html.index("</script>", start)
    return json.loads(html[start:end])


def test_page_rewrites_links_assets_and_scripts(reader_client: TestClient) -> None:
    response = reader_client.get("/article/Reader_test")
    assert response.status_code == 200
    assert response.headers["content-security-policy"] == READER_CSP
    assert response.headers["x-content-type-options"] == "nosniff"
    html = response.text

    # Internal links stay in the service; external links open a new tab.
    assert 'href="/article/Ibuprofen"' in html
    assert 'href="https://example.org/x"' in html
    assert 'target="_blank"' in html
    assert 'rel="noopener noreferrer"' in html
    assert 'href="#lead"' in html
    assert "javascript:alert" not in html

    # Assets are same-origin archive reads; remote and inline scripts are gone.
    assert 'href="/api/asset/_assets_/style.css"' in html
    assert "remote.css" not in html
    assert 'src="/api/asset/_assets_/pic.png"' in html
    assert 'src="/api/asset/_assets_/formula.svg"' in html
    assert "srcset=" not in html
    assert "onclick" not in html
    assert "onerror" not in html
    assert "evil.example/frame" not in html
    assert "evil.example/submit" not in html
    assert 'alert("archive")' not in html
    assert "evil.js" not in html
    assert html.count('src="/static/reader.js"') == 1

    # CSS url(...) references in inline styles and <style> blocks must not
    # resolve under /article/.
    assert "/article/_assets_/" not in html
    page = LexborHTMLParser(html)
    lead = page.css_first("#lead")
    assert lead is not None
    assert "/api/asset/_assets_/pic.png" in (lead.attributes.get("style") or "")
    style_text = page.css_first("style").text() if page.css_first("style") else ""
    assert "/api/asset/_assets_/pic.png" in style_text


def test_every_link_stays_inside_the_archive(reader_client: TestClient) -> None:
    page = LexborHTMLParser(reader_client.get("/article/Reader_test").text)
    for node in page.css("a[href]"):
        href = node.attributes.get("href") or ""
        assert ".." not in href.split("/")
        if href.startswith("#"):
            continue
        if href.startswith(("http://", "https://")):
            assert node.attributes.get("target") == "_blank"
            continue
        assert href == "/" or href.startswith(("/article/", "/api/asset/"))


def test_cited_unit_is_embedded_for_highlight(
    reader_client: TestClient, reader_service: ZimService
) -> None:
    index, anchor = _details_unit(reader_service)
    response = reader_client.get(f"/article/Reader_test?unit={index}#{anchor}")
    assert response.status_code == 200
    payload = _cited(response.text)
    assert isinstance(payload, dict)
    assert payload["kind"] == "paragraph"
    assert str(payload["text"]).startswith("Details sentence")
    assert payload["anchor"] == "Details"


def test_unknown_unit_index_has_no_highlight_payload(reader_client: TestClient) -> None:
    response = reader_client.get("/article/Reader_test?unit=9999")
    assert response.status_code == 200
    assert _cited(response.text) is None


def test_missing_article_returns_html_error(reader_client: TestClient) -> None:
    response = reader_client.get("/article/Does_not_exist")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")
    assert "Article unavailable" in response.text


def test_reader_search_redirects_to_first_hit(reader_client: TestClient) -> None:
    response = reader_client.get("/search?q=Reader", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "/article/Reader_test"


def test_reader_search_without_hits_returns_page(reader_client: TestClient) -> None:
    response = reader_client.get("/search?q=zzzznotfound", follow_redirects=False)
    assert response.status_code == 404
    assert "No article matches that search" in response.text


def test_reader_follows_meta_refresh_stub(reader_service: ZimService) -> None:
    article = read_article(reader_service, None, "Stub")
    assert article.path == "Reader_test"
    assert article.units


def test_reader_page_cache_counts_hits(reader_service: ZimService) -> None:
    reader = Reader(reader_service, cache_entries=4, cache_bytes=2_000_000)
    assert reader.page("Reader_test").path == "Reader_test"
    reader.page("Reader_test")
    assert reader.stats()["hits"] == 1
    assert reader.stats()["misses"] == 1


def test_twenty_citation_targets_highlight_the_right_unit(
    reader_client: TestClient, reader_service: ZimService
) -> None:
    article = read_article(reader_service, None, "Long_article")
    units = [unit for unit in article.units if unit.text.startswith("Fact number")]
    assert len(units) == 20
    for unit in units:
        anchor = article.section(unit).anchor
        assert anchor
        response = reader_client.get(f"/article/Long_article?unit={unit.index}#{anchor}")
        assert response.status_code == 200
        assert f'id="{anchor}"' in response.text
        payload = _cited(response.text)
        assert isinstance(payload, dict)
        assert payload["text"] == unit.text
        assert payload["anchor"] == anchor
