import { API_PREFIX, apiJson } from "@/lib/api";
import type { WitnessCheck } from "@/lib/dockets";
import type { Tenant } from "@/lib/runs";
import { withTenant } from "@/lib/tenant-scope";
import { selectedTenant } from "@/lib/tenant-selection";

export type TenantDisagreement = {
  tenant: Tenant;
  group: string;
  title: string;
  note: string | null;
  failing: WitnessCheck[];
  passing: WitnessCheck[];
};

export type DisagreementReport = { at: string; freshnessDays: number; groups: number; rows: TenantDisagreement[] };

/** Every tenant, or the tenant chosen in the switcher. */
export function getDisagreements(): Promise<DisagreementReport> {
  return apiJson<DisagreementReport>("/witnesses/disagreements");
}

/** A same-origin link for the CSV download (the chosen tenant, or every tenant). */
export function disagreementsCsvHref(): string {
  return `${API_PREFIX}${withTenant("/witnesses/disagreements?format=csv", selectedTenant())}`;
}
