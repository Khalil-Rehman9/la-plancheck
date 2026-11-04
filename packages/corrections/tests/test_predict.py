"""Tests for ``commonly_cited``, ``model_predictions`` and ``merge``."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from lapc_corrections import (
    CATEGORY_TO_TRIGGER,
    FREQUENCY_RANK,
    CorrectionTable,
    TriggerFlags,
    commonly_cited,
    merge,
    model_predictions,
)
from lapc_corrections.predict import eligible
from lapc_corrections.training import FrequencyModel, features_for_flags

ALL_CATEGORIES = [
    "lot",
    "density",
    "height",
    "setback",
    "floor_area",
    "lot_coverage",
    "open_space",
    "parking",
    "adu",
    "sb9",
    "informational",
]


def _everything(project_type: str | None = None) -> TriggerFlags:
    return TriggerFlags(
        project_type=project_type,
        hillside_area=True,
        hcr=True,
        hpoz=True,
        historic_resource=True,
        coastal_zone=True,
        specific_plan=True,
        vhfhsz=True,
        near_major_transit=True,
        adu_present=True,
        multi_family=True,
        finding_categories_failed=ALL_CATEGORIES,
        finding_categories_needs_info=[],
    )


def test_ordering_by_frequency_rank(table: CorrectionTable) -> None:
    rows = commonly_cited(_everything(), table, limit=1000)
    ranks = [FREQUENCY_RANK[r.frequency] for r in rows]
    assert ranks == sorted(ranks)
    assert rows[0].frequency == "very_common"
    assert rows[-1].frequency == "occasional"


def test_everything_on_with_no_project_type_returns_whole_table(table: CorrectionTable) -> None:
    rows = commonly_cited(_everything(), table, limit=1000)
    assert sorted(r.correction_id for r in rows) == sorted(table.ids())


def test_topic_boost_from_failed_categories(table: CorrectionTable) -> None:
    flags = TriggerFlags(
        project_type="single_family", hpoz=True, finding_categories_failed=["height"]
    )
    rows = commonly_cited(flags, table, limit=1000)
    common = [r for r in rows if r.frequency == "common"]
    matched = [r.topic == "height" for r in common]
    # Within the same frequency, height rows come before the rest (True block then False block) ...
    assert True in matched and False in matched
    assert matched == sorted(matched, reverse=True)
    # ... and within each block the ids are sorted.
    ids_height = [r.correction_id for r in common if r.topic == "height"]
    ids_other = [r.correction_id for r in common if r.topic != "height"]
    assert ids_height == sorted(ids_height)
    assert ids_other == sorted(ids_other)
    assert "zon.hpoz.coa" in ids_other


def test_setback_category_maps_to_setbacks_topic(table: CorrectionTable) -> None:
    flags = TriggerFlags(project_type="single_family", finding_categories_needs_info=["setback"])
    rows = commonly_cited(flags, table, limit=1000)
    assert "zon.setback.dimension" in [r.correction_id for r in rows]
    common = [r for r in rows if r.frequency == "common"]
    assert common[0].topic == "setbacks"


def test_project_type_filtering(table: CorrectionTable) -> None:
    flags = TriggerFlags(project_type="adu", finding_categories_failed=["floor_area"])
    rows = commonly_cited(flags, table, limit=1000)
    assert rows
    for row in rows:
        assert "adu" in row.project_types, row.correction_id
    assert "zon.rfa.table" not in [r.correction_id for r in rows]  # single_family only


def test_project_type_none_keeps_every_project_type(table: CorrectionTable) -> None:
    flags = TriggerFlags(project_type=None, finding_categories_failed=["floor_area"])
    ids = [r.correction_id for r in commonly_cited(flags, table, limit=1000)]
    assert "zon.rfa.table" in ids
    assert "zon.far.multi_family" in ids


def test_always_rows_without_any_trigger(table: CorrectionTable) -> None:
    flags = TriggerFlags(project_type="single_family")
    rows = commonly_cited(flags, table, limit=1000)
    assert rows
    assert all(r.always for r in rows)
    ids = {r.correction_id for r in rows}
    assert {"zon.general.zoning_info", "zon.general.site_plan"} <= ids
    assert "zon.height.datum" not in ids


def test_always_rows_still_respect_project_types(table: CorrectionTable) -> None:
    # project_type="adu" switches the `adu` trigger on by itself; everything else is `always`.
    rows = commonly_cited(TriggerFlags(project_type="adu"), table, limit=1000)
    assert all("adu" in r.project_types for r in rows)
    assert all(r.always or r.topic == "adu" for r in rows)
    assert "zon.adu.setbacks" in [r.correction_id for r in rows]
    assert "zon.general.legal_lot" in [r.correction_id for r in rows]


def test_limit(table: CorrectionTable) -> None:
    flags = _everything("single_family")
    assert len(commonly_cited(flags, table, limit=3)) == 3
    assert commonly_cited(flags, table, limit=0) == []
    assert len(commonly_cited(flags, table)) == 12
    assert len(commonly_cited(flags, table, limit=10_000)) == len(eligible(flags, table))
    with pytest.raises(ValueError):
        commonly_cited(flags, table, limit=-1)


def test_determinism_independent_of_table_order(table: CorrectionTable) -> None:
    flags = _everything("duplex")
    first = [r.correction_id for r in commonly_cited(flags, table)]
    assert first == [r.correction_id for r in commonly_cited(flags, table)]
    shuffled_rows = list(table.corrections)
    random.Random(7).shuffle(shuffled_rows)
    shuffled = table.model_copy(update={"corrections": shuffled_rows})
    assert [r.correction_id for r in commonly_cited(flags, shuffled)] == first


def test_hpoz_flag_pulls_hpoz_rows(table: CorrectionTable) -> None:
    on = commonly_cited(TriggerFlags(project_type="single_family", hpoz=True), table, limit=1000)
    off = commonly_cited(TriggerFlags(project_type="single_family", hpoz=False), table, limit=1000)
    assert "zon.hpoz.coa" in [r.correction_id for r in on]
    assert "zon.hpoz.coa" not in [r.correction_id for r in off]
    assert {r.topic for r in on if not r.always} == {"hpoz"}


def test_verification_example_from_the_assignment(table: CorrectionTable) -> None:
    flags = TriggerFlags(
        project_type="single_family",
        hillside_area=False,
        hcr=False,
        hpoz=True,
        historic_resource=False,
        coastal_zone=False,
        specific_plan=False,
        vhfhsz=False,
        near_major_transit=None,
        adu_present=False,
        multi_family=False,
        finding_categories_failed=["height", "setback"],
        finding_categories_needs_info=[],
    )
    ids = [r.correction_id for r in commonly_cited(flags, table)]
    assert ids == [
        "zon.general.site_plan",
        "zon.general.zoning_info",
        "zon.height.datum",
        "zon.height.envelope_encroachment",
        "zon.height.flat_vs_sloped",
        "zon.setback.accessory_bldg",
        "zon.setback.dimension",
        "zon.setback.prevailing_front",
        "zon.setback.projections",
        "zon.hpoz.coa",
        "zon.hpoz.contributing",
        "zon.hpoz.preservation_plan",
    ]


def test_overlay_flags_pull_their_rows(table: CorrectionTable) -> None:
    cases = {
        "coastal_zone": "zon.coastal.cdp",
        "specific_plan": "zon.specific_plan.project_permit",
        "hillside_area": "zon.hillside.slope_analysis",
        "hcr": "zon.hillside.hcr",
        "vhfhsz": "zon.hillside.vhfhsz",
        "adu_present": "zon.adu.setbacks",
    }
    for flag, correction_id in cases.items():
        flags = TriggerFlags(project_type="single_family", **{flag: True})
        ids = [r.correction_id for r in commonly_cited(flags, table, limit=1000)]
        assert correction_id in ids, flag
        off = TriggerFlags(project_type="single_family")
        assert correction_id not in [
            r.correction_id for r in commonly_cited(off, table, limit=1000)
        ]


def test_transit_flag_and_none(table: CorrectionTable) -> None:
    on = TriggerFlags(project_type="single_family", near_major_transit=True)
    unknown = TriggerFlags(project_type="single_family", near_major_transit=None)
    assert "zon.parking.ab2097" in [r.correction_id for r in commonly_cited(on, table, limit=1000)]
    assert "zon.parking.ab2097" not in [
        r.correction_id for r in commonly_cited(unknown, table, limit=1000)
    ]


def test_multi_family_trigger_derived_from_project_type(table: CorrectionTable) -> None:
    ids = [
        r.correction_id
        for r in commonly_cited(TriggerFlags(project_type="duplex"), table, limit=1000)
    ]
    assert "zon.density.lot_area_per_unit" in ids
    assert "zon.general.passageways" in ids
    single = [
        r.correction_id
        for r in commonly_cited(TriggerFlags(project_type="single_family"), table, limit=1000)
    ]
    assert "zon.general.passageways" not in single


def test_category_to_trigger_mapping() -> None:
    flags = TriggerFlags(finding_categories_failed=["lot", "sb9", "informational"])
    assert flags.active_triggers() == {"density"}
    assert CATEGORY_TO_TRIGGER["floor_area"] == "rfa"
    assert "informational" not in CATEGORY_TO_TRIGGER
    assert TriggerFlags(finding_categories_needs_info=["informational"]).topics_at_issue() == {
        "general"
    }


def test_needs_info_categories_count_as_triggers(table: CorrectionTable) -> None:
    flags = TriggerFlags(project_type="single_family", finding_categories_needs_info=["parking"])
    ids = [r.correction_id for r in commonly_cited(flags, table, limit=1000)]
    assert "zon.parking.count" in ids
    assert "zon.parking.stall_dimensions" in ids


# --------------------------------------------------------------------------- merge


def test_merge_deduplicates_by_id_curated_first(table: CorrectionTable) -> None:
    a = table.get("zon.height.datum")
    b = table.get("zon.setback.dimension")
    c = table.get("zon.parking.count")
    b_model = b.model_copy(update={"source": "model"})
    c_model = c.model_copy(update={"source": "model"})
    merged = merge([a, b], [b_model, c_model], limit=12)
    assert [r.correction_id for r in merged] == [
        "zon.height.datum",
        "zon.setback.dimension",
        "zon.parking.count",
    ]
    assert merged[1].source == "curated"
    assert merged[2].source == "model"
    assert len(merge([a, b], [b_model, c_model], limit=2)) == 2
    assert merge([], [], limit=5) == []


# --------------------------------------------------------------------------- model predictions


def _saved_model(path: Path) -> Path:
    examples = [
        (
            frozenset({"ptype:single_family", "trig:hpoz", "topic:height"}),
            frozenset({"zon.hpoz.coa", "zon.height.datum", "zon.general.zoning_info"}),
        ),
        (
            frozenset({"ptype:single_family", "trig:hpoz"}),
            frozenset({"zon.hpoz.coa", "zon.hpoz.contributing"}),
        ),
        (
            frozenset({"ptype:adu", "trig:adu"}),
            frozenset({"zon.adu.setbacks", "zon.adu.by_right_800", "zon.not.in.table"}),
        ),
    ]
    return FrequencyModel().fit(examples).save(path / "model.json")


def test_model_predictions_from_saved_frequency_model(
    tmp_path: Path, table: CorrectionTable
) -> None:
    model_path = _saved_model(tmp_path)
    flags = TriggerFlags(project_type="single_family", hpoz=True)
    rows = model_predictions(flags, model_path, table, limit=5)
    assert rows
    assert all(r.source == "model" for r in rows)
    assert all(r.notes.startswith("model probability ") for r in rows)
    ids = [r.correction_id for r in rows]
    assert ids[0] == "zon.hpoz.coa"
    assert "zon.not.in.table" not in ids  # unknown ids are never invented
    assert "zon.adu.setbacks" not in ids  # project_types filter still applies
    probabilities = [float(r.notes.split()[-1]) for r in rows]
    assert probabilities == sorted(probabilities, reverse=True)
    assert len(rows) <= 5


def test_model_predictions_min_probability_and_merge(
    tmp_path: Path, table: CorrectionTable
) -> None:
    model_path = _saved_model(tmp_path)
    flags = TriggerFlags(project_type="single_family", hpoz=True)
    strict = model_predictions(flags, model_path, table, min_probability=0.99)
    assert strict == []
    model_rows = model_predictions(flags, model_path, table, limit=3)
    curated = commonly_cited(flags, table, limit=3)
    merged = merge(curated, model_rows, limit=12)
    assert len({r.correction_id for r in merged}) == len(merged)
    assert merged[:3] == curated
    assert "zon.hpoz.coa" in {r.correction_id for r in merged}


def test_features_for_flags_vocabulary() -> None:
    flags = TriggerFlags(
        project_type="duplex", coastal_zone=True, finding_categories_failed=["setback"]
    )
    features = features_for_flags(flags)
    assert {"ptype:duplex", "trig:coastal", "trig:multi_family", "trig:setbacks"} <= features
    assert "topic:setbacks" in features
