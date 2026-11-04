/**
 * Pure state machine for polling `GET /plancheck/jobs/{id}` (no timers, no React, no network).
 *
 * The component feeds events in (`tick` when a delay elapsed, `response` with the job, `error`,
 * `hidden` / `visible` from the Page Visibility API) and acts on the returned phase:
 * `fetching` -> call the API; `waiting` -> arm a timer for `delayMs`; `paused` -> do nothing until
 * `visible`; `done` / `failed` / `timed_out` are terminal and ignore every further event.
 *
 * Delays grow 1 s, 1 s, 2 s, 3 s, 5 s and stay at 5 s. Polling times out after 10 minutes of
 * un-paused wall-clock time (time spent hidden does not count).
 */
import type { JobStatus } from "@/lib/plancheck";

export const POLL_DELAYS_MS: readonly number[] = [1000, 1000, 2000, 3000, 5000];
export const POLL_MAX_DELAY_MS = 5000;
export const POLL_TIMEOUT_MS = 10 * 60 * 1000;

/** Delay before poll number `attempt` (0-based): 1 s, 1 s, 2 s, 3 s, then 5 s for ever. */
export function nextDelay(attempt: number): number {
  if (!Number.isFinite(attempt) || attempt < 0) return POLL_DELAYS_MS[0];
  return POLL_DELAYS_MS[Math.min(Math.floor(attempt), POLL_DELAYS_MS.length - 1)];
}

export type PollPhase =
  | "fetching"
  | "waiting"
  | "paused"
  | "done"
  | "failed"
  | "timed_out";

export const TERMINAL_PHASES: ReadonlySet<PollPhase> = new Set(["done", "failed", "timed_out"]);

export interface PollState {
  phase: PollPhase;
  /** Number of responses (or errors) received so far; drives `nextDelay`. */
  attempt: number;
  /** Wall-clock ms when polling started. */
  startedAt: number;
  /** Ms spent hidden (excluded from the timeout). */
  pausedMs: number;
  /** When the current pause began, or null. */
  pausedAt: number | null;
  /** The phase to resume to after a pause. */
  resumePhase: "fetching" | "waiting";
  /** Delay to arm when `phase === "waiting"`. */
  delayMs: number | null;
  /** Latest job status, if any. */
  job: JobStatus | null;
  /** Latest transport / API error message, if any. */
  error: string | null;
  consecutiveErrors: number;
}

export type PollEvent =
  | { type: "tick"; now: number }
  | { type: "response"; job: JobStatus; now: number }
  | { type: "error"; message: string; now: number; fatal?: boolean }
  | { type: "hidden"; now: number }
  | { type: "visible"; now: number };

/** Fresh state: fetch immediately. */
export function initialState(now: number): PollState {
  return {
    phase: "fetching",
    attempt: 0,
    startedAt: now,
    pausedMs: 0,
    pausedAt: null,
    resumePhase: "fetching",
    delayMs: null,
    job: null,
    error: null,
    consecutiveErrors: 0,
  };
}

/** True for `done`, `failed` and `timed_out`. */
export function isTerminal(phase: PollPhase): boolean {
  return TERMINAL_PHASES.has(phase);
}

/** Un-paused milliseconds since polling started. */
export function elapsedMs(state: PollState, now: number): number {
  const paused = state.pausedMs + (state.pausedAt !== null ? now - state.pausedAt : 0);
  return Math.max(0, now - state.startedAt - paused);
}

function timedOut(state: PollState, now: number): boolean {
  return elapsedMs(state, now) >= POLL_TIMEOUT_MS;
}

function scheduleNext(state: PollState, now: number): PollState {
  if (timedOut(state, now)) return { ...state, phase: "timed_out", delayMs: null };
  const delayMs = nextDelay(state.attempt);
  return { ...state, phase: "waiting", resumePhase: "waiting", attempt: state.attempt + 1, delayMs };
}

/** Apply one event. Terminal states never change. */
export function reduce(state: PollState, event: PollEvent): PollState {
  if (isTerminal(state.phase)) return state;

  switch (event.type) {
    case "hidden": {
      if (state.phase === "paused") return state;
      return {
        ...state,
        phase: "paused",
        pausedAt: event.now,
        resumePhase: state.phase === "waiting" ? "waiting" : "fetching",
        delayMs: null,
      };
    }
    case "visible": {
      if (state.phase !== "paused") return state;
      const pausedMs = state.pausedMs + Math.max(0, event.now - (state.pausedAt ?? event.now));
      const resumed: PollState = { ...state, pausedMs, pausedAt: null };
      if (timedOut(resumed, event.now)) return { ...resumed, phase: "timed_out", delayMs: null };
      // Coming back to the tab: refresh at once rather than finishing the old delay.
      return { ...resumed, phase: "fetching", delayMs: null };
    }
    case "tick": {
      if (state.phase === "paused") return state;
      if (timedOut(state, event.now)) return { ...state, phase: "timed_out", delayMs: null };
      if (state.phase === "waiting") return { ...state, phase: "fetching", delayMs: null };
      return state;
    }
    case "response": {
      if (state.phase === "paused") return state;
      const next: PollState = {
        ...state,
        job: event.job,
        error: null,
        consecutiveErrors: 0,
      };
      if (event.job.status === "done") return { ...next, phase: "done", delayMs: null };
      if (event.job.status === "failed") return { ...next, phase: "failed", delayMs: null };
      return scheduleNext(next, event.now);
    }
    case "error": {
      if (state.phase === "paused") return state;
      const next: PollState = {
        ...state,
        error: event.message,
        consecutiveErrors: state.consecutiveErrors + 1,
      };
      if (event.fatal) return { ...next, phase: "failed", delayMs: null };
      return scheduleNext(next, event.now);
    }
  }
}
