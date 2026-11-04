"""Stage 2: split letters into numbered items, strip identifying details, keep cited sections.

Anonymisation is regex-based and conservative: street addresses, APNs, permit and case numbers,
e-mail addresses, phone numbers and labelled names (``Applicant:``, ``Owner:`` ...) are replaced by
bracketed placeholders. Review the output before sharing it: regexes cannot catch every name.
"""

from __future__ import annotations

import re

from .common import CitedSection, Item, RawLetter

_STREET_SUFFIX = (
    r"(?:Street|St|Avenue|Ave|Boulevard|Blvd|Drive|Dr|Road|Rd|Way|Place|Pl|Lane|Ln|Court|Ct|"
    r"Terrace|Ter|Circle|Cir|Highway|Hwy|Parkway|Pkwy)"
)

#: ``(pattern, replacement)`` pairs applied in order by :func:`anonymise`.
ANONYMISE_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
    (re.compile(r"(?:\(\d{3}\)\s*|\b\d{3}[-. ])\d{3}[-. ]\d{4}\b"), "[phone]"),
    (re.compile(r"\b\d{4}-\d{3}-\d{3}\b"), "[apn]"),
    (re.compile(r"\b\d{5}-\d{5}-\d{5}\b"), "[permit]"),
    (
        re.compile(r"\b(?:ZA|DIR|CPC|APC[A-Z]{1,2}|VTT|AA|ENV|PAR|ADM)-\d{4}-\d+(?:-[A-Z0-9]+)*\b"),
        "[case]",
    ),
    (
        re.compile(
            r"\b\d{1,6}\s+(?:[NSEW]\.?\s+)?(?:[A-Z][A-Za-z'.-]*\s+){1,4}"
            + _STREET_SUFFIX
            + r"\b\.?"
        ),
        "[address]",
    ),
    (
        re.compile(
            r"(?im)^(\s*(?:Applicant|Owner|Architect|Engineer|Designer|Contact|Attn|Attention|"
            r"Prepared by|Plan check engineer|Plan checker|Inspector|Agent)\s*:)\s*.*$"
        ),
        r"\1 [redacted]",
    ),
    (re.compile(r"(?im)^(\s*Dear)\s+[^\n:,]+([:,])"), r"\1 [redacted]\2"),
    (re.compile(r"\b(?:Mr|Ms|Mrs|Dr)\.\s+[A-Z][A-Za-z'-]+(?:\s+[A-Z][A-Za-z'-]+)?"), "[name]"),
)

_ITEM_START_RE = re.compile(r"^\s*(?:Item\s+)?(\d{1,3})[.)]\s+(\S.*)$")
_STOP_RE = re.compile(
    r"^\s*(?:Sincerely|Regards|Respectfully|Prepared by|Plan check engineer|Plan checker|"
    r"End of corrections|--+\s*$)",
    re.IGNORECASE,
)

_LAMC_SECTION = (
    r"(\d{1,2}\.\d{2}(?:\.\d{1,2})?"
    r"(?:\s*[A-Z](?![A-Za-z])(?:\.\d{1,2})?(?:\s*\([a-z0-9]{1,3}\))*)?)"
)
_LAMC_RE = re.compile(
    r"(?:LAMC|L\.A\.M\.C\.|Los Angeles Municipal Code|Municipal Code)\s*"
    r"(?:Sec(?:tion)?s?\.?\s*|§+\s*)?" + _LAMC_SECTION
)
_LAMC_OF_RE = re.compile(
    r"Sec(?:tion)?s?\.?\s*" + _LAMC_SECTION + r"\s+of\s+the\s+(?:LAMC|Los Angeles Municipal Code)"
)
_GOV_RE = re.compile(
    r"(?:Gov(?:ernment|\.)?\s*Code|Government Code)\s*(?:Sec(?:tion)?s?\.?\s*|§+\s*)?"
    r"(\d{5}(?:\.\d{1,2})?)"
)

_PROJECT_TYPE_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"\b(?:apartment|multiple dwelling|multi-?family|small lot|(?:[3-9]|\d{2,})[- ]unit)",
            re.IGNORECASE,
        ),
        "small_multifamily",
    ),
    (re.compile(r"\b(?:duplex|two-family|two[- ]unit|2[- ]unit)\b", re.IGNORECASE), "duplex"),
    (re.compile(r"\b(?:ADU|JADU|accessory dwelling unit)\b", re.IGNORECASE), "adu"),
    (re.compile(r"\b(?:single[- ]family|one-family|SFD|SFR)\b", re.IGNORECASE), "single_family"),
)


def anonymise(text: str) -> str:
    """Replace addresses, APNs, permit/case numbers, contacts and labelled names by placeholders."""
    for pattern, replacement in ANONYMISE_RULES:
        text = pattern.sub(replacement, text)
    return text


def _normalise_section(raw: str) -> str:
    section = re.sub(r"\s+", " ", raw.strip())
    section = re.sub(r"\s*\(", "(", section)
    section = re.sub(r"(\d)\s*([A-Z])(?=\.|$|\()", r"\1 \2", section)
    return section.strip(" .")


def extract_sections(text: str) -> list[CitedSection]:
    """Return the LAMC / Gov. Code sections cited in ``text`` (de-duplicated, in order)."""
    found: list[CitedSection] = []
    seen: set[tuple[str, str]] = set()

    def add(code: str, raw: str) -> None:
        section = _normalise_section(raw)
        key = (code, section)
        if section and key not in seen:
            seen.add(key)
            found.append(CitedSection(code=code, section=section))

    for match in _LAMC_RE.finditer(text):
        add("LAMC", match.group(1))
    for match in _LAMC_OF_RE.finditer(text):
        add("LAMC", match.group(1))
    for match in _GOV_RE.finditer(text):
        add("Gov. Code", match.group(1))
    return found


def guess_project_type(text: str) -> str | None:
    """Guess the project type from the letter text (multi-family > duplex > ADU > single-family)."""
    for pattern, project_type in _PROJECT_TYPE_RULES:
        if pattern.search(text):
            return project_type
    return None


def split_items(text: str) -> list[tuple[int, str]]:
    """Split a letter into ``(item_no, text)`` pairs by its numbered items.

    An item starts at a line such as ``3. Dimension ...`` or ``Item 3) ...`` and continues until
    the next item start, a closing line (``Sincerely``, ``End of corrections``) or a form feed.
    Text before the first item (the header) is dropped.
    """
    items: list[tuple[int, list[str]]] = []
    current: list[str] | None = None
    for line in text.replace("\f", "\n\f\n").splitlines():
        if line == "\f" or _STOP_RE.match(line):
            current = None
            continue
        match = _ITEM_START_RE.match(line)
        if match:
            current = [match.group(2).strip()]
            items.append((int(match.group(1)), current))
            continue
        if current is not None and line.strip():
            current.append(line.strip())
    return [(number, " ".join(lines)) for number, lines in items]


def normalise_letter(letter: RawLetter) -> list[Item]:
    """Anonymise one letter and return its items with cited sections and a project-type guess."""
    clean = anonymise(letter.text)
    project_type = guess_project_type(clean)
    return [
        Item(
            letter_id=letter.letter_id,
            item_no=number,
            text=body,
            sections=extract_sections(body),
            project_type=project_type,
        )
        for number, body in split_items(clean)
    ]


def normalise_letters(letters: list[RawLetter]) -> list[Item]:
    """Normalise every letter (letters without numbered items contribute nothing)."""
    items: list[Item] = []
    for letter in letters:
        items.extend(normalise_letter(letter))
    return items
