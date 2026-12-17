/**
 * Primary destinations. A destination is added only when its feature exists
 * (design system §14). Themed names always carry a plain description.
 */
export const destinations = {
  overview: { href: "/", label: "Overview", description: "Posture at a glance" },
  import: { href: "/import", label: "Import results", description: "Add ScubaGear, Maester or Prowler output" },
  runs: { href: "/runs", label: "Runs", description: "Results and changes between runs" },
  portfolio: { href: "/portfolio", label: "Portfolio", description: "Every tenant, the ones needing attention first" },
  dockets: { href: "/dockets", label: "Dockets", description: "Controls and their evidence" },
  witnesses: { href: "/witnesses", label: "Disagreements", description: "Where two tools disagree about the same setting" },
  documents: { href: "/documents", label: "Policy documents", description: "Policies with owners and review dates" },
  policy: { href: "/policy", label: "Policy repository", description: "Evidence as code: reviewed settings, syncs and drift" },
  posture: { href: "/posture", label: "Sign-in methods", description: "Authentication methods and Microsoft Secure Score" },
  ca: { href: "/conditional-access", label: "Conditional Access", description: "Every policy in plain English, and every change" },
  drift: { href: "/drift", label: "Drift", description: "Configuration drift from Microsoft TCM, kept for good" },
  writs: { href: "/writs", label: "Writs", description: "Evidence packs, signed for auditors" },
  requests: { href: "/requests", label: "Requests", description: "Auditors' evidence request lists, answered" },
  ledger: { href: "/ledger", label: "Ledger", description: "Evidence history, signed and hash-linked" },
  frameworks: { href: "/frameworks", label: "Frameworks", description: "Controls and check mappings" },
  snapshots: { href: "/access/snapshots", label: "Snapshots", description: "Who has access, from Microsoft Graph" },
  campaigns: { href: "/access/campaigns", label: "Campaigns", description: "Access reviews: keep or revoke each grant" },
  tier0: { href: "/access/tier0", label: "Paths to tier 0", description: "Who can become a Global Administrator, and how" },
  sod: { href: "/access/sod", label: "Separation of duties", description: "People who hold both sides of a toxic combination" },
  workloads: { href: "/access/workloads", label: "Workload identities", description: "Apps and service principals, riskiest first" },
  collection: { href: "/collection", label: "Collection", description: "Ingest tokens for scheduled collectors" },
  alerts: { href: "/alerts", label: "Alerts", description: "Webhooks and Microsoft Teams" },
} as const;

export type Destination = keyof typeof destinations;

export const navigationGroups: { label: string; items: Destination[] }[] = [
  { label: "Evidence", items: ["overview", "portfolio", "import", "runs", "dockets", "ca", "posture", "drift", "witnesses", "ledger", "writs", "requests", "documents", "policy"] },
  { label: "Excommunicado · Access reviews", items: ["campaigns", "snapshots", "tier0", "sod", "workloads"] },
  { label: "Setup", items: ["frameworks", "collection", "alerts"] },
];

function under(pathname: string, href: string): boolean {
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function activeDestination(pathname: string): Destination | null {
  if (pathname === "/") return "overview";
  for (const [key, item] of Object.entries(destinations)) {
    if (item.href !== "/" && under(pathname, item.href)) return key as Destination;
  }
  return null;
}
