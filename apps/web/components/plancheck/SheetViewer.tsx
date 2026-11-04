"use client";

/**
 * Sheet viewer: a thumbnail rail, a toolbar and a stage where PDF.js renders the uploaded page
 * into a canvas (or an `<img>` of the server raster for DXF sets) under an SVG overlay that draws
 * the report's markups for that page, with a legend in the corner.
 *
 * Loaded client-only (`next/dynamic` with `ssr: false` in `PlanCheckReportView`): PDF.js needs
 * `window`, `document` and a worker. Every markup element carries `data-markup`, `data-finding`,
 * `data-status` and `data-highlighted` so tests and deep links can address it; the rail buttons
 * carry `data-sheet-tab` and `data-state`.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, Eye, EyeOff, Maximize2, ZoomIn, ZoomOut } from "lucide-react";
import * as pdfjs from "pdfjs-dist";
import type { PDFDocumentProxy, RenderTask } from "pdfjs-dist";

import { Button } from "@/components/ui/button";
import { absoluteApiUrl, jobFileUrl } from "@/lib/api";
import { authHeaders } from "@/lib/auth";
import { isHighlighted, markupsForPage, markupStyle, STATUS_COLORS, toViewport } from "@/lib/markups";
import {
  findingStatusLabel,
  SHEET_KIND_LABELS,
  type Markup,
  type MarkupStatus,
  type PlanCheckReport,
  type SheetInfo,
} from "@/lib/plancheck";
import { cn } from "@/lib/utils";

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

export const ZOOM_MIN = 50;
export const ZOOM_MAX = 200;
export const ZOOM_STEP = 25;

/** Clamp a zoom percentage to the 50-200 % range. */
export function clampZoom(value: number): number {
  return Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, Math.round(value)));
}

const LEGEND: MarkupStatus[] = ["fail", "needs_info", "pass", "fact"];

export interface SheetViewerProps {
  report: PlanCheckReport;
  /** Selected `page_index`. */
  page: number;
  onPageChange: (page: number) => void;
  selectedFindingId: string | null;
  onSelectFinding: (findingId: string | null) => void;
  className?: string;
}

