import { describe, expect, it } from "vitest";

import { sampleReport } from "@/lib/__fixtures__/sample";
import {
  countMarkupsByPage,
  isHighlighted,
  markupColor,
  markupsForPage,
  markupStyle,
  pageForFinding,
  pageWithMostMarkups,
  round2,
  sheetScale,
  toViewport,
} from "@/lib/markups";
import type { Markup } from "@/lib/plancheck";

const report = sampleReport;

const bbox = (coords: number[], coord_space: Markup["coord_space"] = "pdf_points"): Markup => ({
  id: "m-x",
  page_index: 0,
  kind: "bbox",
  coords,
  coord_space,
  color: "#dc2626",
  label: "x",
  finding_id: "f-001",
  fact_key: "lot_area_sqft",
  status: "fail",
});

const polyline = (coords: number[][], coord_space: Markup["coord_space"] = "pdf_points"): Markup => ({
  id: "m-p",
  page_index: 1,
  kind: "polyline",
  coords,
  coord_space,
  color: "#2563eb",
  label: "Property line (site plan)",
  finding_id: null,
  fact_key: "lot_area_sqft",
  status: "fact",
});

describe("toViewport: bbox", () => {
  it("scales a pdf_points bbox onto a page rendered at 2x", () => {
    // 792 x 612 pt sheet rendered at 1584 x 1224 px: every coordinate doubles.
    const shape = toViewport(bbox([72, 520, 310, 534]), { width: 792, height: 612 }, 1584, 1224);
    expect(shape).toEqual({ kind: "bbox", x: 144, y: 1040, width: 476, height: 28 });
  });

  it("scales a raster_px bbox with different x and y factors", () => {
    // 1600 x 1000 px sheet rendered at 800 x 400 px: x halves, y is multiplied by 0.4.
    const shape = toViewport(
      bbox([100, 200, 300, 450], "raster_px"),
      { width: 1600, height: 1000 },
      800,
      400,
    );
    expect(shape).toEqual({ kind: "bbox", x: 50, y: 80, width: 100, height: 100 });
  });

  it("normalises a bbox whose corners arrive in reverse order", () => {
    const shape = toViewport(bbox([310, 534, 72, 520]), { width: 792, height: 612 }, 792, 612);
    expect(shape).toEqual({ kind: "bbox", x: 72, y: 520, width: 238, height: 14 });
  });

  it("rounds to two decimals", () => {
    // 792 -> 1000 is a factor of 1.2626..., so raw products carry long tails.
    const shape = toViewport(bbox([72, 520, 310, 534]), { width: 792, height: 612 }, 1000, 772.73);
    expect(shape.kind).toBe("bbox");
    if (shape.kind === "bbox") {
      expect(shape.x).toBe(90.91);
      expect(shape.width).toBe(300.51);
      for (const v of [shape.x, shape.y, shape.width, shape.height]) {
        expect(round2(v)).toBe(v);
      }
    }
  });

  it("maps a degenerate zero-size sheet to zero, never NaN or Infinity", () => {
    const shape = toViewport(bbox([72, 520, 310, 534]), { width: 0, height: 0 }, 800, 600);
    expect(shape).toEqual({ kind: "bbox", x: 0, y: 0, width: 0, height: 0 });
    expect(sheetScale({ width: 0, height: 612 }, 800, 600)).toEqual({ sx: 0, sy: 600 / 612 });
  });
});

