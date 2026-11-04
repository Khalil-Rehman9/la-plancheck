import { describe, expect, it } from "vitest";

import { sampleReport } from "@/lib/__fixtures__/sample";
import type { ReportFlag } from "@/lib/api";
import {
  envelopeDisplay,
  flagBuckets,
  flagDetail,
  headlineFlags,
  itemNumber,
  keyNumbers,
  shortFlagLabel,
  splitValueText,
  titleCaseAddress,
} from "@/lib/report-summary";

describe("splitValueText", () => {
  it("splits a parenthetical qualifier", () => {
    expect(splitValueText("33 ft (28 ft where roof slope < 25%)")).toEqual({
      primary: "33 ft",
      rest: "28 ft where roof slope < 25%",
    });
  });
  it("splits on a semicolon", () => {
    expect(splitValueText("20 ft; prevailing setback may govern")).toEqual({
      primary: "20 ft",
      rest: "prevailing setback may govern",
    });
  });
  it("keeps text without a separator whole", () => {
    expect(splitValueText("0.45 x lot area")).toEqual({ primary: "0.45 x lot area", rest: null });
  });
  it("uses the earliest separator", () => {
    expect(splitValueText("5 ft (min); plus 1 ft per story")).toEqual({
      primary: "5 ft",
      rest: "min); plus 1 ft per story",
    });
  });
});

describe("itemNumber", () => {
  it("returns finite numbers only", () => {
    expect(itemNumber({ value: 33 })).toBe(33);
    expect(itemNumber({ value: "33" })).toBeNull();
    expect(itemNumber({ value: null })).toBeNull();
    expect(itemNumber(null)).toBeNull();
  });
});

describe("keyNumbers", () => {
  const tiles = keyNumbers(sampleReport.feasibility);
  it("starts with the lot area and never exceeds six tiles", () => {
    expect(tiles[0]).toMatchObject({ key: "lot_area", label: "Lot area" });
    expect(tiles.length).toBeLessThanOrEqual(6);
  });
  it("includes height, floor area, setbacks, parking and ADU when the envelope has them", () => {
    const keys = tiles.map((t) => t.key);
    for (const expected of ["max_height", "max_floor_area", "setbacks", "parking", "adu"]) {
      expect(keys).toContain(expected);
    }
  });
  it("formats the setback tile as front · side · rear", () => {
    const setbacks = tiles.find((t) => t.key === "setbacks");
    expect(setbacks?.value).toMatch(/^[\d.,]+ · [\d.,]+ · [\d.,]+ ft$/);
    expect(setbacks?.detail).toBe("front · side · rear");
  });
  it("carries the citation and review status of the rule", () => {
    const height = tiles.find((t) => t.key === "max_height");
    expect(height?.citation?.code).toBe("LAMC");
    expect(typeof height?.unverified).toBe("boolean");
  });
  it("copes with an empty envelope", () => {
    const tilesForEmpty = keyNumbers({
      parcel: sampleReport.feasibility.parcel,
      envelope: { ...sampleReport.feasibility.envelope, items: [] },
    });
    expect(tilesForEmpty.map((t) => t.key)).toEqual(["lot_area"]);
  });
});

function flag(partial: Partial<ReportFlag> & Pick<ReportFlag, "key" | "status">): ReportFlag {
  return {
    label: partial.key,
    severity: "info",
    explanation: "",
    impact: "",
    source_dataset: null,
    attributes: {},
    citation: null,
    ...partial,
  };
}

describe("flagBuckets", () => {
  const flags = [
    flag({ key: "hpoz", status: "yes", severity: "caution", label: "HPOZ" }),
    flag({ key: "vhfhsz", status: "yes", severity: "blocker", label: "Fire" }),
    flag({ key: "community_plan_area", status: "yes" }),
    flag({ key: "coastal_zone", status: "no" }),
    flag({ key: "liquefaction", status: "unknown" }),
    flag({ key: "sb9", status: "no" }),
    flag({ key: "adu", status: "yes" }),
  ];
  const buckets = flagBuckets(flags);
  it("keeps context flags out of the overlay groups", () => {
    expect(buckets.applies.map((f) => f.key)).toEqual(["vhfhsz", "hpoz"]);
    expect(buckets.context.map((f) => f.key)).toEqual(["community_plan_area", "adu"]);
    expect(buckets.absent.map((f) => f.key)).toEqual(["coastal_zone"]);
    expect(buckets.unknown.map((f) => f.key)).toEqual(["liquefaction"]);
  });
  it("names only the serious overlays in the headline", () => {
    expect(headlineFlags(flags).map((f) => f.key)).toEqual(["vhfhsz", "hpoz"]);
  });
});