export default function SheetViewer({
  report,
  page,
  onPageChange,
  selectedFindingId,
  onSelectFinding,
  className,
}: SheetViewerProps) {
  const sheetIndex = Math.max(
    0,
    report.sheets.findIndex((s) => s.page_index === page),
  );
  const sheet = report.sheets[sheetIndex];
  const prevSheet = report.sheets[sheetIndex - 1];
  const nextSheet = report.sheets[sheetIndex + 1];
  const pageMarkups = useMemo(() => markupsForPage(report.markups, page), [report.markups, page]);
  const isPdf = report.source.format === "pdf";

  const [zoom, setZoom] = useState(100);
  const [showMarkups, setShowMarkups] = useState(true);
  const [containerWidth, setContainerWidth] = useState(0);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [activeMarkupId, setActiveMarkupId] = useState<string | null>(null);
  const [pdfDoc, setPdfDoc] = useState<PDFDocumentProxy | null>(null);
  const [pdfError, setPdfError] = useState<string | null>(null);
  const [rendered, setRendered] = useState<{ w: number; h: number } | null>(null);
  const [rendering, setRendering] = useState(false);

  const containerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const renderTaskRef = useRef<RenderTask | null>(null);

  // Fit-to-width at 100 %: the page fills the stage minus its padding; zoom scales from there.
  const fitWidth = containerWidth > 0 ? Math.max(160, containerWidth - 34) : 800;
  const pageWidth = Math.max(120, Math.round((fitWidth * zoom) / 100));
  const aspect = sheet && sheet.width > 0 && sheet.height > 0 ? sheet.height / sheet.width : 612 / 792;
  const pageHeight = Math.round(pageWidth * aspect);
  const overlayW = rendered?.w ?? pageWidth;
  const overlayH = rendered?.h ?? pageHeight;

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const measure = () => setContainerWidth(el.clientWidth);
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Load the PDF once per job.
  const fileUrl = absoluteApiUrl(report.source.file_url || jobFileUrl(report.job_id));
  useEffect(() => {
    if (!isPdf) return;
    let cancelled = false;
    let task: pdfjs.PDFDocumentLoadingTask | null = null;
    setPdfDoc(null);
    setPdfError(null);
    (async () => {
      try {
        const httpHeaders = await authHeaders();
        task = pdfjs.getDocument({ url: fileUrl, httpHeaders, withCredentials: false });
        const doc = await task.promise;
        if (cancelled) return;
        setPdfDoc(doc);
      } catch (err) {
        if (cancelled) return;
        setPdfError(err instanceof Error ? err.message : String(err));
      }
    })();
    return () => {
      cancelled = true;
      task?.destroy().catch(() => undefined);
    };
  }, [fileUrl, isPdf]);

  // Render the selected page whenever the page, zoom or stage width changes.
  useEffect(() => {
    if (!isPdf || !pdfDoc || !canvasRef.current) return;
    const canvas = canvasRef.current;
    let cancelled = false;
    setRendering(true);
    (async () => {
      try {
        const pdfPage = await pdfDoc.getPage(page + 1);
        if (cancelled) return;
        const base = pdfPage.getViewport({ scale: 1 });
        const scale = pageWidth / base.width;
        const viewport = pdfPage.getViewport({ scale });
        const dpr = Math.min(2, window.devicePixelRatio || 1);
        canvas.width = Math.floor(viewport.width * dpr);
        canvas.height = Math.floor(viewport.height * dpr);
        canvas.style.width = `${Math.floor(viewport.width)}px`;
        canvas.style.height = `${Math.floor(viewport.height)}px`;
        const ctx = canvas.getContext("2d");
        if (!ctx) throw new Error("Canvas 2D context unavailable");
        renderTaskRef.current?.cancel();
        const task = pdfPage.render({
          canvas,
          canvasContext: ctx,
          viewport,
          transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : undefined,
        });
        renderTaskRef.current = task;
        await task.promise;
        if (cancelled) return;
        setRendered({ w: Math.floor(viewport.width), h: Math.floor(viewport.height) });
        setRendering(false);
      } catch (err) {
        if (cancelled || err instanceof pdfjs.RenderingCancelledException) return;
        setPdfError(err instanceof Error ? err.message : String(err));
        setRendering(false);
      }
    })();
    return () => {
      cancelled = true;
      renderTaskRef.current?.cancel();
      renderTaskRef.current = null;
    };
  }, [pdfDoc, page, pageWidth, isPdf]);

  // A raster page (DXF, or a PDF the browser could not render) has the layout size by construction.
  const useRaster = !isPdf || pdfError !== null;
  useEffect(() => {
    if (useRaster) setRendered({ w: pageWidth, h: pageHeight });
  }, [useRaster, pageWidth, pageHeight]);

  const selectMarkup = useCallback(
    (m: Markup) => {
      setActiveMarkupId(m.id);
      onSelectFinding(m.finding_id);
    },
    [onSelectFinding],
  );

  const captionMarkup =
    pageMarkups.find((m) => m.id === hoveredId) ??
    pageMarkups.find((m) => m.id === activeMarkupId) ??
    pageMarkups.find((m) => selectedFindingId !== null && m.finding_id === selectedFindingId) ??
    null;

  if (!sheet) {
    return <p className="p-6 text-sm text-muted-foreground">This report has no sheets.</p>;
  }

  return (
    <div className={cn("flex min-h-0 min-w-0", className)} data-sheet-viewer={page}>
      <SheetRail sheets={report.sheets} page={page} onPageChange={onPageChange} markups={report.markups} />

      <div className="flex min-w-0 flex-1 flex-col">
        <div className="flex h-11 shrink-0 items-center gap-2 border-b bg-card px-2 sm:px-3">
          <label className="sr-only" htmlFor="sheet-select">
            Sheet
          </label>
          <select
            id="sheet-select"
            value={page}
            onChange={(e) => onPageChange(Number(e.target.value))}
            className="h-8 max-w-[11rem] rounded-md border bg-background px-2 text-sm lg:hidden"
          >
            {report.sheets.map((s) => (
              <option key={s.page_index} value={s.page_index}>
                {s.sheet_number ?? `p.${s.page_index + 1}`} · {SHEET_KIND_LABELS[s.kind] ?? s.kind}
              </option>
            ))}
          </select>
          <div className="hidden min-w-0 items-center gap-2 lg:flex">
            <span className="tnum text-sm font-semibold">{sheet.sheet_number ?? `Page ${page + 1}`}</span>
            {sheet.title && <span className="truncate text-sm text-muted-foreground">{sheet.title}</span>}
            <span className="shrink-0 rounded bg-muted px-1.5 py-0.5 text-[11px] text-muted-foreground">
              {SHEET_KIND_LABELS[sheet.kind] ?? sheet.kind}
            </span>
          </div>

          <div className="ml-auto flex items-center gap-0.5">
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              disabled={!prevSheet}
              onClick={() => prevSheet && onPageChange(prevSheet.page_index)}
              aria-label="Previous sheet"
            >
              <ChevronLeft aria-hidden="true" />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              disabled={!nextSheet}
              onClick={() => nextSheet && onPageChange(nextSheet.page_index)}
              aria-label="Next sheet"
            >
              <ChevronRight aria-hidden="true" />
            </Button>
            <span className="mx-1 h-4 w-px bg-border" aria-hidden="true" />
            <div className="flex items-center" role="group" aria-label="Zoom">
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                onClick={() => setZoom((z) => clampZoom(z - ZOOM_STEP))}
                disabled={zoom <= ZOOM_MIN}
                aria-label="Zoom out"
              >
                <ZoomOut aria-hidden="true" />
              </Button>
              <span className="tnum w-11 text-center text-xs text-muted-foreground" data-zoom={zoom}>
                {zoom}%
              </span>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                onClick={() => setZoom((z) => clampZoom(z + ZOOM_STEP))}
                disabled={zoom >= ZOOM_MAX}
                aria-label="Zoom in"
              >
                <ZoomIn aria-hidden="true" />
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                onClick={() => setZoom(100)}
                aria-label="Fit width"
                title="Fit width"
              >
                <Maximize2 aria-hidden="true" />
              </Button>
            </div>
            <span className="mx-1 h-4 w-px bg-border" aria-hidden="true" />
            <Button
              type="button"
              variant="ghost"
              size="sm"
              aria-pressed={showMarkups}
              onClick={() => setShowMarkups((v) => !v)}
              className="text-xs"
              data-markups-toggle={showMarkups ? "on" : "off"}
            >
              {showMarkups ? <Eye aria-hidden="true" /> : <EyeOff aria-hidden="true" />}
              Markups
            </Button>
          </div>
        </div>

        <div className="relative min-h-0 flex-1">
          <div
            ref={containerRef}
            className="scrollbar-thin absolute inset-0 overflow-auto bg-[oklch(0.94_0.008_250)] p-4"
            data-sheet-stage
          >
            <div
              className="relative mx-auto bg-white shadow-[0_1px_2px_rgba(15,23,42,0.12),0_10px_30px_rgba(15,23,42,0.10)]"
              style={{ width: overlayW, height: overlayH }}
            >
              {isPdf && !pdfError && (
                <canvas
                  ref={canvasRef}
                  className="block bg-white"
                  data-sheet-canvas={page}
                  aria-label={`Sheet ${sheet.sheet_number ?? page + 1}`}
                />
              )}
              {useRaster && (
                // eslint-disable-next-line @next/next/no-img-element -- API raster with dynamic size; next/image cannot proxy an authenticated API URL
                <img
                  src={absoluteApiUrl(sheet.raster_url)}
                  alt={`Sheet ${sheet.sheet_number ?? page + 1} raster`}
                  width={pageWidth}
                  height={pageHeight}
                  className="block bg-white"
                  style={{ width: pageWidth, height: pageHeight }}
                  data-sheet-raster={page}
                />
              )}
              <svg
                className={cn("absolute inset-0", !showMarkups && "invisible")}
                width={overlayW}
                height={overlayH}
                viewBox={`0 0 ${overlayW} ${overlayH}`}
                role="img"
                aria-label={`${pageMarkups.length} markup${pageMarkups.length === 1 ? "" : "s"} on this sheet`}
                data-markup-layer={page}
              >
                {pageMarkups.map((m) => {
                  const highlighted = isHighlighted(m, selectedFindingId, hoveredId ?? activeMarkupId);
                  const shape = toViewport(m, sheet, overlayW, overlayH);
                  const style = markupStyle(m, highlighted);
                  const common = {
                    "data-markup": m.id,
                    "data-finding": m.finding_id ?? "",
                    "data-status": m.status,
                    "data-highlighted": highlighted ? "true" : "false",
                    stroke: style.stroke,
                    strokeWidth: style.strokeWidth,
                    fill: style.fill,
                    fillOpacity: style.fillOpacity,
                    strokeDasharray: style.strokeDasharray,
                    className: "cursor-pointer outline-none focus-visible:stroke-[4]",
                    tabIndex: 0,
                    role: "button",
                    "aria-label": m.label,
                    onMouseEnter: () => setHoveredId(m.id),
                    onMouseLeave: () => setHoveredId((h) => (h === m.id ? null : h)),
                    onFocus: () => setHoveredId(m.id),
                    onBlur: () => setHoveredId((h) => (h === m.id ? null : h)),
                    onClick: () => selectMarkup(m),
                    onKeyDown: (e: React.KeyboardEvent) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        selectMarkup(m);
                      }
                    },
                  } as const;
                  return shape.kind === "bbox" ? (
                    <rect
                      key={m.id}
                      x={shape.x}
                      y={shape.y}
                      width={Math.max(shape.width, 2)}
                      height={Math.max(shape.height, 2)}
                      rx={2}
                      {...common}
                    >
                      <title>{m.label}</title>
                    </rect>
                  ) : (
                    <polyline key={m.id} points={shape.points} {...common}>
                      <title>{m.label}</title>
                    </polyline>
                  );
                })}
              </svg>
              {rendering && isPdf && !pdfError && (
                <div className="pointer-events-none absolute inset-x-0 top-2 flex justify-center">
                  <span className="rounded-md bg-foreground/80 px-2 py-0.5 text-[11px] text-background">
                    Rendering…
                  </span>
                </div>
              )}
            </div>
          </div>
          <div
            className="pointer-events-none absolute right-3 bottom-3 flex items-center gap-3 rounded-md border bg-card/95 px-2.5 py-1.5 text-[11px] text-muted-foreground shadow-sm backdrop-blur"
            aria-label="Markup legend"
          >
            {LEGEND.map((s) => (
              <span key={s} className="inline-flex items-center gap-1.5">
                <span className="size-2 rounded-sm" style={{ background: STATUS_COLORS[s] }} aria-hidden="true" />
                {findingStatusLabel(s)}
              </span>
            ))}
          </div>
        </div>

        <div className="flex h-8 shrink-0 items-center gap-2 border-t bg-card px-3 text-xs text-muted-foreground">
          {pdfError && (
            <span className="text-warn">
              The browser could not render the PDF ({pdfError}); showing the server raster instead.
            </span>
          )}
          {captionMarkup ? (
            <span data-markup-caption={captionMarkup.id} className="flex min-w-0 items-center gap-1.5">
              <span
                className="inline-block size-2 shrink-0 rounded-sm"
                style={{ background: captionMarkup.color }}
                aria-hidden="true"
              />
              <span className="truncate">{captionMarkup.label}</span>
            </span>
          ) : (
            <span className="truncate">
              {pageMarkups.length === 0
                ? "No markups on this sheet."
                : `${pageMarkups.length} markup${pageMarkups.length === 1 ? "" : "s"} on this sheet. Hover one to see what was read there; click to open its finding.`}
            </span>
          )}
        </div>
      </div>
    </div>
  );
}

