import { apiJson } from "@/lib/api";
import type { Tenant } from "@/lib/runs";
import type { Tool } from "@/lib/runs-format";

export type PortfolioSource = { tool: Tool; lastRunAt: string | null; quiet: boolean };

export type PortfolioRow = {
  tenant: Tenant;
  frameworks: Record<string, Record<string, number>>;
  sources: PortfolioSource[];
  activeDrift: number | null;
  privilegedUnreviewed: number | null;
  accessSummary: string | null;
  lastWritAt: string | null;
  attention: string[];
};

export type Portfolio = {
  at: string;
  quietDays: number;
  frameworks: { key: string; name: string }[];
  tenants: PortfolioRow[];
};

export function getPortfolio(): Promise<Portfolio> {
  return apiJson<Portfolio>("/portfolio");
}
