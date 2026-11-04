/**
 * Typed access to the canonical sample report (`docs/dev/fixtures/plancheck_report.sample.json`,
 * copied here by the web package; the API validates the same file).
 *
 * A JSON import widens literal strings to `string` and tuples to arrays, so the fixture is
 * narrowed with `as` (TypeScript still checks that every field is *comparable* to the contract
 * type, which catches renamed or missing properties). `Loosen` only relaxes the one tuple in the
 * Phase 1 shape (`parcel.centroid`), which `as` cannot bridge inside a nested object.
 */
import type { PlanCheckReport } from "@/lib/plancheck";

import raw from "./plancheck_report.sample.json";

type Loosen<T> = T extends [number, number]
  ? number[]
  : T extends (infer U)[]
    ? Loosen<U>[]
    : T extends object
      ? { [K in keyof T]: Loosen<T[K]> }
      : T;

/** The sample `PlanCheckReport` (9 findings, 12 markups including one polyline). */
export const sampleReport: PlanCheckReport = (raw as Loosen<PlanCheckReport>) as PlanCheckReport;
