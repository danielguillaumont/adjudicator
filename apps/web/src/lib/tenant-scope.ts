/**
 * Which tenant the app is looking at. Pure helpers (no imports) so Node's test runner
 * can load them; the browser side lives in tenant-selection.ts.
 *
 * Every API call carries the selected tenant as `tenantId`, except calls that aren't
 * about one tenant (sign-in, health, the tenant list, the portfolio, frameworks).
 * Without a selection no tenantId is sent and the API uses the first tenant by name,
 * the same default the switcher shows (ADR 0020).
 */
export const TENANT_STORAGE_KEY = "adjudicator.tenant";
export const TENANT_URL_PARAM = "tenant";

const UNSCOPED_ROOTS = ["/auth", "/health", "/tenants", "/portfolio", "/frameworks"];
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function isTenantId(value: unknown): value is string {
  return typeof value === "string" && UUID.test(value);
}

export function isTenantScoped(path: string): boolean {
  const pathname = path.split("?")[0];
  return !UNSCOPED_ROOTS.some((root) => pathname === root || pathname.startsWith(`${root}/`));
}

/** Add tenantId to an API path, unless it's unscoped or already names a tenant. */
export function withTenant(path: string, tenantId: string | null | undefined): string {
  if (!isTenantId(tenantId) || !isTenantScoped(path)) return path;
  const [pathname, query = ""] = path.split("?", 2);
  const params = new URLSearchParams(query);
  if (params.has("tenantId")) return path;
  params.set("tenantId", tenantId);
  return `${pathname}?${params.toString()}`;
}

/** The selection: a ?tenant= link wins over the stored choice. Invalid values are ignored. */
export function chooseTenant(urlValue: string | null, storedValue: string | null): string | null {
  if (isTenantId(urlValue)) return urlValue;
  if (isTenantId(storedValue)) return storedValue;
  return null;
}
