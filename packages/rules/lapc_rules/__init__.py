"""lapc_rules: versioned YAML rule packs + deterministic checks for City of LA residential zoning.

Phase 1 builds the development envelope for a zone on a site; Phase 2 (:mod:`lapc_rules.findings`)
runs the same rules against the facts a drawing set states and returns cited findings.

The LLM explains; this package decides. Every rule carries an LAMC / Gov. Code citation and a
``review_status`` so the developer can see which numbers have been verified against the code text.
Reports built on it are a pre-check, not an approval.
"""

from __future__ import annotations

from .envelope import (
    KEY_ORDER,
    adu_allowances,
    applicable_rules,
    build_envelope,
    run_check,
    sb9_eligibility,
    sb9_summary,
)
from .findings import (
    CHECK_FACT_KEYS,
    CHECK_UNITS,
    FACT_KEYS,
    FACT_SPECS,
    SEVERITY_BY_STATUS,
    CoordSpace,
    FactMethod,
    FactSpec,
    FactStatus,
    Finding,
    FindingStatus,
    ProjectType,
    Proposal,
    ProposalFact,
    Severity,
    SheetRef,
    fact_keys_for_rule,
    facts_for_checks,
    finding_from_check,
    primary_fact_key,
    run_checks,
)
from .loader import (
    DEFAULT_PACK_ID,
    RulePackError,
    default_pack,
    load_pack,
    load_packs,
    validate_pack,
)
from .models import (
    AppliesTo,
    CheckResult,
    Citation,
    Envelope,
    EnvelopeItem,
    ParsedZone,
    Rule,
    RulePack,
    SiteFacts,
    ZoneDef,
)
from .registry import UnknownCheckError, get_check, known_checks, register_check
from .zones import SUPPORTED_ZONE_CODES, parse_zone_string, zone_family

__all__ = [
    "CHECK_FACT_KEYS",
    "CHECK_UNITS",
    "DEFAULT_PACK_ID",
    "FACT_KEYS",
    "FACT_SPECS",
    "KEY_ORDER",
    "SEVERITY_BY_STATUS",
    "SUPPORTED_ZONE_CODES",
    "AppliesTo",
    "CheckResult",
    "Citation",
    "CoordSpace",
    "Envelope",
    "EnvelopeItem",
    "FactMethod",
    "FactSpec",
    "FactStatus",
    "Finding",
    "FindingStatus",
    "ParsedZone",
    "ProjectType",
    "Proposal",
    "ProposalFact",
    "Rule",
    "RulePack",
    "RulePackError",
    "Severity",
    "SheetRef",
    "SiteFacts",
    "UnknownCheckError",
    "ZoneDef",
    "adu_allowances",
    "applicable_rules",
    "build_envelope",
    "default_pack",
    "fact_keys_for_rule",
    "facts_for_checks",
    "finding_from_check",
    "get_check",
    "known_checks",
    "load_pack",
    "load_packs",
    "parse_zone_string",
    "primary_fact_key",
    "register_check",
    "run_check",
    "run_checks",
    "sb9_eligibility",
    "sb9_summary",
    "validate_pack",
    "zone_family",
]
