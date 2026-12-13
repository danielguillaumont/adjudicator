import { apiJson } from "@/lib/api";

export type AuthMethod = { name: string; enabled: boolean; weak: boolean; text: string };
export type PostureOverview = {
  tenant: { id: string; displayName: string } | null;
  methodsTakenAt: string | null;
  migration: string | null;
  methods: AuthMethod[];
  methodChanges: { at: string; lines: string[] }[];
  score: string | null;
  days: { day: string; current: string; max: string }[];
  scoreChanges: string[];
};

export function getPosture(): Promise<PostureOverview> {
  return apiJson<PostureOverview>("/posture");
}
