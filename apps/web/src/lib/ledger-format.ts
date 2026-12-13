/** Pure helpers for ledger rows. No imports, so Node's test runner can load it. */

export type LedgerPayload = Record<string, unknown>;

const TOOL_LABELS: Record<string, string> = { scubagear: "ScubaGear", maester: "Maester", prowler: "Prowler", tcm: "Microsoft TCM", manual: "Manual" };

function text(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value : null;
}

/** One line naming what an entry is about, built only from known payload fields. */
export function linkedSummary(entryType: string, payload: LedgerPayload): string {
  if (entryType === "run.imported") {
    const tool = TOOL_LABELS[text(payload.tool) ?? ""] ?? "Tool";
    const version = text(payload.toolVersion);
    const count = typeof payload.resultCount === "number" ? payload.resultCount : null;
    const executed = text(payload.executedAt);
    const when = executed ? ` from ${executed.slice(0, 16).replace("T", " ")} UTC` : "";
    const results = count === null ? "" : `, ${count} results`;
    return `${tool}${version ? ` ${version}` : ""} run${when}${results}`;
  }
  if (entryType === "tenant.created") {
    return text(payload.displayName) ?? "Tenant";
  }
  if (entryType === "mapping.decided") {
    const check = text(payload.checkRef) ?? "check";
    const control = text(payload.controlRef) ?? "control";
    const framework = text(payload.framework);
    const verb = payload.decision === "approve" ? "Approved" : payload.decision === "reject" ? "Rejected" : "Decided";
    return `${verb} ${check} → ${framework ? `${framework} ` : ""}${control}`;
  }
  if (entryType === "ruling.recorded") {
    const decision = text(payload.decision)?.replace("_", " ") ?? "ruling";
    return `Ruling on ${text(payload.controlRef) ?? "control"}: ${decision}`;
  }
  if (entryType === "exception.created") {
    const until = text(payload.expiresAt)?.slice(0, 10);
    return `Exception for ${text(payload.controlRef) ?? "control"}${until ? ` until ${until}` : ""}`;
  }
  if (entryType === "document.added") {
    return `${text(payload.title) ?? "File"} attached to ${text(payload.controlRef) ?? "control"}`;
  }
  if (entryType === "writ.exported") {
    const from = text(payload.periodFrom);
    const to = text(payload.periodTo);
    const raw = payload.includesRaw === true ? ", with raw output" : "";
    return `Writ for ${text(payload.framework) ?? "framework"}${from && to ? `, ${from} to ${to}` : ""}${raw}`;
  }
  if (entryType === "catalog.synced") {
    const catalogs = Array.isArray(payload.catalogs) ? payload.catalogs.length : 0;
    const changes = (payload.changes ?? {}) as Record<string, unknown>;
    const added = typeof changes.mappingsAdded === "number" ? changes.mappingsAdded : 0;
    return `${catalogs} framework catalogs, ${added} curated mappings added`;
  }
  if (entryType === "identity.snapshot") {
    const taken = text(payload.takenAt);
    const counts = (payload.counts ?? {}) as Record<string, unknown>;
    const grants = typeof counts.grants === "number" ? `, ${counts.grants} grants` : "";
    const partial = payload.completeness === "partial" ? " (partial)" : "";
    const when = taken ? ` from ${taken.slice(0, 16).replace("T", " ")} UTC` : "";
    return `Identity snapshot${when}${grants}${partial}`;
  }
  if (entryType === "campaign.created") {
    const items = typeof payload.items === "number" ? `, ${payload.items} items` : "";
    return `Access review “${text(payload.name) ?? "untitled"}” started${items}`;
  }
  if (entryType === "review.decided") {
    const decision = DECISION_WORDS[text(payload.decision) ?? ""] ?? "Decided";
    const via = payload.via === "sheet" ? " (offline sheet)" : "";
    return `${decision}: ${text(payload.principal) ?? "account"} · ${text(payload.resource) ?? "access"}${via}`;
  }
  if (entryType === "campaign.sheet_exported") {
    const rows = typeof payload.rows === "number" ? `${payload.rows} rows` : "rows";
    return `Reviewer sheet for ${text(payload.reviewer) ?? "all reviewers"}, ${rows} (${text(payload.format) ?? "file"})`;
  }
  if (entryType === "campaign.sheet_imported") {
    const decided = typeof payload.decided === "number" ? payload.decided : 0;
    return `Reviewer sheet imported, ${decided} decision${decided === 1 ? "" : "s"} recorded`;
  }
  if (entryType === "campaign.completed") {
    const counts = (payload.counts ?? {}) as Record<string, unknown>;
    const revoke = typeof counts.revoke === "number" ? `, ${counts.revoke} to revoke` : "";
    return `Access review “${text(payload.name) ?? "untitled"}” completed${revoke}`;
  }
  if (entryType === "campaign.delegated") {
    const n = typeof payload.items === "number" ? payload.items : 0;
    return `${n} review item${n === 1 ? "" : "s"} delegated to ${text(payload.to) ?? "another reviewer"}`;
  }
  if (entryType === "campaign.reminded") {
    const reviewers = payload.reviewers && typeof payload.reviewers === "object" ? Object.keys(payload.reviewers as object).length : 0;
    return `Reminder recorded for ${reviewers} reviewer${reviewers === 1 ? "" : "s"} with items waiting`;
  }
  if (entryType === "remediation.planned") {
    const items = Array.isArray(payload.items) ? payload.items.length : 0;
    return `${items} revocation${items === 1 ? "" : "s"} planned`;
  }
  if (entryType === "remediation.script_generated") {
    const n = typeof payload.inScript === "number" ? payload.inScript : 0;
    return `Revocation script downloaded, ${n} revocation${n === 1 ? "" : "s"} in it`;
  }
  if (entryType === "remediation.dry_run") {
    const n = typeof payload.wouldChange === "number" ? payload.wouldChange : 0;
    return `Dry run: ${n} revocation${n === 1 ? "" : "s"} would be carried out, nothing changed`;
  }
  if (entryType === "owner.password_set") {
    const name = text(payload.username) ?? "owner";
    return payload.created === true ? `Owner account “${name}” created` : `Owner password changed for “${name}”`;
  }
  if (entryType === "ingest_token.created") return `Ingest token “${text(payload.name) ?? "unnamed"}” created (upload runs only)`;
  if (entryType === "ingest_token.revoked") return `Ingest token “${text(payload.name) ?? "unnamed"}” revoked`;
  if (entryType === "alert_channel.created") {
    const kind = payload.kind === "teams" ? "Microsoft Teams" : "webhook";
    return `Alert channel “${text(payload.name) ?? "unnamed"}” added (${kind})`;
  }
  if (entryType === "alert_channel.removed") return `Alert channel “${text(payload.name) ?? "unnamed"}” removed`;
  const subject = `${text(payload.principal) ?? "account"} · ${text(payload.resource) ?? "access"}`;
  if (entryType === "remediation.executed") return `Revoked by Adjudicator: ${subject}`;
  if (entryType === "remediation.failed") return `Revocation failed: ${subject}`;
  if (entryType === "remediation.verified") return `Revocation verified: ${subject}`;
  if (entryType === "remediation.not_observed") return `Revocation not observed: ${subject}`;
  if (entryType === "access.settings_changed") {
    const limit = typeof payload.globalAdminLimit === "number" ? `Global Admin limit ${payload.globalAdminLimit}` : "";
    const domains = Array.isArray(payload.partnerDomains) ? `${payload.partnerDomains.length} partner domains` : "";
    return [domains, limit].filter(Boolean).join(", ") || "Access review settings";
  }
  return "";
}

