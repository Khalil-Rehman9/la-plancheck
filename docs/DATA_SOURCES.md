# Data sources

Every GIS layer the pre-check reads, where it comes from, under what terms, and which report flag
it drives. The machine-readable version of this table is `packages/geo/lapc_geo/datasets.yaml`
(served by `GET /datasets`). **Pre-check, not approval:** all of these layers are generalized public
data; final determinations are made by LADBS and Los Angeles City Planning (ZIMAS).

## Catalogue

| key | title | publisher | portal | service (ArcGIS REST) | licence / terms | redistribution | refresh | fields used | drives flag |
|---|---|---|---|---|---|---|---|---|---|
| `zoning` | Zoning (City of Los Angeles) | LA City Planning via LA GeoHub | https://geohub.lacity.org/datasets/lahub::zoning | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/Zoning/FeatureServer/0 | City of LA GeoHub Terms of Use (open data, attribution requested) — wording unverified | attribution | weekly | `ZONE_CMPLT`, `ZONE_CLASS`, `HEIGHT_DIST`, `ZONE_SMRY` | zoning (base), `hcr` (derived) |
| `parcels` | LA County Assessor Parcels | LA County Assessor via LA County eGIS (republished on GeoHub as "LA County Parcels") | https://egis-lacounty.hub.arcgis.com/datasets/lacounty::la-county-parcels | https://public.gis.lacounty.gov/public/rest/services/LACounty_Cache/LACounty_Parcel/MapServer/0 | LA County eGIS / Assessor terms (attribution, accuracy disclaimed) — wording unverified | runtime_only | monthly | `AIN`, `APN`, `SitusFullAddress`, `UseType`, `UseDescription`, `Shape_Area` | parcel geometry, lot area |
| `city_boundary` | City Boundary of Los Angeles | Bureau of Engineering via GeoHub | https://geohub.lacity.org/datasets/lahub::city-boundary-of-los-angeles | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/City_Boundary_of_Los_Angeles/FeatureServer/0 | GeoHub Terms of Use — wording unverified | attribution | quarterly | `CITY` | `city_boundary` (OutsideCityOfLA) |
| `hillside_area` | Hillside Area (LAMC 12.03) | LA City Planning via GeoHub | https://geohub.lacity.org/datasets/lahub::hillside-area | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/Hillside_Area/FeatureServer/0 | GeoHub Terms of Use — wording unverified | attribution | quarterly | `HILLSIDE` | `hillside_area` |
| `hcr` | Hillside Construction Regulation district | derived from `zoning` | (see zoning) | none — derived from the `-HCR` suffix of `ZONE_CMPLT` | as zoning | attribution | weekly | — | `hcr` |
| `vhfhsz` | Very High Fire Hazard Severity Zone | LAFD / CAL FIRE via GeoHub (alt: CAL FIRE FHSZ LRA) | https://geohub.lacity.org/datasets/lahub::very-high-fire-hazard-severity-zones | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/Very_High_Fire_Hazard_Severity_Zones/FeatureServer/0 | City layer: GeoHub terms; CAL FIRE maps: State public records — wording unverified | attribution | annual | `HAZ_CLASS` | `vhfhsz` |
| `alquist_priolo` | Alquist-Priolo Earthquake Fault Zones | California Geological Survey (republished on GeoHub) | https://geohub.lacity.org/datasets/lahub::alquist-priolo-fault-zones | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/Alquist_Priolo_Fault_Zones/FeatureServer/0 (alt: CGS `CGS_Earthquake_Hazard_Zones/MapServer/0`) | State of California public records (CGS asks for citation) — wording unverified | attribution | annual | `NAME` | `alquist_priolo` |
| `fault_rupture_study_area` | Fault Rupture Study Areas | LA City Planning / LADBS via GeoHub | https://geohub.lacity.org/datasets/lahub::fault-rupture-study-area | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/Fault_Rupture_Study_Area/FeatureServer/0 | GeoHub Terms of Use — wording unverified | attribution | annual | `NAME` | `fault_rupture_study_area` |
| `liquefaction` | Liquefaction Zones (Seismic Hazard Zones) | CGS (republished on GeoHub) | https://geohub.lacity.org/datasets/lahub::liquefaction-areas | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/Liquefaction_Areas/FeatureServer/0 | State public records — wording unverified | attribution | annual | `ZONE` | `liquefaction` |
| `landslide` | Landslide Zones (Seismic Hazard Zones) | CGS (republished on GeoHub) | https://geohub.lacity.org/datasets/lahub::landslide-areas | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/Landslide_Areas/FeatureServer/0 | State public records — wording unverified | attribution | annual | `ZONE` | `landslide` |
| `hpoz` | Historic Preservation Overlay Zones | Office of Historic Resources via GeoHub | https://geohub.lacity.org/datasets/lahub::historic-preservation-overlay-zone-hpoz | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/Historic_Preservation_Overlay_Zone/FeatureServer/0 | GeoHub Terms of Use — wording unverified | attribution | quarterly | `NAME`, `ORDINANCE` | `hpoz` |
| `historic_resource` | Historic-Cultural Monuments / HistoricPlacesLA | Office of Historic Resources via GeoHub | https://geohub.lacity.org/datasets/lahub::historic-cultural-monuments | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/Historic_Cultural_Monuments/FeatureServer/0 | GeoHub Terms of Use — wording unverified | attribution | quarterly | `NAME`, `HCM_NUMBER` (field names unconfirmed) | `historic_resource` |
| `specific_plan` | Specific Plans | LA City Planning via GeoHub | https://geohub.lacity.org/datasets/lahub::specific-plan | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/Specific_Plan/FeatureServer/0 | GeoHub Terms of Use — wording unverified | attribution | quarterly | `SP_NAME`, `ORDINANCE` | `specific_plan` |
| `coastal_zone` | Coastal Zone (single/dual permit jurisdiction) | LA City Planning via GeoHub (Coastal Commission boundary) | https://geohub.lacity.org/datasets/lahub::coastal-zone | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/Coastal_Zone/FeatureServer/0 | GeoHub Terms of Use — wording unverified | attribution | quarterly | `NAME`, `PERMIT_JURISDICTION` | `coastal_zone` |
| `cpio` | Community Plan Implementation Overlay | LA City Planning via GeoHub | https://geohub.lacity.org/datasets/lahub::community-plan-implementation-overlay-cpio | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/Community_Plan_Implementation_Overlay/FeatureServer/0 | GeoHub Terms of Use — wording unverified | attribution | quarterly | `NAME`, `SUBAREA` | `cpio` |
| `ico` | Interim Control Ordinances | LA City Planning via GeoHub | https://geohub.lacity.org/datasets/lahub::interim-control-ordinance | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/Interim_Control_Ordinance/FeatureServer/0 | GeoHub Terms of Use — wording unverified | attribution | monthly | `NAME`, `ORDINANCE` | `ico` |
| `community_plan_area` | Community Plan Areas | LA City Planning via GeoHub | https://geohub.lacity.org/datasets/lahub::community-plan-areas | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/Community_Plan_Areas/FeatureServer/0 | GeoHub Terms of Use — wording unverified | attribution | quarterly | `NAME` | `community_plan_area` |
| `council_district` | Council Districts (adopted 2021) | City of LA via GeoHub | https://geohub.lacity.org/datasets/lahub::council-districts-adopted-2021 | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/Council_Districts_Adopted_2021/FeatureServer/0 | GeoHub Terms of Use — wording unverified | attribution | annual | `DISTRICT`, `NAME` | `council_district` |
| `major_transit_stop` | Major Transit Stops / HQTA | SCAG / LA Metro via GeoHub | https://geohub.lacity.org/datasets/lahub::high-quality-transit-areas-hqta-2045 | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/High_Quality_Transit_Areas_HQTA_2045/FeatureServer/0 | SCAG Regional Data Platform open data (attribution) — wording unverified | attribution | annual | `TYPE` | `major_transit_stop` (AB 2097 parking, ADU parking) |
| `methane_zone` | Methane Zones / Buffer Zones | LADBS via GeoHub | https://geohub.lacity.org/datasets/lahub::methane-zones | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/Methane_Zones/FeatureServer/0 | GeoHub Terms of Use — wording unverified | attribution | annual | `METHANE_ZONE` | `methane_zone` |
| `oil_field` (optional) | Oil Field Areas | LA City Planning / CalGEM via GeoHub | https://geohub.lacity.org/datasets/lahub::oil-fields | https://services5.arcgis.com/7nsPwEMP38bSkCjy/arcgis/rest/services/Oil_Fields/FeatureServer/0 | GeoHub terms; CalGEM data State public records — wording unverified | attribution | annual | `NAME` | `oil_field` |
| `flood_zone` (optional) | FEMA National Flood Hazard Layer | FEMA | https://www.fema.gov/flood-maps/national-flood-hazard-layer | https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/28 | US federal work, public domain | ok | quarterly | `FLD_ZONE`, `ZONE_SUBTY` | `flood_zone` |

