"""Query analysis and unit ranking for citation-only answers.

Retrieval never writes prose. It maps a question to verbatim units that the
answer layer may quote, and it decides whether the archive can answer at all.
The score is deliberately explainable:

* **body coverage** - how many query concepts occur in the unit (dominant);
* **heading coverage** - how many occur in the section path;
* **exact phrase** - the question's content words appear contiguously;
* **lead** - the unit is in the lead section;
* **search rank** - the source article ranked highly in the full-text index.

A candidate is only accepted when both body coverage and total score clear
configured floors. Everything else is a refusal with nearby article suggestions,
never an unsupported answer.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import quote

from grounded_wiki.errors import GroundedWikiError, QueryTimeout
from grounded_wiki.extract import Article, Section, Sentence, Unit
from grounded_wiki.reader import read_article
from grounded_wiki.zim import SearchHit

if TYPE_CHECKING:
    from grounded_wiki.cache import ArticleCache
    from grounded_wiki.zim import ZimService

TOKEN_RE = re.compile(r"[a-z0-9]+(?:[-'][a-z0-9]+)*")

# Question scaffolding, not content. Negations ("not", "no", "never") are kept:
# they change what the question asks, even if retrieval can only rank them.
STOPWORDS = frozenset(
    {
        "a",
        "about",
        "above",
        "after",
        "also",
        "am",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "being",
        "before",
        "below",
        "between",
        "but",
        "by",
        "can",
        "could",
        "describe",
        "diagram",
        "diagrams",
        "did",
        "display",
        "displays",
        "do",
        "doe",
        "does",
        "done",
        "during",
        "explain",
        "figure",
        "figures",
        "for",
        "from",
        "he",
        "her",
        "here",
        "his",
        "how",
        "i",
        "if",
        "image",
        "images",
        "in",
        "into",
        "is",
        "it",
        "its",
        "may",
        "me",
        "might",
        "must",
        "my",
        "of",
        "on",
        "or",
        "our",
        "over",
        "photo",
        "photos",
        "picture",
        "pictures",
        "please",
        "shall",
        "she",
        "should",
        "show",
        "showing",
        "shown",
        "shows",
        "such",
        "tell",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "thi",
        "this",
        "those",
        "to",
        "under",
        "us",
        "use",
        "used",
        "uses",
        "using",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "whom",
        "whose",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
    }
)

# Question scaffolding, but more specific: these words describe the shape of
# the answer ("symptoms", "treatment") rather than its subject. The subject-only
# search drops them so "symptoms of depression" searches "depression" too.
GENERIC_TERMS = frozenset(
    {
        "cause",
        "causes",
        "common",
        "commonly",
        "complication",
        "complications",
        "definition",
        "diagnose",
        "diagnosed",
        "diagnosis",
        "effect",
        "effects",
        "happen",
        "happens",
        "prevent",
        "prevention",
        "risk",
        "risks",
        "sign",
        "signs",
        "symptom",
        "symptoms",
        "treat",
        "treated",
        "treating",
        "treatment",
        "treatments",
        "treats",
        "work",
        "works",
    }
)

# Units that carry an explanatory answer. Captions and formulas may be the
# right answer to a narrow question, but they must not win a broad one merely
# because they sit under the matching heading.
PROSE_UNITS = frozenset({"paragraph", "list_item", "blockquote", "table_row"})

# Multi-word phrases mapped to the vocabulary Wikipedia is more likely to use.
# Keys and values are raw token sequences; they are normalized at import.
PHRASE_SYNONYMS: dict[tuple[str, ...], tuple[tuple[str, ...], ...]] = {
    ("heart", "attack"): (("myocardial", "infarction"),),
    ("high", "blood", "pressure"): (("hypertension",),),
    ("low", "blood", "pressure"): (("hypotension",),),
    ("side", "effect"): (
        ("adverse", "effect"),
        ("adverse", "reaction"),
        ("side", "effects"),
    ),
    ("side", "effects"): (
        ("adverse", "effects"),
        ("adverse", "reactions"),
        ("side", "effect"),
    ),
    ("blood", "sugar"): (("blood", "glucose"), ("glucose",)),
    ("blood", "clot"): (("thrombus",), ("thrombosis",)),
    ("blood", "clots"): (("thrombi",), ("thrombosis",)),
    ("stomach", "ulcer"): (("peptic", "ulcer"),),
    ("kidney", "failure"): (("renal", "failure"),),
    ("kidney", "disease"): (("renal", "disease"),),
    ("liver", "disease"): (("hepatic", "disease"),),
    ("lung", "cancer"): (("lung", "carcinoma"),),
    ("breast", "cancer"): (("breast", "carcinoma"),),
    ("mental", "health"): (("mental", "disorder"),),
    ("sexually", "transmitted"): (("sexually", "transmitted", "infection"),),
    ("blood", "thinner"): (("anticoagulant",),),
    ("water", "pill"): (("diuretic",),),
    ("pain", "killer"): (("analgesic",),),
}

# Question shape -> headings that answer it. Question words are often dropped
# as stopwords ("used", "diagnosed"), so intent has to be read from the raw
# question and matched against section headings separately.
_MEDIA_WORDS = re.compile(
    r"\b(?:images?|pictures?|photos?|figures?|diagrams?|illustrations?)\b"
)
_FORMULA_WORDS = re.compile(r"\b(?:formulas?|chemical formula|molecular formula)\b")
_HEADING_INTENTS: tuple[tuple[re.Pattern[str], tuple[str, ...]], ...] = (
    (
        re.compile(r"\b(?:used?|uses?|using|indicated?|indications?|prescribed)\b"),
        ("medical use", "medical uses", "clinical use", "indication", "indications"),
    ),
    (
        re.compile(r"\b(?:side[ -]effects?|adverse[ -](?:effects?|reactions?)|safety)\b"),
        ("adverse effects", "side effects", "adverse reactions", "adverse effect"),
    ),
    (
        re.compile(r"\b(?:signs?|symptoms?|present(?:s|ing|ation)?|manifestations?)\b"),
        ("signs and symptoms", "symptoms", "signs", "presentation", "clinical features"),
    ),
    (
        re.compile(r"\b(?:causes?|caused|etiology|aetiology|why)\b"),
        ("causes", "cause", "etiology", "aetiology", "risk factors", "pathogenesis"),
    ),
    (
        re.compile(r"\b(?:diagnosed?|diagnosis|diagnostic|detect(?:ed|ion)?)\b"),
        ("diagnosis", "diagnostic approach", "diagnostic criteria", "detection"),
    ),
    (
        re.compile(r"\b(?:treated?|treats?|treating|treatment|management|managed|therapy)\b"),
        ("treatment", "management", "therapy", "treatments"),
    ),
    (
        re.compile(r"\b(?:prevent(?:ed|ion|ing)?|avoid(?:ed|ing)?|prophylaxis)\b"),
        ("prevention", "prevent", "prophylaxis"),
    ),
    (
        re.compile(r"\b(?:prognosis|outlook|survival|fatal)\b"),
        ("prognosis", "outlook"),
    ),
    (
        re.compile(r"\b(?:common|prevalence|incidence|epidemiology)\b"),
        ("epidemiology", "prevalence", "incidence"),
    ),
    (
        re.compile(r"\b(?:classified?|classification|types?|subtypes?)\b"),
        ("classification", "types", "subtypes"),
    ),
    (
        re.compile(r"\b(?:metaboli[sz]ed?|metabolism|pharmacokinetics)\b"),
        ("pharmacokinetics", "metabolism"),
    ),
    (
        re.compile(r"\b(?:doses?|dosage|dosing)\b"),
        ("dosage", "dose", "dosing", "dosage and administration"),
    ),
    (
        re.compile(r"\b(?:mechanism|works?|pharmacodynamics)\b"),
        ("mechanism", "mechanism of action", "pharmacodynamics"),
    ),
    (
        re.compile(r"\b(?:contraindications?|avoided?)\b"),
        ("contraindications", "contraindication"),
    ),
)

# Single-word medical acronyms and lay terms.
TOKEN_SYNONYMS: dict[str, tuple[tuple[str, ...], ...]] = {
    "mi": (("myocardial", "infarction"),),
    "nsaid": (("nonsteroidal", "anti-inflammatory", "drug"),),
    "nsaids": (("nonsteroidal", "anti-inflammatory", "drugs"),),
    "copd": (("chronic", "obstructive", "pulmonary", "disease"),),
    "uti": (("urinary", "tract", "infection"),),
    "gerd": (("gastroesophageal", "reflux", "disease"),),
    "cpr": (("cardiopulmonary", "resuscitation"),),
    "tb": (("tuberculosis",),),
    "hiv": (("human", "immunodeficiency", "virus"),),
    "aids": (("acquired", "immunodeficiency", "syndrome"),),
    "ecg": (("electrocardiogram",),),
    "ekg": (("electrocardiogram",),),
    "mri": (("magnetic", "resonance", "imaging"),),
    "ct": (("computed", "tomography"),),
    "kidney": (("renal",),),
    "liver": (("hepatic",),),
    "heart": (("cardiac",),),
    "lung": (("pulmonary",),),
    "brain": (("cerebral",),),
    "stomach": (("gastric",),),
    "sugar": (("glucose",),),
    "fat": (("lipid",), ("cholesterol",)),
    "child": (("pediatric",), ("paediatric",)),
    "children": (("pediatric",), ("paediatric",)),
    "pregnant": (("pregnancy",),),
    "pregnancy": (("pregnant",),),
    "symptom": (("sign",),),
    "symptoms": (("signs",),),
    "treatment": (("management",), ("therapy",)),
    "treatments": (("management",), ("therapies",)),
    "cause": (("etiology",), ("aetiology",)),
    "causes": (("etiology",), ("aetiology",)),
    "caused": (("etiology",), ("aetiology",)),
    "diagnose": (("diagnosis",), ("diagnostic",)),
    "diagnoses": (("diagnosis",), ("diagnostic",)),
    "diagnosed": (("diagnosis",), ("diagnostic",)),
    "diagnosing": (("diagnosis",), ("diagnostic",)),
    "prevent": (("prevention",), ("prophylaxis",)),
    "prevents": (("prevention",), ("prophylaxis",)),
    "prevented": (("prevention",), ("prophylaxis",)),
    "preventing": (("prevention",), ("prophylaxis",)),
    "treat": (("treatment",), ("management",)),
    "treats": (("treatment",), ("management",)),
    "treated": (("treatment",), ("management",)),
    "treating": (("treatment",), ("management",)),
    "dose": (("dosage",), ("dosing",)),
    "doses": (("dosage",), ("dosing",)),
    "deadly": (("fatal",),),
    "cure": (("treatment",), ("management",)),
}


def _tokenize(text: str) -> tuple[str, ...]:
    return tuple(_stem(match) for match in TOKEN_RE.findall(text.casefold()))


def _stem(token: str) -> str:
    """Crude plural fold, applied identically to queries and documents.

    It only removes a trailing ``s`` from longer words, so "doses" and "dose"
    agree while "ss" endings are left alone. Both sides use the same rule, so
    even an imperfect fold stays consistent.
    """
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _build_phrase_table() -> dict[tuple[str, ...], tuple[tuple[str, ...], ...]]:
    table: dict[tuple[str, ...], tuple[tuple[str, ...], ...]] = {}
    for raw, alternatives in PHRASE_SYNONYMS.items():
        key = _tokenize(" ".join(raw))
        table[key] = tuple(_tokenize(" ".join(alt)) for alt in alternatives)
    return table


def _build_token_table() -> dict[tuple[str, ...], tuple[tuple[str, ...], ...]]:
    table: dict[tuple[str, ...], tuple[tuple[str, ...], ...]] = {}
    for raw, alternatives in TOKEN_SYNONYMS.items():
        key = _tokenize(raw)
        table[key] = tuple(_tokenize(" ".join(alt)) for alt in alternatives)
    return table


_PHRASES = _build_phrase_table()
_TOKENS = _build_token_table()
_MAX_PHRASE = max((len(key) for key in (*_PHRASES, *_TOKENS)), default=1)


@dataclass(frozen=True)
class Query:
    """A question reduced to concepts and their accepted surface forms."""

    raw: str
    terms: tuple[str, ...]
    concepts: tuple[tuple[tuple[str, ...], ...], ...]
    content_tokens: tuple[str, ...]
    intent_phrases: tuple[tuple[str, ...], ...] = ()
    media_intent: bool = False
    formula_intent: bool = False

    @property
    def empty(self) -> bool:
        return not self.concepts

    @property
    def search_text(self) -> str:
        """Full-text query: original terms plus one synonym per concept.

        Xapian ranks by term overlap, so adding the Wikipedia-side synonym
        ("myocardial infarction" for "heart attack") moves the right article up
        without discarding the words the reader actually typed.
        """
        parts: list[str] = []
        for concept in self.concepts:
            parts.extend(concept[0])
            if len(concept) > 1:
                parts.extend(concept[1])
        return " ".join(parts) or self.raw


def analyze_query(text: str) -> Query:
    """Split a question into concepts, applying medical synonyms."""
    tokens = _tokenize(text)
    content = [token for token in tokens if token not in STOPWORDS]
    concepts: list[tuple[tuple[str, ...], ...]] = []
    terms: list[str] = []
    seen: set[tuple[str, ...]] = set()
    index = 0
    while index < len(content):
        matched = _longest_match(content, index)
        sequence: tuple[str, ...]
        if matched is None:
            sequence = (content[index],)
            alternatives: tuple[tuple[str, ...], ...] = ()
        else:
            sequence, alternatives = matched
        if sequence not in seen:
            seen.add(sequence)
            concepts.append((sequence, *alternatives))
            terms.append(" ".join(sequence))
        index += len(sequence)
    return Query(
        raw=text,
        terms=tuple(terms),
        concepts=tuple(concepts),
        content_tokens=tuple(content),
        intent_phrases=_intent_phrases(text),
        media_intent=bool(_MEDIA_WORDS.search(text)),
        formula_intent=bool(_FORMULA_WORDS.search(text)),
    )


def _intent_phrases(text: str) -> tuple[tuple[str, ...], ...]:
    """Section-heading phrases implied by the question's shape."""
    lowered = text.casefold()
    phrases: list[tuple[str, ...]] = []
    seen: set[tuple[str, ...]] = set()
    for pattern, headings in _HEADING_INTENTS:
        if not pattern.search(lowered):
            continue
        for heading in headings:
            phrase = _tokenize(heading)
            if phrase and phrase not in seen:
                seen.add(phrase)
                phrases.append(phrase)
    return tuple(phrases)



