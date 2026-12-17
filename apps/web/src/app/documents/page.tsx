"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { WriteGate } from "@/components/ui/write-gate";
import { TONE_CLASSES } from "@/lib/dockets-format";
import {
  type DocumentsOverview,
  type PolicyDocument,
  addDocument,
  getDocuments,
  reviewDocument,
} from "@/lib/documents";
import { CADENCE_OPTIONS, parseControls, stateTone } from "@/lib/documents-format";

type Load = { state: "loading" } | { state: "ready"; data: DocumentsOverview } | { state: "error"; message: string };
const card = "min-w-0 rounded-[10px] border border-border bg-surface-raised px-4 py-3 text-[13px] [overflow-wrap:anywhere]";
const fieldClass = "mt-1.5 block h-9 w-full rounded-[7px] border border-border bg-surface px-3 text-[13px] text-text-primary";
const labelClass = "text-[12px] font-medium text-text-secondary";

function day(iso: string | null): string {
  return iso ? iso.slice(0, 10) : "";
}

function ReviewForm({ doc, tenantId, onDone }: { doc: PolicyDocument; tenantId: string; onDone: (message: string) => void }) {
  const [reviewer, setReviewer] = useState(doc.owner);
  const [version, setVersion] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const id = doc.id.slice(0, 8);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!reviewer.trim() || !version.trim()) return setError("Say who reviewed it and which version.");
    setBusy(true);
    setError(null);
    try {
      const result = await reviewDocument(doc.id, { tenantId, reviewer, version, note });
      setVersion("");
      setNote("");
      onDone(result.message);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <WriteGate>
      <form onSubmit={submit} className="mt-3 grid gap-3 rounded-[10px] border border-border-subtle p-3 md:grid-cols-[1fr_110px_1fr_auto] md:items-end">
        <div>
          <label htmlFor={`reviewer-${id}`} className={labelClass}>Reviewed by</label>
          <input id={`reviewer-${id}`} value={reviewer} maxLength={200} onChange={(e) => setReviewer(e.target.value)} className={fieldClass} />
        </div>
        <div>
          <label htmlFor={`version-${id}`} className={labelClass}>Version</label>
          <input id={`version-${id}`} value={version} maxLength={40} onChange={(e) => setVersion(e.target.value)} className={fieldClass} />
        </div>
        <div>
          <label htmlFor={`note-${id}`} className={labelClass}>What changed (optional)</label>
          <input id={`note-${id}`} value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} className={fieldClass} />
        </div>
        <Button type="submit" variant="secondary" disabled={busy}>
          {busy ? "Recording…" : "Record review"}
        </Button>
        {error && <p role="alert" className="text-[13px] text-danger-text md:col-span-4">{error}</p>}
      </form>
    </WriteGate>
  );
}

function AddForm({ tenantId, onDone }: { tenantId: string; onDone: (message: string) => void }) {
  const [title, setTitle] = useState("");
  const [owner, setOwner] = useState("");
  const [version, setVersion] = useState("");
  const [cadence, setCadence] = useState<string>("annually");
  const [lastReviewed, setLastReviewed] = useState("");
  const [location, setLocation] = useState("");
  const [controls, setControls] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const parsed = parseControls(controls);
    if ("problem" in parsed) return setError(parsed.problem);
    if (!title.trim() || !owner.trim() || !version.trim() || !lastReviewed) {
      return setError("Give a title, an owner, the current version and when it was last reviewed.");
    }
    setBusy(true);
    setError(null);
    try {
      const result = await addDocument({
        tenantId,
        title,
        owner,
        location,
        reviewEvery: cadence,
        version,
        lastReviewedAt: `${lastReviewed}T00:00:00Z`,
        controls: parsed.controls,
      });
      setTitle("");
      setVersion("");
      setControls("");
      onDone(result.message);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <WriteGate>
      <form onSubmit={submit} className="grid gap-3 rounded-[10px] border border-border-subtle p-4 md:grid-cols-3">
        <div>
          <label htmlFor="doc-title" className={labelClass}>Title</label>
          <input id="doc-title" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} className={fieldClass} />
        </div>
        <div>
          <label htmlFor="doc-owner" className={labelClass}>Owner</label>
          <input id="doc-owner" value={owner} maxLength={200} onChange={(e) => setOwner(e.target.value)} className={fieldClass} />
        </div>
        <div>
          <label htmlFor="doc-version" className={labelClass}>Current version</label>
          <input id="doc-version" value={version} maxLength={40} onChange={(e) => setVersion(e.target.value)} className={fieldClass} />
        </div>
        <div>
          <label htmlFor="doc-cadence" className={labelClass}>Reviewed</label>
          <select id="doc-cadence" value={cadence} onChange={(e) => setCadence(e.target.value)} className={fieldClass}>
            {CADENCE_OPTIONS.map((option) => (
              <option key={option} value={option}>{option}</option>
            ))}
          </select>
        </div>
        <div>
          <label htmlFor="doc-last" className={labelClass}>Last reviewed (UTC)</label>
          <input id="doc-last" type="date" value={lastReviewed} onChange={(e) => setLastReviewed(e.target.value)} className={fieldClass} />
        </div>
        <div>
          <label htmlFor="doc-location" className={labelClass}>Where it lives (optional)</label>
          <input id="doc-location" value={location} maxLength={500} onChange={(e) => setLocation(e.target.value)} className={fieldClass} />
        </div>
        <div className="md:col-span-3">
          <label htmlFor="doc-controls" className={labelClass}>Controls it supports (framework and control, separated by commas)</label>
          <input id="doc-controls" value={controls} placeholder="nist-csf-2 GV.PO-01, iso-27001-2022 5.1" onChange={(e) => setControls(e.target.value)} className={fieldClass} />
        </div>
        <div className="flex flex-wrap items-center gap-3 md:col-span-3">
          <Button type="submit" variant="secondary" disabled={busy}>
            {busy ? "Adding…" : "Add document"}
          </Button>
          <span className="text-[12px] text-text-muted">Past its next review date, the controls it supports show as Stale.</span>
        </div>
        {error && <p role="alert" className="text-[13px] text-danger-text md:col-span-3">{error}</p>}
      </form>
    </WriteGate>
  );
}

