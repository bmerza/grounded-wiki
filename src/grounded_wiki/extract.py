"""Turn one ZIM article into verbatim sections and units.

The extraction contract is narrow on purpose: every unit's text is a slice of
the source document, and every citation anchor is a real ``id`` from the source.
Nothing is generated, summarised, or re-worded here.

What this module does **not** keep:

* navigation and maintenance chrome (navboxes, edit links, reference lists,
  hatnotes, infoboxes as units);
* inline math, because its hidden MathML text and fallback ``alt`` are not
  prose. A unit that had inline math is kept for diagnostics but marked
  ``citable=False``: quoting "where  is the rate" would be broken prose.
  Display formulas become ``formula`` units carrying MathML, TeX, and the
  fallback image.
* media without captions is still collected and flagged, so the UI can show it
  without implying an interpretation.

The output is plain frozen dataclasses; caching and retrieval live elsewhere.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING
from urllib.parse import quote

from selectolax.lexbor import LexborHTMLParser

from grounded_wiki.paths import asset_path
from grounded_wiki.sentence import split_sentences

if TYPE_CHECKING:
    from collections.abc import Iterator

    from selectolax.lexbor import LexborNode

SECTION_SKIP_TITLES = frozenset(
    {
        "references",
        "external links",
        "see also",
        "further reading",
        "notes",
        "citations",
        "bibliography",
        "sources",
        "footnotes",
        "works cited",
    }
)

# Classes whose subtrees are never answer material. Infoboxes are not walked as
# prose; only selected factual rows are quoted (see INFOBOX_LABELS).
NOISE_CLASSES = frozenset(
    {
        "navbox",
        "vertical-navbox",
        "navbox-inner",
        "navbox-subgroup",
        "infobox-image",
        "metadata",
        "ambox",
        "mbox",
        "reflist",
        "references",
        "mw-references-wrap",
        "reference",
        "hatnote",
        "dablink",
        "toc",
        "sidebar",
        "mw-editsection",
        "shortdescription",
        "mw-empty-elt",
        "printfooter",
        "catlinks",
        "noprint",
        "mw-authority-control",
        "mw-indicators",
    }
)

NOISE_TAGS = frozenset({"script", "style", "link", "meta", "noscript", "template"})

BLOCK_TAGS = frozenset(
    {
        "p",
        "div",
        "section",
        "ul",
        "ol",
        "li",
        "dl",
        "dt",
        "dd",
        "table",
        "tr",
        "td",
        "th",
        "figure",
        "figcaption",
        "blockquote",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "br",
        "hr",
        "center",
        "caption",
    }
)

WRAPPER_TAGS = frozenset(
    {
        "section",
        "div",
        "center",
        "main",
        "article",
        "header",
        "footer",
        "aside",
        "span",
    }
)

FIGURE_REFERENCE_RE = re.compile(
    r"\b(?:figure|diagram|image|illustration|pictured)\b"
    r"|\bas shown\b|\bsee the (?:figure|diagram|image)\b",
    re.IGNORECASE,
)

MEANINGFUL_TEXT = re.compile(r"[A-Za-z0-9]")

# Tables that carry layout or navigation rather than article data.
SKIP_TABLE_CLASSES = frozenset(
    {"navbox", "vertical-navbox", "infobox", "metadata", "ambox", "mbox", "sidebar"}
)

# Infobox rows that are factual answers, not branding or maintenance. They stay
# structured (label + value) and are quoted like any other table row.
INFOBOX_LABELS = frozenset(
    {
        "formula",
        "chemical formula",
        "molecular formula",
        "routes of administration",
        "route of administration",
        "metabolism",
        "elimination half-life",
        "half-life",
        "excretion",
        "bioavailability",
        "atc code",
        "legal status",
        "pregnancy category",
        "addiction liability",
    }
)


@dataclass(frozen=True)
class Media:
    """One image, video, or formula asset referenced by the source."""

    path: str
    url: str
    kind: str = "image"
    caption: str = ""
    alt: str = ""
    has_caption: bool = False
    license: str = "unknown"
    attribution: str = ""


@dataclass(frozen=True)
class Formula:
    """One math expression, kept in every representation the source offers.

    Display fallback order is MathML, then the source SVG, then TeX/alt text.
    Nothing here is generated: each field is copied from the article.
    """

    tex: str = ""
    mathml: str = ""
    alt: str = ""
    media: Media | None = None

    @property
    def source(self) -> str:
        """Textual form used for indexing and as the last-resort display."""
        return self.tex or self.alt

    @property
    def format(self) -> str:
        return "tex" if self.tex else ("alt" if self.alt else "mathml")


@dataclass(frozen=True)
class Sentence:
    """A sentence of a unit, with offsets into :attr:`Article.text`."""

    text: str
    start: int
    end: int


@dataclass(frozen=True)
class Section:
    """One heading in document order. Index 0 is the lead section."""

    index: int
    level: int
    heading: str
    anchor: str | None
    path: tuple[str, ...]
    parent: int | None
    skipped: bool = False

    @property
    def anchored(self) -> bool:
        """The lead cites the article path; every other section needs its id."""
        return self.index == 0 or self.anchor is not None

    @property
    def citable(self) -> bool:
        """Skipped or unanchored sections can never be cited."""
        return not self.skipped and self.anchored


@dataclass(frozen=True)
class Unit:
    """A verbatim slice of the article, ready for retrieval or display."""

    index: int
    unit_type: str
    text: str
    section: int
    start: int
    end: int
    media: tuple[Media, ...] = ()
    cells: tuple[str, ...] = ()
    headers: tuple[tuple[str, ...], ...] = ()
    context: str = ""
    formulas: tuple[Formula, ...] = ()
    sentences: tuple[Sentence, ...] = ()
    has_inline_math: bool = False
    citable: bool = True


@dataclass(frozen=True)
class Article:
    """A parsed article: sections, units, and the canonical text they index."""

    path: str
    title: str
    is_disambiguation: bool
    sections: tuple[Section, ...]
    units: tuple[Unit, ...]
    text: str
    hatnotes: tuple[str, ...] = ()

    def section(self, unit: Unit) -> Section:
        return self.sections[unit.section]

    def citable_units(self) -> Iterator[Unit]:
        for unit in self.units:
            if unit.citable and self.sections[unit.section].citable:
                yield unit


@dataclass
class _Builder:
    """Accumulates unit text and the offsets into the article's canonical text."""

    parts: list[str] = field(default_factory=list)
    length: int = 0

    def add(self, text: str) -> tuple[int, int]:
        if self.parts:
            self.parts.append("\n")
            self.length += 1
        start = self.length
        self.parts.append(text)
        self.length += len(text)
        return start, self.length

    def text(self) -> str:
        return "".join(self.parts)


