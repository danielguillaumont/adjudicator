"use client";

import { useEffect, useState } from "react";

import { type Tenant, listTenants } from "@/lib/runs";
import { selectedTenant, switchTenant } from "@/lib/tenant-selection";

/**
 * Which tenant every screen shows. Hidden with fewer than two tenants. Without a
 * choice the first tenant by name is shown, as the API does (ADR 0020).
 */
export function TenantSwitcher() {
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [current, setCurrent] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    listTenants()
      .then((rows) => {
        if (!live) return;
        setTenants(rows);
        const chosen = selectedTenant();
        setCurrent(rows.some((t) => t.id === chosen) ? chosen : (rows[0]?.id ?? null));
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);

  if (tenants.length < 2 || current === null) return null;
  return (
    <label className="flex min-w-0 items-center gap-2 text-[12px] text-text-muted">
      <span className="hidden sm:inline">Tenant</span>
      <select
        aria-label="Tenant"
        value={current}
        onChange={(event) => switchTenant(event.target.value)}
        className="h-8 max-w-[220px] truncate rounded-[7px] border border-border bg-surface px-2 text-[12px] text-text-primary"
      >
        {tenants.map((tenant) => (
          <option key={tenant.id} value={tenant.id}>
            {tenant.displayName}
          </option>
        ))}
      </select>
    </label>
  );
}