describe("toViewport: polyline", () => {
  it("scales a closed pdf_points polyline and builds the SVG points string", () => {
    const shape = toViewport(
      polyline([
        [90, 70],
        [520, 70],
        [520, 700],
        [90, 700],
        [90, 70],
      ]),
      { width: 792, height: 612 },
      396,
      306,
    );
    expect(shape.kind).toBe("polyline");
    if (shape.kind === "polyline") {
      expect(shape.coords).toEqual([
        [45, 35],
        [260, 35],
        [260, 350],
        [45, 350],
        [45, 35],
      ]);
      expect(shape.points).toBe("45,35 260,35 260,350 45,350 45,35");
    }
  });

  it("scales a raster_px polyline with independent axis factors", () => {
    const shape = toViewport(
      polyline(
        [
          [0, 0],
          [1600, 0],
          [1600, 1000],
        ],
        "raster_px",
      ),
      { width: 1600, height: 1000 },
      400,
      500,
    );
    if (shape.kind === "polyline") {
      expect(shape.coords).toEqual([
        [0, 0],
        [400, 0],
        [400, 500],
      ]);
    } else {
      throw new Error("expected a polyline");
    }
  });

  it("rounds polyline vertices to two decimals", () => {
    const shape = toViewport(polyline([[1, 1]]), { width: 3, height: 3 }, 1, 1);
    if (shape.kind !== "polyline") throw new Error("expected a polyline");
    expect(shape.coords).toEqual([[0.33, 0.33]]);
  });

  it("transforms the fixture's property-line polyline (m-009) at 1:1", () => {
    const m009 = report.markups.find((m) => m.id === "m-009");
    expect(m009?.kind).toBe("polyline");
    const sheet = report.sheets[1];
    const shape = toViewport(m009 as Markup, sheet, sheet.width, sheet.height);
    if (shape.kind !== "polyline") throw new Error("expected a polyline");
    expect(shape.coords[0]).toEqual([90, 70]);
    expect(shape.coords).toHaveLength(5);
    expect(shape.coords[0]).toEqual(shape.coords[4]);
  });
});

describe("pages", () => {
  it("counts the fixture's markups per page (6 / 4 / 0 / 2)", () => {
    const counts = countMarkupsByPage(report.markups);
    expect(counts.get(0)).toBe(6);
    expect(counts.get(1)).toBe(4);
    expect(counts.has(2)).toBe(false);
    expect(counts.get(3)).toBe(2);
    expect(report.markups).toHaveLength(12);
  });

  it("opens the fixture on page 0 (the page with the most markups)", () => {
    expect(pageWithMostMarkups(report.markups)).toBe(0);
  });

  it("breaks ties towards the lowest page and falls back when there are no markups", () => {
    const tied = [
      { ...bbox([0, 0, 1, 1]), page_index: 3 },
      { ...bbox([0, 0, 1, 1]), page_index: 1 },
      { ...bbox([0, 0, 1, 1]), page_index: 3 },
      { ...bbox([0, 0, 1, 1]), page_index: 1 },
    ];
    expect(pageWithMostMarkups(tied)).toBe(1);
    expect(pageWithMostMarkups([])).toBe(0);
    expect(pageWithMostMarkups([], 2)).toBe(2);
  });

  it("filters markups for a page in report order", () => {
    expect(markupsForPage(report.markups, 3).map((m) => m.id)).toEqual(["m-007", "m-011"]);
    expect(markupsForPage(report.markups, 2)).toEqual([]);
  });

  it("finds the page of a finding's markup", () => {
    expect(pageForFinding(report.markups, "f-004")).toBe(1);
    expect(pageForFinding(report.markups, "f-007")).toBe(3);
    expect(pageForFinding(report.markups, "f-009")).toBeNull();
  });
});

describe("highlight helpers", () => {
  it("uses the markup colour when valid, else the status colour", () => {
    expect(markupColor({ color: "#DC2626", status: "fail" })).toBe("#dc2626");
    expect(markupColor({ color: "red", status: "needs_info" })).toBe("#d97706");
    expect(markupColor({ color: "", status: "fact" })).toBe("#2563eb");
  });

  it("thickens the stroke and fill when highlighted; facts are dashed", () => {
    const plain = markupStyle({ color: "#16a34a", status: "pass", kind: "bbox" }, false);
    const hot = markupStyle({ color: "#16a34a", status: "pass", kind: "bbox" }, true);
    expect(hot.strokeWidth).toBeGreaterThan(plain.strokeWidth);
    expect(hot.fillOpacity).toBeGreaterThan(plain.fillOpacity);
    expect(plain.strokeDasharray).toBeUndefined();
    const fact = markupStyle({ color: "#2563eb", status: "fact", kind: "polyline" }, false);
    expect(fact.fill).toBe("none");
    expect(fact.strokeDasharray).toBeDefined();
  });

  it("highlights by selected finding or by active markup id", () => {
    const m = { id: "m-004", finding_id: "f-004" };
    expect(isHighlighted(m, "f-004", null)).toBe(true);
    expect(isHighlighted(m, "f-001", null)).toBe(false);
    expect(isHighlighted(m, null, "m-004")).toBe(true);
    expect(isHighlighted({ id: "m-009", finding_id: null }, null, null)).toBe(false);
  });
});
