#!/usr/bin/env node
/**
 * Tiny stand-in for the plan-check API, for `plancheck.e2e.mjs --api mock`.
 *
 * It serves the canonical sample report (`lib/__fixtures__/plancheck_report.sample.json`), the
 * uploaded PDF as `/file`, and PNG rasters rendered by `lapc_extract.render_sheet_png`. Facts,
 * findings and markups are the fixture's, not an analysis of the uploaded set: this exists only
 * so the viewer can be exercised end to end before `POST /plancheck/jobs` is available.
 *
 *   node e2e/mock-api.mjs [--port 8000] [--pdf /tmp/lapc-e2e/single_family_01.pdf]
 *                         [--python /home/user/la-plancheck/.venv/bin/python] [--running-polls 2]
 */
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const args = parseArgs(process.argv.slice(2));
const PORT = Number(args.port ?? 8000);
const PYTHON = args.python ?? resolve(here, "../../../.venv/bin/python");
const RUNNING_POLLS = Number(args["running-polls"] ?? 2);
const FIXTURE = JSON.parse(
  readFileSync(resolve(here, "../lib/__fixtures__/plancheck_report.sample.json"), "utf8"),
);
const JOB_ID = FIXTURE.job_id;

const state = {
  pdf: args.pdf ? readFileSync(resolve(args.pdf)) : null,
  filename: args.pdf ? args.pdf.split("/").pop() : "single_family_01.pdf",
  address: FIXTURE.input.address,
  projectType: FIXTURE.input.project_type,
  createdAt: null,
  polls: 0,
  pngs: new Map(),
};

function parseArgs(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a.startsWith("--")) {
      const key = a.slice(2);
      const next = argv[i + 1];
      if (next !== undefined && !next.startsWith("--")) {
        out[key] = next;
        i++;
      } else out[key] = "true";
    }
  }
  return out;
}

/** Render every page of the current PDF to PNG with the extract package's raster helper. */
function renderPngs() {
  if (!state.pdf) return;
  const dir = mkdtempSync(join(tmpdir(), "lapc-mock-"));
  const pdfPath = join(dir, "set.pdf");
  writeFileSync(pdfPath, state.pdf);
  const script = [
    "import sys, pathlib",
    "from lapc_extract import ingest, render_sheet_png",
    "pdf, out = sys.argv[1], pathlib.Path(sys.argv[2])",
    "ds = ingest(pdf)",
    "for i in range(ds.page_count):",
    "    (out / f'{i}.png').write_bytes(render_sheet_png(ds, i, dpi=72))",
    "print(ds.page_count)",
  ].join("\n");
  const count = Number(execFileSync(PYTHON, ["-c", script, pdfPath, dir], { encoding: "utf8" }).trim());
  state.pngs.clear();
  for (let i = 0; i < count; i++) state.pngs.set(i, readFileSync(join(dir, `${i}.png`)));
  console.log(`[mock-api] rendered ${count} sheet PNGs to ${dir}`);
}

/** Minimal multipart/form-data parser: returns {fields, file: {filename, data} | null}. */
function parseMultipart(body, contentType) {
  const m = /boundary=(?:"([^"]+)"|([^;]+))/i.exec(contentType ?? "");
  if (!m) return { fields: {}, file: null };
  const boundary = Buffer.from(`--${m[1] ?? m[2]}`);
  const fields = {};
  let file = null;
  let start = body.indexOf(boundary);
  while (start !== -1) {
    const next = body.indexOf(boundary, start + boundary.length);
    if (next === -1) break;
    const part = body.subarray(start + boundary.length + 2, next - 2); // skip CRLF after boundary and before next
    const sep = part.indexOf("\r\n\r\n");
    if (sep !== -1) {
      const headers = part.subarray(0, sep).toString("utf8");
      const data = part.subarray(sep + 4);
      const name = /name="([^"]*)"/i.exec(headers)?.[1];
      const filename = /filename="([^"]*)"/i.exec(headers)?.[1];
      if (filename !== undefined) file = { filename, data };
      else if (name) fields[name] = data.toString("utf8");
    }
    start = next;
  }
  return { fields, file };
}

function report() {
  return {
    ...FIXTURE,
    generated_at: new Date().toISOString(),
    input: {
      ...FIXTURE.input,
      filename: state.filename,
      size_bytes: state.pdf?.length ?? FIXTURE.input.size_bytes,
      address: state.address,
      project_type: state.projectType,
    },
    source: { ...FIXTURE.source, page_count: state.pngs.size || FIXTURE.source.page_count },
    sheets: FIXTURE.sheets.filter((s) => state.pngs.size === 0 || s.page_index < state.pngs.size),
    warnings: [
      "MOCK API: facts, findings and markups are the sample fixture's, not an analysis of the uploaded file.",
      ...FIXTURE.warnings,
    ],
  };
}

const STEPS = ["ingest", "classify", "extract", "feasibility", "checks", "markups", "summary", "render"];