const DECISION_WORDS: Record<string, string> = { keep: "Keep", revoke: "Revoke", needs_info: "Needs info" };

/** The artifact this entry commits to, if any (short form for display). */
export function linkedArtifact(payload: LedgerPayload): string | null {
  const sha = text(payload.artifactSha256);
  return sha && /^[0-9a-f]{64}$/.test(sha) ? sha : null;
}

/** Where a ledger entry's subject lives in the app, or null. */
export function linkedHref(entryType: string, payload: LedgerPayload): string | null {
  const runId = typeof payload.runId === "string" ? payload.runId : null;
  if (entryType === "run.imported" && runId) return `/runs?run=${encodeURIComponent(runId)}`;
  const framework = typeof payload.framework === "string" ? payload.framework : null;
  const control = typeof payload.controlRef === "string" ? payload.controlRef : null;
  if (["ruling.recorded", "exception.created", "document.added"].includes(entryType) && framework && control) {
    return `/dockets?framework=${encodeURIComponent(framework)}&control=${encodeURIComponent(control)}`;
  }
  if (entryType === "mapping.decided" || entryType === "catalog.synced") return "/frameworks";
  if (entryType === "writ.exported") return "/writs";
  const snapshotId = typeof payload.snapshotId === "string" ? payload.snapshotId : null;
  if (entryType === "identity.snapshot" && snapshotId) return `/access/snapshots?snapshot=${encodeURIComponent(snapshotId)}`;
  const campaignId = typeof payload.campaignId === "string" ? payload.campaignId : null;
  if (entryType.startsWith("campaign.") || entryType.startsWith("remediation.") || entryType === "review.decided") {
    return campaignId ? `/access/campaigns/review?campaign=${encodeURIComponent(campaignId)}` : "/access/campaigns";
  }
  if (entryType === "access.settings_changed") return "/access/campaigns/settings";
  if (entryType.startsWith("ingest_token.")) return "/collection";
  if (entryType.startsWith("alert_channel.")) return "/alerts";
  return null;
}
