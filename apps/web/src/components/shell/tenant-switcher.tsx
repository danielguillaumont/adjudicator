"use client";

import { useEffect, useState } from "react";

import { type Tenant, listTenants } from "@/lib/runs";
import { openTenant, selectedTenant } from "@/lib/tenant-selection";

/**
 * Which tenant every screen shows. Hidden with fewer than two tenants. "All tenants"
 * is no choice: lists (runs, ledger, portfolio) show every tenant, and single-tenant
 * screens show the first tenant by name, as the API does (ADR 0020).
 */
export function TenantSwitcher() {
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [current, setCurrent] = useState("");

  useEffect(() => {
    let live = true;
    listTenants()
      .then((rows) => {
        if (!live) return;
        setTenants(rows);
        const chosen = selectedTenant();
        setCurrent(rows.some((t) => t.id === chosen) ? (chosen as string) : "");
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);

  if (tenants.length < 2) return null;
  return (
    <label className="flex min-w-0 items-center gap-2 text-[12px] text-text-muted">
      <span className="hidden sm:inline">Tenant</span>
      <select
        aria-label="Tenant"
        value={current}
        onChange={(event) => openTenant(event.target.value || null)}
        className="h-8 max-w-[150px] truncate rounded-[7px] sm:max-w-[220px] border border-border bg-surface px-2 text-[12px] text-text-primary"
      >
        <option value="">All tenants</option>
        {tenants.map((tenant) => (
          <option key={tenant.id} value={tenant.id}>
            {tenant.displayName}
          </option>
        ))}
      </select>
    </label>
  );
}