def normalize_ws(text: str) -> str:
    """Collapse whitespace, normalise exotic spaces, and trim."""
    cleaned = (
        text.replace("\u00a0", " ")
        .replace("\u200b", "")
        .replace("\ufeff", "")
        .replace("\u2011", "-")
    )
    return re.sub(r"\s+", " ", cleaned).strip()


def _children(node: LexborNode) -> Iterator[LexborNode]:
    child = node.child
    while child is not None:
        yield child
        child = child.next


def _classes(node: LexborNode) -> set[str]:
    return set((node.attributes.get("class") or "").split())


def _is_math(node: LexborNode) -> bool:
    return "mwe-math-element" in _classes(node) or node.tag == "math"


def _is_noise(node: LexborNode) -> bool:
    if node.tag in NOISE_TAGS:
        return True
    if node.attributes.get("id") in {"toc", "References", "External_links"}:
        return True
    return bool(_classes(node) & NOISE_CLASSES)


def _heading_of(node: LexborNode) -> LexborNode | None:
    """Return the heading element inside a heading wrapper, if any."""
    if node.tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
        return node
    if "mw-heading" in _classes(node):
        for child in _children(node):
            if child.tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                return child
    return None


def _collect(node: LexborNode, *, skip_nested_lists: bool = False) -> tuple[str, list[LexborNode]]:
    """Flatten visible prose, returning the text and any inline math nodes."""
    pieces: list[str] = []
    math_nodes: list[LexborNode] = []

    def walk(current: LexborNode) -> None:
        for child in _children(current):
            tag = child.tag
            if tag == "-text":
                pieces.append(child.text() or "")
                continue
            if tag in NOISE_TAGS or _is_noise(child):
                continue
            if _is_math(child):
                math_nodes.append(child)
                continue
            if skip_nested_lists and tag in {"ul", "ol", "dl"}:
                continue
            if tag == "br":
                pieces.append(" ")
                continue
            block = tag in BLOCK_TAGS
            if block:
                pieces.append(" ")
            walk(child)
            if block:
                pieces.append(" ")

    walk(node)
    return normalize_ws("".join(pieces)), math_nodes


