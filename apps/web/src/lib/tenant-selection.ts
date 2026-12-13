import { TENANT_STORAGE_KEY, TENANT_URL_PARAM, chooseTenant, isTenantId } from "@/lib/tenant-scope";

function stored(): string | null {
  try {
    return window.localStorage.getItem(TENANT_STORAGE_KEY);
  } catch {
    return null;
  }
}

/** The tenant the app is looking at, or null for the API's default (first by name). */
export function selectedTenant(): string | null {
  if (typeof window === "undefined") return null;
  const fromUrl = new URLSearchParams(window.location.search).get(TENANT_URL_PARAM);
  const chosen = chooseTenant(fromUrl, stored());
  // A shared ?tenant= link becomes the remembered choice, so it survives navigation.
  if (chosen && chosen === fromUrl && chosen !== stored()) rememberTenant(chosen);
  return chosen;
}

export function rememberTenant(tenantId: string | null): void {
  try {
    if (isTenantId(tenantId)) window.localStorage.setItem(TENANT_STORAGE_KEY, tenantId);
    else window.localStorage.removeItem(TENANT_STORAGE_KEY);
  } catch {
    // Storage unavailable (private mode, sandboxed preview): the choice lasts this page only.
  }
}

/**
 * Open a tenant (or all tenants, with null) at a path, the current page by default,
 * with a full load so every screen fetches that tenant's data.
 */
export function openTenant(tenantId: string | null, path?: string): void {
  rememberTenant(tenantId);
  const url = new URL(path ?? window.location.href, window.location.href);
  url.searchParams.delete(TENANT_URL_PARAM);
  if (isTenantId(tenantId)) url.searchParams.set(TENANT_URL_PARAM, tenantId);
  window.location.assign(url.toString());
}
