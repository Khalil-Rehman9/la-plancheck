/**
 * Auth and billing mode switches for the browser (`NEXT_PUBLIC_AUTH_MODE`, `NEXT_PUBLIC_BILLING_MODE`).
 *
 * UNVERIFIED: the Clerk JS SDK is not installed in this repository and Clerk is unreachable from
 * the build environment, so the `window.Clerk` path has never run against a real session. It
 * follows Clerk's documented browser API (`window.Clerk.session.getToken()`); a developer with
 * Clerk keys verifies it by loading the Clerk script in `app/layout.tsx` and checking that
 * `GET /me` on an API started with `LAPC_AUTH_MODE=clerk` returns their user id. Without Clerk the
 * token is read from `localStorage["lapc_dev_token"]`, which lets a developer paste a session JWT
 * for manual testing.
 */

export type AuthMode = "none" | "clerk";
export type BillingMode = "off" | "stripe";

export const DEV_TOKEN_STORAGE_KEY = "lapc_dev_token";

interface ClerkSessionLike {
  getToken(): Promise<string | null>;
}

interface ClerkLike {
  session?: ClerkSessionLike | null;
  user?: { primaryEmailAddress?: { emailAddress?: string } | null } | null;
}

declare global {
  interface Window {
    Clerk?: ClerkLike;
  }
}

/** `NEXT_PUBLIC_AUTH_MODE` lower-cased; anything other than `clerk` means `none`. */
export function authMode(): AuthMode {
  return process.env.NEXT_PUBLIC_AUTH_MODE?.trim().toLowerCase() === "clerk" ? "clerk" : "none";
}

/** `NEXT_PUBLIC_BILLING_MODE` lower-cased; anything other than `stripe` means `off`. */
export function billingMode(): BillingMode {
  return process.env.NEXT_PUBLIC_BILLING_MODE?.trim().toLowerCase() === "stripe" ? "stripe" : "off";
}

/** The dev token from localStorage, or null (also null outside a browser or when storage throws). */
export function readDevToken(): string | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(DEV_TOKEN_STORAGE_KEY);
    const token = raw?.trim();
    return token && token.length > 0 ? token : null;
  } catch {
    return null;
  }
}

/**
 * Bearer token for API requests: `window.Clerk.session.getToken()` when the Clerk script is
 * present, else the dev token. Null when neither exists or outside a browser.
 */
export async function getAuthToken(): Promise<string | null> {
  if (typeof window === "undefined") return null;
  const session = window.Clerk?.session;
  if (session && typeof session.getToken === "function") {
    try {
      const token = await session.getToken();
      if (token) return token;
    } catch {
      // Fall through to the dev token.
    }
  }
  return readDevToken();
}

/** `{Authorization: Bearer ...}` when auth mode is `clerk` and a token exists, else `{}`. */
export async function authHeaders(): Promise<Record<string, string>> {
  if (authMode() !== "clerk") return {};
  const token = await getAuthToken();
  return token ? { authorization: `Bearer ${token}` } : {};
}
