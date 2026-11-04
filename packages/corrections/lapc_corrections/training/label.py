"""Stage 3: give each item a ``topic`` and map it to the curated ``correction_id``s.

The topic comes first from the cited LAMC / Gov. Code section (``SECTION_TOPIC_RULES``), then from a
keyword table on the item text. Items whose section and text map to nothing get ``topic:
general`` and ``needs_review: true`` so a human looks at them before they train anything.
"""

from __future__ import annotations

import re

from ..models import CorrectionTable
from ..table import default_table
from .common import CitedSection, Item, LabelledItem

#: ``(section regex, topic)`` tried in order against each cited section (``None`` = the section is
#: ambiguous and the keyword table decides, e.g. LAMC 12.03 definitions).
SECTION_TOPIC_RULES: tuple[tuple[re.Pattern[str], str | None], ...] = tuple(
    (re.compile(pattern), topic)
    for pattern, topic in (
        # LAMC
        (r"^12\.20\.3", "hpoz"),
        (r"^12\.20\.2", "coastal"),
        (r"^12\.22 A\.33", "adu"),
        (r"^12\.21 A\.[456]", "parking"),
        (r"^12\.21 G", "open_space"),
        (r"^12\.21 C\.10\(c\)", "lot_coverage"),
        (r"^12\.21 C\.10\(d\)", "height"),
        (r"^12\.21 C\.10", "hillside"),
        (r"^12\.21 C\.8", "hillside"),
        (r"^12\.21 C\.5", "setbacks"),
        (r"^12\.21 C\.2", "general"),
        (r"^12\.21\.1 B", "height"),
        (r"^12\.21\.1 A\.10", "height"),
        (r"^12\.21\.1", None),  # height limit or FAR: keywords decide
        (r"^12\.22 C", "setbacks"),
        (r"^12\.(?:07|08|09|10)(?:\.\d+)? C\.[123]$", "setbacks"),
        (r"^12\.(?:07|08|09|10)(?:\.\d+)? C\.4", "density"),
        (r"^12\.(?:07|08|09|10)(?:\.\d+)? C\.5", None),  # RFA or lot coverage: keywords decide
        (r"^12\.(?:07|08|09|10)(?:\.\d+)? A", "density"),
        (r"^12\.(?:07|08|09|10)(?:\.\d+)? C$", "setbacks"),
        (r"^12\.03", None),  # definitions: keywords decide
        (r"^13\.20", "hillside"),
        (r"^13\.14", "specific_plan"),
        (r"^11\.5\.7", "specific_plan"),
        (r"^12\.26", "general"),
        (r"^12\.32", "general"),
        (r"^12\.37", "general"),
        (r"^17\.", "general"),
        (r"^46\.", "general"),
        # Gov. Code
        (r"^65852\.21", "sb9"),
        (r"^66411\.7", "sb9"),
        (r"^663(?:1\d|2\d|3\d|4[0-2])", "adu"),
        (r"^65852\.2", "adu"),
        (r"^65863\.2", "parking"),
        (r"^65590", "coastal"),
        (r"^5117[5-9]|^5118\d", "hillside"),
    )
)

#: ``(keyword regex, topic)`` tried in order against the item text.
KEYWORD_TOPIC_RULES: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), topic)
    for pattern, topic in (
        (
            r"\b(?:HPOZ|historic preservation|certificate of appropriateness|conforming work)\b",
            "hpoz",
        ),
        (r"\b(?:coastal|mello act)\b", "coastal"),
        (r"\b(?:specific plan|CPIO|interim control|overlay district)\b", "specific_plan"),
        (r"\b(?:SB ?9|urban lot split|two-unit development|ministerial)\b", "sb9"),
        (r"\b(?:ADU|JADU|accessory dwelling)\b", "adu"),
        (r"\b(?:hillside|slope|grading|retaining wall|haul route|HCR|fire hazard)\b", "hillside"),
        (r"\b(?:open space)\b", "open_space"),
        (r"\b(?:parking|stall|driveway|garage door|back-?up|transit stop)\b", "parking"),
        (r"\b(?:lot coverage|footprint)\b", "lot_coverage"),
        (r"\b(?:floor area|RFA|FAR|ceiling height)\b", "floor_area"),
        (r"\b(?:height|ridge|parapet|datum|encroachment plane|roof structure)\b", "height"),
        (r"\b(?:setback|yard|projection|eave|fence|lot line|property line)\b", "setbacks"),
        (r"\b(?:density|dwelling unit|lot area|guest house|kitchen)\b", "density"),
    )
)