def _longest_match(
    content: list[str], index: int
) -> tuple[tuple[str, ...], tuple[tuple[str, ...], ...]] | None:
    limit = min(_MAX_PHRASE, len(content) - index)
    for length in range(limit, 0, -1):
        sequence = tuple(content[index : index + length])
        if length > 1 and sequence in _PHRASES:
            return sequence, _PHRASES[sequence]
        if length == 1 and sequence in _TOKENS:
            return sequence, _TOKENS[sequence]
    return None


def _sentence_case(text: str) -> str:
    return text[:1].upper() + text[1:]


def _title_candidates(query: Query) -> tuple[str, ...]:
    """Plausible article titles, longest and most specific first.

    Full-text search can bury the obvious article under narrow articles that
    repeat a word. Asking the title index directly ("type 2 diabetes") recovers
    it without guessing: the title either exists or it does not.
    """
    raw = [token for token in TOKEN_RE.findall(query.raw.casefold()) if token not in STOPWORDS]
    ordered: list[str] = []

    def add(text: str) -> None:
        cleaned = " ".join(text.split())
        if not cleaned:
            return
        variants = [_sentence_case(cleaned)]
        if len(cleaned) <= 5 and cleaned.isalnum():
            variants.append(cleaned.upper())
        for variant in variants:
            if variant not in ordered:
                ordered.append(variant)

    # Keep the words the reader typed, including "of": real titles do
    # ("Symptoms of depression"). Leading scaffolding is trimmed, not interior
    # stopwords, so natural questions survive as title candidates.
    surface = TOKEN_RE.findall(query.raw.casefold())
    while surface and surface[0] in STOPWORDS:
        surface.pop(0)
    for size in range(min(6, len(surface)), 1, -1):
        window = surface[:size]
        while window and window[-1] in STOPWORDS:
            window = window[:-1]
        if len(window) > 1:
            add(" ".join(window))
    for size in range(min(5, len(raw)), 1, -1):
        for start in range(len(raw) - size + 1):
            add(" ".join(raw[start : start + size]))
    phrases = [
        " ".join(alternative)
        for concept in query.concepts
        for alternative in concept[1:]
        if len(alternative) > 1
    ]
    for phrase in sorted(phrases, key=lambda item: (-len(item), item)):
        add(phrase)
    for token in raw:
        add(token)
    for concept in query.concepts:
        for alternative in concept[1:]:
            if len(alternative) == 1:
                add(alternative[0])
    return tuple(ordered)


