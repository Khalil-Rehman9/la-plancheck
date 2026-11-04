# lapc_extract

Drawing-set ingestion, sheet classification and fact extraction for the LA residential zoning
plan pre-check (Phase 2). PDF or DXF in; sheets, facts with confidences and sheet references out.
The deterministic rules in `lapc_rules` decide; this package only reads. Every output is a
**pre-check input, not an approval**.

```python
from lapc_extract import extract_drawing_set

result = extract_drawing_set("set.pdf", project_type="single_family")
for fact in result.facts:
    print(fact.key, fact.value, fact.unit, fact.confidence, fact.status, fact.method)
```

* `ingest()` / `ingest_pdf()` / `ingest_dxf()` - PyMuPDF text spans + vector paths, ezdxf
  TEXT/MTEXT/DIMENSION + LINE/LWPOLYLINE/POLYLINE/CIRCLE mapped to a 1600 px wide `raster_px`
  space; `.dwg` raises `UnsupportedFormat`.
* `classify_sheets()` - title-block regexes with the 0.98 / 0.95 / 0.70 / 0.50 / 0.20 ladder; a
  vision backend is consulted only below 0.70.
* `extract_facts()` - one extractor per fact key, the confidence formula and the needs_info policy
  are documented in `lapc_extract/facts.py`; thresholds come from `DEFAULT_THRESHOLDS` merged with
  the `LAPC_EXTRACT_THRESHOLDS` JSON object.
* `parse_dimension()` / `find_dimensions()` - architectural dimension strings; never guess.
* Backends: `DeterministicBackend` (text heuristics, default without `ANTHROPIC_API_KEY`) and
  `ClaudeVisionBackend` (Anthropic Messages API, base64 PNG + structured JSON output, confidences
  capped at 0.9, per-sheet fallback to the deterministic result on any API error, timeout, parse
  failure or refusal, with a warning in `ExtractionResult.warnings`).
* `render_sheet_png()` - PyMuPDF pixmap for PDF, Pillow for DXF.
* `python -m lapc_extract.synth` and `python -m lapc_extract.benchmark` - synthetic corpus and
  benchmark harness, see `benchmarks/README.md`.

## Out of scope (by design, documented here and in `docs/EXTRACTION.md`)

* North arrow and scale bar detection.
* Scale inference from vector geometry (no lengths are measured off line work; only dimension
  strings and tables are read).
* OCR of scanned, raster-only PDFs. A page without a text layer gets the warning
  `page N has no text layer; scanned sets need the vision backend`; the deterministic backend then
  reports the affected facts as `needs_info`.
* DWG. Convert to DXF first; `.dwg` raises `UnsupportedFormat`.

## Unverified in the build environment

The Anthropic API is unreachable where this package was built and `ANTHROPIC_API_KEY` was unset.
`ClaudeVisionBackend` is exercised only through a fake client (request shape, JSON parsing,
confidence clamping, per-sheet fallback) and a `@pytest.mark.live` test. Verify the live path with:

```
LAPC_LIVE=1 ANTHROPIC_API_KEY=sk-... .venv/bin/pytest -q packages/extract -m live
```

## Tests

```
cd /home/user/la-plancheck && LAPC_DATA_MODE=fixtures .venv/bin/pytest -q packages/extract
.venv/bin/ruff check packages/extract && .venv/bin/ruff format --check packages/extract
```
