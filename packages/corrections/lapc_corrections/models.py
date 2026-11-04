"""Pydantic v2 models for the curated corrections table and the API's trigger flags.

These are the interfaces pinned in ``docs/dev/PHASE2_CONTRACTS.md`` section 5. The YAML-facing
models (:class:`Correction`, :class:`CorrectionTable`) forbid unknown fields so that a typo in the
data file fails loudly at load time. :class:`Citation` is re-used from ``lapc_rules`` so a
correction cites the code exactly the way a rule does (LAMC / Gov. Code only).

Nothing in this module is a finding. A correction is "commonly cited for projects like this";
it never decides pass/fail and the API never maps one to a ``Finding``.
"""

from __future__ import annotations

from datetime import date
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from lapc_rules import Citation, ProjectType

Topic = Literal[
    "setbacks",
    "height",
    "floor_area",
    "lot_coverage",
    "parking",
    "open_space",
    "density",
    "hillside",
    "hpoz",
    "coastal",
    "specific_plan",
    "adu",
    "sb9",
    "general",
]
Frequency = Literal["very_common", "common", "occasional"]
Source = Literal["curated", "model"]
ReviewStatus = Literal["verified", "needs_verification"]

#: Every topic a correction may carry, in the order the data file groups them.
TOPICS: tuple[str, ...] = get_args(Topic)

#: Every project type a correction may apply to (from ``lapc_rules.ProjectType``).
PROJECT_TYPES: tuple[str, ...] = get_args(ProjectType)

#: Allowed ``triggered_by`` names (contract section 5). ``always`` means "for every project of the
#: listed project types"; the other names correspond to :meth:`TriggerFlags.active_triggers`.
TRIGGER_NAMES: tuple[str, ...] = (
    "height",
    "setbacks",
    "rfa",
    "lot_coverage",
    "parking",
    "open_space",
    "density",
    "hillside",
    "hcr",
    "hpoz",
    "historic_resource",
    "coastal",
    "specific_plan",
    "vhfhsz",
    "transit",
    "adu",
    "multi_family",
    "always",
)

#: Rank used for the deterministic ordering of :func:`lapc_corrections.predict.commonly_cited`.
FREQUENCY_RANK: dict[str, int] = {"very_common": 0, "common": 1, "occasional": 2}

#: ``lapc_rules`` finding categories (``RuleCategory``) -> correction topic. Categories without a
#: topic of their own map to the closest one (``lot`` -> ``density``, ``informational`` ->
#: ``general``); ``setback`` (singular, rules) becomes ``setbacks`` (plural, corrections).
CATEGORY_TO_TOPIC: dict[str, str] = {
    "lot": "density",
    "density": "density",
    "height": "height",
    "setback": "setbacks",
    "floor_area": "floor_area",
    "lot_coverage": "lot_coverage",
    "open_space": "open_space",
    "parking": "parking",
    "adu": "adu",
    "sb9": "sb9",
    "informational": "general",
}

#: Finding categories -> trigger flag name switched on when a finding in that category failed or
#: needs information. ``informational`` findings switch nothing on.
CATEGORY_TO_TRIGGER: dict[str, str] = {
    "lot": "density",
    "density": "density",
    "height": "height",
    "setback": "setbacks",
    "floor_area": "rfa",
    "lot_coverage": "lot_coverage",
    "open_space": "open_space",
    "parking": "parking",
    "adu": "adu",
    "sb9": "density",
}


class _YamlModel(BaseModel):
    """Base for models that are authored in YAML: unknown keys are rejected."""

    model_config = ConfigDict(extra="forbid")