def _title_tokens(title: str) -> tuple[str, ...]:
    """Title tokens for matching, without a disambiguator.

    "Depression (mood)" is the article about depression; the parenthetical names
    the sense, not an extra topic. Counting it would halve the title focus for
    the most obvious article while a narrower "Catatonic depression" ties it.
    """
    return _tokenize(re.sub(r"\s*\([^)]*\)\s*$", "", title))


def _contains(tokens: tuple[str, ...], sequence: tuple[str, ...]) -> bool:
    return _find(tokens, sequence) is not None


def _find(tokens: tuple[str, ...], sequence: tuple[str, ...]) -> int | None:
    if not sequence or len(sequence) > len(tokens):
        return None
    width = len(sequence)
    for index in range(len(tokens) - width + 1):
        if tokens[index : index + width] == sequence:
            return index
    return None


def _title_focus(tokens: tuple[str, ...], query: Query) -> float:
    """Share of title tokens covered by a fully matched *subject* concept.

    A concept only counts when the whole alternative appears in the title, so
    generic pages do not qualify by sharing one word: "Cancer" has no "breast
    cancer" and scores 0 for that question, while "Aspirin" scores 1.0 for a
    question whose only title-supported concept is aspirin.

    Question-shape words ("signs", "symptoms", "causes") are ignored for this
    measure. Otherwise a page titled "Signs and symptoms" would look like a
    perfect title match for every "signs and symptoms of X" question even
    though it says nothing about X.
    """
    if not tokens:
        return 0.0
    subject = [
        concept for concept in query.concepts if not _generic_concept(concept)
    ]
    concepts = subject or list(query.concepts)
    covered = [False] * len(tokens)
    for concept in concepts:
        for alternative in concept:
            start = _find(tokens, alternative)
            if start is not None:
                for index in range(start, start + len(alternative)):
                    covered[index] = True
                break
    return sum(covered) / len(tokens)