Redistribution classes: **ok** = may be bundled and shipped; **attribution** = may be shipped with
credit to the publisher; **runtime_only** = query at runtime / keep in our own PostGIS, never ship
bulk extracts (LA County parcels).

## What could NOT be verified from the build environment

The container that produced this repository could reach PyPI, npm and GitHub only. **None of the
`service_url`s above were reached**, so every catalogue entry carries
`service_url_verified: false`, and the following are best-knowledge rather than confirmed facts:

* the exact ArcGIS item names / layer indexes on `services5.arcgis.com/7nsPwEMP38bSkCjy` (the
  GeoHub organisation) and the County `public.gis.lacounty.gov` MapServer;
* the field names for the HCM (`NAME`, `HCM_NUMBER`), Specific Plan (`SP_NAME`), Coastal Zone
  (`PERMIT_JURISDICTION`), CPIO (`SUBAREA`), VHFHSZ (`HAZ_CLASS`) and HQTA (`TYPE`) layers;
* the exact licence wording on each portal page;
* whether `Shape_Area` on the County parcel service is in square US-survey feet (EPSG:2229). The
  store cross-checks it against the EPSG:2229 geometry area and falls back to geometry when they
  disagree by more than 25 %, so a unit mismatch degrades gracefully.

Verify from a machine with internet access:

