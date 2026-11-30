/**
 * The static, read-only demo (`ADJ_STATIC_DEMO=1` builds; published under /demo/).
 * Pure module: no React, no fetch. Also used by the recorder (e2e/record-demo.spec.ts),
 * so the keys it writes are exactly the keys the demo looks up.
 */

export const STATIC_DEMO = process.env.NEXT_PUBLIC_ADJ_STATIC_DEMO === "1";

/** Path prefix of the exported app, e.g. "/adjudicator/demo"; empty for a normal build. */
export const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH ?? "";

export const DEMO_READ_ONLY = "Read-only demo — run it locally to try this.";
export const DEMO_NOT_RECORDED =
  "This view isn't recorded in the read-only demo. Run Adjudicator locally to explore everything.";

/** POSTs that only read (they change nothing), so the demo may replay them. */
export const READ_ONLY_POSTS = ["/access/campaigns/preview"] as const;

/** The explainer site that hosts the demo (BASE_PATH without its trailing /demo). */
export const SITE_PATH = `${BASE_PATH.replace(/\/demo\/?$/, "")}/`;

/** The published sample writ, which stands in for the writ preview in the demo. */
export const SAMPLE_WRIT_URL = `${SITE_PATH}sample-writ/`;

/** A static asset under the app's base path (plain <img> and <a> don't add it). */
export function assetPath(path: string): string {
  return `${BASE_PATH}${path}`;
}

/** Stable JSON: object keys sorted, so equal bodies give equal keys. */
export function canonicalJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonicalJson).join(",")}]`;
  if (value && typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>)
      .filter(([, v]) => v !== undefined)
      .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
    return `{${entries.map(([k, v]) => `${JSON.stringify(k)}:${canonicalJson(v)}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

/**
 * The lookup key for an API request: method, path (as the browser encodes it) and the
 * query sorted by name then value. Read-only POSTs add their canonical JSON body.
 * `path` is relative to /api, e.g. "/runs?limit=20".
 */
export function demoKey(path: string, method = "GET", body?: string | null): string {
  const url = new URL(path, "http://demo.invalid");
  const pairs = [...url.searchParams.entries()].sort(([a, x], [b, y]) =>
    a === b ? (x < y ? -1 : x > y ? 1 : 0) : a < b ? -1 : 1,
  );
  const query = new URLSearchParams(pairs).toString();
  let key = `${method.toUpperCase()} ${url.pathname}${query ? `?${query}` : ""}`;
  if (method.toUpperCase() !== "GET" && body) {
    let parsed: unknown = body;
    try {
      parsed = JSON.parse(body);
    } catch {
      // not JSON: keep the raw text
    }
    key += ` ${canonicalJson(parsed)}`;
  }
  return key;
}

export function isReadOnlyPost(path: string): boolean {
  const pathname = new URL(path, "http://demo.invalid").pathname;
  return (READ_ONLY_POSTS as readonly string[]).includes(pathname);
}