def _generic_concept(concept: tuple[tuple[str, ...], ...]) -> bool:
    """A concept describes the answer shape, not the subject."""
    return any(token in GENERIC_TERMS for token in concept[0])


def _subject_anchor(query: Query) -> tuple[tuple[str, ...], ...] | None:
    """The concept that names the thing being asked about.

    After "of"/"for" the subject follows ("symptoms of depression", "treatment
    for acne"). Otherwise the first subject concept is the topic ("What causes
    asthma?", "How is aspirin used..."). This keeps a shared adjective from
    qualifying an off-topic page: "chemical symbol for gold" anchors on gold,
    which "Chemical nomenclature" does not contain.
    """
    concepts = [concept for concept in query.concepts if not _generic_concept(concept)]
    if not concepts:
        return None
    text = query.raw.casefold()
    for match in re.finditer(r"\b(of|for)\b", text):
        if match.group(1) == "for" and re.search(
            r"\b(?:used?|uses?|using|indicated?|prescribed)\s+$", text[: match.start()]
        ):
            continue
        after = _tokenize(text[match.end() :])
        for concept in concepts:
            if any(_contains(after, alternative) for alternative in concept):
                return concept
        break
    return concepts[0]


def _concept_matches(tokens: tuple[str, ...], concept: tuple[tuple[str, ...], ...]) -> bool:
    return any(_contains(tokens, alternative) for alternative in concept)