class Correction(_YamlModel):
    """One commonly issued correction, paraphrased in plain English and cited to the code."""

    correction_id: str = Field(pattern=r"^[a-z0-9_.-]+$", description='e.g. "zon.height.datum".')
    topic: Topic
    text: str = Field(min_length=1, description="The correction as LADBS / Planning phrase it.")
    citation: Citation = Field(description="LAMC / Gov. Code citation, never a building code.")
    project_types: list[ProjectType] = Field(min_length=1)
    triggered_by: list[str] = Field(
        default_factory=list,
        description="Trigger flag names (TRIGGER_NAMES); empty or `always` = always eligible.",
    )
    frequency: Frequency
    source: Source
    review_status: ReviewStatus
    notes: str | None = None

    @field_validator("triggered_by")
    @classmethod
    def _known_triggers(cls, value: list[str]) -> list[str]:
        unknown = sorted(set(value) - set(TRIGGER_NAMES))
        if unknown:
            raise ValueError(f"unknown trigger name(s): {unknown}; allowed: {list(TRIGGER_NAMES)}")
        if len(set(value)) != len(value):
            raise ValueError("duplicate trigger names")
        return value

    @field_validator("project_types")
    @classmethod
    def _unique_project_types(cls, value: list[ProjectType]) -> list[ProjectType]:
        if len(set(value)) != len(value):
            raise ValueError("duplicate project types")
        return value

    @property
    def always(self) -> bool:
        """True when the row is eligible for every project of its project types."""
        return not self.triggered_by or "always" in self.triggered_by

    def applies_to(self, project_type: str | None) -> bool:
        """Return whether the row's ``project_types`` include ``project_type`` (``None`` = yes)."""
        return project_type is None or project_type in self.project_types

    def is_triggered(self, active: set[str]) -> bool:
        """Return whether the row is eligible given the set of active trigger names."""
        return self.always or any(name in active for name in self.triggered_by)


class CorrectionTable(_YamlModel):
    """A versioned, cited table of commonly issued corrections."""

    table_id: str
    version: str
    effective_date: date
    source_notes: str
    source_urls: dict[str, str] = Field(default_factory=dict)
    corrections: list[Correction] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> CorrectionTable:
        seen: set[str] = set()
        duplicates: list[str] = []
        for row in self.corrections:
            if row.correction_id in seen:
                duplicates.append(row.correction_id)
            seen.add(row.correction_id)
        if duplicates:
            raise ValueError(f"duplicate correction_id(s): {sorted(set(duplicates))}")
        return self

    def get(self, correction_id: str) -> Correction | None:
        """Return the row with ``correction_id`` or ``None``."""
        for row in self.corrections:
            if row.correction_id == correction_id:
                return row
        return None

    def by_topic(self) -> dict[str, list[Correction]]:
        """Group the rows by topic, in :data:`TOPICS` order (topics without rows are omitted)."""
        grouped: dict[str, list[Correction]] = {}
        for topic in TOPICS:
            rows = [row for row in self.corrections if row.topic == topic]
            if rows:
                grouped[topic] = rows
        return grouped

    def ids(self) -> list[str]:
        """Return every ``correction_id`` in table order."""
        return [row.correction_id for row in self.corrections]


class TriggerFlags(BaseModel):
    """What the API passes in: site overlays, project type and the finding categories at issue."""

    project_type: ProjectType | None = None
    hillside_area: bool = False
    hcr: bool = False
    hpoz: bool = False
    historic_resource: bool = False
    coastal_zone: bool = False
    specific_plan: bool = False
    vhfhsz: bool = False
    near_major_transit: bool | None = None
    adu_present: bool = False
    multi_family: bool = False
    finding_categories_failed: list[str] = Field(default_factory=list)
    finding_categories_needs_info: list[str] = Field(default_factory=list)

    def active_triggers(self) -> set[str]:
        """Return the trigger names switched on by these flags (never includes ``always``)."""
        active: set[str] = set()
        site_flags = {
            "hillside": self.hillside_area,
            "hcr": self.hcr,
            "hpoz": self.hpoz,
            "historic_resource": self.historic_resource,
            "coastal": self.coastal_zone,
            "specific_plan": self.specific_plan,
            "vhfhsz": self.vhfhsz,
            "transit": self.near_major_transit is True,
            "adu": self.adu_present or self.project_type == "adu",
            "multi_family": self.multi_family
            or self.project_type in ("duplex", "small_multifamily"),
        }
        active.update(name for name, on in site_flags.items() if on)
        for category in (*self.finding_categories_failed, *self.finding_categories_needs_info):
            trigger = CATEGORY_TO_TRIGGER.get(category)
            if trigger is not None:
                active.add(trigger)
        return active

    def topics_at_issue(self) -> set[str]:
        """Return the correction topics of the failed / needs_info finding categories."""
        return {
            CATEGORY_TO_TOPIC[c]
            for c in (*self.finding_categories_failed, *self.finding_categories_needs_info)
            if c in CATEGORY_TO_TOPIC
        }
