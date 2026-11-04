# Offline fixtures (hand-built stand-ins)

Every `*.geojson` file here is a **hand-built stand-in**, not data recorded from the live
services. The build environment could not reach LA GeoHub, LA County eGIS, CGS, FEMA, the Census
geocoder or Nominatim, so the files were generated from public knowledge of the three test sites:

| site | address | what the fixture asserts |
|---|---|---|
| `getty_house` | 605 S Irving Blvd, 90005 | `R1-1`, HPOZ "Windsor Square", ~0.9 acre lot |
| `ennis_house` | 2607 Glendower Ave, 90027 | `R1-1`, Hillside Area, VHFHSZ, HCM #149 "Ennis House", ~0.5 acre lot |
| `venice_ofw` | 2509 Ocean Front Walk, 90291 | `RD1.5-1-O`, Coastal Zone (dual permit), Venice Coastal Zone Specific Plan, ~30 x 90 ft lot |

Geometries are rectangles drawn in EPSG:2229 around the approximate real-world coordinates and
projected to EPSG:4326; attribute names match the real layers (`ZONE_CMPLT`, `AIN`, `APN`,
`SitusFullAddress`, `UseType`, `Shape_Area`, ...), but the values (APNs in particular) are
placeholders. `city_boundary.geojson` is a crude outline of the City (main body + harbor strip).
Layers nobody checked at the three sites (liquefaction, Alquist-Priolo, fault rupture study
areas, landslide, flood zone, major transit stops, methane, oil fields, CPIO, ICO) ship **no**
fixture file at all. `GeoJsonStore` treats a missing file as "dataset not loaded", so those flags
resolve to `unknown` and the report lists them under "Not evaluated (layer not loaded...)". That is
the honest state: an empty FeatureCollection would assert `no` ("checked, nothing intersects"),
which the contract reserves for layers that were actually loaded. `make record-fixtures` writes
the real (possibly empty) files with `lapc_recorded_at` set, after which `no` is a true answer.

Every file carries `"lapc_recorded_at": null` to signal "not recorded". `sites.json` keeps the
**expected** values with `"verified": false`.

## Replacing them with real data

```bash
make record-fixtures          # = python -m lapc_geo.record_fixtures
```

from a machine with internet access. It geocodes each site, downloads the parcel polygon and
every catalogue layer intersecting it, rewrites the `*.geojson` files and `geocodes.json`,
stamps `lapc_recorded_at`, and sets `verified: true` plus an `observed` block in `sites.json`.
Compare `observed` with `expected` and fix `expected` by hand where the live data disagrees.