def _coverage_concepts(
    tokens: tuple[str, ...], concepts: tuple[tuple[tuple[str, ...], ...], ...]
) -> float:
    if not concepts:
        return 0.0
    matched = sum(1 for concept in concepts if _concept_matches(tokens, concept))
    return matched / len(concepts)


@dataclass(frozen=True)
class SentenceMatch:
    sentence: Sentence
    coverage: float


@dataclass(frozen=True)
class Citation:
    """Everything a UI needs to link a quote back to the archive."""

    path: str
    title: str
    section: str
    section_path: str
    anchor: str | None
    snapshot_uuid: str
    snapshot_date: str
    unit_index: int | None = None

    @property
    def url(self) -> str:
        base = "/article/" + quote(self.path, safe="/")
        if self.unit_index is not None:
            base += f"?unit={self.unit_index}"
        return f"{base}#{self.anchor}" if self.anchor else base

    @property
    def source_url(self) -> str:
        base = "https://en.wikipedia.org/wiki/" + quote(self.path, safe="/")
        return f"{base}#{self.anchor}" if self.anchor else base


@dataclass(frozen=True)
class Candidate:
    unit: Unit
    section: Section
    article_path: str
    article_title: str
    score: float
    coverage: float
    heading_coverage: float
    title_coverage: float
    title_focus: float
    lead_coverage: float
    support: float
    phrase_match: bool
    search_rank: int
    sentence: SentenceMatch | None
    citation: Citation
    intent_match: bool = False
    media_match: bool = False
    formula_match: bool = False


