"""Answer assembly: turn ranked units into a citation-only response.

The answer layer adds no prose. It copies verbatim units, their citations, and
their source media, and it re-verifies every unit against the parsed article
before returning it. A unit that fails the check raises
:class:`InvariantViolation` instead of being displayed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal
from urllib.parse import quote

from pydantic import BaseModel, Field, field_validator

from grounded_wiki.errors import GroundedWikiError, InvariantViolation
from grounded_wiki.extract import Article, Formula, Media, Unit
from grounded_wiki.reader import read_article
from grounded_wiki.retrieve import Candidate, Citation, Retriever

if TYPE_CHECKING:
    from grounded_wiki.cache import ArticleCache
    from grounded_wiki.zim import SearchHit, ZimService

logger = logging.getLogger(__name__)


class AskRequest(BaseModel):
    """A single chat question."""

    query: str = Field(min_length=1, max_length=500)
    language: Literal["en"] = "en"
    limit: int = Field(default=3, ge=1, le=3)

    @field_validator("query")
    @classmethod
    def _query_text(cls, value: str) -> str:
        if any((ord(ch) < 32 and ch not in "\t\n\r") or ord(ch) == 127 for ch in value):
            raise ValueError("query contains control characters")
        return value


class Snapshot(BaseModel):
    archive: str
    title: str
    date: str
    uuid: str


class AnswerImage(BaseModel):
    path: str
    url: str
    kind: str
    caption: str
    alt: str
    license: str
    attribution: str


class AnswerFormula(BaseModel):
    tex: str
    mathml: str
    alt: str
    media: AnswerImage | None = None


class AnswerTable(BaseModel):
    headers: list[list[str]]
    cells: list[str]
    caption: str


class AnswerCitation(BaseModel):
    article: str
    section: str
    section_path: str
    path: str
    anchor: str | None
    url: str
    source_url: str
    snapshot_uuid: str
    snapshot_date: str


class AnswerUnit(BaseModel):
    unit_type: str
    text: str
    citation: AnswerCitation
    images: list[AnswerImage] = Field(default_factory=list)
    formulas: list[AnswerFormula] = Field(default_factory=list)
    table: AnswerTable | None = None


class NearbyArticle(BaseModel):
    title: str
    path: str
    url: str
    snippet: str


class AskResponse(BaseModel):
    query: str
    language: Literal["en"] = "en"
    snapshot: Snapshot
    refused: bool
    reason: str | None = None
    units: list[AnswerUnit] = Field(default_factory=list)
    nearby: list[NearbyArticle] = Field(default_factory=list)


@dataclass(frozen=True)
class _Verified:
    article: Article
    unit: Unit
    citation: Citation


def normalize_source(text: str) -> str:
    """Whitespace-insensitive form used for the verbatim invariant."""
    return " ".join(text.split())


class Answerer:
    """Assemble answers for one open archive and cache."""

    def __init__(
        self,
        service: ZimService,
        cache: ArticleCache | None = None,
        retriever: Retriever | None = None,
    ) -> None:
        self._service = service
        self._cache = cache
        self._retriever = retriever or Retriever(service, cache)

    def ask(self, request: AskRequest) -> AskResponse:
        result = self._retriever.retrieve(request.query, limit=request.limit)
        snapshot = Snapshot(
            archive=self._service.info.flavour,
            title=self._service.info.title,
            date=self._service.info.snapshot_date,
            uuid=self._service.info.uuid,
        )
        if not result.accepted:
            return AskResponse(
                query=result.query,
                language=request.language,
                snapshot=snapshot,
                refused=True,
                reason=result.reason,
                units=[],
                nearby=_nearby(result.nearby),
            )
        units = [self._answer_unit(candidate) for candidate in result.candidates]
        return AskResponse(
            query=result.query,
            language=request.language,
            snapshot=snapshot,
            refused=False,
            units=units,
            nearby=[],
        )

    def _answer_unit(self, candidate: Candidate) -> AnswerUnit:
        verified = self._verify(candidate)
        unit = verified.unit
        citation = verified.citation
        table = None
        if unit.unit_type == "table_row":
            table = AnswerTable(
                headers=[list(row) for row in unit.headers],
                cells=list(unit.cells),
                caption=unit.context,
            )
        return AnswerUnit(
            unit_type=unit.unit_type,
            text=unit.text,
            citation=AnswerCitation(
                article=citation.title,
                section=citation.section,
                section_path=citation.section_path,
                path=citation.path,
                anchor=citation.anchor,
                url=citation.url,
                source_url=citation.source_url,
                snapshot_uuid=citation.snapshot_uuid,
                snapshot_date=citation.snapshot_date,
            ),
            images=[_image(media) for media in unit.media],
            formulas=[_formula(formula) for formula in unit.formulas],
            table=table,
        )

    def _verify(self, candidate: Candidate) -> _Verified:
        """Re-read the source and prove this unit is inside it.

        The check is deliberately redundant with retrieval: it never trusts the
        candidate's cached copy and it compares normalized text, so whitespace
        differences cannot hide a fabricated or edited quote.
        """
        try:
            article = read_article(self._service, self._cache, candidate.article_path)
        except GroundedWikiError as exc:
            raise InvariantViolation(
                f"cannot re-read cited article {candidate.article_path!r}",
                detail=exc.message,
            ) from exc

        unit = next(
            (item for item in article.units if item.index == candidate.unit.index),
            None,
        )
        if unit is None or unit.text != candidate.unit.text:
            raise InvariantViolation(
                f"unit {candidate.unit.index} does not exist in {article.path!r}",
                detail="retrieval returned a unit that the source does not contain",
            )
        source = normalize_source(article.text)
        quoted = normalize_source(unit.text)
        if not quoted or quoted not in source:
            logger.error(
                "invariant violation: article=%s unit=%s text=%r",
                article.path,
                unit.index,
                unit.text[:200],
            )
            raise InvariantViolation(
                f"unit {unit.index} of {article.path!r} is not a substring of its source",
                detail="refusing to return text that is not verbatim",
            )
        section = article.section(unit)
        if not section.citable:
            raise InvariantViolation(
                f"unit {unit.index} of {article.path!r} is in a non-citable section",
            )
        citation = Citation(
            path=article.path,
            title=article.title,
            section=section.heading or article.title,
            section_path=" > ".join(section.path),
            anchor=section.anchor,
            snapshot_uuid=self._service.info.uuid,
            snapshot_date=self._service.info.snapshot_date,
            unit_index=unit.index,
        )
        return _Verified(article=article, unit=unit, citation=citation)


def _image(media: Media) -> AnswerImage:
    return AnswerImage(
        path=media.path,
        url=media.url,
        kind=media.kind,
        caption=media.caption,
        alt=media.alt,
        license=media.license,
        attribution=media.attribution,
    )


def _formula(formula: Formula) -> AnswerFormula:
    return AnswerFormula(
        tex=formula.tex,
        mathml=formula.mathml,
        alt=formula.alt,
        media=_image(formula.media) if formula.media is not None else None,
    )


def _nearby(hits: tuple[SearchHit, ...]) -> list[NearbyArticle]:
    nearby: list[NearbyArticle] = []
    seen: set[str] = set()
    for hit in hits[:8]:
        if not hit.path or hit.path in seen:
            continue
        seen.add(hit.path)
        nearby.append(
            NearbyArticle(
                title=hit.title or hit.path,
                path=hit.path,
                url="/article/" + quote(hit.path, safe="/"),
                snippet=hit.snippet,
            )
        )
    return nearby
