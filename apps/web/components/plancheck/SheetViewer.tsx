"use client";

/**
 * Sheet viewer: PDF.js renders the uploaded page into a canvas (or an `<img>` of the server
 * raster for DXF sets), and an SVG overlay draws the report's markups for that page.
 *
 * Loaded client-only (`next/dynamic` with `ssr: false` in `PlanCheckReportView`): PDF.js needs
 * `window`, `document` and a worker. Every markup element carries `data-markup`, `data-finding`,
 * `data-status` and `data-highlighted` so tests and deep links can address it.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Maximize2, ZoomIn, ZoomOut } from "lucide-react";
import * as pdfjs from "pdfjs-dist";
import type { PDFDocumentProxy, RenderTask } from "pdfjs-dist";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { absoluteApiUrl, jobFileUrl } from "@/lib/api";
import { authHeaders } from "@/lib/auth";
import { isHighlighted, markupsForPage, markupStyle, toViewport } from "@/lib/markups";
import { SHEET_KIND_LABELS, type Markup, type PlanCheckReport, type SheetInfo } from "@/lib/plancheck";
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

export interface SheetViewerProps {
  report: PlanCheckReport;
  /** Selected `page_index`. */
  page: number;
  onPageChange: (page: number) => void;
  selectedFindingId: string | null;
  onSelectFinding: (findingId: string | null) => void;
}

export default function SheetViewer({
  report,
  page,
  onPageChange,
  selectedFindingId,
  onSelectFinding,
}: SheetViewerProps) {
  const sheet = report.sheets.find((s) => s.page_index === page) ?? report.sheets[0];
  const pageMarkups = useMemo(() => markupsForPage(report.markups, page), [report.markups, page]);
  const isPdf = report.source.format === "pdf";

  const [zoom, setZoom] = useState(100);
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

  // Fit-to-width at 100 %: the page is as wide as the stage, zoom scales from there.
  const fitWidth = containerWidth > 0 ? containerWidth - 2 : 800;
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
        if (cancelled) {
          // The cleanup below destroys the loading task (and with it the document).
          return;
        }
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
    return <p className="text-sm text-muted-foreground">This report has no sheets.</p>;
  }

  return (
    <div className="space-y-3" data-sheet-viewer={page}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Tabs value={String(page)} onValueChange={(v) => onPageChange(Number(v))} className="min-w-0 flex-1">
          <TabsList variant="line" className="max-w-full flex-wrap justify-start gap-1 h-auto">
            {report.sheets.map((s) => (
              <TabsTrigger
                key={s.page_index}
                value={String(s.page_index)}
                data-sheet-tab={s.page_index}
                className="h-8 flex-none px-2"
                title={s.title ?? undefined}
              >
                <span className="font-mono">{s.sheet_number ?? `p.${s.page_index + 1}`}</span>
                <Badge variant="secondary" className="font-normal">
                  {SHEET_KIND_LABELS[s.kind] ?? s.kind}
                </Badge>
                {markupsForPage(report.markups, s.page_index).length > 0 && (
                  <span className="font-mono text-[10px] text-muted-foreground">
                    {markupsForPage(report.markups, s.page_index).length}
                  </span>
                )}
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
        <div className="flex items-center gap-1" role="group" aria-label="Zoom">
          <Button
            type="button"
            variant="outline"
            size="icon-sm"
            onClick={() => setZoom((z) => clampZoom(z - ZOOM_STEP))}
            disabled={zoom <= ZOOM_MIN}
            aria-label="Zoom out"
          >
            <ZoomOut aria-hidden="true" />
          </Button>
          <span className="w-12 text-center font-mono text-xs" data-zoom={zoom}>
            {zoom}%
          </span>
          <Button
            type="button"
            variant="outline"
            size="icon-sm"
            onClick={() => setZoom((z) => clampZoom(z + ZOOM_STEP))}
            disabled={zoom >= ZOOM_MAX}
            aria-label="Zoom in"
          >
            <ZoomIn aria-hidden="true" />
          </Button>
          <Button
            type="button"
            variant="outline"
            size="icon-sm"
            onClick={() => setZoom(100)}
            aria-label="Fit width"
            title="Fit width"
          >
            <Maximize2 aria-hidden="true" />
          </Button>
        </div>
      </div>

      <div
        ref={containerRef}
        className="relative max-h-[75vh] overflow-auto rounded-lg border bg-muted/40"
        data-sheet-stage
      >
        <div className="relative mx-auto" style={{ width: overlayW, height: overlayH }}>
          {isPdf && !pdfError && (
            <canvas
              ref={canvasRef}
              className="block bg-white shadow-sm"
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
              className="block bg-white shadow-sm"
              style={{ width: pageWidth, height: pageHeight }}
              data-sheet-raster={page}
            />
          )}
          <svg
            className="absolute inset-0"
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
              <Badge variant="secondary">Rendering…</Badge>
            </div>
          )}
        </div>
      </div>

      <div className="flex min-h-5 flex-wrap items-center gap-2 text-xs text-muted-foreground">
        {pdfError && (
          <span className="text-amber-700 dark:text-amber-300">
            The browser could not render the PDF ({pdfError}); showing the server raster instead.
          </span>
        )}
        {captionMarkup ? (
          <span data-markup-caption={captionMarkup.id}>
            <span
              className="mr-1 inline-block size-2.5 rounded-sm align-middle"
              style={{ background: captionMarkup.color }}
              aria-hidden="true"
            />
            {captionMarkup.label}
          </span>
        ) : (
          <span>
            {pageMarkups.length === 0
              ? "No markups on this sheet."
              : "Hover or click a markup to see what was read there; click to select its finding."}
          </span>
        )}
      </div>

      <ThumbnailStrip sheets={report.sheets} page={page} onPageChange={onPageChange} markups={report.markups} />
    </div>
  );
}

function ThumbnailStrip({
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
    <div className="flex gap-2 overflow-x-auto pb-1" role="list" aria-label="Sheet thumbnails">
      {sheets.map((s) => {
        const count = markupsForPage(markups, s.page_index).length;
        const active = s.page_index === page;
        return (
          <button
            key={s.page_index}
            type="button"
            role="listitem"
            data-sheet-thumb={s.page_index}
            aria-current={active ? "true" : undefined}
            onClick={() => onPageChange(s.page_index)}
            className={cn(
              "flex w-28 shrink-0 flex-col gap-1 rounded-md border p-1 text-left text-[11px] hover:bg-accent",
              active && "border-foreground ring-2 ring-ring/40",
            )}
            title={s.title ?? undefined}
          >
            {/* eslint-disable-next-line @next/next/no-img-element -- API-served thumbnail; dimensions depend on the sheet */}
            <img
              src={absoluteApiUrl(s.thumbnail_url)}
              alt={`Thumbnail of sheet ${s.sheet_number ?? s.page_index + 1}`}
              className="aspect-[4/3] w-full rounded-sm bg-white object-contain"
              loading="lazy"
            />
            <span className="flex items-center justify-between gap-1">
              <span className="truncate font-mono">{s.sheet_number ?? `p.${s.page_index + 1}`}</span>
              {count > 0 && <span className="font-mono text-muted-foreground">{count}</span>}
            </span>
          </button>
        );
      })}
    </div>
  );
}
