"use client";

import { useEffect, useRef, useState } from "react";
import type { Map as MapLibreMap, StyleSpecification } from "maplibre-gl";

import "maplibre-gl/dist/maplibre-gl.css";

import type { GeoJsonGeometry } from "@/lib/api";
import { cn } from "@/lib/utils";

export const DEFAULT_MAP_STYLE = "https://tiles.openfreemap.org/styles/positron";

/** Style URL from `NEXT_PUBLIC_MAP_STYLE` (inlined at build time), with the OpenFreeMap default. */
export function mapStyleUrl(): string {
  const raw = process.env.NEXT_PUBLIC_MAP_STYLE?.trim();
  return raw && raw.length > 0 ? raw : DEFAULT_MAP_STYLE;
}

/** Raster-free fallback style: a plain background so the parcel still renders offline. */
export const BLANK_STYLE: StyleSpecification = {
  version: 8,
  name: "LA PlanCheck blank",
  sources: {},
  layers: [{ id: "background", type: "background", paint: { "background-color": "#eef2f6" } }],
};

/** True when `geometry` is a non-empty Polygon / MultiPolygon the map can draw. */
export function isDrawableGeometry(geometry: unknown): geometry is GeoJsonGeometry {
  if (!geometry || typeof geometry !== "object") return false;
  const g = geometry as { type?: unknown; coordinates?: unknown };
  if (g.type !== "Polygon" && g.type !== "MultiPolygon") return false;
  if (!Array.isArray(g.coordinates) || g.coordinates.length === 0) return false;
  const [west, south, east, north] = geometryBounds(g as GeoJsonGeometry);
  return [west, south, east, north].every(Number.isFinite);
}

/** [west, south, east, north] bounds of a Polygon / MultiPolygon. */
export function geometryBounds(geometry: GeoJsonGeometry): [number, number, number, number] {
  let west = Infinity;
  let south = Infinity;
  let east = -Infinity;
  let north = -Infinity;
  const rings: number[][][] =
    geometry.type === "Polygon" ? geometry.coordinates : geometry.coordinates.flat(1);
  for (const ring of rings) {
    for (const [lon, lat] of ring) {
      if (lon < west) west = lon;
      if (lon > east) east = lon;
      if (lat < south) south = lat;
      if (lat > north) north = lat;
    }
  }
  return [west, south, east, north];
}

interface ParcelMapProps {
  /** Expected to be a Polygon / MultiPolygon; anything else renders a placeholder, not a crash. */
  geometry: GeoJsonGeometry | null | undefined;
  /** [lon, lat] */
  centroid: [number, number];
  className?: string;
}

const PARCEL_SOURCE = "lapc-parcel";

/**
 * MapLibre map showing the parcel polygon (fill + outline) and a centroid marker, fitted to the
 * parcel bounds. When the basemap style cannot be loaded (offline, blocked CDN) it falls back to
 * `BLANK_STYLE` so the parcel itself still shows.
 */
export function ParcelMap({ geometry, centroid, className }: ParcelMapProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [basemapFailed, setBasemapFailed] = useState(false);
  const [mapFailed, setMapFailed] = useState(false);
  const drawable = isDrawableGeometry(geometry);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || !drawable) return;

    let map: MapLibreMap | null = null;
    let cancelled = false;

    // maplibre-gl touches `window` at import time; load it only in the browser.
    import("maplibre-gl")
      .then((maplibregl) => {
        if (cancelled || !containerRef.current) return;

        // maplibre-gl v6 locates its worker next to the main module via import.meta.url, which
        // does not survive bundling; point it at the worker file emitted as a static asset.
        maplibregl.setWorkerUrl(
          new URL("maplibre-gl/dist/maplibre-gl-worker.mjs", import.meta.url).href,
        );

        const [west, south, east, north] = geometryBounds(geometry);
        let styleLoaded = false;
        let fellBack = false;

        const m = new maplibregl.Map({
          container,
          style: mapStyleUrl(),
          bounds: [west, south, east, north],
          fitBoundsOptions: { padding: 48, maxZoom: 19 },
          attributionControl: false,
          cooperativeGestures: true,
        });
        map = m;
        m.addControl(new maplibregl.AttributionControl({ compact: true }), "bottom-right");
        m.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");

        const addParcel = () => {
          if (m.getSource(PARCEL_SOURCE)) return;
          m.addSource(PARCEL_SOURCE, {
            type: "geojson",
            data: { type: "Feature", properties: {}, geometry },
          });
          m.addLayer({
            id: `${PARCEL_SOURCE}-fill`,
            type: "fill",
            source: PARCEL_SOURCE,
            paint: { "fill-color": "#2563eb", "fill-opacity": 0.18 },
          });
          m.addLayer({
            id: `${PARCEL_SOURCE}-line`,
            type: "line",
            source: PARCEL_SOURCE,
            paint: { "line-color": "#1d4ed8", "line-width": 2.5 },
          });
        };

        m.on("style.load", () => {
          styleLoaded = true;
          addParcel();
        });

        // A style that fails to load never fires `style.load`; switch to the blank style once.
        // Errors carrying a sourceId are tile/source errors after the style resolved: cosmetic.
        m.on("error", (event) => {
          const sourceId = (event as { sourceId?: string }).sourceId;
          if (styleLoaded || fellBack || sourceId) return;
          fellBack = true;
          setBasemapFailed(true);
          m.setStyle(BLANK_STYLE);
        });

        new maplibregl.Marker({ color: "#1d4ed8" }).setLngLat(centroid).addTo(m);
      })
      // A chunk-load failure or a MapLibre constructor error would otherwise be an unhandled
      // rejection and an empty grey box with no notice.
      .catch((err: unknown) => {
        console.error("ParcelMap: could not initialise the map", err);
        if (!cancelled) setMapFailed(true);
      });

    return () => {
      cancelled = true;
      map?.remove();
      map = null;
    };
  }, [geometry, centroid, drawable]);

  const notice = !drawable
    ? "Parcel outline unavailable for this report."
    : mapFailed
      ? "Map could not be loaded; see the parcel details alongside."
      : basemapFailed
        ? "Basemap unavailable; showing the parcel outline only."
        : null;

  return (
    // A labelled region, not role="img": MapLibre mounts a focusable canvas and zoom buttons
    // inside this element, which role="img" would hide from assistive technology.
    <div
      className={cn("relative overflow-hidden rounded-lg border bg-muted", className)}
      role="region"
      aria-label="Parcel map"
    >
      <div ref={containerRef} className="h-full w-full" />
      {notice && (
        <div
          className={cn(
            "pointer-events-none absolute rounded bg-background/90 px-2 py-1 text-xs text-muted-foreground shadow-sm",
            drawable && !mapFailed
              ? "bottom-2 left-2"
              : "top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2",
          )}
          role="status"
        >
          {notice}
        </div>
      )}
    </div>
  );
}
