/**
 * The browser talks only to the web origin; `/api/*` is forwarded to the API
 * at runtime. These pure helpers decide what may be forwarded.
 */
export const DEFAULT_API_URL = "http://127.0.0.1:8400";

/** Request headers forwarded upstream. Everything else is dropped. */
export const FORWARDED_REQUEST_HEADERS = [
  "accept",
  "authorization",
  "content-type",
  "cookie",
  "x-adjudicator-client",
  "x-csrf-token",
] as const;

/** Largest request body forwarded (the API's 50 MB upload cap plus form overhead). */
export const MAX_FORWARDED_BODY_BYTES = 51 * 1024 * 1024;

/** True when a declared Content-Length is over the forwarding cap. */
export function bodyTooLarge(contentLength: string | null): boolean {
  if (contentLength === null) return false;
  const size = Number(contentLength);
  return Number.isFinite(size) && size > MAX_FORWARDED_BODY_BYTES;
}

/** Response headers passed back to the browser. */
export const FORWARDED_RESPONSE_HEADERS = [
  "content-disposition",
  "content-type",
  "set-cookie",
  "cache-control",
  // The writ summary preview is HTML; keep the API's lock-down headers on it.
  "content-security-policy",
  "x-content-type-options",
  "x-adjudicator-ledger-seq",
] as const;

const SAFE_SEGMENT = /^[A-Za-z0-9._~-]+$/;

/**
 * Build the upstream URL, or return null when the path is not a plain
 * relative API path (no `..`, no encoded slashes, no scheme tricks).
 */
export function upstreamUrl(base: string, segments: string[], search: string): string | null {
  if (segments.length === 0) return null;
  for (const segment of segments) {
    if (!SAFE_SEGMENT.test(segment) || segment === "." || segment === "..") return null;
  }
  const root = new URL(base);
  if (root.protocol !== "http:" && root.protocol !== "https:") return null;
  const path = `${root.pathname.replace(/\/$/, "")}/api/${segments.join("/")}`;
  const target = new URL(path, root);
  target.search = search;
  if (target.origin !== root.origin) return null;
  return target.toString();
}

export function pickHeaders(source: Headers, allowed: readonly string[]): Headers {
  const result = new Headers();
  for (const name of allowed) {
    if (name === "set-cookie") {
      for (const cookie of source.getSetCookie?.() ?? []) result.append(name, cookie);
      continue;
    }
    const value = source.get(name);
    if (value !== null) result.set(name, value);
  }
  return result;
}
