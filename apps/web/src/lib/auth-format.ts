/** Pure helpers for owner sign-in (only used when the API has ADJ_REQUIRE_LOGIN=1). */

export const CSRF_COOKIE = "adj_csrf";
export const CSRF_HEADER = "X-CSRF-Token";

/** The CSRF token the API set at sign-in, read from `document.cookie`. */
export function csrfFromCookie(cookie: string): string | null {
  for (const part of cookie.split(";")) {
    const [name, ...rest] = part.trim().split("=");
    if (name === CSRF_COOKIE) {
      const value = rest.join("=");
      return value ? decodeURIComponent(value) : null;
    }
  }
  return null;
}

/** Where to go after signing in: a local path only, never another site. */
export function safeNext(next: string | null | undefined): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) return "/";
  if (next.startsWith("/login")) return "/";
  return next;
}

export function loginHref(current: string): string {
  const next = safeNext(current);
  return next === "/" ? "/login" : `/login?next=${encodeURIComponent(next)}`;
}
