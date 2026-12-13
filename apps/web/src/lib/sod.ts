import { apiJson } from "@/lib/api";

export type SodRule = {
  id: string;
  title: string;
  why: string;
  sides: { name: string; items: string[] }[];
  sources: { title: string; url: string }[];
  frameworks: Record<string, string[]>;
  origin: string;
};

export type SodMatch = {
  ruleId: string;
  ruleTitle: string;
  key: string;
  label: string;
  kind: string;
  sides: { name: string; via: string[] }[];
  sentence: string;
};

export type SodReport = { snapshotId: string; takenAt: string; rules: SodRule[]; matches: SodMatch[] };

export function getSod(snapshotId: string): Promise<SodReport> {
  return apiJson<SodReport>(`/identity/snapshots/${encodeURIComponent(snapshotId)}/sod`);
}