function SheetRail({
  sheets,
  page,
  onPageChange,
  markups,
}: {
  sheets: SheetInfo[];
  page: number;
  onPageChange: (page: number) => void;
  markups: Markup[];
}) {
  return (
    <nav aria-label="Sheets" className="hidden w-44 shrink-0 flex-col border-r bg-muted/30 lg:flex">
      <div className="flex items-baseline justify-between px-3 pt-2.5 pb-1.5 text-[11px] font-semibold tracking-wider text-muted-foreground uppercase">
        Sheets <span className="tnum font-normal">{sheets.length}</span>
      </div>
      <ul className="scrollbar-thin min-h-0 flex-1 space-y-2 overflow-y-auto px-3 pb-3" role="tablist">
        {sheets.map((s) => {
          const count = markupsForPage(markups, s.page_index).length;
          const active = s.page_index === page;
          return (
            <li key={s.page_index}>
              <button
                type="button"
                role="tab"
                aria-selected={active}
                data-sheet-tab={s.page_index}
                data-sheet-thumb={s.page_index}
                data-state={active ? "active" : "inactive"}
                onClick={() => onPageChange(s.page_index)}
                title={s.title ?? undefined}
                className={cn(
                  "w-full rounded-lg border bg-card p-1.5 text-left transition-colors",
                  active ? "border-primary ring-2 ring-primary/20" : "hover:border-foreground/30",
                )}
              >
                {/* eslint-disable-next-line @next/next/no-img-element -- API-served thumbnail; dimensions depend on the sheet */}
                <img
                  src={absoluteApiUrl(s.thumbnail_url)}
                  alt={`Thumbnail of sheet ${s.sheet_number ?? s.page_index + 1}`}
                  className="aspect-[4/3] w-full rounded-sm bg-white object-contain"
                  loading="lazy"
                />
                <div className="mt-1.5 flex items-center justify-between gap-1 px-0.5">
                  <span className="tnum truncate text-xs font-semibold">
                    {s.sheet_number ?? `p.${s.page_index + 1}`}
                  </span>
                  {count > 0 && (
                    <span className="tnum rounded-full bg-muted px-1.5 text-[10px] text-muted-foreground">
                      {count}
                    </span>
                  )}
                </div>
                <div className="truncate px-0.5 text-[11px] text-muted-foreground">
                  {SHEET_KIND_LABELS[s.kind] ?? s.kind}
                </div>
              </button>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