@dataclass(frozen=True)
class RetrievalResult:
    query: str
    accepted: bool
    confidence: float
    reason: str
    candidates: tuple[Candidate, ...]
    nearby: tuple[SearchHit, ...] = ()

    @property
    def articles(self) -> tuple[str, ...]:
        """Distinct article paths in candidate order (for hit-rate metrics)."""
        seen: dict[str, None] = {}
        for candidate in self.candidates:
            seen.setdefault(candidate.article_path, None)
        return tuple(seen)


@dataclass(frozen=True)
class RetrievalConfig:
    search_limit: int = 8
    max_per_article: int = 2
    min_coverage: float = 0.6
    min_score: float = 0.55
    # An article must be about the question, not merely mention its words in a
    # subsection: whole query concepts must cover this share of its title.
    # "Roman lead poisoning theory" fails "Roman Empire"; "Depression (mood)"
    # passes "symptoms of depression".
    min_support: float = 0.50
    # Near-duplicate guard, 3-token shingle Jaccard. Exact duplicates are
    # always removed; this catches paraphrases with a shared opening clause.
    dedup_similarity: float = 0.80
    # Cooperative deadline for one question. Parsing is local and fast; this
    # exists so a poisoned archive or pathological article cannot hold a request
    # open forever.
    timeout_seconds: float = 10.0
    # Explainable score weights. They are config so the golden-set evaluation
    # can record exactly which ranking produced a metric.
    body_weight: float = 0.45
    heading_weight: float = 0.15
    phrase_weight: float = 0.12
    lead_weight: float = 0.04
    title_weight: float = 0.18
    exact_title_weight: float = 0.25
    lead_coverage_weight: float = 0.06
    search_weight: float = 0.04
    intent_weight: float = 0.18
    media_weight: float = 0.20
    formula_weight: float = 0.25


