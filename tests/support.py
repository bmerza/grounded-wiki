"""Deterministic ZIM fixture used by tests.

Built with `libzim.writer` instead of downloaded, so tests never need network
access and never touch the multi-gigabyte production archive. The content
deliberately includes real markup: headings with `id` attributes, a table, a
figure, percent-encoded asset names, redirects, and a non-asset HTML entry.
"""

from __future__ import annotations

import base64
from pathlib import Path

from libzim.writer import Creator, Hint, Item, StringProvider

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg=="
)

ASPIRIN_HTML = b"""<!DOCTYPE html>
<html lang="en"><head><title>Aspirin</title></head>
<body>
<h1 id="top">Aspirin</h1>
<p>Aspirin is a medication used to reduce pain, fever, or inflammation.</p>
<h2 id="Medical_use">Medical use</h2>
<h3 id="Heart_attack_and_stroke">Heart attack and stroke</h3>
<p>Aspirin is used to prevent heart attacks and strokes in people at high risk.</p>
<table id="doses"><caption>Typical doses</caption>
<tr><th>Use</th><th>Dose</th></tr>
<tr><td>Pain</td><td>300 mg</td></tr>
</table>
<figure><img src="./_assets_/abc/Figure.png" alt="Chemical structure">
<figcaption>Structure of aspirin</figcaption></figure>
<span class="mwe-math-element">C9H8O4</span>
</body></html>
"""

IBUPROFEN_HTML = b"""<!DOCTYPE html>
<html lang="en"><head><title>Ibuprofen</title></head>
<body><h1 id="top">Ibuprofen</h1>
<p>Ibuprofen is a nonsteroidal anti-inflammatory drug.</p>
</body></html>
"""

PAGE_HTML = b"<!DOCTYPE html><html><body><p>Not an asset.</p></body></html>"
CSS_BYTES = b"body { font-family: sans-serif; }\n"


class _StringItem(Item):
    def __init__(
        self,
        path: str,
        title: str,
        mimetype: str,
        content: bytes,
        *,
        front_article: bool = True,
    ) -> None:
        super().__init__()
        self._path = path
        self._title = title
        self._mimetype = mimetype
        self._content = content
        self._front_article = front_article

    def get_path(self) -> str:
        return self._path

    def get_title(self) -> str:
        return self._title

    def get_mimetype(self) -> str:
        return self._mimetype

    def get_contentprovider(self) -> StringProvider:
        return StringProvider(self._content)

    def get_hints(self) -> dict[Hint, int]:
        return {Hint.FRONT_ARTICLE: 1} if self._front_article else {}


def build_fixture(path: Path, *, indexing: bool = True) -> Path:
    """Write the fixture archive and return its path."""
    creator = Creator(path)
    creator.config_indexing(indexing, "eng")
    with creator:
        creator.add_metadata("Title", "Grounded Wiki Fixture")
        creator.add_metadata("Language", "eng")
        creator.add_metadata("Date", "2026-01-01")
        creator.add_metadata("Flavour", "maxi")
        creator.add_metadata("Tags", "wikipedia;_ftindex:yes")
        creator.add_item(_StringItem("Aspirin", "Aspirin", "text/html", ASPIRIN_HTML))
        creator.add_item(_StringItem("Ibuprofen", "Ibuprofen", "text/html", IBUPROFEN_HTML))
        creator.add_item(
            _StringItem(
                "_assets_/abc/Figure.png", "Figure", "image/png", PNG_BYTES, front_article=False
            )
        )
        creator.add_item(
            _StringItem(
                "_assets_/abc/style.css", "style", "text/css", CSS_BYTES, front_article=False
            )
        )
        creator.add_item(
            _StringItem(
                "_assets_/abc/page.html", "page", "text/html", PAGE_HTML, front_article=False
            )
        )
        creator.add_item(
            _StringItem(
                "_assets_/abc/encoded%2C_name.png",
                "encoded",
                "image/png",
                PNG_BYTES,
                front_article=False,
            )
        )
        creator.add_redirection("Redirected", "Redirected", "Aspirin", {})
        creator.add_redirection("Chain", "Chain", "Redirected", {})
        creator.set_mainpath("Aspirin")
    return path