def _text_of(node: LexborNode, *, skip_nested_lists: bool = False) -> str:
    return _collect(node, skip_nested_lists=skip_nested_lists)[0]


def _media(node: LexborNode, *, kind: str = "image", caption: str = "") -> Media | None:
    src = node.attributes.get("src") or node.attributes.get("data-src")
    if not src or src.startswith("data:"):
        return None
    try:
        path = asset_path(src)
    except ValueError:
        return None
    return Media(
        path=path,
        url="/api/asset/" + quote(path, safe="/"),
        kind=kind,
        caption=caption,
        alt=normalize_ws(node.attributes.get("alt") or ""),
        has_caption=bool(caption),
    )


def _figure_media(figure: LexborNode) -> tuple[Media, ...]:
    captions = [_collect(node)[0] for node in figure.css("figcaption")]
    caption = next((text for text in captions if text), "")
    found: list[Media] = []
    for img in figure.css("img"):
        media = _media(img, caption=caption)
        if media is not None:
            found.append(media)
    for video in figure.css("video, audio"):
        kind = "video" if video.tag == "video" else "audio"
        source = video.css_first("source[src]")
        media = _media(source if source is not None else video, kind=kind, caption=caption)
        if media is not None:
            found.append(media)
    return tuple(found)


def _infobox_media(root: LexborNode) -> tuple[Media, ...]:
    """The infobox's main image, if any. Only the first: a lead unit with eight
    chemistry thumbnails is noise, not context."""
    for table in root.css("table.infobox"):
        for img in table.css("img"):
            media = _media(img, caption="")
            if media is not None:
                return (media,)
    return ()


def _formula(node: LexborNode) -> Formula | None:
    """Capture a math node's MathML, TeX, alt text, and fallback image."""
    math = node if node.tag == "math" else node.css_first("math")
    tex = ""
    alt = ""
    mathml = ""
    if math is not None:
        annotation = math.css_first("annotation[encoding='application/x-tex']")
        if annotation is not None:
            tex = normalize_ws(annotation.text() or "")
        alt = normalize_ws(math.attributes.get("alttext") or "")
        mathml = math.html or ""
    if not alt:
        image = node.css_first("img")
        if image is not None:
            alt = normalize_ws(image.attributes.get("alt") or "")
    media = _formula_media(node)
    formula = Formula(tex=tex, mathml=mathml, alt=alt, media=media)
    if not formula.source and not mathml:
        return None
    return formula


def _formula_media(node: LexborNode) -> Media | None:
    """The fallback image of a math element, if it has one."""
    image = node.css_first("img")
    if image is None:
        return None
    return _media(image, kind="formula")


def _formulas(nodes: list[LexborNode]) -> tuple[Formula, ...]:
    found = [formula for formula in (_formula(node) for node in nodes) if formula is not None]
    return tuple(found)


@dataclass
class _GridRow:
    cells: list[str]
    all_header: bool
    has_math: bool
    text: str = ""


def _span(value: str | None) -> int:
    try:
        return max(int(value or 1), 1)
    except ValueError:
        return 1


def _table_grid(rows: list[LexborNode]) -> list[_GridRow]:
    """Expand a table into a rectangular grid, honouring rowspan and colspan.

    Without span expansion, a header like "Systolic blood pressure (colspan=3)"
    sits in one column while the data has three, so every later header is
    misaligned. This is the difference between a readable row and a column soup.
    """
    pending: dict[int, tuple[str, int]] = {}
    grid_rows: list[_GridRow] = []
    for row in rows:
        cells = [cell for cell in _children(row) if cell.tag in {"td", "th"}]
        if not cells:
            continue
        values: list[str] = []
        has_math = False
        column = 0
        index = 0
        all_header = all(cell.tag == "th" for cell in cells)
        while True:
            held = pending.get(column)
            if held is not None:
                text, remaining = held
                values.append(text)
                if remaining > 1:
                    pending[column] = (text, remaining - 1)
                else:
                    del pending[column]
                column += 1
                continue
            if index >= len(cells):
                break
            cell = cells[index]
            index += 1
            text, math_nodes = _collect(cell)
            has_math = has_math or bool(math_nodes)
            colspan = _span(cell.attributes.get("colspan"))
            rowspan = _span(cell.attributes.get("rowspan"))
            for offset in range(colspan):
                values.append(text)
                if rowspan > 1:
                    pending[column + offset] = (text, rowspan - 1)
            column += colspan
        while values and not values[-1]:
            values.pop()
        grid_rows.append(
            _GridRow(
                cells=values,
                all_header=all_header,
                has_math=has_math,
                text=_collect(row)[0],
            )
        )
    return grid_rows