export default function DocumentsPage() {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [message, setMessage] = useState<string | null>(null);
  const refresh = useCallback(() => {
    getDocuments()
      .then((data) => setLoad({ state: "ready", data }))
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, []);
  useEffect(refresh, [refresh]);
  const data = load.state === "ready" ? load.data : null;
  const done = (text: string) => {
    setMessage(text);
    refresh();
  };

  return (
    <AppShell sectionLabel="Policy documents">
      <PageBody>
        <PageHeader
          eyebrow="Evidence · documents with review dates"
          title="Policy documents"
          description="Policies and standards with an owner and a review cadence, attached to the controls they support. A document past its review date makes those controls Stale until it's reviewed again. Each review is recorded in the ledger."
        />
        {message && <p role="status" className="mb-3 text-[13px] text-success-text">{message}</p>}
        {load.state === "loading" && <LoadingRows label="Loading policy documents" />}
        {load.state === "error" && (
          <ErrorState title="Can't load policy documents" message={load.message} action={<Button onClick={refresh}>Try again</Button>} />
        )}
        {data && data.documents.length === 0 && (
          <EmptyState title="No policy documents yet">
            <p>Add your information security policy and the standards under it below.</p>
          </EmptyState>
        )}
        {data && data.documents.length > 0 && (
          <ul className="mb-8 space-y-3">
            {data.documents.map((doc) => (
              <li key={doc.id} className={card}>
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-[15px] font-semibold">{doc.title}</h2>
                  {doc.stateLabel && (
                    <span className={`rounded-full border px-2 py-0.5 text-[12px] ${TONE_CLASSES[stateTone(doc.state)]}`}>{doc.stateLabel}</span>
                  )}
                </div>
                <p className="mt-1 text-text-secondary">
                  Version {doc.version} · owner {doc.owner} · reviewed {doc.cadence} · last reviewed {day(doc.lastReviewed)} · next review by {day(doc.nextReview)}
                </p>
                {doc.location && <p className="text-[12px] text-text-muted">Kept at: {doc.location}</p>}
                <p className="mt-1 text-[12px] text-text-muted">
                  Supports: {doc.controls.map((c) => `${c.framework} ${c.ref}`).join(", ")}
                </p>
                <details className="mt-2">
                  <summary className="cursor-pointer text-[12px] font-medium text-text-secondary">Review history ({doc.reviews.length})</summary>
                  <ul className="mt-1 text-[12px] text-text-secondary">
                    {doc.reviews.map((r) => (
                      <li key={r.reviewedAt}>
                        {day(r.reviewedAt)}: version {r.version}, reviewed by {r.reviewer}
                        {r.note ? `. ${r.note}` : ""}
                      </li>
                    ))}
                  </ul>
                </details>
                {data.tenant && <ReviewForm doc={doc} tenantId={data.tenant.id} onDone={done} />}
              </li>
            ))}
          </ul>
        )}
        {data && data.tenant && (
          <section aria-labelledby="add-document">
            <h2 id="add-document" className="mb-2 text-[15px] font-semibold">Add a document</h2>
            <AddForm tenantId={data.tenant.id} onDone={done} />
          </section>
        )}
      </PageBody>
    </AppShell>
  );
}
