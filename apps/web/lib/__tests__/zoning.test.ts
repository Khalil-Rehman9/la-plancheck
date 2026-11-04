import { describe, expect, it } from "vitest";

import type { EnvelopeItem, ReportFlag, ReportZoning } from "@/lib/api";
import {
  citationLabel,
  envelopeCategory,
  formatFraction,
  formatNumber,
  formatSqft,
  formatZone,
  groupEnvelope,
  groupFlags,
  isApnLike,
  normalizeApn,
  parseZoneString,
  reportFilename,
  sb9Label,
  severityClass,
  statusLabel,
} from "@/lib/zoning";

describe("parseZoneString", () => {
  it.each([
    ["R1-1", { zoneClass: "R1", heightDistrict: "1", qualifiers: [], overlays: [] }],
    ["RS-1", { zoneClass: "RS", heightDistrict: "1", qualifiers: [], overlays: [] }],
    ["RE15-1-H", { zoneClass: "RE15", heightDistrict: "1", qualifiers: [], overlays: ["H"] }],
    ["RD1.5-1", { zoneClass: "RD1.5", heightDistrict: "1", qualifiers: [], overlays: [] }],
    ["R2-1VL", { zoneClass: "R2", heightDistrict: "1VL", qualifiers: [], overlays: [] }],
    ["R3-1-O", { zoneClass: "R3", heightDistrict: "1", qualifiers: [], overlays: ["O"] }],
    ["[Q]R3-1-CDO", { zoneClass: "R3", heightDistrict: "1", qualifiers: ["Q"], overlays: ["CDO"] }],
    ["(T)(Q)R4-2", { zoneClass: "R4", heightDistrict: "2", qualifiers: ["T", "Q"], overlays: [] }],
    ["R1-1-HCR", { zoneClass: "R1", heightDistrict: "1", qualifiers: [], overlays: ["HCR"] }],
    ["R1V2-1-RIO", { zoneClass: "R1V2", heightDistrict: "1", qualifiers: [], overlays: ["RIO"] }],
    ["RE40-1-H", { zoneClass: "RE40", heightDistrict: "1", qualifiers: [], overlays: ["H"] }],
    ["R1-1D", { zoneClass: "R1", heightDistrict: "1", qualifiers: ["D"], overlays: [] }],
    ["R1F1-1", { zoneClass: "R1F1", heightDistrict: "1", qualifiers: [], overlays: [] }],
    ["R1-1XL", { zoneClass: "R1", heightDistrict: "1XL", qualifiers: [], overlays: [] }],
    ["RD1.5-1-O", { zoneClass: "RD1.5", heightDistrict: "1", qualifiers: [], overlays: ["O"] }],
  ])("parses %s", (raw, expected) => {
    expect(parseZoneString(raw)).toEqual(expected);
  });

  it("does not throw on unknown strings", () => {
    expect(parseZoneString("PF")).toEqual({
      zoneClass: "PF",
      heightDistrict: null,
      qualifiers: [],
      overlays: [],
    });
    expect(parseZoneString("")).toEqual({
      zoneClass: "",
      heightDistrict: null,
      qualifiers: [],
      overlays: [],
    });
  });

  it("treats a non height-district second token as an overlay", () => {
    expect(parseZoneString("OS-HCR")).toEqual({
      zoneClass: "OS",
      heightDistrict: null,
      qualifiers: [],
      overlays: ["HCR"],
    });
  });
});

describe("formatZone", () => {
  it("orders chips qualifiers, class, height district, overlays", () => {
    const chips = formatZone("[Q]R3-1-CDO");
    expect(chips.map((c) => [c.kind, c.text])).toEqual([
      ["qualifier", "[Q]"],
      ["class", "R3"],
      ["height", "HD 1"],
      ["overlay", "CDO"],
    ]);
    expect(chips[3].title).toMatch(/Community Design Overlay/);
  });

  it("uses the API zoning fields and description when given the zoning section", () => {
    const zoning: ReportZoning = {
      zone_string: "(T)(Q)R4-2",
      zone_class: "R4",
      zone_family: "R4",
      height_district: "2",
      qualifiers: ["Q", "T"],
      overlays: [],
      split_zoning: false,
      zones: [{ zone_string: "(T)(Q)R4-2", area_fraction: 1 }],
      zone_description: "R4 Multiple Dwelling Zone (LAMC 12.11)",
      is_residential: true,
    };
    const chips = formatZone(zoning);
    expect(chips.map((c) => c.text)).toEqual(["[Q]", "(T)", "R4", "HD 2"]);
    expect(chips.find((c) => c.kind === "class")?.title).toBe(
      "R4 Multiple Dwelling Zone (LAMC 12.11)",
    );
  });

  it("falls back to generic titles for unknown codes", () => {
    const chips = formatZone("R1-1-ZZZ");
    expect(chips.at(-1)?.title).toMatch(/ZZZ/);
  });
});

function flag(partial: Partial<ReportFlag> & Pick<ReportFlag, "key" | "status" | "severity">) {
  return {
    label: partial.key,
    explanation: "",
    impact: "",
    source_dataset: partial.key,
    attributes: {},
    citation: null,
    ...partial,
  } satisfies ReportFlag;
}