describe("flagDetail and shortFlagLabel", () => {
  it("picks a name attribute when present", () => {
    expect(flagDetail({ attributes: { HPOZ_NAME: "Windsor Square" } })).toBe("Windsor Square");
    expect(flagDetail({ attributes: { CD: 4 } })).toBe("4");
    expect(flagDetail({ attributes: { OBJECTID: 12 } })).toBeNull();
  });
  it("drops a trailing parenthetical from long labels", () => {
    expect(shortFlagLabel("Historic Preservation Overlay Zone (HPOZ)")).toBe(
      "Historic Preservation Overlay Zone",
    );
    expect(shortFlagLabel("Oil field area")).toBe("Oil field area");
  });
});

describe("envelopeDisplay", () => {
  it("shows numeric rules as number + unit with the wording as qualifier", () => {
    expect(
      envelopeDisplay({ value: 17552.61, unit: "sq ft", value_text: "0.45 x 39,005.8 sq ft = 17,552.61 sq ft" }),
    ).toEqual({ primary: "17,553 sq ft", qualifier: "0.45 × 39,005.8 sq ft = 17,552.61 sq ft" });
    expect(
      envelopeDisplay({ value: 33, unit: "ft", value_text: "33 ft (28 ft where roof slope < 25%)" }),
    ).toEqual({ primary: "33 ft", qualifier: "28 ft where roof slope < 25%" });
    expect(
      envelopeDisplay({ value: 2, unit: "spaces", value_text: "2 covered spaces per single-family dwelling" }),
    ).toEqual({ primary: "2 spaces", qualifier: "covered spaces per single-family dwelling" });
  });
  it("singularises count units and drops a qualifier equal to the value", () => {
    expect(envelopeDisplay({ value: 1, unit: "units", value_text: "1 unit(s)" })).toEqual({
      primary: "1 unit",
      qualifier: null,
    });
    expect(envelopeDisplay({ value: 15, unit: "ft", value_text: "15 ft" })).toEqual({
      primary: "15 ft",
      qualifier: null,
    });
  });
  it("keeps the whole wording when the number is part of an expression", () => {
    expect(
      envelopeDisplay({ value: 5000, unit: "sq ft", value_text: "5,000 sq ft of lot area per unit" }),
    ).toEqual({ primary: "5,000 sq ft", qualifier: "5,000 sq ft of lot area per unit" });
    expect(envelopeDisplay({ value: 0.45, unit: "FAR", value_text: "0.45 x lot area" })).toEqual({
      primary: "0.45 FAR",
      qualifier: "0.45 × lot area",
    });
    expect(
      envelopeDisplay({ value: 1, unit: "units", value_text: "1 unit(s) (capped at 1 unit(s)) - one dwelling" }),
    ).toEqual({ primary: "1 unit", qualifier: "capped at 1 unit(s) · one dwelling" });
  });
  it("splits text-only rules on the first separator", () => {
    expect(envelopeDisplay({ value: null, unit: null, value_text: "0.45 x lot area; verify" })).toEqual({
      primary: "0.45 × lot area",
      qualifier: "verify",
    });
  });
});

describe("titleCaseAddress", () => {
  it("title-cases an all-caps address and keeps directions and the state", () => {
    expect(titleCaseAddress("605 S IRVING BLVD LOS ANGELES CA 90005")).toBe(
      "605 S Irving Blvd Los Angeles CA 90005",
    );
    expect(titleCaseAddress("2509 OCEAN FRONT WALK, VENICE, CA, 90291")).toBe(
      "2509 Ocean Front Walk, Venice, CA, 90291",
    );
  });
  it("leaves mixed-case input alone", () => {
    expect(titleCaseAddress("605 S Irving Blvd, Los Angeles, CA 90005")).toBe(
      "605 S Irving Blvd, Los Angeles, CA 90005",
    );
  });
});