def _table_units(table: LexborNode) -> tuple[list[Unit], str]:
    """Extract data rows with their header rows; returns units and caption."""
    caption_node = next((child for child in _children(table) if child.tag == "caption"), None)
    caption = _collect(caption_node)[0] if caption_node is not None else ""
    grid = _table_grid(table.css("tr"))
    if not grid:
        return [], caption

    width = max(len(row.cells) for row in grid)
    header_rows: list[tuple[str, ...]] = []
    data_rows: list[_GridRow] = []
    for row in grid:
        if row.all_header:
            # A full-width all-header row groups the rows below it ("ACC/AHA
            # 2017") and is not a column header, even when it precedes the data.
            if width > 1 and len(set(row.cells)) == 1:
                continue
            # Leading all-header rows describe columns; later ones group rows.
            if not data_rows:
                header_rows.append(tuple(row.cells))
            continue
        data_rows.append(row)

    headers = tuple(header_rows)
    units: list[Unit] = []
    for row in data_rows:
        values = [value for value in row.cells if value]
        if not values:
            continue
        units.append(
            Unit(
                index=-1,
                unit_type="table_row",
                text=row.text or " ".join(values),
                section=-1,
                start=0,
                end=0,
                cells=tuple(row.cells),
                headers=headers,
                context=caption,
                has_inline_math=row.has_math,
                citable=not row.has_math,
            )
        )
    return units, caption