class Retriever:
    """Rank verbatim units for a question, with an explicit refusal path."""

    def __init__(
        self,
        service: ZimService,
        cache: ArticleCache | None = None,
        config: RetrievalConfig | None = None,
    ) -> None:
        self._service = service
        self._cache = cache
        self.config = config or RetrievalConfig()

    def retrieve(self, question: str, limit: int = 5) -> RetrievalResult:
        started = time.monotonic()
        query = analyze_query(question)
        if query.empty:
            return RetrievalResult(question, False, 0.0, "empty_query", ())
        hits = self._search(query)
        if not hits:
            return RetrievalResult(question, False, 0.0, "no_results", ())
        self._check_deadline(started)

        scored: list[Candidate] = []
        off_topic = False
        for rank, hit in hits:
            self._check_deadline(started)
            article = self._article(hit.path)
            if article is None or article.is_disambiguation:
                continue
            title_tokens = _title_tokens(article.title)
            title_coverage = self._coverage(title_tokens, query)
            # Share of the title that a whole subject concept accounts for. This
            # separates "Breast cancer" from the generic "Cancer" page, and
            # drops "Roman lead poisoning theory" for "Roman Empire".
            title_focus = _title_focus(title_tokens, query)
            lead_tokens = (
                *title_tokens,
                *(
                    token
                    for unit in article.units
                    if unit.section == 0
                    for token in _tokenize(unit.text)
                ),
            )
            lead_coverage = self._coverage(lead_tokens, query)
            support = max(title_coverage, lead_coverage)
            if title_focus < self.config.min_support:
                off_topic = True
                continue
            anchor = _subject_anchor(query)
            if anchor is not None and not _concept_matches(title_tokens, anchor):
                # A page that shares an adjective ("chemical nomenclature" for
                # "chemical symbol for gold") is not about the question's
                # subject. The last subject concept is the head noun in natural
                # questions, so require it in the title.
                off_topic = True
                continue
            # The title is context for every section. Without it, a section that
            # says "Symptoms include..." scores as if it never mentioned the
            # disease, and a related article that repeats the name wins.
            heading_concepts = tuple(
                concept
                for concept in query.concepts
                if not _concept_matches(title_tokens, concept)
            )
            for unit in article.citable_units():
                self._check_deadline(started)
                section = article.section(unit)
                body = _tokenize(unit.text)
                heading = _tokenize(" ".join((*section.path, section.heading)))
                coverage = self._coverage((*body, *title_tokens, *heading), query)
                if coverage <= 0.0:
                    continue
                heading_coverage = _coverage_concepts(heading, heading_concepts)
                phrase_match = _contains(body, query.content_tokens)
                intent_match = unit.unit_type in PROSE_UNITS and any(
                    _contains(heading, phrase) for phrase in query.intent_phrases
                )
                media_match = query.media_intent and (
                    bool(unit.media) or unit.unit_type == "caption"
                )
                formula_match = query.formula_intent and (
                    bool(unit.formulas)
                    or "formula" in _tokenize(unit.text)
                    or (
                        bool(unit.cells)
                        and any(cell.casefold() == "formula" for cell in unit.cells)
                    )
                )
                cfg = self.config
                score = (
                    cfg.body_weight * coverage
                    + cfg.heading_weight * heading_coverage
                    + cfg.phrase_weight * (1.0 if phrase_match else 0.0)
                    + cfg.lead_weight * (1.0 if unit.section == 0 else 0.0)
                    + cfg.title_weight * title_focus
                    + cfg.exact_title_weight * (1.0 if title_focus >= 1.0 else 0.0)
                    + cfg.lead_coverage_weight * lead_coverage
                    + cfg.search_weight * (1.0 / (rank + 1))
                    + cfg.intent_weight * (1.0 if intent_match else 0.0)
                    + cfg.media_weight * (1.0 if media_match else 0.0)
                    + cfg.formula_weight * (1.0 if formula_match else 0.0)
                )
                scored.append(
                    Candidate(
                        unit=unit,
                        section=section,
                        article_path=article.path,
                        article_title=article.title,
                        score=round(score, 6),
                        coverage=coverage,
                        heading_coverage=heading_coverage,
                        title_coverage=title_coverage,
                        title_focus=title_focus,
                        lead_coverage=lead_coverage,
                        support=support,
                        phrase_match=phrase_match,
                        search_rank=rank,
                        sentence=self._best_sentence(unit, query),
                        citation=self._citation(article, section, unit.index),
                        intent_match=intent_match,
                        media_match=media_match,
                        formula_match=formula_match,
                    )
                )

        scored.sort(key=_candidate_sort_key)
        best = scored[0] if scored else None
        # An image question quotes the unit that carries the picture; that text
        # may only name the article and one attribute, so a partial match is
        # enough once title and media agree.
        coverage_floor = 0.5 if query.media_intent else self.config.min_coverage
        accepted = (
            best is not None
            and best.coverage >= coverage_floor
            and best.score >= self.config.min_score
        )
        if not accepted or best is None:
            if best is None:
                reason = "off_topic" if off_topic else "no_matching_units"
            elif best.coverage < coverage_floor:
                reason = "low_coverage"
            else:
                reason = "low_score"
            return RetrievalResult(
                question,
                False,
                best.score if best else 0.0,
                reason,
                (),
                tuple(hit for _, hit in hits),
            )

        # A single-concept question may legitimately need three units from the
        # one article; mixed questions stay diverse across articles.
        per_article = limit if len(query.concepts) == 1 else self.config.max_per_article
        selected = _select(scored, limit, per_article, self.config.dedup_similarity)
        return RetrievalResult(
            question,
            True,
            best.score,
            "accepted",
            selected,
        )

    def _search(self, query: Query) -> list[tuple[int, SearchHit]]:
        """Search original terms, the subject alone, and synonyms.

        A synonym can rescue ranking ("heart attack" -> myocardial infarction)
        or hurt it ("side effects" -> adverse reactions). A subject-only search
        ("symptoms of depression" -> "depression") rescues articles buried by
        generic question words. Running all and keeping each article's best
        rank is more stable than choosing one.
        """
        best: dict[str, tuple[int, int, SearchHit]] = {}
        for position, hit in enumerate(self._title_hits(query)):
            best[hit.path] = (position, -1, hit)
        subject = " ".join(token for token in query.content_tokens if token not in GENERIC_TERMS)
        texts = list(
            dict.fromkeys(
                (
                    " ".join(query.content_tokens),
                    subject,
                    query.search_text,
                )
            )
        )
        for attempt, text in enumerate(texts):
            if not text:
                continue
            page = self._service.search(text, limit=self.config.search_limit)
            for position, hit in enumerate(page.hits):
                previous = best.get(hit.path)
                if previous is None or position < previous[0]:
                    best[hit.path] = (position, attempt, hit)
        ordered = sorted(best.values(), key=lambda item: (item[0], item[1], item[2].path))
        return [(rank, hit) for rank, (_, _, hit) in enumerate(ordered)]

    def _title_hits(self, query: Query) -> tuple[SearchHit, ...]:
        hits: list[SearchHit] = []
        seen: set[str] = set()
        for title in _title_candidates(query)[:24]:
            try:
                path = self._service.resolve_title(title)
            except GroundedWikiError:
                continue
            if path in seen:
                continue
            seen.add(path)
            hits.append(SearchHit(path=path, title=title, snippet=""))
            if len(hits) >= 3:
                break
        return tuple(hits)

    def _check_deadline(self, started: float) -> None:
        if time.monotonic() - started > self.config.timeout_seconds:
            raise QueryTimeout(
                "retrieval exceeded its time budget",
                detail=f"{self.config.timeout_seconds:.1f}s",
            )

    def _article(self, path: str) -> Article | None:
        try:
            return read_article(self._service, self._cache, path)
        except GroundedWikiError:
            return None

    @staticmethod
    def _coverage(tokens: tuple[str, ...], query: Query) -> float:
        return _coverage_concepts(tokens, query.concepts)

    @staticmethod
    def _best_sentence(unit: Unit, query: Query) -> SentenceMatch | None:
        best: SentenceMatch | None = None
        for sentence in unit.sentences:
            tokens = _tokenize(sentence.text)
            matched = sum(1 for concept in query.concepts if _concept_matches(tokens, concept))
            coverage = matched / len(query.concepts) if query.concepts else 0.0
            if best is None or coverage > best.coverage:
                best = SentenceMatch(sentence, coverage)
        return best

    def _citation(self, article: Article, section: Section, unit_index: int) -> Citation:
        info = self._service.info
        return Citation(
            path=article.path,
            title=article.title,
            section=section.heading or article.title,
            section_path=" > ".join(section.path),
            anchor=section.anchor,
            snapshot_uuid=info.uuid,
            snapshot_date=info.snapshot_date,
            unit_index=unit_index,
        )


