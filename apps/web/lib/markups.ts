/**
 * Pure helpers for drawing sheet markups over a rendered page (no React, no network).
 *
 * Markup coordinates are in the sheet's `coord_space` (`pdf_points` for PDF, `raster_px` for
 * DXF). Both spaces have their origin at the top-left with y growing downwards, so the transform
 * to the rendered page is a plain per-axis scale: `rendered / sheet`.
 */
import type { Markup, MarkupStatus, SheetInfo } from "@/lib/plancheck";

export interface ViewportRect {
  kind: "bbox";
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface ViewportPolyline {
  kind: "polyline";
  /** `[x, y]` pairs in rendered pixels. */
  coords: Array<[number, number]>;
  /** SVG `points` attribute. */
  points: string;
}

export type ViewportShape = ViewportRect | ViewportPolyline;

/** Round to 2 decimals (sub-pixel noise would otherwise churn the DOM on every resize). */
export function round2(value: number): number {
  return Math.round(value * 100) / 100;
}

/** Scale factors from sheet units to rendered pixels; a zero-size sheet gives scale 0, never NaN. */
export function sheetScale(
  sheet: Pick<SheetInfo, "width" | "height">,
  renderedWidth: number,
  renderedHeight: number,
): { sx: number; sy: number } {
  const sx = sheet.width > 0 && Number.isFinite(sheet.width) ? renderedWidth / sheet.width : 0;
  const sy = sheet.height > 0 && Number.isFinite(sheet.height) ? renderedHeight / sheet.height : 0;
  return { sx, sy };
}

/** True when `coords` is the polyline form `[[x, y], ...]`. */
export function isPolylineCoords(coords: number[] | number[][]): coords is number[][] {
  return coords.length > 0 && Array.isArray(coords[0]);
}

/**
 * Transform a markup to rendered-page pixels.
 *
 * A bbox becomes a normalised rect (x0/x1 and y0/y1 may arrive in either order); a polyline keeps
 * its vertices. A markup whose `kind` disagrees with its `coords` shape is interpreted by the
 * coords shape (a polyline with one bbox-like list is treated as a bbox).
 */
export function toViewport(
  markup: Pick<Markup, "kind" | "coords">,
  sheet: Pick<SheetInfo, "width" | "height">,
  renderedWidth: number,
  renderedHeight: number,
): ViewportShape {
  const { sx, sy } = sheetScale(sheet, renderedWidth, renderedHeight);
  if (isPolylineCoords(markup.coords)) {
    const coords = markup.coords.map(
      ([x, y]): [number, number] => [round2((x ?? 0) * sx), round2((y ?? 0) * sy)],
    );
    return { kind: "polyline", coords, points: coords.map(([x, y]) => `${x},${y}`).join(" ") };
  }
  const [x0 = 0, y0 = 0, x1 = 0, y1 = 0] = markup.coords;
  const left = Math.min(x0, x1) * sx;
  const top = Math.min(y0, y1) * sy;
  return {
    kind: "bbox",
    x: round2(left),
    y: round2(top),
    width: round2(Math.abs(x1 - x0) * sx),
    height: round2(Math.abs(y1 - y0) * sy),
  };
}

/** The markups drawn on page `pageIndex`, in report order. */
export function markupsForPage(markups: readonly Markup[], pageIndex: number): Markup[] {
  return markups.filter((m) => m.page_index === pageIndex);
}

/** Markup count per page (pages without markups are absent). */
export function countMarkupsByPage(markups: readonly Markup[]): Map<number, number> {
  const counts = new Map<number, number>();
  for (const m of markups) counts.set(m.page_index, (counts.get(m.page_index) ?? 0) + 1);
  return counts;
}

/** The page with the most markups; ties go to the lowest page; `fallback` when there are none. */
export function pageWithMostMarkups(markups: readonly Markup[], fallback = 0): number {
  let best = fallback;
  let bestCount = -1;
  for (const [page, count] of countMarkupsByPage(markups)) {
    if (count > bestCount || (count === bestCount && page < best)) {
      best = page;
      bestCount = count;
    }
  }
  return best;
}

/** Page of the first markup for a finding, or null. */
export function pageForFinding(markups: readonly Markup[], findingId: string): number | null {
  const m = markups.find((x) => x.finding_id === findingId);
  return m ? m.page_index : null;
}

/** The API's status colours (`lapc_api/services/markups.py`), used when a markup carries no colour. */
export const STATUS_COLORS: Record<MarkupStatus, string> = {
  fail: "#dc2626",
  pass: "#16a34a",
  needs_info: "#d97706",
  not_applicable: "#64748b",
  fact: "#2563eb",
};

const HEX_RE = /^#([0-9a-f]{6})$/i;

/** Stroke colour for a markup: its own `#rrggbb` when valid, else the colour of its status. */
export function markupColor(markup: Pick<Markup, "color" | "status">): string {
  return HEX_RE.test(markup.color) ? markup.color.toLowerCase() : STATUS_COLORS[markup.status];
}

export interface MarkupStyle {
  stroke: string;
  strokeWidth: number;
  fill: string;
  fillOpacity: number;
  strokeDasharray?: string;
}

/**
 * SVG presentation for a markup. Highlighted shapes get a thicker stroke and a visible fill;
 * `fact` markups are dashed so they read as "source", not as a finding.
 */
export function markupStyle(
  markup: Pick<Markup, "color" | "status" | "kind">,
  highlighted: boolean,
): MarkupStyle {
  const color = markupColor(markup);
  const style: MarkupStyle = {
    stroke: color,
    strokeWidth: highlighted ? 3 : 1.5,
    fill: markup.kind === "polyline" ? "none" : color,
    fillOpacity: markup.kind === "polyline" ? 0 : highlighted ? 0.3 : 0.12,
  };
  if (markup.status === "fact") style.strokeDasharray = highlighted ? "6 3" : "4 3";
  return style;
}

/** Whether a markup should be highlighted for the current selection / hover. */
export function isHighlighted(
  markup: Pick<Markup, "id" | "finding_id">,
  selectedFindingId: string | null,
  activeMarkupId: string | null,
): boolean {
  if (activeMarkupId !== null && markup.id === activeMarkupId) return true;
  return selectedFindingId !== null && markup.finding_id === selectedFindingId;
}
