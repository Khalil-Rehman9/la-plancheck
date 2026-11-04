import { afterEach, describe, expect, it, vi } from "vitest";

import { sampleReport } from "@/lib/__fixtures__/sample";
import {
  absoluteApiUrl,
  apiErrorTitle,
  codeForStatus,
  createPlanCheckJob,
  feasibilityPdfUrl,
  fetchJob,
  jobFileUrl,
  jobReportJsonUrl,
  jobReportPdfUrl,
  jobSheetPngUrl,
  parseApiError,
  type ApiErrorCode,
} from "@/lib/api";
import {
  FACT_KEYS,
  FACT_SPECS,
  factLabel,
  findingStatusLabel,
  formatBytes,
  formatFactValue,
  PLANCHECK_DISCLAIMER,
  summariseStats,
  type Finding,
  type Markup,
  type PlanCheckReport,
  type SheetInfo,
} from "@/lib/plancheck";

// A typed import: the fixture must be comparable to the contract shape for this file to compile.
const report: PlanCheckReport = sampleReport;

const REPORT_KEYS = [
  "job_id",
  "schema_version",
  "kind",
  "disclaimer",
  "generated_at",
  "input",
  "source",
  "feasibility",
  "sheets",
  "facts",
  "findings",
  "markups",
  "commonly_cited",
  "summary",
  "stats",
  "extraction",
  "usage",
  "links",
  "warnings",
];

describe("sample fixture", () => {
  it("has exactly the contract's top-level keys and schema 2.0", () => {
    expect(Object.keys(report).sort()).toEqual([...REPORT_KEYS].sort());
    expect(report.schema_version).toBe("2.0");
    expect(report.kind).toBe("pre_check");
    expect(report.disclaimer).toBe(PLANCHECK_DISCLAIMER);
    expect(report.feasibility.schema_version).toBe("1.1");
    expect(report.feasibility.findings).toHaveLength(report.findings.length);
    expect(report.feasibility.proposal?.source).toBe("extraction");
  });

  it("has 9 findings and 12 markups including one polyline", () => {
    expect(report.findings).toHaveLength(9);
    expect(report.markups).toHaveLength(12);
    expect(report.markups.filter((m: Markup) => m.kind === "polyline")).toHaveLength(1);
    expect(report.markups.filter((m: Markup) => m.status === "fact")).toHaveLength(4);
  });

  it("pins the sub-model key sets (SheetInfo, Markup, Finding)", () => {
    const sheet: SheetInfo = report.sheets[0];
    expect(Object.keys(sheet).sort()).toEqual(
      [
        "page_index",
        "sheet_number",
        "title",
        "kind",
        "width",
        "height",
        "coord_space",
        "thumbnail_url",
        "raster_url",
        "classification_confidence",
        "classification_method",
      ].sort(),
    );
    const markup: Markup = report.markups[0];
    expect(Object.keys(markup).sort()).toEqual(
      ["id", "page_index", "kind", "coords", "coord_space", "color", "label", "finding_id", "fact_key", "status"].sort(),
    );
    const finding: Finding = report.findings[0];
    expect(Object.keys(finding).sort()).toEqual(
      [
        "finding_id",
        "rule_id",
        "title",
        "category",
        "check",
        "status",
        "measured",
        "limit",
        "unit",
        "message",
        "explanation",
        "citation",
        "sheet_refs",
        "fact_keys",
        "review_status",
        "severity",
      ].sort(),
    );
    for (const f of report.findings) {
      expect(f.citation.code).toMatch(/LAMC|Gov\. Code/);
      expect(Array.isArray(f.sheet_refs)).toBe(true);
    }
  });

  it("uses the pinned FACT_SPECS labels and units for every extracted fact", () => {
    expect(FACT_KEYS).toHaveLength(30);
    for (const fact of report.facts) {
      expect(FACT_SPECS[fact.key], fact.key).toBeDefined();
      expect(fact.label).toBe(FACT_SPECS[fact.key].label);
      if (fact.status === "ok") expect(fact.unit).toBe(FACT_SPECS[fact.key].unit);
      if (fact.status === "needs_info") expect(fact.value).toBeNull();
    }
    expect(factLabel("proposed_rfa_sqft")).toBe("Residential floor area (total)");
    expect(factLabel("unknown_key")).toBe("unknown_key");
  });

  it("summariseStats reproduces the fixture's stats", () => {
    expect(summariseStats(report)).toEqual(report.stats);
    expect(summariseStats({ findings: [], facts: [], sheets: [] })).toEqual({
      findings: { pass: 0, fail: 0, needs_info: 0, not_applicable: 0 },
      facts: { ok: 0, needs_info: 0 },
      sheets_by_kind: {},
    });
  });
});

describe("display helpers", () => {
  it("formats fact values", () => {
    expect(formatFactValue(39005, "sq ft")).toBe("39,005 sq ft");
    expect(formatFactValue(34.5, "ft")).toBe("34.5 ft");
    expect(formatFactValue(true)).toBe("yes");
    expect(formatFactValue(false)).toBe("no");
    expect(formatFactValue("grade")).toBe("grade");
    expect(formatFactValue(null, "ft")).toBe("—");
    expect(formatFactValue({ "1": 3900, "2": 2950 }, "sq ft")).toBe("1: 3,900 · 2: 2,950 sq ft");
  });

  it("labels statuses and byte sizes", () => {
    expect(findingStatusLabel("needs_info")).toBe("Needs info");
    expect(findingStatusLabel("fact")).toBe("Fact");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(184233)).toBe("180 KB");
    expect(formatBytes(62 * 1024 * 1024)).toBe("62.0 MB");
  });
});