class _Parser:
    def __init__(self) -> None:
        self.sections: list[Section] = [
            Section(index=0, level=0, heading="", anchor=None, path=(), parent=None)
        ]
        self.units: list[Unit] = []
        self.builder = _Builder()
        self.stack: list[tuple[int, int]] = []
        self.skip_level: int | None = None
        self.last_paragraph: dict[int, str] = {}
        self.last_unit: dict[int, int] = {}
        self.figures: dict[int, list[Media]] = {}
        self.lead_media: list[Media] = []
        self.lead_assigned = False

    @property
    def current(self) -> int:
        return self.stack[-1][1] if self.stack else 0

    def open_heading(self, heading: LexborNode) -> None:
        tag = heading.tag or "h2"
        level = int(tag[1]) if tag[1:].isdigit() else 2
        text = normalize_ws(heading.text() or "")
        if not text:
            return
        while self.stack and self.stack[-1][0] >= level:
            self.stack.pop()
        parent = self.stack[-1][1] if self.stack else 0
        anchor = heading.attributes.get("id") or None
        # A heading at or above the skipped level leaves the skipped subtree;
        # a deeper heading stays inside it and inherits the skip.
        if self.skip_level is not None and level <= self.skip_level:
            self.skip_level = None
        title_skipped = text.lower() in SECTION_SKIP_TITLES
        skipped = title_skipped or self.skip_level is not None
        if title_skipped:
            self.skip_level = level if self.skip_level is None else min(self.skip_level, level)
        index = len(self.sections)
        self.sections.append(
            Section(
                index=index,
                level=level,
                heading=text,
                anchor=anchor,
                path=self.sections[parent].path + (text,),
                parent=parent,
                skipped=skipped,
            )
        )
        self.stack.append((level, index))

    def _active(self) -> bool:
        return self.skip_level is None

    def add(
        self,
        unit_type: str,
        text: str,
        *,
        media: tuple[Media, ...] = (),
        cells: tuple[str, ...] = (),
        headers: tuple[tuple[str, ...], ...] = (),
        context: str = "",
        formulas: tuple[Formula, ...] = (),
        has_inline_math: bool = False,
        citable: bool = True,
    ) -> None:
        if not text or not MEANINGFUL_TEXT.search(text):
            return
        target = self.current
        section = self.sections[target]
        if section.skipped:
            return
        citable = citable and section.anchored
        start, end = self.builder.add(text)
        unit = Unit(
            index=len(self.units),
            unit_type=unit_type,
            text=text,
            section=target,
            start=start,
            end=end,
            media=media,
            cells=cells,
            headers=headers,
            context=context,
            formulas=formulas,
            has_inline_math=has_inline_math,
            citable=citable,
        )
        self.units.append(unit)
        self.last_unit[target] = unit.index
        if unit_type == "paragraph":
            self.last_paragraph[target] = text

    def attach_media(self, media: tuple[Media, ...]) -> None:
        if not media or not self.units:
            return
        index = self.last_unit.get(self.current, self.last_unit.get(0, len(self.units) - 1))
        # Prefer the last prose unit: a captionless diagram after a formula
        # belongs to the sentence around it, not to the formula itself.
        for candidate in range(index, -1, -1):
            if self.units[candidate].unit_type in PROSE_UNITS:
                index = candidate
                break
        unit = self.units[index]
        self.units[index] = replace(unit, media=tuple(dict.fromkeys((*unit.media, *media))))

    def add_figure(self, figure: LexborNode) -> None:
        media = _figure_media(figure)
        if not media:
            return
        self.figures.setdefault(self.current, []).extend(media)
        caption = media[0].caption
        if caption:
            self.add("caption", caption, media=media)
        else:
            self.attach_media(media)

    def walk(self, node: LexborNode) -> None:
        for child in _children(node):
            tag = child.tag
            if tag == "-text":
                continue
            heading = _heading_of(child)
            if heading is not None:
                self.open_heading(heading)
                continue
            if tag in NOISE_TAGS or _is_noise(child):
                continue
            if _is_math(child):
                self.add_formula(child)
                continue
            if tag in WRAPPER_TAGS:
                self.walk(child)
            elif tag == "p":
                self.add_paragraph(child)
            elif tag in {"ul", "ol"}:
                self.walk_list(child)
            elif tag == "dl":
                self.walk_dl(child)
            elif tag == "table":
                self.add_table(child)
            elif tag == "figure":
                self.add_figure(child)
            elif tag == "blockquote":
                self.add_text_unit("blockquote", child)
            elif tag in {"figcaption", "caption"}:
                continue
            elif any(
                descendant.tag in BLOCK_TAGS
                for descendant in child.iter(include_text=False)
                if descendant is not child
            ):
                self.walk(child)

    def add_text_unit(self, unit_type: str, node: LexborNode) -> None:
        if not self._active():
            return
        text, math_nodes = _collect(node)
        formulas = _formulas(math_nodes)
        if not text:
            for math_node in math_nodes:
                self.add_formula(math_node)
            return
        self.add(
            unit_type,
            text,
            media=tuple(formula.media for formula in formulas if formula.media is not None),
            formulas=formulas,
            has_inline_math=bool(math_nodes),
            citable=not math_nodes,
        )

    def add_paragraph(self, node: LexborNode) -> None:
        if not self._active():
            return
        text, math_nodes = _collect(node)
        formulas = _formulas(math_nodes)
        if not text and math_nodes:
            for math_node in math_nodes:
                self.add_formula(math_node)
            return
        if not text:
            return
        media = tuple(formula.media for formula in formulas if formula.media is not None)
        if not self.lead_assigned and self.current == 0 and self.lead_media:
            self.add(
                "paragraph",
                text,
                media=tuple(dict.fromkeys((*self.lead_media, *media))),
                formulas=formulas,
                has_inline_math=bool(math_nodes),
                citable=not math_nodes,
            )
            self.lead_assigned = True
        else:
            self.add(
                "paragraph",
                text,
                media=media,
                formulas=formulas,
                has_inline_math=bool(math_nodes),
                citable=not math_nodes,
            )
        if FIGURE_REFERENCE_RE.search(text):
            figures = self.figures.get(self.current, [])
            if figures:
                self.attach_media((figures[-1],))

    def walk_list(self, node: LexborNode) -> None:
        if not self._active():
            return
        context = self.last_paragraph.get(self.current, "")
        for item in _children(node):
            if item.tag == "-text":
                continue
            if item.tag in {"ul", "ol"}:
                self.walk_list(item)
                continue
            if item.tag != "li":
                continue
            text, math_nodes = _collect(item, skip_nested_lists=True)
            formulas = _formulas(math_nodes)
            if text:
                self.add(
                    "list_item",
                    text,
                    media=tuple(formula.media for formula in formulas if formula.media is not None),
                    formulas=formulas,
                    context=context,
                    has_inline_math=bool(math_nodes),
                    citable=not math_nodes,
                )
            for nested in _children(item):
                if nested.tag in {"ul", "ol"}:
                    self.walk_list(nested)

    def walk_dl(self, node: LexborNode) -> None:
        if not self._active():
            return
        context = self.last_paragraph.get(self.current, "")
        for item in _children(node):
            if item.tag in {"dt", "dd"}:
                text, math_nodes = _collect(item, skip_nested_lists=True)
                formulas = _formulas(math_nodes)
                if text:
                    self.add(
                        "list_item",
                        text,
                        media=tuple(
                            formula.media for formula in formulas if formula.media is not None
                        ),
                        formulas=formulas,
                        context=context,
                        has_inline_math=bool(math_nodes),
                        citable=not math_nodes,
                    )
                elif math_nodes:
                    for math_node in math_nodes:
                        self.add_formula(math_node)
            elif item.tag in {"ul", "ol"}:
                self.walk_list(item)

    def add_table(self, table: LexborNode) -> None:
        if not self._active():
            return
        classes = _classes(table)
        if classes & SKIP_TABLE_CLASSES:
            if "infobox" in classes:
                self.add_infobox(table)
            return
        rows, caption = _table_units(table)
        for row in rows:
            self.add(
                "table_row",
                row.text,
                cells=row.cells,
                headers=row.headers,
                context=row.context or caption,
                has_inline_math=row.has_inline_math,
                citable=row.citable,
            )

    def add_infobox(self, table: LexborNode) -> None:
        """Keep the factual rows a reader would quote, not the whole infobox."""
        for row in table.css("tr"):
            cells = [cell for cell in _children(row) if cell.tag in {"th", "td"}]
            if len(cells) < 2:
                continue
            label, _ = _collect(cells[0])
            label = normalize_ws(label)
            if label.casefold() not in INFOBOX_LABELS:
                continue
            value, math_nodes = _collect(cells[1])
            for extra in cells[2:]:
                more, more_math = _collect(extra)
                if more:
                    value = f"{value} {more}".strip()
                math_nodes = [*math_nodes, *more_math]
            if not value:
                continue
            self.add(
                "table_row",
                f"{label} | {value}",
                cells=(label, value),
                context="Infobox",
                has_inline_math=bool(math_nodes),
                citable=not math_nodes,
            )

    def add_formula(self, node: LexborNode) -> None:
        if not self._active():
            return
        formula = _formula(node)
        if formula is None or not formula.source:
            return
        self.add(
            "formula",
            formula.source,
            media=(formula.media,) if formula.media is not None else (),
            formulas=(formula,),
        )


