import { CSRF_HEADER, csrfFromCookie, loginHref } from "@/lib/auth-format";
import { ApiError, errorMessage, withTimeout } from "@/lib/request";

/** Same-origin API path; the web server proxies it to the Adjudicator API. */
export const API_PREFIX = "/api";

/** Writes carry this header; the API refuses writes without it (cross-site guard). */
export const CLIENT_HEADER = "X-Adjudicator-Client";

/**
 * Headers for a write: the client header, and the CSRF token when the owner
 * is signed in (the API requires it then; without sign-in there is none).
 */
export function writeHeaders(extra: Record<string, string> = {}): Record<string, string> {
  const headers: Record<string, string> = { [CLIENT_HEADER]: "web", ...extra };
  const csrf = typeof document === "undefined" ? null : csrfFromCookie(document.cookie);
  if (csrf) headers[CSRF_HEADER] = csrf;
  return headers;
}

/** A 401 means sign-in is on and the session ended: go to the sign-in page. */
export function redirectToSignIn(): void {
  if (typeof window === "undefined" || window.location.pathname === "/login") return;
  window.location.assign(loginHref(`${window.location.pathname}${window.location.search}`));
}

async function readBody(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

export async function apiJson<T>(path: string, init: RequestInit = {}, timeoutMs?: number): Promise<T> {
  return withTimeout(async (signal) => {
    const response = await fetch(`${API_PREFIX}${path}`, { cache: "no-store", ...init, signal });
    const body = await readBody(response);
    if (response.status === 401 && !path.startsWith("/auth/")) redirectToSignIn();
    if (!response.ok) throw new ApiError(errorMessage(response.status, body), response.status);
    return body as T;
  }, timeoutMs);
}

export type Health = { status: string; database: string };

export function getHealth(): Promise<Health> {
  return apiJson<Health>("/health", {}, 5_000);
}
