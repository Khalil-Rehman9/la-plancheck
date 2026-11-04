import { describe, expect, it } from "vitest";

import { sampleReport } from "@/lib/__fixtures__/sample";
import {
  countByStatus,
  filterFindings,
  findingsForSheet,
  groupFindings,
  limitText,
  measuredText,
  missingFactKeys,
  missingFactLabels,
  presentStatuses,
  sheetRefPages,
  sortFindings,
} from "@/lib/findings";
import type { Finding } from "@/lib/plancheck";

const report = sampleReport;
const findings = report.findings;

describe("sortFindings", () => {
  it("orders fail, needs_info, pass, not_applicable, then rule id", () => {
    const ids = sortFindings(findings).map((f) => `${f.status}:${f.rule_id}`);
    expect(ids).toEqual([
      "fail:bmo.height.single_family",
      "fail:r1.side_yard",
      "needs_info:r1.rear_yard",
      "pass:bmo.rfa.r1",
      "pass:parking.single_family",
      "pass:r1.density",
      "pass:r1.front_yard",
      "pass:r1.lot_area",
      "not_applicable:adu.state_standards",
    ]);
  });

  it("does not mutate the input", () => {
    const before = findings.map((f) => f.finding_id);
    sortFindings(findings);
    expect(findings.map((f) => f.finding_id)).toEqual(before);
  });
});

describe("groupFindings / countByStatus", () => {
  it("groups the fixture's nine findings with every status key present", () => {
    const groups = groupFindings(findings);
    expect(Object.keys(groups).sort()).toEqual(["fail", "needs_info", "not_applicable", "pass"]);
    expect(groups.fail.map((f) => f.finding_id)).toEqual(["f-007", "f-004"]);
    expect(groups.needs_info.map((f) => f.finding_id)).toEqual(["f-005"]);
    expect(groups.pass).toHaveLength(5);
    expect(groups.not_applicable.map((f) => f.finding_id)).toEqual(["f-009"]);
  });

  it("counts match the fixture's stats and include zeros", () => {
    expect(countByStatus(findings)).toEqual(report.stats.findings);
    expect(countByStatus([])).toEqual({ fail: 0, needs_info: 0, pass: 0, not_applicable: 0 });
    expect(presentStatuses(findings)).toEqual(["fail", "needs_info", "pass", "not_applicable"]);
    expect(presentStatuses(findings.filter((f) => f.status === "pass"))).toEqual(["pass"]);
  });
});

describe("filterFindings / findingsForSheet", () => {
  it("filters by status and keeps the sort order", () => {
    expect(filterFindings(findings, "fail").map((f) => f.finding_id)).toEqual(["f-007", "f-004"]);
    expect(filterFindings(findings, "all")).toHaveLength(9);
    expect(filterFindings(findings, "needs_info")).toHaveLength(1);
  });

  it("selects the findings that reference a sheet", () => {
    // Page 3 (elevations) is referenced only by the height finding.
    expect(findingsForSheet(findings, 3).map((f) => f.finding_id)).toEqual(["f-007"]);
    // Page 2 (floor plans) carries no fact source in the fixture.
    expect(findingsForSheet(findings, 2)).toEqual([]);
    // Every finding reads something from the cover sheet.
    expect(findingsForSheet(findings, 0)).toHaveLength(9);
  });
});

describe("text helpers", () => {
  it("formats measured vs limit with the unit", () => {
    const height = findings.find((f) => f.finding_id === "f-007") as Finding;
    expect(measuredText(height)).toBe("34.5 ft");
    expect(limitText(height)).toBe("33 ft");
    const lot = findings.find((f) => f.finding_id === "f-001") as Finding;
    expect(measuredText(lot)).toBe("39,005.8 sq ft");
    expect(limitText(lot)).toBe("5,000 sq ft");
  });

  it("says 'not read' for a needs_info finding without a value and a dash otherwise", () => {
    const rear = findings.find((f) => f.finding_id === "f-005") as Finding;
    expect(measuredText(rear)).toBe("not read");
    const adu = findings.find((f) => f.finding_id === "f-009") as Finding;
    expect(measuredText(adu)).toBe("—");
    expect(limitText(adu)).toBe("—");
  });

  it("names the missing facts of a needs_info finding from its message", () => {
    const rear = findings.find((f) => f.finding_id === "f-005") as Finding;
    expect(missingFactKeys(rear, report.facts)).toEqual(["rear_setback_ft"]);
    expect(missingFactLabels(rear, report.facts)).toEqual(["Rear setback"]);
    expect(missingFactKeys(findings[0], report.facts)).toEqual([]);
  });

  it("falls back to the needs_info facts, then the primary key, when the message names none", () => {
    const base = findings.find((f) => f.finding_id === "f-005") as Finding;
    const vague = { ...base, message: "Insufficient information." };
    expect(missingFactKeys(vague, report.facts)).toEqual(["rear_setback_ft"]);
    expect(missingFactKeys(vague, [])).toEqual(["rear_setback_ft"]);
    expect(missingFactKeys({ ...vague, fact_keys: [] }, [])).toEqual([]);
  });

  it("lists distinct sheet-ref pages in first-seen order", () => {
    const height = findings.find((f) => f.finding_id === "f-007") as Finding;
    expect(sheetRefPages(height).map((p) => p.page_index)).toEqual([3, 0]);
    expect(sheetRefPages(height)[0].sheet_number).toBe("A-3");
  });
});
