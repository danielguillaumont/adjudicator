"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { TableScroll } from "@/components/ui/table-scroll";
import { WriteGate } from "@/components/ui/write-gate";
import { STATIC_DEMO } from "@/lib/demo-mode";
import { TONE_CLASSES } from "@/lib/dockets-format";
import { listFrameworks } from "@/lib/frameworks";
import type { FrameworkSummary } from "@/lib/frameworks-format";
import {
  type RequestLink,
  type RequestListDetail,
  type RequestListIndex,
  decideLink,
  getRequestList,
  importRequestList,
  listRequestLists,
} from "@/lib/requests";
import { REQUEST_META, type RequestStatus, countsLine, exportHref, uploadProblem } from "@/lib/requests-format";
import { formatUtc } from "@/lib/runs-format";

type Load<T> = { state: "loading" } | { state: "ready"; data: T } | { state: "error"; message: string };
const chip = "inline-flex h-6 shrink-0 items-center gap-1.5 rounded-full border px-2 text-[12px] font-medium leading-none";

function RequestChip({ status }: { status: RequestStatus }) {
  const meta = REQUEST_META[status];
  return (
    <span className={`${chip} ${TONE_CLASSES[meta.tone]}`}>
      <span aria-hidden="true">{meta.icon}</span>
      {meta.label}
    </span>
  );
}

function ImportForm({ tenantId, onDone }: { tenantId: string; onDone: (detail: RequestListDetail) => void }) {
  const [title, setTitle] = useState("");
  const [auditor, setAuditor] = useState("");
  const [framework, setFramework] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [frameworks, setFrameworks] = useState<FrameworkSummary[]>([]);
  const [state, setState] = useState<{ kind: "idle" | "working" | "error"; message?: string }>({ kind: "idle" });

  useEffect(() => {
    listFrameworks().then(setFrameworks).catch(() => setFrameworks([]));
  }, []);

  const problem = uploadProblem(title, file);
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (problem || !file) return;
    setState({ kind: "working" });
    try {
      onDone(await importRequestList({ tenantId, title, auditor, framework, file }));
      setState({ kind: "idle" });
      setTitle("");
      setAuditor("");
      setFile(null);
    } catch (error) {
      setState({ kind: "error", message: (error as Error).message });
    }
  }

  const input = "mt-1 w-full rounded-md border border-border bg-surface px-3 py-2 text-[13px]";
  return (
    <WriteGate>
      <form onSubmit={submit} className="mb-6 rounded-[10px] border border-border bg-surface-raised p-4" aria-label="Import a request list">
        <h2 className="text-[14px] font-semibold">Import an auditor&apos;s list</h2>
        <p className="mt-1 text-[12px] text-text-muted">
          A .csv or .xlsx with a column headed Request, Description or Evidence requested. Request text and the auditor&apos;s name are
          redacted before they&apos;re stored. Controls the list names are suggested for your review.
        </p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          <label className="text-[12px] font-medium">
            Title
            <input className={input} value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} required />
          </label>
          <label className="text-[12px] font-medium">
            Auditor (optional)
            <input className={input} value={auditor} onChange={(e) => setAuditor(e.target.value)} maxLength={200} />
          </label>
          <label className="text-[12px] font-medium">
            Framework the list refers to (optional)
            <select className={input} value={framework} onChange={(e) => setFramework(e.target.value)}>
              <option value="">Any (match control IDs with letters)</option>
              {frameworks.map((f) => (
                <option key={f.key} value={f.key}>
                  {f.name} {f.version}
                </option>
              ))}
            </select>
          </label>
          <label className="text-[12px] font-medium">
            File
            <input
              className={input}
              type="file"
              accept=".csv,.xlsx"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
          </label>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <Button type="submit" variant="primary" disabled={Boolean(problem) || state.kind === "working"}>
            {state.kind === "working" ? "Importing…" : "Import list"}
          </Button>
          {problem && (title || file) && <span className="text-[12px] text-text-muted">{problem}</span>}
        </div>
        {state.kind === "error" && (
          <div className="mt-3">
            <ErrorState title="The list wasn't imported" message={state.message ?? ""} />
          </div>
        )}
      </form>
    </WriteGate>
  );
}

function LinkRow({ link, onDecide, busy }: { link: RequestLink; onDecide: (id: string, d: "approve" | "reject") => void; busy: boolean }) {
  return (
    <li className="flex flex-wrap items-center gap-2">
      <span className={link.status === "rejected" ? "line-through text-text-muted" : ""}>
        <span className="font-technical">{link.label}</span>
        <span className="text-text-muted"> · {link.detail}</span>
      </span>
      {link.status === "pending" && !STATIC_DEMO && (
        <span className="flex gap-1.5">
          <Button disabled={busy} onClick={() => onDecide(link.id, "approve")} aria-label={`Approve ${link.label}`}>
            Approve
          </Button>
          <Button disabled={busy} onClick={() => onDecide(link.id, "reject")} aria-label={`Reject ${link.label}`}>
            Reject
          </Button>
        </span>
      )}
      {link.status === "pending" && <span className="text-[11px] text-text-muted">Suggested: {link.reason}</span>}
      {link.status === "approved" && !link.hasEvidence && <span className="text-[11px] text-warning-text">No current evidence</span>}
    </li>
  );
}