def parse_article(html: str | bytes, *, path: str, title: str | None = None) -> Article:
    """Parse one article. ``path`` is the ZIM entry path used in citations."""
    if isinstance(html, bytes):
        html = html.decode("utf-8", "replace")
    document = LexborHTMLParser(html)
    root = document.css_first(".mw-parser-output") or document.body
    if root is None:
        raise ValueError(f"article {path!r} has no body")
    resolved_title = (title or "").strip()
    if not resolved_title:
        title_node = document.css_first("title")
        resolved_title = normalize_ws(title_node.text() if title_node is not None else "")
    resolved_title = resolved_title or path.replace("_", " ")
    lowered = resolved_title.lower()
    is_disambiguation = lowered.endswith("(disambiguation)") or path.lower().endswith(
        "(disambiguation)"
    )

    parser = _Parser()
    parser.lead_media = list(_infobox_media(root))
    parser.walk(root)
    if parser.lead_media and not parser.lead_assigned and parser.units:
        first = parser.units[0]
        parser.units[0] = replace(
            first, media=tuple(dict.fromkeys((*first.media, *parser.lead_media)))
        )

    units = tuple(_with_sentences(unit) for unit in parser.units)

    return Article(
        path=path,
        title=resolved_title,
        is_disambiguation=is_disambiguation,
        sections=tuple(parser.sections),
        units=units,
        text=parser.builder.text(),
        hatnotes=tuple(
            text for text in (normalize_ws(node.text()) for node in root.css(".hatnote")) if text
        ),
    )


PROSE_UNITS = frozenset({"paragraph", "list_item", "blockquote", "caption"})


def _with_sentences(unit: Unit) -> Unit:
    """Attach sentence spans that point into the article's canonical text."""
    if unit.unit_type not in PROSE_UNITS or not unit.text:
        return unit
    spans = split_sentences(unit.text)
    sentences = tuple(
        Sentence(
            text=unit.text[start:end],
            start=unit.start + start,
            end=unit.start + end,
        )
        for start, end in spans
    )
    return replace(unit, sentences=sentences)