describe("groupFlags", () => {
  it("groups by status and sorts blockers first then by label", () => {
    const grouped = groupFlags([
      flag({ key: "hpoz", label: "HPOZ", status: "yes", severity: "caution" }),
      flag({ key: "vhfhsz", label: "Very High Fire", status: "yes", severity: "blocker" }),
      flag({ key: "coastal_zone", label: "Coastal Zone", status: "no", severity: "info" }),
      flag({ key: "liquefaction", label: "Liquefaction", status: "unknown", severity: "caution" }),
      flag({ key: "alquist_priolo", label: "Alquist-Priolo", status: "yes", severity: "blocker" }),
    ]);
    expect(grouped.yes.map((f) => f.key)).toEqual(["alquist_priolo", "vhfhsz", "hpoz"]);
    expect(grouped.unknown.map((f) => f.key)).toEqual(["liquefaction"]);
    expect(grouped.no.map((f) => f.key)).toEqual(["coastal_zone"]);
  });

  it("returns empty arrays for every status when there are no flags", () => {
    expect(groupFlags([])).toEqual({ yes: [], unknown: [], no: [] });
  });
});

describe("severityClass / labels", () => {
  it("colours blocker red, caution amber, info slate", () => {
    expect(severityClass("blocker")).toMatch(/red/);
    expect(severityClass("caution")).toMatch(/amber/);
    expect(severityClass("info")).toMatch(/slate/);
    expect(severityClass("blocker", "dot")).toBe("bg-red-500");
    expect(severityClass("caution", "border")).toBe("border-l-amber-500");
  });

  it("labels statuses and SB 9 eligibility", () => {
    expect(statusLabel("yes")).toBe("Applies");
    expect(statusLabel("unknown")).toBe("Unknown");
    expect(sb9Label("conditional")).toBe("Conditionally eligible");
    expect(sb9Label("not_applicable")).toBe("Not applicable");
  });
});

function item(key: string, label = key): EnvelopeItem {
  return {
    key,
    label,
    value: 1,
    unit: null,
    value_text: "1",
    rule_id: `rule.${key}`,
    citation: { code: "LAMC", section: "12.21", title: null, url: null },
    conditions: null,
    notes: null,
    review_status: "verified",
  };
}

describe("groupEnvelope", () => {
  it("groups by category in a fixed order and omits empty categories", () => {
    const groups = groupEnvelope([
      item("adu_max_sqft"),
      item("front_setback_ft"),
      item("max_height_ft"),
      item("min_lot_area_sqft"),
      item("rear_setback_ft"),
      item("parking_spaces"),
      item("max_rfa_sqft"),
      item("max_density_units"),
    ]);
    expect(groups.map((g) => g.category)).toEqual([
      "Lot",
      "Density",
      "Height",
      "Setbacks",
      "Floor area & coverage",
      "Open space & parking",
      "ADU / JADU",
    ]);
    expect(groups[3].items.map((i) => i.key)).toEqual(["front_setback_ft", "rear_setback_ft"]);
  });

  it("puts the engine's text-only rows under Informational, after the numeric groups", () => {
    expect(envelopeCategory("hcr_regulations")).toBe("Informational");
    expect(envelopeCategory("ab2097_parking")).toBe("Informational");
    const groups = groupEnvelope([item("ab2097_parking"), item("adu_max_sqft"), item("mystery")]);
    expect(groups.map((g) => g.category)).toEqual(["ADU / JADU", "Informational", "Other"]);
  });

  it("classifies unknown keys by keyword, defaulting to Other", () => {
    expect(envelopeCategory("max_height_hillside_ft")).toBe("Height");
    expect(envelopeCategory("side_yard_ft")).toBe("Setbacks");
    expect(envelopeCategory("jadu_parking")).toBe("ADU / JADU");
    expect(envelopeCategory("mystery")).toBe("Other");
    expect(groupEnvelope([item("mystery")])).toEqual([
      { category: "Other", items: [item("mystery")] },
    ]);
  });
});

describe("formatting helpers", () => {
  it("formats numbers, areas and fractions", () => {
    expect(formatNumber(7500)).toBe("7,500");
    expect(formatNumber(33.333, 1)).toBe("33.3");
    expect(formatNumber(null)).toBe("—");
    expect(formatSqft(7500)).toBe("7,500 sq ft");
    expect(formatFraction(0.624)).toBe("62%");
  });

  it("labels citations", () => {
    expect(citationLabel({ code: "LAMC", section: "12.21.1 A.1", title: null, url: null })).toBe(
      "LAMC 12.21.1 A.1",
    );
  });

  it("recognises and normalises APNs", () => {
    expect(isApnLike("5077-019-003")).toBe(true);
    expect(isApnLike("5077019003")).toBe(true);
    expect(isApnLike("5077 019 003")).toBe(true);
    expect(isApnLike("605 S Irving Blvd")).toBe(false);
    expect(normalizeApn("5077019003")).toBe("5077-019-003");
    expect(normalizeApn(" 5077 019 003 ")).toBe("5077-019-003");
    expect(normalizeApn("not an apn")).toBeNull();
  });

  it("builds a safe report file name", () => {
    expect(
      reportFilename({ report_id: "abc", parcel: { apn: "5503-016-001" } as never }),
    ).toBe("la-plancheck-5503-016-001.json");
  });
});