function ListDetail({ id }: { id: string }) {
  const [load, setLoad] = useState<Load<RequestListDetail>>({ state: "loading" });
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const refresh = useCallback(() => {
    getRequestList(id)
      .then((data) => setLoad({ state: "ready", data }))
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, [id]);
  useEffect(refresh, [refresh]);

  async function decide(linkId: string, decision: "approve" | "reject") {
    setBusy(true);
    setProblem(null);
    try {
      setLoad({ state: "ready", data: await decideLink(id, linkId, decision) });
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  if (load.state === "loading") return <LoadingRows label="Loading the list" />;
  if (load.state === "error") {
    return <ErrorState title="Can't load this list" message={load.message} action={<Button onClick={refresh}>Try again</Button>} />;
  }
  const data = load.data;
  return (
    <section aria-labelledby="list-title" className="mt-6">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h2 id="list-title" className="text-[16px] font-semibold">
          {data.title}
        </h2>
        {!STATIC_DEMO && (
          <span className="text-[13px]">
            Answered list:{" "}
            <a className="text-gold underline underline-offset-2" href={exportHref(data.id, "xlsx")} download>
              XLSX
            </a>
            {" · "}
            <a className="text-gold underline underline-offset-2" href={exportHref(data.id, "csv")} download>
              CSV
            </a>
          </span>
        )}
      </div>
      <p className="mt-1 text-[12px] text-text-muted">
        {countsLine(data.counts)}. As of {formatUtc(data.at)}. From {data.sourceFile}
        {data.auditor ? `, sent by ${data.auditor}` : ""}. Provided means every linked item has current evidence; a control&apos;s own
        status is shown next to it.
      </p>
      {problem && (
        <div className="mt-3">
          <ErrorState title="That decision wasn't saved" message={problem} />
        </div>
      )}
      <TableScroll label="Requests">
        <table className="mt-3 w-full text-left text-[13px]">
          <thead className="text-[12px] text-text-muted">
            <tr>
              <th scope="col" className="py-2 pr-3 font-medium">Request</th>
              <th scope="col" className="py-2 pr-3 font-medium">Status</th>
              <th scope="col" className="py-2 font-medium">Answered with</th>
            </tr>
          </thead>
          <tbody>
            {data.requests.map((request) => (
              <tr key={request.id} className="border-t border-border align-top">
                <td className="max-w-[420px] py-3 pr-3">
                  <span className="font-technical text-[12px] text-text-muted">{request.ref}</span>
                  <p>{request.text}</p>
                  {request.due && <p className="text-[11px] text-text-muted">Due {request.due}</p>}
                </td>
                <td className="py-3 pr-3">
                  <RequestChip status={request.status} />
                  <p className="mt-1 max-w-[220px] text-[11px] text-text-muted">{request.reason}</p>
                </td>
                <td className="py-3">
                  {request.links.length === 0 ? (
                    <span className="text-text-muted">Nothing suggested. Link a control or document with the CLI or API.</span>
                  ) : (
                    <ul className="space-y-1.5">
                      {request.links.map((link) => (
                        <LinkRow key={link.id} link={link} onDecide={decide} busy={busy} />
                      ))}
                    </ul>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableScroll>
    </section>
  );
}

export default function RequestsPage() {
  const [load, setLoad] = useState<Load<RequestListIndex>>({ state: "loading" });
  const [selected, setSelected] = useState<string | null>(null);
  const refresh = useCallback(() => {
    listRequestLists()
      .then((data) => {
        setLoad({ state: "ready", data });
        setSelected((current) => current ?? data.lists[0]?.id ?? null);
      })
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, []);
  useEffect(refresh, [refresh]);
  const data = load.state === "ready" ? load.data : null;

  return (
    <AppShell sectionLabel="Requests">
      <PageBody>
        <PageHeader
          eyebrow="Evidence · auditors' requests"
          title="Requests"
          description="Import an auditor's evidence request list, confirm which controls and documents answer each request, and send back the answered list. Signed copies go in every writ."
        />
        {load.state === "loading" && <LoadingRows label="Loading request lists" />}
        {load.state === "error" && (
          <ErrorState title="Can't load request lists" message={load.message} action={<Button onClick={refresh}>Try again</Button>} />
        )}
        {data?.tenant && !STATIC_DEMO && (
          <ImportForm
            tenantId={data.tenant.id}
            onDone={(detail) => {
              setSelected(detail.id);
              refresh();
            }}
          />
        )}
        {data && data.lists.length === 0 && (
          <EmptyState title="No request lists yet">
            <p>When an auditor sends a list of evidence requests, import it here.</p>
          </EmptyState>
        )}
        {data && data.lists.length > 0 && (
          <ul className="flex flex-wrap gap-2" aria-label="Request lists">
            {data.lists.map((row) => (
              <li key={row.id}>
                <button
                  type="button"
                  onClick={() => setSelected(row.id)}
                  aria-pressed={selected === row.id}
                  className={`rounded-[10px] border px-3 py-2 text-left text-[13px] ${
                    selected === row.id ? "border-gold bg-surface-active" : "border-border bg-surface-raised hover:bg-surface-hover"
                  }`}
                >
                  <span className="block font-semibold">{row.title}</span>
                  <span className="block text-[11px] text-text-muted">
                    {row.requests} requests · {countsLine(row.counts)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {selected && <ListDetail key={selected} id={selected} />}
      </PageBody>
    </AppShell>
  );
}
