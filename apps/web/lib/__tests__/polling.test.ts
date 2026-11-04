import { describe, expect, it } from "vitest";

import type { JobStatus } from "@/lib/plancheck";
import {
  elapsedMs,
  initialState,
  isTerminal,
  nextDelay,
  POLL_TIMEOUT_MS,
  reduce,
  type PollState,
} from "@/lib/polling";

function job(status: JobStatus["status"]): JobStatus {
  return {
    job_id: "j1",
    status,
    created_at: "2026-11-04T18:00:00Z",
    updated_at: "2026-11-04T18:00:01Z",
    progress: { step: status === "done" ? "done" : "extract", pct: status === "done" ? 100 : 30, message: "" },
    input: {
      filename: "set.pdf",
      content_type: "application/pdf",
      size_bytes: 1,
      address: "605 S Irving Blvd",
      apn: null,
      project_type: "single_family",
    },
    error: status === "failed" ? { code: "extraction_failed", message: "boom" } : null,
    report: null,
    links: { self: "/plancheck/jobs/j1", json: "", pdf: "", file: "" },
  };
}

/** Run `n` running responses + ticks from a fresh state; returns the state after the last tick. */
function afterRounds(n: number, start = 0): PollState {
  let s = initialState(start);
  let now = start;
  for (let i = 0; i < n; i++) {
    s = reduce(s, { type: "response", job: job("running"), now });
    now += s.delayMs ?? 0;
    s = reduce(s, { type: "tick", now });
  }
  return s;
}

describe("nextDelay", () => {
  it("grows 1 s, 1 s, 2 s, 3 s, 5 s and caps at 5 s", () => {
    expect([0, 1, 2, 3, 4, 5, 6, 50].map(nextDelay)).toEqual([
      1000, 1000, 2000, 3000, 5000, 5000, 5000, 5000,
    ]);
  });

  it("treats negative or non-finite attempts as the first delay", () => {
    expect(nextDelay(-1)).toBe(1000);
    expect(nextDelay(Number.NaN)).toBe(1000);
  });
});

describe("reduce", () => {
  it("starts fetching and waits with the next delay after a running response", () => {
    const s0 = initialState(0);
    expect(s0.phase).toBe("fetching");
    const s1 = reduce(s0, { type: "response", job: job("running"), now: 0 });
    expect(s1.phase).toBe("waiting");
    expect(s1.delayMs).toBe(1000);
    expect(s1.attempt).toBe(1);
    expect(s1.job?.status).toBe("running");
    const s2 = reduce(s1, { type: "tick", now: 1000 });
    expect(s2.phase).toBe("fetching");
    expect(s2.delayMs).toBeNull();
  });

  it("walks the delay ladder across successive responses", () => {
    const delays: number[] = [];
    let s = initialState(0);
    let now = 0;
    for (let i = 0; i < 6; i++) {
      s = reduce(s, { type: "response", job: job("queued"), now });
      delays.push(s.delayMs ?? -1);
      now += s.delayMs ?? 0;
      s = reduce(s, { type: "tick", now });
    }
    expect(delays).toEqual([1000, 1000, 2000, 3000, 5000, 5000]);
  });

  it("is terminal on done and ignores later events", () => {
    const s = reduce(initialState(0), { type: "response", job: job("done"), now: 0 });
    expect(s.phase).toBe("done");
    expect(isTerminal(s.phase)).toBe(true);
    expect(reduce(s, { type: "tick", now: 5000 })).toBe(s);
    expect(reduce(s, { type: "hidden", now: 5000 })).toBe(s);
    expect(reduce(s, { type: "error", message: "x", now: 5000 })).toBe(s);
  });

  it("is terminal on failed", () => {
    const s = reduce(initialState(0), { type: "response", job: job("failed"), now: 0 });
    expect(s.phase).toBe("failed");
    expect(s.job?.error?.code).toBe("extraction_failed");
    expect(reduce(s, { type: "response", job: job("running"), now: 1 })).toBe(s);
  });

  it("keeps polling through transient errors and stops on a fatal one", () => {
    const s1 = reduce(initialState(0), { type: "error", message: "network", now: 0 });
    expect(s1.phase).toBe("waiting");
    expect(s1.error).toBe("network");
    expect(s1.consecutiveErrors).toBe(1);
    const s2 = reduce(reduce(s1, { type: "tick", now: 1000 }), {
      type: "response",
      job: job("running"),
      now: 1000,
    });
    expect(s2.error).toBeNull();
    expect(s2.consecutiveErrors).toBe(0);
    const fatal = reduce(s2, { type: "error", message: "job_not_found", now: 2000, fatal: true });
    expect(fatal.phase).toBe("failed");
    expect(fatal.error).toBe("job_not_found");
  });

  it("times out after 10 minutes", () => {
    const s = afterRounds(3);
    const late = reduce(s, { type: "response", job: job("running"), now: POLL_TIMEOUT_MS + 1 });
    expect(late.phase).toBe("timed_out");
    expect(isTerminal(late.phase)).toBe(true);
    const viaTick = reduce(
      reduce(initialState(0), { type: "response", job: job("running"), now: 0 }),
      { type: "tick", now: POLL_TIMEOUT_MS },
    );
    expect(viaTick.phase).toBe("timed_out");
  });

  it("pauses while the tab is hidden and resumes with an immediate fetch", () => {
    const waiting = reduce(initialState(0), { type: "response", job: job("running"), now: 0 });
    const hidden = reduce(waiting, { type: "hidden", now: 500 });
    expect(hidden.phase).toBe("paused");
    expect(hidden.delayMs).toBeNull();
    // Nothing moves while paused.
    expect(reduce(hidden, { type: "tick", now: 2000 })).toBe(hidden);
    expect(reduce(hidden, { type: "response", job: job("running"), now: 2000 })).toBe(hidden);
    expect(reduce(hidden, { type: "hidden", now: 2000 })).toBe(hidden);
    const visible = reduce(hidden, { type: "visible", now: 60_500 });
    expect(visible.phase).toBe("fetching");
    expect(visible.pausedMs).toBe(60_000);
    expect(visible.pausedAt).toBeNull();
  });

  it("does not count hidden time towards the timeout", () => {
    const waiting = reduce(initialState(0), { type: "response", job: job("running"), now: 0 });
    const hidden = reduce(waiting, { type: "hidden", now: 1000 });
    const back = reduce(hidden, { type: "visible", now: POLL_TIMEOUT_MS + 1000 });
    expect(back.phase).toBe("fetching");
    expect(elapsedMs(back, POLL_TIMEOUT_MS + 1000)).toBe(1000);
    const stillRunning = reduce(back, { type: "response", job: job("running"), now: POLL_TIMEOUT_MS + 1500 });
    expect(stillRunning.phase).toBe("waiting");
  });

  it("ignores visible when not paused", () => {
    const s = initialState(0);
    expect(reduce(s, { type: "visible", now: 10 })).toBe(s);
  });
});