_TOKEN_RE = re.compile(r"[a-z]{3,}")
_STOPWORDS = frozenset(
    "the and for with that this from show provide dimension per all any each where into onto "
    "site plan plans sheet sheets cover every are not sq lamc code section".split()
)
#: Minimum token overlap (Jaccard) for a keyword-only match to a curated row.
MIN_TEXT_OVERLAP = 0.12


def _section_matches(cited: str, row_section: str) -> bool:
    a, b = cited.lower(), row_section.lower()
    if a == b:
        return True
    return any(a.startswith(b + sep) or b.startswith(a + sep) for sep in (" ", ".", "("))


def topic_from_sections(sections: list[CitedSection], text: str) -> str | None:
    """Return the topic implied by the cited sections (keywords break ties), or ``None``."""
    for cited in sections:
        for pattern, topic in SECTION_TOPIC_RULES:
            if pattern.match(cited.section):
                if topic is not None:
                    return topic
                keyword_topic = topic_from_keywords(text)
                if keyword_topic is not None:
                    return keyword_topic
                break
    return None


def topic_from_keywords(text: str) -> str | None:
    """Return the first keyword-table topic found in ``text``, or ``None``."""
    for pattern, topic in KEYWORD_TOPIC_RULES:
        if pattern.search(text):
            return topic
    return None


def _tokens(text: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS}


def text_overlap(a: str, b: str) -> float:
    """Jaccard overlap of the content tokens of two texts (0..1)."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def match_corrections(item: Item, topic: str, table: CorrectionTable) -> list[str]:
    """Return the best-matching curated ``correction_id`` for ``item`` within ``topic`` (0 or 1).

    A row whose citation matches a cited section scores highest; ties are broken by the token
    overlap between the item text and the row text, then by id. Without a section match the row
    needs an overlap of at least :data:`MIN_TEXT_OVERLAP`.
    """
    scored: list[tuple[float, str]] = []
    for row in table.corrections:
        if row.topic != topic:
            continue
        section_hit = any(
            cited.code == row.citation.code
            and _section_matches(cited.section, row.citation.section)
            for cited in item.sections
        )
        overlap = text_overlap(item.text, row.text)
        if section_hit:
            scored.append((2.0 + overlap, row.correction_id))
        elif overlap >= MIN_TEXT_OVERLAP:
            scored.append((overlap, row.correction_id))
    if not scored:
        return []
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [scored[0][1]]


def label_item(item: Item, table: CorrectionTable | None = None) -> LabelledItem:
    """Label one item with its topic, matching ``correction_id``s and ``needs_review``."""
    table = table if table is not None else default_table()
    method = "none"
    topic = topic_from_sections(item.sections, item.text)
    if topic is not None:
        method = "section"
    else:
        topic = topic_from_keywords(item.text)
        if topic is not None:
            method = "keyword"
    if topic is None:
        return LabelledItem(
            **item.model_dump(), topic="general", correction_ids=[], needs_review=True
        )
    ids = match_corrections(item, topic, table)
    return LabelledItem(
        **item.model_dump(),
        topic=topic,
        correction_ids=ids,
        needs_review=not ids,
        label_method=method,
    )


def label_items(items: list[Item], table: CorrectionTable | None = None) -> list[LabelledItem]:
    """Label every item against ``table`` (default: the shipped curated table)."""
    table = table if table is not None else default_table()
    return [label_item(item, table) for item in items]