describe("URL builders", () => {
  afterEach(() => vi.unstubAllEnvs());

  it("builds the root-relative job paths", () => {
    expect(jobSheetPngUrl("abc", 2)).toBe("/plancheck/jobs/abc/sheets/2.png");
    expect(jobSheetPngUrl("abc", 2, 240)).toBe("/plancheck/jobs/abc/sheets/2.png?w=240");
    expect(jobFileUrl("abc")).toBe("/plancheck/jobs/abc/file");
    expect(jobReportPdfUrl("abc")).toBe("/plancheck/jobs/abc/report.pdf");
    expect(jobReportJsonUrl("abc")).toBe("/plancheck/jobs/abc/report.json");
    expect(jobFileUrl("a/b")).toBe("/plancheck/jobs/a%2Fb/file");
  });

  it("matches the fixture's links and sheet URLs", () => {
    const id = report.job_id;
    expect(jobFileUrl(id)).toBe(report.links.file);
    expect(jobReportPdfUrl(id)).toBe(report.links.pdf);
    expect(jobReportJsonUrl(id)).toBe(report.links.json);
    expect(jobSheetPngUrl(id, 1, 240)).toBe(report.sheets[1].thumbnail_url);
    expect(jobSheetPngUrl(id, 1)).toBe(report.sheets[1].raster_url);
    expect(jobFileUrl(id)).toBe(report.source.file_url);
  });

  it("builds the feasibility PDF URL for an address or APN", () => {
    expect(feasibilityPdfUrl({ address: "605 S Irving Blvd, Los Angeles, CA 90005" })).toBe(
      "/feasibility/report.pdf?address=605+S+Irving+Blvd%2C+Los+Angeles%2C+CA+90005",
    );
    expect(feasibilityPdfUrl({ apn: "5503-016-001", include_summary: false })).toBe(
      "/feasibility/report.pdf?apn=5503-016-001&include_summary=false",
    );
    expect(feasibilityPdfUrl({})).toBe("/feasibility/report.pdf");
  });

  it("absoluteApiUrl prefixes the API base and passes absolute URLs through", () => {
    vi.stubEnv("NEXT_PUBLIC_API_URL", "http://api.test:8000/");
    expect(absoluteApiUrl(report.links.pdf)).toBe(`http://api.test:8000${report.links.pdf}`);
    expect(absoluteApiUrl("plancheck/jobs/x/file")).toBe("http://api.test:8000/plancheck/jobs/x/file");
    expect(absoluteApiUrl("https://cdn.example.com/r.pdf")).toBe("https://cdn.example.com/r.pdf");
    expect(absoluteApiUrl("//cdn.example.com/r.pdf")).toBe("//cdn.example.com/r.pdf");
    expect(absoluteApiUrl(absoluteApiUrl(report.links.pdf))).toBe(`http://api.test:8000${report.links.pdf}`);
  });

  it("absoluteApiUrl is idempotent for a relative /api base", () => {
    vi.stubEnv("NEXT_PUBLIC_API_URL", "/api");
    expect(absoluteApiUrl("/plancheck/jobs/x/file")).toBe("/api/plancheck/jobs/x/file");
    expect(absoluteApiUrl("/api/plancheck/jobs/x/file")).toBe("/api/plancheck/jobs/x/file");
  });
});

describe("parseApiError: Phase 2 codes", () => {
  const cases: Array<[number, ApiErrorCode]> = [
    [400, "unsupported_file_type"],
    [413, "upload_too_large"],
    [402, "payment_required"],
    [401, "unauthorized"],
    [403, "job_forbidden"],
    [404, "job_not_found"],
    [409, "job_not_done"],
    [404, "sheet_not_found"],
    [404, "billing_disabled"],
  ];

  it.each(cases)("maps HTTP %i {detail: {code: %s}}", (status, code) => {
    const err = parseApiError(status, { detail: { code, message: `msg ${code}` } });
    expect(err.status).toBe(status);
    expect(err.code).toBe(code);
    expect(err.message).toBe(`msg ${code}`);
    expect(apiErrorTitle(code)).not.toBe("Request failed");
  });

  it("infers the code from the status when a proxy strips the body", () => {
    expect(parseApiError(413, "<html>Request Entity Too Large</html>").code).toBe("upload_too_large");
    expect(parseApiError(401, null).code).toBe("unauthorized");
    expect(parseApiError(402, { detail: "no credit" }).code).toBe("payment_required");
    expect(codeForStatus(500)).toBe("http_error");
    expect(apiErrorTitle("made_up")).toBe("Request failed");
  });
});

describe("job client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
  });

  it("POSTs multipart to /plancheck/jobs without forcing a content-type", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_URL", "http://api.test");
    const fetchMock = vi.fn(
      async () =>
        new Response(JSON.stringify({ job_id: "j1", status: "queued", links: { self: "/plancheck/jobs/j1" } }), {
          status: 202,
          headers: { "content-type": "application/json" },
        }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const fd = new FormData();
    fd.set("address", "605 S Irving Blvd");
    const created = await createPlanCheckJob(fd);
    expect(created.job_id).toBe("j1");
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("http://api.test/plancheck/jobs");
    expect(init.method).toBe("POST");
    expect(init.body).toBe(fd);
    expect((init.headers as Record<string, string>)["content-type"]).toBeUndefined();
    expect((init.headers as Record<string, string>).authorization).toBeUndefined();
  });

  it("throws ApiError with the job_not_found code", async () => {
    vi.stubEnv("NEXT_PUBLIC_API_URL", "http://api.test");
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(JSON.stringify({ detail: { code: "job_not_found", message: "nope" } }), {
            status: 404,
            headers: { "content-type": "application/json" },
          }),
      ),
    );
    await expect(fetchJob("missing")).rejects.toMatchObject({ code: "job_not_found", status: 404 });
  });
});