```bash
python -m lapc_geo.catalog --verify              # f=pjson against every service_url, checks fields
python -m lapc_geo.catalog --verify --discover   # + GeoHub Hub API / ArcGIS Online search for failures
```

The command writes `data/catalog_verify_report.json` with per-dataset status, missing fields and
proposed replacement URLs. It never edits `datasets.yaml`: apply the proposals by hand, re-run, then
set `service_url_verified: true`. Then re-record the offline fixtures:

```bash
make record-fixtures    # python -m lapc_geo.record_fixtures
```

The shipped fixtures in `packages/geo/fixtures/` are hand-built stand-ins (see the README there);
`sites.json` keeps the expected values with `verified: false` until recorded.

## Sources we deliberately do not use

* **ZIMAS (zimas.lacity.org).** The City's parcel viewer has no documented API and its terms do
  not permit automated access. We do not scrape it. We use the same underlying GeoHub layers and
  tell users to confirm in ZIMAS.
* **SCAG countywide zoning / general plan land use.** Published for regional planning purposes,
  harmonised across jurisdictions and explicitly not authoritative for a parcel; we never use it for
  a determination. The City zoning layer is the only zoning source.
* **Zoneomics** (paid API) is a possible commercial fallback for zoning strings outside the City
  of LA or when GeoHub is down; it is not integrated, and its output would still be labelled as a
  pre-check.
* **Archistar** or other commercial feasibility tools: not consulted; no rule packs, code or UI are
  copied.

## Geocoders

| geocoder | endpoint | terms we honour |
|---|---|---|
| US Census (`census`, default) | `https://geocoding.geo.census.gov/geocoder/locations/onelineaddress?benchmark=Public_AR_Current&format=json` | Public federal service, no key. Keep request volume modest; use the batch endpoint for bulk work. Results are street-segment interpolations, so the point may land on the neighbouring parcel on wide lots — the report shows the matched address and parcel for the user to confirm. |
| Nominatim (`nominatim`, fallback) | `https://nominatim.openstreetmap.org/search?format=jsonv2&limit=1&countrycodes=us` | OSM Nominatim usage policy: max **1 request/second** (enforced in `NominatimGeocoder`), an identifying `User-Agent` (`LAPC_NOMINATIM_USER_AGENT`), no bulk geocoding, results © OpenStreetMap contributors (ODbL). Not for heavy or production use. |
| Fixture (`fixture`) | `packages/geo/fixtures/geocodes.json` | Offline development and tests only. |

**Production should use a paid geocoder** (Esri World Geocoding, Google, Mapbox, Geocodio...) or
LA County's own locator and keep Nominatim out of the request path.

## Data vintage and refresh policy

* Every load records `geo.dataset_vintage(dataset_key, loaded_at, feature_count, source_url)`;
  the API surfaces it as `data.vintage` in each report so a reader can see how old each layer is.
* Target cadence (`refresh` column): zoning weekly; parcels monthly; ICO monthly (time-limited
  ordinances); other City overlays quarterly; hazard and State layers annually; FEMA quarterly.
  `make seed` (`python -m lapc_geo.load --all`) is idempotent and resumable: re-running it upserts by
  source id and sweeps rows that disappeared upstream.
* The fixtures carry `lapc_recorded_at`; `null` means hand-built. A report produced from fixtures
  says `data.mode = "fixtures"` and warns that the site's expected values are unverified.
* When a dataset is missing from the current store its flag is reported as `unknown`, never `no`.
