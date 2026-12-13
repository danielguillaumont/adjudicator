"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";

import { type Load, Notice, Tag, fieldClass, labelClass, listClass } from "@/components/access/parts";
import { AppShell } from "@/components/shell/app-shell";
import { Button, LinkButton } from "@/components/ui/buttons";
import { PageBody, PageHeader, SectionTitle } from "@/components/ui/page";
import { ErrorState, LoadingRows } from "@/components/ui/states";
import {
  type CampaignDetail,
  type CampaignQuality,
  type CampaignWrite,
  type RemediationView,
  type ReviewItem,
  completeCampaign,
  decide,
  delegateItems,
  downloadScript,
  exportSheet,
  getCampaign,
  getQuality,
  getRemediation,
  importSheet,
  remindReviewers,
  saveBlob,
} from "@/lib/campaigns";
import {
  CAMPAIGN_STATUS_META,
  DECISION_LABELS,
  DECISION_TONES,
  GROUP_LABELS,
  ITEM_FILTERS,
  ITEM_REVIEW_STATUS,
  REMEDIATION_STATE_META,
  type Decision,
  type ItemFilter,
  SUGGESTION_LABELS,
  SUGGESTION_TONES,
  type Tone,
  completionBlocker,
  day,
  dueText,
  factLines,
  justificationProblem,
  matchesItem,
  nextUndecided,
  progressLine,
  remediationDetail,
  remediationLine,
  shortcutDecision,
  topSuggestion,
  RISK_LABELS,
  RISK_TONES,
  qualityLine,
  riskSummary,
} from "@/lib/campaigns-format";
import { ASSIGNMENT_LABELS, KIND_LABELS } from "@/lib/identity-format";
import { now } from "@/lib/clock";
import { WriteGate } from "@/components/ui/write-gate";
import { DEMO_READ_ONLY, STATIC_DEMO } from "@/lib/demo-mode";

type Message = { tone: Tone; text: string } | null;

function ItemRow({
  item,
  selected,
  checked,
  editable,
  onSelect,
  onCheck,
}: {
  item: ReviewItem;
  selected: boolean;
  checked: boolean;
  editable: boolean;
  onSelect: () => void;
  onCheck: () => void;
}) {
  const suggestion = topSuggestion(item.recommendations);
  return (
    <li className={["flex items-start gap-3 px-3 py-2.5", selected ? "bg-surface-active" : "hover:bg-surface-hover"].join(" ")}>
      {editable && (
        <input
          type="checkbox"
          checked={checked}
          onChange={onCheck}
          aria-label={`Select ${item.principal.label}, ${item.resource.name}`}
          className="mt-1 size-4 shrink-0 accent-gold"
        />
      )}
      <button type="button" onClick={onSelect} aria-current={selected ? "true" : undefined} className="min-w-0 flex-1 text-left">
        <span className="flex items-baseline justify-between gap-2">
          <span className="truncate font-technical text-[13px] text-text-primary">{item.principal.label}</span>
          {item.decision ? (
            <Tag tone={DECISION_TONES[item.decision]}>{DECISION_LABELS[item.decision]}</Tag>
          ) : suggestion && suggestion !== "keep" ? (
            <Tag tone={SUGGESTION_TONES[suggestion]}>{suggestion === "revoke" ? "Flagged" : "Check"}</Tag>
          ) : null}
        </span>
        <span className="block truncate text-[12px] text-text-secondary">
          {item.facts.risk && item.facts.risk.level !== "routine" ? `${RISK_LABELS[item.facts.risk.level]} · ` : ""}
          {item.resource.name}
          {item.resource.privileged ? " · privileged" : ""}
        </span>
      </button>
    </li>
  );
}

