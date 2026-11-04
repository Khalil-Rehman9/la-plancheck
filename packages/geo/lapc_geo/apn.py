"""Assessor parcel number helpers.

LA County APNs are ten digits grouped ``BBBB-PPP-LLL`` (map book, page, parcel); the AIN is the
same ten digits without separators.
"""

from __future__ import annotations

import re

_DIGITS = re.compile(r"\D+")


def normalize_apn(value: str) -> str:
    """Return the canonical ``5077-019-003`` form of an APN/AIN written in any common style.

    Accepts ``5077-019-003``, ``5077019003`` and ``5077 019 003`` (and mixtures). Raises
    ``ValueError`` when the input does not contain exactly ten digits.
    """
    digits = _DIGITS.sub("", value or "")
    if len(digits) != 10:
        raise ValueError(f"APN must contain exactly 10 digits, got {value!r}")
    return f"{digits[:4]}-{digits[4:7]}-{digits[7:]}"


def apn_to_ain(value: str) -> str:
    """Return the 10-digit AIN for any accepted APN form."""
    return normalize_apn(value).replace("-", "")


def is_apn_like(value: str) -> bool:
    """True when ``value`` looks like an APN/AIN (ten digits with optional separators)."""
    try:
        normalize_apn(value)
    except ValueError:
        return False
    return True
