"use client";

import Link from "next/link";
import { type FormEvent, useCallback, useEffect, useState } from "react";

import { type Load, Notice, Tag, fieldClass, labelClass, listClass } from "@/components/access/parts";
import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader, SectionTitle } from "@/components/ui/page";
import { ErrorState, LoadingRows } from "@/components/ui/states";
import {
  type AlertChannel,
  type AlertsView,
  addChannel,
  getAlerts,
  removeChannel,
  sendNow,
  testChannel,
  updateChannel,
} from "@/lib/alerts";
import { type AlertKind, CHANNEL_KIND_LABELS, type ChannelKind, deliveryLine, pendingCount } from "@/lib/alerts-format";
import { WriteGate } from "@/components/ui/write-gate";

type Message = { tone: "success" | "danger"; text: string } | null;

function KindChoices({
  kinds,
  chosen,
  onChange,
  idPrefix,
}: {
  kinds: AlertsView["kinds"];
  chosen: AlertKind[];
  onChange: (next: AlertKind[]) => void;
  idPrefix: string;
}) {
  return (
    <fieldset className="space-y-1.5">
      <legend className={labelClass}>Send these alerts</legend>
      {kinds.map((k) => (
        <label key={k.kind} htmlFor={`${idPrefix}-${k.kind}`} className="flex cursor-pointer items-center gap-2 text-[13px] text-text-primary">
          <input
            id={`${idPrefix}-${k.kind}`}
            type="checkbox"
            className="size-4 accent-gold"
            checked={chosen.includes(k.kind)}
            onChange={() => onChange(chosen.includes(k.kind) ? chosen.filter((c) => c !== k.kind) : [...chosen, k.kind])}
          />
          {k.label}
        </label>
      ))}
    </fieldset>
  );
}

function NewChannel({ view, onAdded }: { view: AlertsView; onAdded: () => void }) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState<ChannelKind>("teams");
  const [url, setUrl] = useState("");
  const [kinds, setKinds] = useState<AlertKind[]>(view.kinds.map((k) => k.kind));
  const [state, setState] = useState<{ busy: boolean; message: Message }>({ busy: false, message: null });

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!name.trim() || !url.trim()) {
      setState({ busy: false, message: { tone: "danger", text: "Give the channel a name and paste its webhook URL." } });
      return;
    }
    if (kinds.length === 0) {
      setState({ busy: false, message: { tone: "danger", text: "Choose at least one kind of alert." } });
      return;
    }
    setState({ busy: true, message: null });
    try {
      await addChannel({ name: name.trim(), kind, url: url.trim(), kinds });
      setName("");
      setUrl("");
      setState({ busy: false, message: { tone: "success", text: "Channel added and recorded in the ledger (without its URL). Send a test to check it." } });
      onAdded();
    } catch (error) {
      setState({ busy: false, message: { tone: "danger", text: (error as Error).message } });
    }
  }

  return (
    <section aria-labelledby="new-channel" className="max-w-[640px]">
      <SectionTitle>
        <span id="new-channel">Add a channel</span>
      </SectionTitle>
      <WriteGate><form onSubmit={submit} className="space-y-4" noValidate>
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="channel-name" className={labelClass}>Name</label>
            <input id="channel-name" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} placeholder="IT channel" className={fieldClass} />
          </div>
          <div>
            <label htmlFor="channel-kind" className={labelClass}>Type</label>
            <select id="channel-kind" value={kind} onChange={(e) => setKind(e.target.value as ChannelKind)} className={fieldClass}>
              {(Object.keys(CHANNEL_KIND_LABELS) as ChannelKind[]).map((k) => (
                <option key={k} value={k}>{CHANNEL_KIND_LABELS[k]}</option>
              ))}
            </select>
          </div>
        </div>
        <div>
          <label htmlFor="channel-url" className={labelClass}>
            Webhook URL (kept secret: only its host is shown afterwards)
          </label>
          <input id="channel-url" type="url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://…" className={`${fieldClass} font-technical`} />
          {kind === "teams" && (
            <p className="mt-1 text-[12px] text-text-muted">
              In Teams, use the Workflows app: &ldquo;Post to a channel when a webhook request is received&rdquo;, then copy its URL.
            </p>
          )}
        </div>
        <KindChoices kinds={view.kinds} chosen={kinds} onChange={setKinds} idPrefix="new" />
        {state.message && <Notice tone={state.message.tone}>{state.message.text}</Notice>}
        <Button type="submit" variant="primary" disabled={state.busy}>
          {state.busy ? "Adding…" : "Add channel"}
        </Button>
      </form></WriteGate>
    </section>
  );
}

