# ruff: noqa: E501 - fixture markup is clearer with one element per line.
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
<div class="mw-parser-output">
<div class="hatnote">Not to be confused with Acetaminophen.</div>
<table class="infobox"><tr><td>
<img src="./_assets_/abc/Lead.png" alt="Aspirin molecule">
<p>Infobox fact that must not become a unit.</p>
</td></tr></table>
<p>Aspirin is a medication used to reduce pain, fever, or inflammation.<sup class="reference">[1]</sup></p>
<h2 id="Medical_use">Medical use</h2>
<figure><img src="./_assets_/abc/Figure.png" alt="Chemical structure">
<figcaption>Structure of aspirin.<sup class="reference">[2]</sup></figcaption></figure>
<p>Aspirin is used to prevent heart attacks and strokes, as shown in the figure.</p>
<ul><li>Pain</li><li>Fever</li></ul>
<h3 id="Heart_attack_and_stroke">Heart attack and stroke</h3>
<p>Aspirin is used to prevent heart attacks and strokes in people at high risk.</p>
<blockquote>A quoted sentence. Another quoted sentence.</blockquote>
<h2 id="Dose">Dose</h2>
<table id="doses"><caption>Typical doses<sup class="reference">[3]</sup></caption>
<tr><th rowspan="2">Use</th><th colspan="2">Dose</th></tr>
<tr><th>Low</th><th>High</th></tr>
<tr><th colspan="3">Adults</th></tr>
<tr><td>Pain</td><td>300 mg</td><td>600 mg</td></tr>
</table>
<h2 id="History">History</h2>
<p>Aspirin was first isolated in 1897.</p>
<h3 id="History_2">History</h3>
<p>The name comes from the plant Spiraea.</p>
<h3>Synthesis</h3>
<p>This section has no identifier in the source.</p>
<h2 id="Pharmacokinetics">Pharmacokinetics</h2>
<p>The concentration <span class="mwe-math-element"><math alttext="C"><semantics><annotation encoding="application/x-tex">C</annotation></semantics></math><img src="./_assets_/abc/Inline.svg" alt="C"></span> is measured.</p>
<div class="mwe-math-element"><math alttext="E=mc^2"><semantics><annotation encoding="application/x-tex">E=mc^2</annotation></semantics></math><img src="./_assets_/abc/Formula.svg" alt="E=mc^2"></div>
<figure><img src="./_assets_/abc/Uncaptioned.png" alt="A chart"></figure>
<h2 id="References">References</h2>
<ol><li>Reference one.</li></ol>
<h3 id="Notes">Notes</h3>
<p>A nested note that must not become a unit.</p>
<h2 id="External_links">External links</h2>
<p>An external link that must not become a unit.</p>
<div class="navbox">Navigation box text.</div>
</div>
</body></html>
"""

IBUPROFEN_HTML = b"""<!DOCTYPE html>
<html lang="en"><head><title>Ibuprofen</title></head>
<body><h1 id="top">Ibuprofen</h1>
<div class="mw-parser-output">
<p>Ibuprofen is a nonsteroidal anti-inflammatory drug.</p>
</div>
</body></html>
"""

DISAMBIGUATION_HTML = b"""<!DOCTYPE html>
<html lang="en"><head><title>Burn (disambiguation)</title></head>
<body><h1 id="top">Burn (disambiguation)</h1>
<div class="mw-parser-output">
<p>Burn may also refer to:</p>
<ul><li>Burn, an injury to flesh.</li><li>Burn, a 2019 film.</li></ul>
</div>
</body></html>
"""

FORMULA_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"></svg>\n'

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
                "Burn_(disambiguation)",
                "Burn (disambiguation)",
                "text/html",
                DISAMBIGUATION_HTML,
            )
        )
        for asset in ("Figure.png", "Lead.png", "Uncaptioned.png"):
            creator.add_item(
                _StringItem(
                    f"_assets_/abc/{asset}",
                    asset,
                    "image/png",
                    PNG_BYTES,
                    front_article=False,
                )
            )
        for asset in ("Formula.svg", "Inline.svg"):
            creator.add_item(
                _StringItem(
                    f"_assets_/abc/{asset}",
                    asset,
                    "image/svg+xml",
                    FORMULA_SVG,
                    front_article=False,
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