def _candidate_sort_key(candidate: Candidate) -> tuple[float, float, int, str, int]:
    # Highest score first; deterministic tie-breaks for reproducible tests.
    return (
        -candidate.score,
        -candidate.coverage,
        candidate.search_rank,
        candidate.article_path,
        candidate.unit.index,
    )


def _dedup_key(text: str) -> str:
    return " ".join(_tokenize(text))


def _shingles(text: str, width: int = 3) -> frozenset[tuple[str, ...]]:
    tokens = _tokenize(text)
    if len(tokens) <= width:
        return frozenset((tokens,))
    return frozenset(tokens[index : index + width] for index in range(len(tokens) - width + 1))


def _similar(left: frozenset[tuple[str, ...]], right: frozenset[tuple[str, ...]]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _select(
    candidates: list[Candidate],
    limit: int,
    max_per_article: int,
    similarity: float = 0.8,
) -> tuple[Candidate, ...]:
    selected: list[Candidate] = []
    per_article: dict[str, int] = {}
    seen_text: set[str] = set()
    seen_shingles: list[frozenset[tuple[str, ...]]] = []
    for candidate in candidates:
        if len(selected) >= limit:
            break
        key = _dedup_key(candidate.unit.text)
        if key in seen_text:
            continue
        if per_article.get(candidate.article_path, 0) >= max_per_article:
            continue
        shingles = _shingles(candidate.unit.text)
        if any(_similar(shingles, other) >= similarity for other in seen_shingles):
            continue
        seen_text.add(key)
        seen_shingles.append(shingles)
        per_article[candidate.article_path] = per_article.get(candidate.article_path, 0) + 1
        selected.append(candidate)
    return tuple(selected)
