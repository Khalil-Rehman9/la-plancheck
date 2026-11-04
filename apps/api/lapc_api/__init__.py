"""``lapc_api``: FastAPI backend for la-plancheck site feasibility pre-checks.

The LLM extracts and explains; deterministic code decides. The API assembles a
:class:`~lapc_api.schemas.FeasibilityReport` from ``lapc_geo`` (parcel, zoning, overlays) and
``lapc_rules`` (envelope, SB 9, ADU), then asks the summary writer for a plain-English summary.
Every report says "pre-check, not approval".
"""

from __future__ import annotations

__version__ = "0.1.0"