function ItemDetail({ campaign, item }: { campaign: CampaignDetail; item: ReviewItem }) {
  const facts = factLines(item.principal.kind, item.facts);
  const risk = riskSummary(item.facts.risk);
  const after = item.reviewStatus ? ITEM_REVIEW_STATUS[item.reviewStatus] : null;
  return (
    <div className="space-y-5">
      <header>
        <p className="text-[12px] text-text-muted">
          {GROUP_LABELS[item.group]} · reviewer: {item.reviewer}
        </p>
        <h2 className="mt-1 text-[18px] font-semibold text-text-primary">
          <span className="font-technical">{item.principal.label}</span> <span className="text-[14px] font-normal text-text-muted">{KIND_LABELS[item.principal.kind]}</span>
        </h2>
        <p className="mt-1 flex flex-wrap items-center gap-2 text-[14px] text-text-secondary">
          {ASSIGNMENT_LABELS[item.assignmentType]}: {item.resource.name}
          {item.resource.privileged && <Tag tone="danger">Privileged</Tag>}
        </p>
      </header>
      {risk && (
        <section aria-labelledby="risk-title" className="rounded-[10px] border border-border-subtle px-3 py-2 text-[13px]">
          <h3 id="risk-title" className="flex flex-wrap items-center gap-2 font-semibold text-text-primary">
            <Tag tone={RISK_TONES[item.facts.risk!.level]}>{risk.label}</Tag>
            <span className="font-normal text-text-muted">sets the queue order; not a probability</span>
          </h3>
          {risk.reasons.length > 0 && (
            <ul className="mt-1 list-disc space-y-0.5 pl-5 text-text-secondary">
              {risk.reasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          )}
        </section>
      )}
      {facts.length > 0 && (
        <ul className="space-y-1 text-[13px] text-text-secondary">
          {facts.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
      <section aria-labelledby="recs-title">
        <h3 id="recs-title" className="mb-2 text-[13px] font-semibold text-text-primary">
          Recommendations <span className="font-normal text-text-muted">· fixed rules, suggestions only</span>
        </h3>
        {item.recommendations.length === 0 ? (
          <p className="text-[13px] text-text-secondary">No rule flagged this item.</p>
        ) : (
          <ul className="space-y-2">
            {item.recommendations.map((r) => (
              <li key={r.code} className="rounded-[10px] border border-border-subtle px-3 py-2 text-[13px]">
                <Tag tone={SUGGESTION_TONES[r.suggestion]}>{SUGGESTION_LABELS[r.suggestion]}</Tag>
                <span className="mt-1 block text-text-primary">{r.message}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
      {item.decision && (
        <section aria-labelledby="decision-title" className="rounded-[10px] border border-border-subtle px-4 py-3 text-[13px]">
          <h3 id="decision-title" className="flex items-center gap-2 font-semibold text-text-primary">
            Decision <Tag tone={DECISION_TONES[item.decision]}>{DECISION_LABELS[item.decision]}</Tag>
          </h3>
          <p className="mt-1 text-text-secondary">
            By {item.decidedBy ?? "unknown"} on {day(item.decidedAt)}
            {item.justification ? `: ${item.justification}` : "."}
          </p>
        </section>
      )}
      {campaign.status === "completed" && after && (
        <p className="flex flex-wrap items-center gap-2 text-[13px] text-text-secondary">
          Now: <Tag tone={after.tone}>{after.label}</Tag> {after.hint}
        </p>
      )}
    </div>
  );
}

function DecisionForm({
  targets,
  privileged,
  justification,
  setJustification,
  busy,
  onDecide,
  textRef,
}: {
  targets: number;
  privileged: boolean;
  justification: string;
  setJustification: (value: string) => void;
  busy: boolean;
  onDecide: (decision: Decision) => void;
  textRef: React.RefObject<HTMLTextAreaElement | null>;
}) {
  return (
    <div className="space-y-3 rounded-[10px] border border-border-subtle p-4">
      <div>
        <label htmlFor="justification" className={labelClass}>
          Justification {privileged ? "(required to keep or revoke)" : "(required to revoke)"}
        </label>
        <textarea
          id="justification"
          ref={textRef}
          value={justification}
          maxLength={4000}
          rows={3}
          onChange={(e) => setJustification(e.target.value)}
          className={`${fieldClass} h-auto py-2`}
          placeholder={privileged ? "Why this access is still needed, or why it should go" : "Optional unless you revoke"}
        />
      </div>
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" disabled={busy} onClick={() => onDecide("keep")} aria-keyshortcuts="K">
          Keep <kbd className="font-technical text-[11px] text-text-muted">K</kbd>
        </Button>
        <Button variant="danger" disabled={busy} onClick={() => onDecide("revoke")} aria-keyshortcuts="R">
          Revoke <kbd className="font-technical text-[11px]">R</kbd>
        </Button>
        <Button variant="ghost" disabled={busy} onClick={() => onDecide("needs_info")} aria-keyshortcuts="N">
          Needs info <kbd className="font-technical text-[11px] text-text-muted">N</kbd>
        </Button>
      </div>
      <p className="text-[12px] text-text-muted">
        {targets > 1 ? `Applies to ${targets} items; each gets its own ledger entry.` : "Recorded in the ledger (evidence history) as soon as you choose."}
      </p>
    </div>
  );
}

function Sheets({ campaign, onImported }: { campaign: CampaignDetail; onImported: (result: CampaignWrite) => void }) {
  const reviewers = useMemo(() => [...new Set(campaign.itemList.map((i) => i.reviewer))].sort(), [campaign.itemList]);
  const [reviewer, setReviewer] = useState<string>(reviewers[0] ?? "");
  const [format, setFormat] = useState<"xlsx" | "csv">("xlsx");
  const [file, setFile] = useState<File | null>(null);
  const [inputKey, setInputKey] = useState(0);
  const [state, setState] = useState<{ busy: boolean; message: Message }>({ busy: false, message: null });

  async function download() {
    setState({ busy: true, message: null });
    try {
      const { blob, fileName } = await exportSheet(campaign.id, reviewer || null, format);
      saveBlob(blob, fileName);
      setState({ busy: false, message: { tone: "success", text: `Downloaded ${fileName}. The export is recorded in the ledger.` } });
    } catch (error) {
      setState({ busy: false, message: { tone: "danger", text: (error as Error).message } });
    }
  }

  async function upload() {
    if (!file) {
      setState({ busy: false, message: { tone: "danger", text: "Choose the filled-in .xlsx or .csv sheet first." } });
      return;
    }
    setState({ busy: true, message: null });
    try {
      const result = await importSheet(campaign.id, file);
      onImported(result);
      setFile(null);
      setInputKey((k) => k + 1);
      setState({ busy: false, message: { tone: "success", text: result.message } });
    } catch (error) {
      setState({ busy: false, message: { tone: "danger", text: (error as Error).message } });
    }
  }

  return (
    <section aria-labelledby="sheets-title" className="space-y-3">
      <SectionTitle aside="For reviewers without an account">
        <span id="sheets-title">Offline reviewer sheets</span>
      </SectionTitle>
      <div className="grid gap-3 rounded-[10px] border border-border-subtle p-4 md:grid-cols-[1fr_120px_auto] md:items-end">
        <div>
          <label htmlFor="sheet-reviewer" className={labelClass}>
            Reviewer
          </label>
          <select id="sheet-reviewer" value={reviewer} onChange={(e) => setReviewer(e.target.value)} className={fieldClass}>
            {reviewers.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
            <option value="">Everyone</option>
          </select>
        </div>
        <div>
          <label htmlFor="sheet-format" className={labelClass}>
            Format
          </label>
          <select id="sheet-format" value={format} onChange={(e) => setFormat(e.target.value as "xlsx" | "csv")} className={fieldClass}>
            <option value="xlsx">Excel (.xlsx)</option>
            <option value="csv">CSV</option>
          </select>
        </div>
        <Button onClick={download} disabled={state.busy}>
          Download sheet
        </Button>
        <div className="md:col-span-2">
          <label htmlFor="sheet-file" className={labelClass}>
            Filled-in sheet
          </label>
          <input
            key={inputKey}
            id="sheet-file"
            type="file"
            accept=".xlsx,.csv"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="mt-1.5 block w-full text-[13px] text-text-secondary file:mr-3 file:rounded-[7px] file:border file:border-border file:bg-surface file:px-3 file:py-1.5 file:text-text-primary"
          />
        </div>
        <Button onClick={upload} disabled={state.busy}>
          Import decisions
        </Button>
      </div>
      <p className="text-[12px] text-text-muted">
        Each row carries a check value. Edited rows, and rows from another review, are refused, and then nothing from the file is applied.
      </p>
      {state.message && <Notice tone={state.message.tone}>{state.message.text}</Notice>}
    </section>
  );
}

function Completion({ campaign, onCompleted }: { campaign: CampaignDetail; onCompleted: (result: CampaignWrite) => void }) {
  const [confirming, setConfirming] = useState(false);
  const [state, setState] = useState<{ busy: boolean; error: string | null }>({ busy: false, error: null });
  const blocker = completionBlocker(campaign.progress);

  async function complete() {
    setState({ busy: true, error: null });
    try {
      onCompleted(await completeCampaign(campaign.id));
    } catch (error) {
      setState({ busy: false, error: (error as Error).message });
      setConfirming(false);
    }
  }

  return (
    <section aria-labelledby="complete-title" className="space-y-3">
      <SectionTitle>
        <span id="complete-title">Complete the review</span>
      </SectionTitle>
      <p className="text-[13px] text-text-secondary">
        {blocker ?? "Every item has a decision. Completing freezes the decisions and attaches the report as evidence to the access review controls."}
      </p>
      {!confirming ? (
        <Button variant="primary" disabled={blocker !== null} onClick={() => setConfirming(true)}>
          Complete review
        </Button>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-text-primary">Decisions can&apos;t be changed afterwards.</span>
          <Button variant="primary" disabled={state.busy} onClick={complete}>
            {state.busy ? "Completing…" : "Complete and freeze"}
          </Button>
          <Button variant="ghost" onClick={() => setConfirming(false)}>
            Cancel
          </Button>
        </div>
      )}
      {state.error && <Notice tone="danger">{state.error}</Notice>}
    </section>
  );
}

function CompletedSummary({ campaign }: { campaign: CampaignDetail }) {
  const p = campaign.progress;
  return (
    <section aria-labelledby="summary-title" className="rounded-[10px] border border-success-border bg-success-surface px-5 py-4 text-[13px]">
      <h2 id="summary-title" className="text-[15px] font-semibold text-success-text">
        Completed {day(campaign.completedAt)}: {p.keep} kept, {p.revoke} to revoke
      </h2>
      <p className="mt-1 text-text-secondary">
        Adjudicator doesn&apos;t change your tenant by itself: run the revocation script below, and the next identity snapshot shows whether each one is gone.
      </p>
      {campaign.evidence.length > 0 && (
        <p className="mt-2 text-text-secondary">
          Evidence for:{" "}
          {campaign.evidence.map((e, index) => (
            <span key={`${e.framework}-${e.controlRef}`}>
              {index > 0 && ", "}
              <Link
                href={`/dockets?framework=${encodeURIComponent(e.framework)}&control=${encodeURIComponent(e.controlRef)}`}
                className="text-gold underline underline-offset-2"
                title={e.frameworkName}
              >
                {e.controlRef}
              </Link>
            </span>
          ))}{" "}
          <span className="text-text-muted">(dockets: controls and their evidence)</span>
        </p>
      )}
    </section>
  );
}

/** Excommunication: what became of each revoke decision, and the script that carries them out. */
function Excommunication({ campaignId }: { campaignId: string }) {
  const [load, setLoad] = useState<Load<RemediationView>>({ state: "loading" });
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Message>(null);

  const fetchView = useCallback(() => {
    getRemediation(campaignId)
      .then((data) => setLoad({ state: "ready", data }))
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, [campaignId]);
  useEffect(fetchView, [fetchView]);

  if (load.state === "loading") return <LoadingRows label="Loading revocations" rows={2} />;
  if (load.state === "error") return <ErrorState title="Couldn't load the revocations" message={load.message} />;
  const view = load.data;
  if (view.items.length === 0) return null;

  async function download() {
    setBusy(true);
    try {
      const { blob, fileName } = await downloadScript(campaignId);
      saveBlob(blob, fileName);
      setMessage({ tone: "success", text: `Downloaded ${fileName}, recorded in the ledger. Run it with -WhatIf first.` });
      fetchView();
    } catch (error) {
      setMessage({ tone: "danger", text: (error as Error).message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="excommunication-title" className="space-y-3">
      <SectionTitle aside={remediationLine(view.counts)}>
        <span id="excommunication-title">Excommunication (approved revocations)</span>
      </SectionTitle>
      <ul className="divide-y divide-border-subtle rounded-[10px] border border-border-subtle text-[13px]">
        {view.items.map((row) => {
          const meta = REMEDIATION_STATE_META[row.state];
          const detail = remediationDetail(row);
          return (
            <li key={row.id} className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1 px-4 py-2.5">
              <div className="min-w-0">
                <p className="truncate text-text-primary">
                  <span className={row.principal.kind === "member" || row.principal.kind === "guest" ? "font-mono text-[12px]" : ""}>{row.principal.label}</span> · {row.resource.name}
                  <span className="text-text-muted"> ({ASSIGNMENT_LABELS[row.assignmentType] ?? row.assignmentType})</span>
                </p>
                {detail && <p className="text-[12px] text-text-muted">{detail}</p>}
              </div>
              <Tag tone={meta.tone} title={meta.hint}>
                {meta.label}
              </Tag>
            </li>
          );
        })}
      </ul>
      {view.open > 0 && (
        <WriteGate>
        <div className="space-y-2 rounded-[10px] border border-border-subtle p-4">
          <p className="text-[13px] text-text-secondary">
            The script removes each open revocation with the Microsoft Graph PowerShell SDK, one commented block per item. It never deletes an account, never touches break-glass accounts or your own, and stops at the first unexpected error.
          </p>
          <label className="flex items-start gap-2 text-[13px] text-text-primary">
            <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} className="mt-0.5" />
            <span>I understand the script contains my tenant&apos;s real object IDs, so I&apos;ll keep it private.</span>
          </label>
          <Button variant="primary" onClick={download} disabled={!consent || busy}>
            Download revocation script (.ps1)
          </Button>
          {view.directExecutionEnabled && (
            <p className="text-[12px] text-text-muted">
              Direct execution is on. Run <code className="font-mono">adj remediate dry-run</code> in a terminal; it can&apos;t be started from the browser.
            </p>
          )}
        </div>
        </WriteGate>
      )}
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
    </section>
  );
}

function Quality({ campaign, refreshKey, onMessage }: { campaign: CampaignDetail; refreshKey: string; onMessage: (text: string) => void }) {
  const [quality, setQuality] = useState<CampaignQuality | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [reminded, setReminded] = useState<Record<string, number> | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    getQuality(campaign.id)
      .then((q) => {
        setQuality(q);
        setFailed(null);
      })
      .catch((error: Error) => setFailed(error.message));
  }, [campaign.id, refreshKey]);
  async function remind() {
    setBusy(true);
    try {
      const result = await remindReviewers(campaign.id);
      setReminded(result.reviewers);
      onMessage(result.message);
    } catch (error) {
      onMessage(error instanceof Error ? error.message : "Couldn't record the reminder.");
    } finally {
      setBusy(false);
    }
  }
  const streaks = quality ? Object.keys(quality.streaks).length : 0;
  return (
    <section aria-labelledby="quality-title" className="space-y-3">
      <h2 id="quality-title" className="text-[15px] font-semibold text-text-primary">
        Review quality <span className="text-[13px] font-normal text-text-muted">· evidence of how decisions were made, never a penalty</span>
      </h2>
      {failed && <p className="text-[13px] text-danger-text">Can&apos;t load review quality: {failed}</p>}
      {quality && quality.reviewers.length === 0 && <p className="text-[13px] text-text-secondary">No decisions yet.</p>}
      {quality && quality.reviewers.length > 0 && (
        <ul className={listClass}>
          {quality.reviewers.map((r) => (
            <li key={r.actor} className="px-3 py-2.5">
              <p className="flex flex-wrap items-center gap-2">
                <span className="font-technical text-text-primary [overflow-wrap:anywhere]">{r.actor}</span>
                {r.rubberStamp && <Tag tone="warning">Possible rubber stamp</Tag>}
              </p>
              <p className="text-[12px] text-text-secondary">{qualityLine(r)}</p>
              {r.flags.length > 0 && (
                <ul className="mt-1 list-disc pl-5 text-[12px] text-text-secondary">
                  {r.flags.map((f) => (
                    <li key={f.code}>{f.text}</li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
      {streaks > 0 && (
        <p className="text-[12px] text-text-secondary">
          {streaks} item{streaks === 1 ? " has" : "s have"} been kept by the same reviewer {quality?.rules.streakReviews ?? 3} or more reviews running.
        </p>
      )}
      {campaign.status !== "completed" && (
        <WriteGate>
          <div className="flex flex-wrap items-center gap-3">
            <Button onClick={() => void remind()} disabled={busy}>
              {busy ? "Recording…" : "Record a reminder"}
            </Button>
            <span className="text-[12px] text-text-muted">Ledgers who still has items waiting; you pass it on.</span>
          </div>
          {reminded && (
            <ul className="mt-2 text-[12px] text-text-secondary">
              {Object.entries(reminded).map(([who, n]) => (
                <li key={who}>
                  {who}: {n} item{n === 1 ? "" : "s"} waiting
                </li>
              ))}
            </ul>
          )}
        </WriteGate>
      )}
    </section>
  );
}

function Delegate({ campaignId, itemIds, onDone }: { campaignId: string; itemIds: string[]; onDone: (result: CampaignWrite | string) => void }) {
  const [to, setTo] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit() {
    setBusy(true);
    try {
      onDone(await delegateItems(campaignId, itemIds, to));
      setTo("");
    } catch (error) {
      onDone(error instanceof Error ? error.message : "Couldn't delegate those items.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="flex flex-wrap items-end gap-2">
      <label className="min-w-0 flex-1">
        <span className={labelClass}>Delegate the undecided ones to</span>
        <input value={to} onChange={(e) => setTo(e.target.value)} maxLength={200} placeholder="Reviewer name" className={fieldClass} />
      </label>
      <Button onClick={() => void submit()} disabled={busy || !to.trim()}>
        {busy ? "Delegating…" : "Delegate"}
      </Button>
    </div>
  );
}

const LIST_PAGE = 250;

function ReviewScreen() {
  const params = useSearchParams();
  const campaignId = params.get("campaign");
  const [load, setLoad] = useState<Load<CampaignDetail>>({ state: "loading" });
  const [selected, setSelected] = useState<string | null>(null);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [filter, setFilter] = useState<ItemFilter>("all");
  const [query, setQuery] = useState("");
  const [justification, setJustification] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Message>(
    params.get("started") ? { tone: "success", text: "Access review started. Every decision you record goes into the ledger." } : null,
  );
  const textRef = useRef<HTMLTextAreaElement | null>(null);

  const fetchCampaign = useCallback(() => {
    if (!campaignId) return;
    getCampaign(campaignId)
      .then((data) => setLoad({ state: "ready", data }))
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, [campaignId]);
  useEffect(fetchCampaign, [fetchCampaign]);

  const campaign = load.state === "ready" ? load.data : null;
  const editable = campaign !== null && campaign.status !== "completed";
  const items = useMemo(() => (campaign ? campaign.itemList.filter((i) => matchesItem(i, filter, query)) : []), [campaign, filter, query]);
  const current = campaign?.itemList.find((i) => i.id === selected) ?? items[0] ?? null;
  // Large reviews (thousands of items) render in pages; the queue is risk-ranked, so the
  // items that need attention are on the first page. The selected item is always shown.
  const listKey = `${filter}\u0000${query}`;
  const [paging, setPaging] = useState({ key: listKey, limit: LIST_PAGE });
  const limit = paging.key === listKey ? paging.limit : LIST_PAGE; // a new filter starts again
  const currentIndex = current ? items.findIndex((i) => i.id === current.id) : -1;
  const shown = items.slice(0, Math.max(limit, currentIndex + 1));
  const currentId = current?.id ?? null;
  const targets = useMemo(() => (checked.size > 0 ? [...checked] : currentId ? [currentId] : []), [checked, currentId]);
  const anyPrivileged = useMemo(
    () => (campaign ? campaign.itemList.some((i) => targets.includes(i.id) && i.resource.privileged) : false),
    [campaign, targets],
  );

  function select(id: string) {
    const item = campaign?.itemList.find((i) => i.id === id);
    setSelected(id);
    setJustification(item?.justification ?? "");
  }

  function applied(result: CampaignWrite) {
    setLoad({ state: "ready", data: result.campaign });
  }

  const record = useCallback(
    async (decision: Decision) => {
      if (!campaign || !editable || targets.length === 0 || busy) return;
      if (STATIC_DEMO) {
        setMessage({ tone: "danger", text: DEMO_READ_ONLY });
        return;
      }
      const problem = justificationProblem(decision, anyPrivileged, justification);
      if (problem) {
        setMessage({ tone: "danger", text: problem });
        textRef.current?.focus();
        return;
      }
      setBusy(true);
      try {
        const result = await decide(campaign.id, targets, decision, justification);
        applied(result);
        setMessage({ tone: "success", text: result.message });
        if (checked.size > 0) {
          setChecked(new Set());
        } else {
          const next = nextUndecided(result.campaign.itemList, targets[0]);
          if (next) {
            setSelected(next);
            setJustification(result.campaign.itemList.find((i) => i.id === next)?.justification ?? "");
          }
        }
      } catch (error) {
        setMessage({ tone: "danger", text: (error as Error).message });
      } finally {
        setBusy(false);
      }
    },
    [anyPrivileged, busy, campaign, checked.size, editable, justification, targets],
  );

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const decision = shortcutDecision({
        key: event.key,
        ctrlKey: event.ctrlKey,
        metaKey: event.metaKey,
        altKey: event.altKey,
        target: event.target as HTMLElement | null,
      });
      if (decision) {
        event.preventDefault();
        void record(decision);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [record]);

  if (!campaignId) {
    return (
      <PageBody>
        <ErrorState title="No access review chosen" message="Open an access review from the Campaigns list." action={<LinkButton href="/access/campaigns">Campaigns</LinkButton>} />
      </PageBody>
    );
  }
  if (load.state === "loading") {
    return (
      <PageBody>
        <LoadingRows label="Loading the access review" />
      </PageBody>
    );
  }
  if (load.state === "error" || !campaign) {
    return (
      <PageBody>
        <ErrorState
          title="Can't load this access review"
          message={load.state === "error" ? load.message : "Unknown error."}
          action={<Button onClick={fetchCampaign}>Try again</Button>}
        />
      </PageBody>
    );
  }

  const meta = CAMPAIGN_STATUS_META[campaign.status];
  const allShownChecked = items.length > 0 && items.every((i) => checked.has(i.id));

  return (
    <PageBody>
      <PageHeader
        eyebrow="Excommunicado · Access review"
        title={campaign.name}
        description={`${progressLine(campaign.progress)}. Items frozen from the snapshot of ${day(campaign.snapshotTakenAt)}.`}
        actions={
          <span className="flex items-center gap-2 text-[13px] text-text-secondary">
            {dueText(campaign.status, campaign.dueAt, campaign.completedAt, now())} <Tag tone={meta.tone}>{meta.label}</Tag>
          </span>
        }
      />
      <div className="space-y-6">
        {campaign.status === "completed" && <CompletedSummary campaign={campaign} />}
        {campaign.status === "completed" && <Excommunication campaignId={campaign.id} />}
        {message && <Notice tone={message.tone}>{message.text}</Notice>}
        <div className="grid grid-cols-1 gap-8 lg:grid-cols-[minmax(300px,400px)_minmax(0,1fr)]">
          <nav aria-label="Review items" className="min-w-0 space-y-3">
            <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter items">
              {ITEM_FILTERS.map((f) => (
                <button
                  key={f.key}
                  type="button"
                  onClick={() => setFilter(f.key)}
                  aria-pressed={filter === f.key}
                  className={[
                    "h-7 rounded-full border px-2.5 text-[12px]",
                    filter === f.key ? "border-gold bg-surface-active text-text-primary" : "border-border-subtle text-text-secondary hover:bg-surface-hover",
                  ].join(" ")}
                >
                  {f.label}
                </button>
              ))}
            </div>
            <label htmlFor="item-search" className="sr-only">
              Search items
            </label>
            <input id="item-search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search by token or access" className={`${fieldClass} mt-0`} />
            {editable && items.length > 0 && (
              <label className="flex items-center gap-2 text-[12px] text-text-secondary">
                <input
                  type="checkbox"
                  checked={allShownChecked}
                  onChange={() => setChecked(allShownChecked ? new Set() : new Set(items.map((i) => i.id)))}
                  className="size-4 accent-gold"
                />
                Select all {items.length} shown
              </label>
            )}
            {items.length === 0 ? (
              <p className="text-[13px] text-text-secondary">No items match this filter.</p>
            ) : (
              <ul className="max-h-[70vh] divide-y divide-border-subtle overflow-y-auto rounded-[10px] border border-border-subtle" data-testid="review-items">
                {shown.map((item) => (
                  <ItemRow
                    key={item.id}
                    item={item}
                    selected={current?.id === item.id}
                    checked={checked.has(item.id)}
                    editable={editable}
                    onSelect={() => select(item.id)}
                    onCheck={() =>
                      setChecked((set) => {
                        const next = new Set(set);
                        if (next.has(item.id)) next.delete(item.id);
                        else next.add(item.id);
                        return next;
                      })
                    }
                  />
                ))}
                {shown.length < items.length && (
                  <li className="px-3 py-2.5">
                    <button type="button" onClick={() => setPaging({ key: listKey, limit: limit + LIST_PAGE })} className="text-[13px] text-gold underline underline-offset-2">
                      Show {Math.min(LIST_PAGE, items.length - shown.length)} more of {items.length - shown.length} remaining
                    </button>
                  </li>
                )}
              </ul>
            )}
            {editable && <p className="text-[12px] text-text-muted">Shortcuts: K keep, R revoke, N needs info.</p>}
          </nav>
          <div className="min-w-0 space-y-6">
            {checked.size > 0 ? (
              <div className="space-y-3">
                <h2 className="text-[18px] font-semibold text-text-primary">{checked.size} items selected</h2>
                <p className="text-[13px] text-text-secondary">
                  {anyPrivileged ? "Some are privileged, so keeping them needs a justification too." : "None are privileged."}{" "}
                  <button type="button" onClick={() => setChecked(new Set())} className="text-gold underline underline-offset-2">
                    Clear selection
                  </button>
                </p>
                {editable && (
                  <WriteGate>
                    <Delegate
                      campaignId={campaign.id}
                      itemIds={[...checked]}
                      onDone={(result) => {
                        if (typeof result === "string") {
                          setMessage({ tone: "danger", text: result });
                          return;
                        }
                        applied(result);
                        setChecked(new Set());
                        setMessage({ tone: "success", text: result.message });
                      }}
                    />
                  </WriteGate>
                )}
              </div>
            ) : (
              current && <ItemDetail campaign={campaign} item={current} />
            )}
            {editable && targets.length > 0 && (
              <WriteGate>
                <DecisionForm
                  targets={targets.length}
                  privileged={anyPrivileged}
                  justification={justification}
                  setJustification={setJustification}
                  busy={busy}
                  onDecide={(d) => void record(d)}
                  textRef={textRef}
                />
              </WriteGate>
            )}
          </div>
        </div>
        <Quality campaign={campaign} refreshKey={JSON.stringify(campaign.progress)} onMessage={(text) => setMessage({ tone: "success", text })} />
        {editable && (
          <WriteGate>
            <Sheets campaign={campaign} onImported={applied} />
            <Completion
              campaign={campaign}
              onCompleted={(result) => {
                applied(result);
                setMessage({ tone: "success", text: result.message });
              }}
            />
          </WriteGate>
        )}
        <p className="text-[12px] text-text-muted">
          People are shown as redacted tokens. To see who a token is, run <span className="font-technical">adj identity whois TOKEN</span> on this machine.{" "}
          <Link href="/access/campaigns" className="text-gold underline underline-offset-2">
            All access reviews
          </Link>
        </p>
      </div>
    </PageBody>
  );
}

export default function ReviewPage() {
  return (
    <AppShell sectionLabel="Access reviews">
      <Suspense
        fallback={
          <PageBody>
            <LoadingRows label="Loading" />
          </PageBody>
        }
      >
        <ReviewScreen />
      </Suspense>
    </AppShell>
  );
}
