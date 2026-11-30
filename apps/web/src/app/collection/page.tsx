"use client";

import { type FormEvent, useCallback, useEffect, useState } from "react";

import { type Load, Notice, Tag, fieldClass, labelClass, listClass } from "@/components/access/parts";
import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader, SectionTitle } from "@/components/ui/page";
import { ErrorState, LoadingRows } from "@/components/ui/states";
import { collectorCommand } from "@/lib/alerts-format";
import { type IngestToken, type IngestTokenList, createToken, getTokens, revokeToken } from "@/lib/collection";
import { WriteGate } from "@/components/ui/write-gate";
import { STATIC_DEMO } from "@/lib/demo-mode";

function when(iso: string | null): string {
  if (!iso) return "never";
  return new Date(iso).toLocaleString("en-GB", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

function NewToken({ onCreated }: { onCreated: () => void }) {
  const [name, setName] = useState("");
  const [created, setCreated] = useState<string | null>(null);
  const [state, setState] = useState<{ busy: boolean; error: string | null }>({ busy: false, error: null });

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!name.trim()) {
      setState({ busy: false, error: "Name the token after the collector that will use it, e.g. Nightly Maester." });
      return;
    }
    setState({ busy: true, error: null });
    try {
      const result = await createToken(name.trim());
      setCreated(result.token);
      setName("");
      setState({ busy: false, error: null });
      onCreated();
    } catch (error) {
      setState({ busy: false, error: (error as Error).message });
    }
  }

  return (
    <section aria-labelledby="new-token">
      <SectionTitle>
        <span id="new-token">New ingest token</span>
      </SectionTitle>
      <WriteGate><form onSubmit={submit} className="flex max-w-[560px] flex-wrap items-end gap-3" noValidate>
        <div className="min-w-[220px] flex-1">
          <label htmlFor="token-name" className={labelClass}>Name (which collector uses it)</label>
          <input id="token-name" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} placeholder="Nightly Maester" className={fieldClass} />
        </div>
        <Button type="submit" variant="primary" disabled={state.busy}>
          {state.busy ? "Creating…" : "Create token"}
        </Button>
      </form></WriteGate>
      {state.error && <div className="mt-3 max-w-[560px]"><Notice tone="danger">{state.error}</Notice></div>}
      {created && (
        <div className="mt-4 max-w-[760px] space-y-2 rounded-[10px] border border-warning-border bg-warning-surface p-4" role="status">
          <p className="text-[13px] font-semibold text-text-primary">Copy this token now. It is shown only once.</p>
          <p className="text-[12px] text-text-secondary">
            It can upload runs for this tenant and nothing else: it can&apos;t read anything. Only a hash is stored.
          </p>
          <code data-testid="new-token" className="block break-all rounded-[7px] border border-border bg-surface px-3 py-2 font-technical text-[12px] text-text-primary">
            {created}
          </code>
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => navigator.clipboard?.writeText(created).catch(() => undefined)}>Copy token</Button>
            <Button variant="ghost" onClick={() => setCreated(null)}>I&apos;ve stored it</Button>
          </div>
        </div>
      )}
    </section>
  );
}

function TokenRow({ token, onChanged }: { token: IngestToken; onChanged: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function revoke() {
    if (!window.confirm(`Revoke "${token.name}"? Collectors using it will be refused from now on.`)) return;
    setBusy(true);
    try {
      await revokeToken(token.id);
      onChanged();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold text-text-primary">{token.name}</span>
          <Tag tone="neutral">{token.scope}</Tag>
          {token.revokedAt ? <Tag tone="danger">Revoked</Tag> : <Tag tone="success">Active</Tag>}
        </div>
        <p className="mt-0.5 text-[12px] text-text-secondary">
          Created {when(token.createdAt)} · last used {when(token.lastUsedAt)}
          {token.revokedAt ? ` · revoked ${when(token.revokedAt)}` : ""}
        </p>
        {error && <p className="mt-1 text-[12px] text-danger-text" role="alert">{error}</p>}
      </div>
      {!token.revokedAt && (
        <Button variant="danger" onClick={revoke} disabled={busy}>
          Revoke<span className="sr-only"> {token.name}</span>
        </Button>
      )}
    </li>
  );
}

function CollectionScreen() {
  const [load, setLoad] = useState<Load<IngestTokenList>>({ state: "loading" });
  const refresh = useCallback(() => {
    getTokens()
      .then((data) => setLoad({ state: "ready", data }))
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, []);
  useEffect(() => refresh(), [refresh]);

  return (
    <PageBody>
      <PageHeader
        eyebrow="Setup"
        title="Collection"
        description="Let scheduled collectors upload Maester and ScubaGear results with an ingest token. Details: docs/collection.md."
      />
      {load.state === "loading" && <LoadingRows label="Loading ingest tokens" />}
      {load.state === "error" && <ErrorState title="Can't load ingest tokens" message={load.message} />}
      {load.state === "ready" && (
        <div className="space-y-10">
          <NewToken onCreated={refresh} />
          <WriteGate>
          <section aria-labelledby="tokens">
            <SectionTitle aside={`${load.data.tenant.displayName}`}>
              <span id="tokens">Ingest tokens</span>
            </SectionTitle>
            {load.data.tokens.length === 0 ? (
              <p className="text-[13px] text-text-secondary">No ingest tokens yet.</p>
            ) : (
              <ul className={listClass}>
                {load.data.tokens.map((t) => (
                  <TokenRow key={t.id} token={t} onChanged={refresh} />
                ))}
              </ul>
            )}
          </section>
          </WriteGate>
          <section aria-labelledby="collector" className="max-w-[860px]">
            <SectionTitle>
              <span id="collector">Run the collector</span>
            </SectionTitle>
            <p className="mb-2 text-[13px] text-text-secondary">
              On the machine that runs Maester or ScubaGear (Windows PowerShell 5.1 or PowerShell 7). Schedule it as a Windows Scheduled Task to collect daily.
            </p>
            <pre tabIndex={0} aria-label="Collector commands" className="overflow-x-auto rounded-[10px] border border-border-subtle bg-surface p-4 font-technical text-[12px] leading-5 text-text-primary">
              {collectorCommand(STATIC_DEMO || typeof window === "undefined" ? "http://127.0.0.1:3000" : window.location.origin)}
            </pre>
            <p className="mt-2 text-[12px] text-text-muted">
              Identity snapshots are scheduled the same way with <code className="font-technical">adj collect identity</code>.
            </p>
          </section>
        </div>
      )}
    </PageBody>
  );
}

export default function CollectionPage() {
  return (
    <AppShell sectionLabel="Collection">
      <CollectionScreen />
    </AppShell>
  );
}