function ChannelRow({ channel, view, onChanged }: { channel: AlertChannel; view: AlertsView; onChanged: () => void }) {
  const [message, setMessage] = useState<Message>(null);
  const [busy, setBusy] = useState(false);
  const pending = pendingCount(view.alerts, channel.id);

  async function run(action: () => Promise<string>) {
    setBusy(true);
    setMessage(null);
    try {
      setMessage({ tone: "success", text: await action() });
      onChanged();
    } catch (error) {
      setMessage({ tone: "danger", text: (error as Error).message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="space-y-3 px-4 py-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-semibold text-text-primary">{channel.name}</span>
            <Tag tone="neutral">{CHANNEL_KIND_LABELS[channel.kind]}</Tag>
            {channel.enabled ? <Tag tone="success">On</Tag> : <Tag tone="neutral">Off</Tag>}
          </div>
          <p className="mt-0.5 font-technical text-[12px] text-text-secondary">{channel.urlHint}</p>
          <p className="mt-0.5 text-[12px] text-text-secondary">{deliveryLine(channel.lastDelivery)}</p>
          {channel.enabled && (
            <p className="mt-0.5 text-[12px] text-text-secondary">
              {pending === 0 ? "Nothing new to send." : `${pending} new alert${pending === 1 ? "" : "s"} would be sent.`}
            </p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            disabled={busy}
            onClick={() =>
              run(async () => {
                const r = await testChannel(channel.id);
                if (r.status === "failed") throw new Error(`The test failed: ${r.error ?? "unknown error"}`);
                return "Test sent. Check the channel for a message marked as a test.";
              })
            }
          >
            Send test<span className="sr-only"> to {channel.name}</span>
          </Button>
          <Button
            variant="ghost"
            disabled={busy}
            onClick={() =>
              run(async () => {
                await updateChannel(channel.id, { enabled: !channel.enabled });
                return channel.enabled ? "Channel turned off." : "Channel turned on.";
              })
            }
          >
            {channel.enabled ? "Turn off" : "Turn on"}<span className="sr-only"> {channel.name}</span>
          </Button>
          <Button
            variant="danger"
            disabled={busy}
            onClick={() => {
              if (!window.confirm(`Remove "${channel.name}"? It will get no more alerts.`)) return;
              void run(async () => {
                await removeChannel(channel.id);
                return "Channel removed.";
              });
            }}
          >
            Remove<span className="sr-only"> {channel.name}</span>
          </Button>
        </div>
      </div>
      <p className="text-[12px] text-text-muted">
        Gets: {channel.kinds.map((k) => view.kinds.find((o) => o.kind === k)?.label ?? k).join("; ")}
      </p>
      {message && <Notice tone={message.tone}>{message.text}</Notice>}
    </li>
  );
}

function AlertsScreen() {
  const [load, setLoad] = useState<Load<AlertsView>>({ state: "loading" });
  const [sending, setSending] = useState<{ busy: boolean; message: Message }>({ busy: false, message: null });
  const refresh = useCallback(() => {
    getAlerts()
      .then((data) => setLoad({ state: "ready", data }))
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, []);
  useEffect(() => refresh(), [refresh]);

  async function send() {
    setSending({ busy: true, message: null });
    try {
      const results = await sendNow();
      const failed = results.filter((r) => r.status === "failed");
      const sent = results.reduce((n, r) => n + (r.status === "sent" ? r.alertCount : 0), 0);
      setSending({
        busy: false,
        message: failed.length
          ? { tone: "danger", text: `${failed.map((r) => `${r.channelName}: ${r.error}`).join(" ")}` }
          : { tone: "success", text: sent ? `Sent ${sent} alert${sent === 1 ? "" : "s"}.` : "Nothing new to send." },
      });
      refresh();
    } catch (error) {
      setSending({ busy: false, message: { tone: "danger", text: (error as Error).message } });
    }
  }

  return (
    <PageBody>
      <PageHeader
        eyebrow="Setup"
        title="Alerts"
        description="Post new privileged access, drift, stale rulings, overdue access reviews and expiring app credentials to a webhook or Microsoft Teams. Redacted data only."
      />
      {load.state === "loading" && <LoadingRows label="Loading alerts" />}
      {load.state === "error" && <ErrorState title="Can't load alerts" message={load.message} />}
      {load.state === "ready" && (
        <div className="space-y-10">
          <section aria-labelledby="current-alerts">
            <SectionTitle aside="A dry run: nothing is sent from this list">
              <span id="current-alerts">Current alerts</span>
            </SectionTitle>
            {load.data.alerts.length === 0 ? (
              <p className="text-[13px] text-text-secondary">Nothing to alert on right now.</p>
            ) : (
              <ul className={listClass}>
                {load.data.alerts.map((a) => (
                  <li key={a.key} className="px-4 py-3">
                    <p className="text-[11px] font-medium uppercase tracking-[0.08em] text-text-muted">{a.kindLabel}</p>
                    <p className="mt-0.5 font-semibold text-text-primary">
                      <Link href={a.link} className="hover:underline underline-offset-2">{a.title}</Link>
                    </p>
                    <p className="mt-0.5 text-[12px] text-text-secondary">{a.detail}</p>
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-2 text-[12px] text-text-muted">
              Alerts are sent after each import and identity snapshot, and by <code className="font-technical">adj alerts run</code>. Each one goes to a channel once.
            </p>
          </section>
          <WriteGate>
          <section aria-labelledby="channels">
            <SectionTitle
              aside={
                load.data.channels.length > 0 ? (
                  <Button onClick={send} disabled={sending.busy}>
                    {sending.busy ? "Sending…" : "Send new alerts now"}
                  </Button>
                ) : undefined
              }
            >
              <span id="channels">Channels</span>
            </SectionTitle>
            {sending.message && <div className="mb-3"><Notice tone={sending.message.tone}>{sending.message.text}</Notice></div>}
            {load.data.channels.length === 0 ? (
              <p className="text-[13px] text-text-secondary">No channels yet. Add one below.</p>
            ) : (
              <ul className={listClass}>
                {load.data.channels.map((c) => (
                  <ChannelRow key={c.id} channel={c} view={load.data} onChanged={refresh} />
                ))}
              </ul>
            )}
          </section>
          </WriteGate>
          <NewChannel view={load.data} onAdded={refresh} />
        </div>
      )}
    </PageBody>
  );
}

export default function AlertsPage() {
  return (
    <AppShell sectionLabel="Alerts">
      <AlertsScreen />
    </AppShell>
  );
}