function jobStatus() {
  const done = state.polls > RUNNING_POLLS;
  const stepIndex = Math.min(STEPS.length - 1, state.polls);
  const now = new Date().toISOString();
  return {
    job_id: JOB_ID,
    status: done ? "done" : state.polls === 0 ? "queued" : "running",
    created_at: state.createdAt ?? now,
    updated_at: now,
    progress: done
      ? { step: "done", pct: 100, message: "Report ready" }
      : { step: STEPS[stepIndex], pct: Math.round((stepIndex / STEPS.length) * 100), message: `mock: ${STEPS[stepIndex]}` },
    input: report().input,
    error: null,
    report: done ? report() : null,
    links: {
      self: `/plancheck/jobs/${JOB_ID}`,
      json: `/plancheck/jobs/${JOB_ID}/report.json`,
      pdf: `/plancheck/jobs/${JOB_ID}/report.pdf`,
      file: `/plancheck/jobs/${JOB_ID}/file`,
    },
  };
}

function send(res, status, body, headers = {}) {
  const isBuffer = Buffer.isBuffer(body);
  res.writeHead(status, {
    "access-control-allow-origin": "*",
    "access-control-allow-headers": "authorization, content-type, accept",
    "access-control-allow-methods": "GET, POST, OPTIONS",
    "content-type": isBuffer ? headers["content-type"] ?? "application/octet-stream" : "application/json",
    ...headers,
  });
  res.end(isBuffer ? body : JSON.stringify(body));
}

function error(res, status, code, message) {
  send(res, status, { detail: { code, message } });
}

function readBody(req) {
  return new Promise((resolveBody) => {
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => resolveBody(Buffer.concat(chunks)));
  });
}

const server = createServer(async (req, res) => {
  const url = new URL(req.url, `http://localhost:${PORT}`);
  const path = url.pathname;
  if (req.method === "OPTIONS") return send(res, 204, Buffer.alloc(0));

  if (path === "/health") {
    return send(res, 200, {
      status: "ok",
      data_mode: "fixtures",
      rules_version: FIXTURE.feasibility.envelope.rules_version,
      summary_backend: "template",
      jobs_mode: "mock",
      app_db: "memory",
      storage: "memory",
      vision_backend: "deterministic",
      auth_mode: "none",
      billing_mode: "off",
    });
  }
  if (path === "/me") {
    return send(res, 200, { user_id: "anonymous", email: null, auth_mode: "none", billing_mode: "off", credits: null });
  }
  if (path === "/billing/checkout") return error(res, 404, "billing_disabled", "Billing is off in the mock API.");

  if (path === "/plancheck/jobs" && req.method === "POST") {
    const body = await readBody(req);
    const { fields, file } = parseMultipart(body, req.headers["content-type"]);
    if (!file) return error(res, 422, "validation_error", "file is required");
    if (!/\.(pdf|dxf)$/i.test(file.filename)) {
      return error(res, 400, "unsupported_file_type", `${file.filename} is not a PDF or DXF`);
    }
    if (!fields.address && !fields.apn) return error(res, 422, "validation_error", "address or apn is required");
    if (file.data.subarray(0, 5).toString() === "%PDF-") {
      state.pdf = file.data;
      state.filename = file.filename;
      renderPngs();
    }
    state.address = fields.address ?? null;
    state.projectType = fields.project_type || null;
    state.createdAt = new Date().toISOString();
    state.polls = 0;
    console.log(`[mock-api] job created for ${file.filename} (${file.data.length} bytes), ${fields.address ?? fields.apn}`);
    return send(res, 202, { job_id: JOB_ID, status: "queued", links: { self: `/plancheck/jobs/${JOB_ID}` } });
  }
  if (path === "/plancheck/jobs" && req.method === "GET") {
    return send(res, 200, { jobs: state.createdAt ? [jobStatus()] : [] });
  }

  const m = /^\/plancheck\/jobs\/([^/]+)(\/.*)?$/.exec(path);
  if (m) {
    if (m[1] !== JOB_ID) return error(res, 404, "job_not_found", `No job ${m[1]}`);
    const sub = m[2] ?? "";
    if (sub === "") {
      state.polls += 1;
      return send(res, 200, jobStatus());
    }
    const done = state.polls > RUNNING_POLLS;
    if (sub === "/report.json") {
      return done ? send(res, 200, report()) : error(res, 409, "job_not_done", "Job is still running");
    }
    if (sub === "/report.pdf") {
      if (!done) return error(res, 409, "job_not_done", "Job is still running");
      // Stand-in: the real API renders a report PDF; the mock streams the uploaded set.
      return send(res, 200, state.pdf ?? Buffer.alloc(0), {
        "content-type": "application/pdf",
        "content-disposition": `inline; filename="report-${JOB_ID}.pdf"`,
      });
    }
    if (sub === "/file") {
      return send(res, 200, state.pdf ?? Buffer.alloc(0), {
        "content-type": "application/pdf",
        "content-disposition": `inline; filename="${state.filename}"`,
      });
    }
    const sheet = /^\/sheets\/(\d+)\.png$/.exec(sub);
    if (sheet) {
      const png = state.pngs.get(Number(sheet[1]));
      if (!png) return error(res, 404, "sheet_not_found", `No sheet ${sheet[1]}`);
      // `?w=` is accepted and ignored: the browser scales the raster.
      return send(res, 200, png, { "content-type": "image/png" });
    }
  }
  if (path === "/feasibility/report.pdf") {
    return send(res, 200, state.pdf ?? Buffer.alloc(0), { "content-type": "application/pdf" });
  }
  return error(res, 404, "not_found", `No route ${req.method} ${path}`);
});

if (state.pdf) renderPngs();
server.listen(PORT, () => console.log(`[mock-api] listening on http://localhost:${PORT} (job ${JOB_ID})`));
