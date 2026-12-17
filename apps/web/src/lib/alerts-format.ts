/** Pure helpers for the Collection and Alerts screens. */

export type AlertKind = "privileged_grant" | "drift" | "stale_ruling" | "overdue_campaign" | "expiring_credential" | "document_review";
export type ChannelKind = "generic" | "teams";

export type Delivery = {
  attemptedAt: string;
  status: "sent" | "failed" | "test" | "nothing_new";
  alertCount: number;
  httpStatus: number | null;
  error: string | null;
};

export const CHANNEL_KIND_LABELS: Record<ChannelKind, string> = {
  generic: "Generic webhook (JSON)",
  teams: "Microsoft Teams (Workflows webhook)",
};

function day(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("en-GB", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "UTC" }) + " UTC";
}

/** One line about a channel's last delivery. */
export function deliveryLine(delivery: Delivery | null): string {
  if (!delivery) return "Nothing sent yet.";
  const when = day(delivery.attemptedAt);
  if (delivery.status === "failed") return `Last attempt failed ${when}: ${delivery.error ?? "unknown error"}`;
  if (delivery.status === "test") return `Test sent ${when}.`;
  if (delivery.status === "nothing_new") return `Checked ${when}: nothing new.`;
  const plural = delivery.alertCount === 1 ? "" : "s";
  return `Sent ${delivery.alertCount} alert${plural} ${when}.`;
}

/** The PowerShell to run the collector with a freshly created token. */
export function collectorCommand(origin: string, tool: "Maester" | "ScubaGear" = "Maester"): string {
  const tokenFile = String.raw`"$env:USERPROFILE\.adjudicator\ingest-token.xml"`;
  const script = String.raw`.\collectors\Invoke-AdjudicatorCollection.ps1`;
  return [
    "# Once: store the token for your Windows account (DPAPI-protected).",
    String.raw`New-Item -ItemType Directory -Force "$env:USERPROFILE\.adjudicator" | Out-Null`,
    `Read-Host -AsSecureString 'Ingest token' | Export-Clixml ${tokenFile}`,
    "# Each run (or as a Scheduled Task):",
    `${script} -AdjudicatorUrl ${origin} -Tool ${tool} -TokenPath ${tokenFile}`,
  ].join("\n");
}

/** How many of the current alerts each channel would be sent (the dry run). */
export function pendingCount(alerts: { pendingFor: string[] }[], channelId: string): number {
  return alerts.filter((a) => a.pendingFor.includes(channelId)).length;
}
