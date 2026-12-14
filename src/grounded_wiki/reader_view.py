"""Server-side reader: rewrite one article's ZIM HTML into a safe page.

The reader never serves source HTML unchanged. It keeps the article's own
markup and stylesheets so figures, tables, and formulas look like the archive,
but it removes every script, resolves links back into this service, and adds a
small toolbar. The chat links into this page with the cited unit index; a tiny
first-party script scrolls to and highlights that exact unit.

Security posture:

- scripts from the archive are removed; the page CSP allows scripts from
  ``self`` only (the reader script);
- links cannot escape the archive: internal links become ``/article/…`` and
  assets become ``/api/asset/…``; external ``http(s)`` links open a new tab;
- no remote origins are allowed by the CSP, so an offline client stays offline.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import quote, unquote

from selectolax.lexbor import LexborHTMLParser, LexborNode

from grounded_wiki.errors import GroundedWikiError
from grounded_wiki.extract import Article, Section, Unit
from grounded_wiki.lru import LruCache
from grounded_wiki.paths import asset_path
from grounded_wiki.reader import read_article

if TYPE_CHECKING:
    from grounded_wiki.cache import ArticleCache
    from grounded_wiki.zim import ZimService

DEFAULT_CACHE_ENTRIES = 16
DEFAULT_CACHE_BYTES = 32 * 1024 * 1024

_REMOVED_TAGS = {
    "script",
    "noscript",
    "iframe",
    "frame",
    "frameset",
    "object",
    "embed",
    "applet",
    "form",
    "input",
    "button",
    "select",
    "textarea",
    "base",
    "meta",
}
_ASSET_PREFIX = re.compile(r"^(?:\.\.?/)*(?:_assets_|_mw_|_res_|_invimages_|_banners_)/")
_EXTERNAL = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//)", re.IGNORECASE)
_CSS_URL = re.compile(r"""url\(\s*(?P<quote>['"]?)(?P<url>[^'")]+)(?P=quote)\s*\)""", re.IGNORECASE)


@dataclass(frozen=True)
class ReaderPage:
    html: str
    path: str
    title: str


class Reader:
    """Render and cache reader pages for one archive."""

    def __init__(
        self,
        service: ZimService,
        cache: ArticleCache | None = None,
        *,
        cache_entries: int = DEFAULT_CACHE_ENTRIES,
        cache_bytes: int = DEFAULT_CACHE_BYTES,
    ) -> None:
        self._service = service
        self._cache = cache
        self._pages: LruCache[str] = LruCache(
            cache_entries,
            cache_bytes,
            size_of=lambda value: len(value.encode("utf-8")),
        )

    def page(self, path: str, unit_index: int | None = None) -> ReaderPage:
        article = read_article(self._service, self._cache, path)
        unit = _select_unit(article, unit_index)
        key = f"{self._service.info.uuid}:{article.path}:{unit.index if unit else '-'}"
        cached = self._pages.get(key)
        if cached is not None:
            return ReaderPage(html=cached, path=article.path, title=article.title)
        page = _render(self._service, article, unit)
        self._pages.put(key, page.html)
        return page

    def stats(self) -> dict[str, int]:
        return {
            "entries": len(self._pages),
            "bytes": self._pages.size_bytes,
            "hits": self._pages.hits,
            "misses": self._pages.misses,
        }


def _select_unit(article: Article, unit_index: int | None) -> Unit | None:
    if unit_index is None:
        return None
    unit = next((item for item in article.units if item.index == unit_index), None)
    if unit is None:
        return None
    if not article.section(unit).citable:
        return None
    return unit


def _render(service: ZimService, article: Article, unit: Unit | None) -> ReaderPage:
    entry = service.read(article.path)
    raw = bytes(entry.content).decode("utf-8", "replace")
    document = LexborHTMLParser(raw)
    root = document.css_first(".mw-parser-output") or document.body
    if root is None:
        raise GroundedWikiError(f"article {article.path!r} has no body")

    styles = _stylesheets(document)
    _rewrite_tree(root)
    markup = root.html

    current = _current_section(article, unit)
    sections = [section for section in article.sections if section.citable and section.heading]
    previous, following = _neighbours(sections, current)

    info = service.info
    html_node = document.css_first("html")
    body_node = document.css_first("body")
    html_class = html_node.attributes.get("class") or "" if html_node else ""
    body_class = body_node.attributes.get("class") or "" if body_node else ""

    title = html.escape(article.title)
    toolbar = _toolbar(article, current, previous, following, info.title, info.snapshot_date)
    cited = _cited_payload(article, unit)

    return ReaderPage(
        html=f"""<!DOCTYPE html>
<html lang="en" class="{html.escape(html_class)}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>{title} — Grounded Wiki</title>
{styles}
<link rel="stylesheet" href="/static/reader.css">
</head>
<body class="{html.escape(body_class)}">
{toolbar}
<main class="gw-main" id="gw-main">{markup}</main>
<script type="application/json" id="gw-cited-data">{cited}</script>
<script src="/static/reader.js" defer></script>
</body>
</html>
""",
        path=article.path,
        title=article.title,
    )


def _stylesheets(document: LexborHTMLParser) -> str:
    links: list[str] = []
    for node in document.css('link[rel~="stylesheet"]'):
        href = node.attributes.get("href")
        if not href or _EXTERNAL.match(href.strip()):
            # A remote stylesheet cannot load offline and the CSP forbids it.
            continue
        try:
            links.append(_asset_url(href))
        except ValueError:
            continue
    return "\n".join(f'<link rel="stylesheet" href="{html.escape(url)}">' for url in links)


def _current_section(article: Article, unit: Unit | None) -> Section | None:
    if unit is not None:
        return article.section(unit)
    return article.sections[0] if article.sections else None


def _neighbours(
    sections: list[Section], current: Section | None
) -> tuple[Section | None, Section | None]:
    headings = [section for section in sections if section.heading]
    if not headings:
        return None, None
    if current is None or current.heading not in {section.heading for section in headings}:
        return None, headings[0]
    index = next(item for item in headings if item.heading == current.heading)
    position = headings.index(index)
    previous = headings[position - 1] if position > 0 else None
    following = headings[position + 1] if position + 1 < len(headings) else None
    return previous, following


def _section_url(path: str, section: Section) -> str:
    base = "/article/" + quote(path, safe="/")
    return f"{base}#{section.anchor}" if section.anchor else base


def _toolbar(
    article: Article,
    current: Section | None,
    previous: Section | None,
    following: Section | None,
    archive_title: str,
    snapshot_date: str,
) -> str:
    facts = html.escape(f"{archive_title} · {snapshot_date}")
    section_label = html.escape(current.heading) if current and current.heading else "Article"
    prev_link = (
        f'<a class="gw-step" href="{html.escape(_section_url(article.path, previous))}" rel="prev">'
        f"← {html.escape(previous.heading or '')}</a>"
        if previous
        else '<span class="gw-step gw-step-off">←</span>'
    )
    next_link = (
        f'<a class="gw-step" href="{html.escape(_section_url(article.path, following))}" '
        'rel="next">'
        f"{html.escape(following.heading or '')} →</a>"
        if following
        else '<span class="gw-step gw-step-off">→</span>'
    )
    return f"""<header class="gw-bar">
  <div class="gw-bar-row">
    <a class="gw-back" href="/">← Chat</a>
    <div class="gw-heading">
      <p class="gw-article">{html.escape(article.title)}</p>
      <p class="gw-section">{section_label} <span class="gw-meta">· {facts}</span></p>
    </div>
    <form class="gw-search" role="search" action="/search" method="get">
      <label class="gw-sr" for="gw-q">Search articles</label>
      <input id="gw-q" type="search" name="q" placeholder="Search articles…" autocomplete="off">
      <button type="submit">Search</button>
    </form>
    <button type="button" id="gw-theme" class="gw-theme" aria-pressed="false">Dark</button>
  </div>
  <nav class="gw-steps" aria-label="Sections">
    {prev_link}
    {next_link}
  </nav>
</header>"""


def _cited_payload(article: Article, unit: Unit | None) -> str:
    if unit is None:
        return "null"
    payload: dict[str, object] = {
        "kind": unit.unit_type,
        "text": unit.text,
        "anchor": article.section(unit).anchor,
    }
    if unit.unit_type == "table_row":
        payload["cells"] = list(unit.cells)
    return json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")


def _rewrite_tree(root: LexborNode) -> None:
    removals: list[LexborNode] = []
    for node in root.traverse(include_text=False):
        tag = node.tag or ""
        if not tag or tag.startswith("-"):
            # Comments and other non-element nodes have no attributes.
            continue
        if tag in _REMOVED_TAGS:
            removals.append(node)
            continue
        for name in list(node.attrs.keys()):
            if name.lower().startswith("on"):
                del node.attrs[name]
        style_value = node.attributes.get("style")
        if style_value:
            node.attrs["style"] = _rewrite_css(style_value)
        if tag == "style":
            # Inline template styles carry icons and backgrounds relative to the
            # article URL; without rewriting they resolve to /article/_assets_/…
            css = node.text()
            rewritten = _rewrite_css(css)
            if rewritten != css:
                node.inner_html = rewritten
            continue
        if tag == "a":
            _rewrite_anchor(node)
        elif tag in {"img", "source", "video", "audio", "track", "input"}:
            _rewrite_media(node)
        elif tag in {"use", "image"}:
            _rewrite_svg_reference(node)
        if "srcset" in node.attrs:
            _rewrite_srcset(node)
    for node in reversed(removals):
        node.decompose()


def _rewrite_anchor(node: LexborNode) -> None:
    href = node.attributes.get("href")
    if href is None:
        return
    stripped = href.strip()
    if not stripped:
        del node.attrs["href"]
        return
    lowered = stripped.lower()
    if lowered.startswith(("javascript:", "vbscript:", "data:")):
        del node.attrs["href"]
        return
    if stripped.startswith("#"):
        return
    if _ASSET_PREFIX.match(stripped):
        try:
            node.attrs["href"] = _asset_url(stripped)
        except ValueError:
            del node.attrs["href"]
        return
    if _EXTERNAL.match(stripped):
        node.attrs["target"] = "_blank"
        node.attrs["rel"] = "noopener noreferrer"
        return
    node.attrs["href"] = _article_url(stripped)


def _rewrite_media(node: LexborNode) -> None:
    src = node.attributes.get("src") or node.attributes.get("data-src")
    if src is None:
        return
    stripped = src.strip()
    if stripped.lower().startswith("data:"):
        # Inline images are allowed by the CSP and need no archive read.
        node.attrs["src"] = stripped
    elif _EXTERNAL.match(stripped):
        # Offline clients cannot load a remote media file; drop it rather than
        # leave a URL the CSP would block anyway.
        del node.attrs["src"]
        if "data-src" in node.attrs:
            del node.attrs["data-src"]
        return
    else:
        try:
            node.attrs["src"] = _asset_url(stripped)
        except ValueError:
            del node.attrs["src"]
            return
    if "data-src" in node.attrs:
        del node.attrs["data-src"]
    if node.tag == "img":
        node.attrs["loading"] = "lazy"
        node.attrs["decoding"] = "async"
    if "srcset" in node.attrs:
        del node.attrs["srcset"]


def _rewrite_svg_reference(node: LexborNode) -> None:
    for name in ("href", "xlink:href"):
        value = node.attributes.get(name)
        if not value or value.startswith("#"):
            continue
        try:
            node.attrs[name] = _asset_url(value)
        except ValueError:
            del node.attrs[name]


def _rewrite_srcset(node: LexborNode) -> None:
    srcset = node.attributes.get("srcset")
    if not srcset:
        return
    parts: list[str] = []
    for candidate in srcset.split(","):
        pieces = candidate.strip().split()
        if not pieces:
            continue
        try:
            url = _asset_url(pieces[0])
        except ValueError:
            continue
        parts.append(" ".join([url, *pieces[1:]]))
    if parts:
        node.attrs["srcset"] = ", ".join(parts)
    else:
        del node.attrs["srcset"]


def _asset_url(value: str) -> str:
    # Inline CSS and some attributes write assets relative to the article URL.
    # All archive assets live at the archive root, so collapse any leading
    # ``./`` or ``../`` segments before validating with ``asset_path``.
    cleaned = re.sub(r"^(?:\.\.?/)+", "", value.strip())
    return "/api/asset/" + quote(asset_path(cleaned), safe="/")


def _rewrite_css(css: str) -> str:
    """Point CSS ``url(...)`` references at the same-origin asset route."""

    def replace(match: re.Match[str]) -> str:
        raw = match.group("url").strip()
        if (
            not raw
            or raw.startswith(("#", "/api/asset/"))
            or raw.lower().startswith("data:")
            or _EXTERNAL.match(raw)
        ):
            return match.group(0)
        try:
            url = _asset_url(raw)
        except ValueError:
            return match.group(0)
        return f'url("{url}")'

    return _CSS_URL.sub(replace, css)


def _article_url(value: str) -> str:
    path, marker, fragment = value.partition("#")
    path = path.split("?", 1)[0]
    path = path.lstrip("./")
    path = unquote(path).replace(" ", "_")
    if not path:
        return "#" + fragment if marker else "#"
    url = "/article/" + quote(path, safe="/")
    return f"{url}#{fragment}" if marker else url
