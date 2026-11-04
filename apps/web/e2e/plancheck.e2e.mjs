#!/usr/bin/env node
/**
 * End-to-end check of the plan-check UI with the preinstalled Playwright (plain node, not vitest).
 *
 *   node e2e/plancheck.e2e.mjs [--api real|mock] [--web http://localhost:3000]
 *                              [--api-url http://localhost:8000] [--timeout 180]
 *
 * Expects the web app on `--web` and the API on `--api-url` (see README for the inline-mode API
 * command). With `--api mock` it starts `e2e/mock-api.mjs` itself on the `--api-url` port.
 * Steps: generate a synthetic set, upload `single_family_01.pdf` with the Getty House address and
 * project type single_family, wait for the report, assert the viewer/findings/disclaimer/download
 * contract and save screenshots to `e2e/screenshots/{upload,report,sheet}.png`. Exit code 1 on
 * the first failed assertion.
 */
import { execFileSync, spawn } from "node:child_process";
import { existsSync, mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const here = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(here, "../../..");
const args = parseArgs(process.argv.slice(2));
const API_MODE = args.api ?? "real";
const WEB = (args.web ?? "http://localhost:3000").replace(/\/+$/, "");
const API_URL = (args["api-url"] ?? "http://localhost:8000").replace(/\/+$/, "");
const TIMEOUT_S = Number(args.timeout ?? 180);
const SYNTH_DIR = args["synth-dir"] ?? "/tmp/lapc-e2e";
const PYTHON = args.python ?? join(repoRoot, ".venv/bin/python");
const ADDRESS = "605 S Irving Blvd, Los Angeles, CA 90005";
const SCREENSHOTS = join(here, "screenshots");

function parseArgs(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (!a.startsWith("--")) continue;
    const next = argv[i + 1];
    if (next !== undefined && !next.startsWith("--")) {
      out[a.slice(2)] = next;
      i++;
    } else out[a.slice(2)] = "true";
  }
  return out;
}

function log(msg) {
  console.log(`[e2e] ${msg}`);
}

function assert(cond, msg) {
  if (!cond) throw new Error(`assertion failed: ${msg}`);
  log(`ok - ${msg}`);
}

async function waitForHttp(url, seconds) {
  const deadline = Date.now() + seconds * 1000;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url);
      if (res.ok) return true;
    } catch {
      // not up yet
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  return false;
}

async function main() {
  mkdirSync(SCREENSHOTS, { recursive: true });

  log(`generating the synthetic set in ${SYNTH_DIR}`);
  execFileSync(PYTHON, ["-m", "lapc_extract.synth", "--out", SYNTH_DIR, "--seed", "7", "--count-per-type", "1"], {
    stdio: "inherit",
  });
  const pdfPath = join(SYNTH_DIR, "single_family_01.pdf");
  assert(existsSync(pdfPath), `synthetic set exists at ${pdfPath}`);

  let mock = null;
  if (API_MODE === "mock") {
    const port = new URL(API_URL).port || "80";
    log(`starting the mock API on port ${port}`);
    mock = spawn(process.execPath, [join(here, "mock-api.mjs"), "--port", port, "--python", PYTHON], {
      stdio: "inherit",
    });
  }
  assert(await waitForHttp(`${API_URL}/health`, 30), `API answers at ${API_URL}/health (mode: ${API_MODE})`);
  assert(await waitForHttp(`${WEB}/plancheck`, 60), `web answers at ${WEB}/plancheck`);

  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1400, height: 1000 } });
  const consoleErrors = [];
  page.on("pageerror", (err) => consoleErrors.push(String(err)));

  try {
    await page.goto(`${WEB}/plancheck`, { waitUntil: "networkidle" });
    assert(
      (await page.getByText("Pre-check, not approval", { exact: false }).count()) >= 2,
      "upload page shows the disclaimer at the top and the bottom",
    );

    await page.locator('input[type="file"]').setInputFiles(pdfPath);
    await page.locator("#plancheck-address").fill(ADDRESS);
    await page.locator("#project-type").click();
    await page.getByRole("option", { name: "Single-family dwelling" }).click();
    assert(
      (await page.locator("#project-type").getAttribute("data-project-type")) === "single_family",
      "project type single_family selected",
    );
    await page.waitForTimeout(400); // let the select's close animation finish before the screenshot
    await page.screenshot({ path: join(SCREENSHOTS, "upload.png"), fullPage: true });

    await page.locator("button[data-submit]").click();
    await page.waitForURL(/\/plancheck\/[^/?]+/, { timeout: 30_000 });
    const jobUrl = page.url();
    log(`job page ${jobUrl}`);

    const reportLocator = page.locator("[data-plancheck-report]");
    const errorLocator = page.locator("[data-job-error]");
    const started = Date.now();
    while (Date.now() - started < TIMEOUT_S * 1000) {
      if ((await reportLocator.count()) > 0) break;
      if ((await errorLocator.count()) > 0) {
        const code = await errorLocator.getAttribute("data-job-error");
        throw new Error(`job failed with code ${code}: ${await errorLocator.innerText()}`);
      }
      await page.waitForTimeout(1000);
    }
    assert((await reportLocator.count()) > 0, `report rendered within ${TIMEOUT_S} s`);

    // Canvas with non-blank pixels (PDF.js rendered something).
    const canvas = page.locator("canvas[data-sheet-canvas]");
    await canvas.waitFor({ state: "visible", timeout: 60_000 });
    const nonBlank = await page.waitForFunction(
      () => {
        const c = document.querySelector("canvas[data-sheet-canvas]");
        if (!c || c.width === 0) return 0;
        const ctx = c.getContext("2d");
        const { data } = ctx.getImageData(0, 0, c.width, c.height);
        let count = 0;
        for (let i = 0; i < data.length; i += 4 * 97) {
          if (data[i + 3] !== 0 && (data[i] < 250 || data[i + 1] < 250 || data[i + 2] < 250)) count++;
        }
        return count;
      },
      null,
      { timeout: 60_000, polling: 500 },
    );
    assert((await nonBlank.jsonValue()) > 0, "canvas has non-blank pixels");

    const initialSheet = await page.locator("[data-sheet-viewer]").getAttribute("data-sheet-viewer");
    const markupCount = await page.locator("svg [data-markup]").count();
    assert(markupCount >= 3, `initially shown sheet ${initialSheet} has >= 3 markups (${markupCount})`);
    await page.screenshot({ path: join(SCREENSHOTS, "report.png"), fullPage: true });

    // Click the first failing finding; fall back to the first finding that has a markup.
    let row = page.locator('[data-finding-row][data-status="fail"]').first();
    if ((await row.count()) === 0) {
      log("no fail finding in this report; using the first finding row with a markup instead");
      const ids = await page.locator("svg [data-markup][data-finding]:not([data-finding=''])").evaluateAll((els) =>
        els.map((e) => e.getAttribute("data-finding")),
      );
      assert(ids.length > 0, "some finding has a markup");
      row = page.locator(`[data-finding-row="${ids[0]}"]`).first();
    }
    const findingId = await row.getAttribute("data-finding-row");
    const rowStatus = await row.getAttribute("data-status");
    await row.click();
    const highlighted = page.locator(`svg [data-markup][data-finding="${findingId}"][data-highlighted="true"]`);
    await highlighted.first().waitFor({ state: "attached", timeout: 15_000 });
    const targetPage = await highlighted.first().evaluate((el) =>
      el.closest("[data-markup-layer]")?.getAttribute("data-markup-layer"),
    );
    const activeTab = await page.locator('[data-sheet-tab][data-state="active"]').getAttribute("data-sheet-tab");
    assert(activeTab === targetPage, `clicking ${findingId} (${rowStatus}) switched to its sheet tab (${activeTab})`);
    assert((await highlighted.count()) >= 1, `markup of ${findingId} has data-highlighted="true"`);
    assert(
      new URL(page.url()).searchParams.get("finding") === findingId,
      `deep link ?finding=${findingId} written to the URL`,
    );

    // The two DisclaimerBanner alerts (top and bottom). The summary may quote the disclaimer too,
    // so count banners, not text nodes.
    const disclaimers = await page
      .locator('[role="alert"]', { hasText: "Facts were extracted from the uploaded drawings" })
      .count();
    assert(disclaimers === 2, `plan-check disclaimer banner appears twice (${disclaimers})`);

    const pdfHref = await page.locator('a[data-download="report.pdf"]').getAttribute("href");
    assert(pdfHref && pdfHref.endsWith("/report.pdf"), `Download report.pdf href ends with /report.pdf (${pdfHref})`);
    assert(
      (await page.locator("text=/\\b(approved|compliant)\\b/i").count()) === 0,
      "the page never says approved or compliant",
    );

    await page.locator("[data-sheet-stage]").scrollIntoViewIfNeeded();
    await page.locator("[data-sheet-viewer]").screenshot({ path: join(SCREENSHOTS, "sheet.png") });
    log(`screenshots saved to ${SCREENSHOTS}`);
    if (consoleErrors.length > 0) log(`page errors (non-fatal): ${consoleErrors.join(" | ")}`);
    log(`PASS (api mode: ${API_MODE})`);
  } finally {
    await browser.close();
    if (mock) mock.kill();
  }
}

main().catch((err) => {
  console.error(`[e2e] FAIL: ${err instanceof Error ? err.message : err}`);
  process.exit(1);
});
