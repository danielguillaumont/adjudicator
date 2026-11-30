"use client";

import { type FormEvent, useEffect, useState } from "react";

import { type Load, Notice, Tag, fieldClass, labelClass, listClass } from "@/components/access/parts";
import { AppShell } from "@/components/shell/app-shell";
import { Button, LinkButton } from "@/components/ui/buttons";
import { PageBody, PageHeader, SectionTitle } from "@/components/ui/page";
import { ErrorState, LoadingRows } from "@/components/ui/states";
import { type AccessSettings, getSettings, saveSettings } from "@/lib/campaigns";
import { parseDomains } from "@/lib/campaigns-format";
import { WriteGate } from "@/components/ui/write-gate";

function SettingsForm({ initial, onSaved }: { initial: AccessSettings; onSaved: (s: AccessSettings) => void }) {
  const [domains, setDomains] = useState(initial.partnerDomains.join("\n"));
  const [breakGlass, setBreakGlass] = useState<string[]>(initial.breakGlass);
  const [limit, setLimit] = useState(String(initial.globalAdminLimit));
  const [state, setState] = useState<{ busy: boolean; message: { tone: "success" | "danger"; text: string } | null }>({ busy: false, message: null });

  async function submit(event: FormEvent) {
    event.preventDefault();
    const n = Number(limit);
    if (!Number.isInteger(n) || n < 1 || n > 50) {
      setState({ busy: false, message: { tone: "danger", text: "The Global Administrator limit must be a whole number from 1 to 50." } });
      return;
    }
    setState({ busy: true, message: null });
    try {
      const saved = await saveSettings({ partnerDomains: parseDomains(domains), breakGlass, globalAdminLimit: n });
      setDomains(saved.partnerDomains.join("\n"));
      onSaved(saved);
      setState({ busy: false, message: { tone: "success", text: "Settings saved and recorded in the ledger. They apply to access reviews started from now on." } });
    } catch (error) {
      setState({ busy: false, message: { tone: "danger", text: (error as Error).message } });
    }
  }

  const choices = initial.breakGlassChoices;
  return (
    <WriteGate><form onSubmit={submit} className="max-w-[760px] space-y-8" noValidate>
      <section>
        <SectionTitle aside="One per line">Recognised partner domains</SectionTitle>
        <label htmlFor="partner-domains" className={labelClass}>
          Guests from other domains are flagged in new reviews. Subdomains count as the partner.
        </label>
        <textarea
          id="partner-domains"
          value={domains}
          rows={5}
          onChange={(e) => setDomains(e.target.value)}
          placeholder="partner.example"
          className={`${fieldClass} h-auto py-2 font-technical`}
        />
      </section>
      <section>
        <SectionTitle aside="Permanent by design">Break-glass accounts</SectionTitle>
        <p className="mb-2 text-[13px] text-text-secondary">
          Emergency Global Administrator accounts. Reviews suggest keeping them, and revocations never touch them.
        </p>
        {choices.length === 0 ? (
          <p className="text-[13px] text-text-secondary">Nobody holds Global Administrator in the latest snapshot.</p>
        ) : (
          <ul className={listClass}>
            {choices.map((c) => (
              <li key={c.key}>
                <label className="flex cursor-pointer items-center justify-between gap-3 px-4 py-2 hover:bg-surface-hover">
                  <span className="flex items-center gap-3">
                    <input
                      type="checkbox"
                      checked={breakGlass.includes(c.key)}
                      onChange={() => setBreakGlass((list) => (list.includes(c.key) ? list.filter((k) => k !== c.key) : [...list, c.key]))}
                      className="size-4 accent-gold"
                    />
                    <span className="font-technical text-text-primary">{c.label}</span>
                  </span>
                  <span className="flex gap-1.5">
                    {c.assignmentType === "eligible" && <Tag tone="info">Eligible (PIM)</Tag>}
                    {c.enabled === false && <Tag tone="warning">Disabled</Tag>}
                  </span>
                </label>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section className="max-w-[260px]">
        <SectionTitle>Global Administrator limit</SectionTitle>
        <label htmlFor="ga-limit" className={labelClass}>
          Flag when more accounts than this hold the role. Microsoft recommends fewer than five.
        </label>
        <input id="ga-limit" type="number" min={1} max={50} value={limit} onChange={(e) => setLimit(e.target.value)} className={fieldClass} />
      </section>
      {state.message && <Notice tone={state.message.tone}>{state.message.text}</Notice>}
      <Button type="submit" variant="primary" disabled={state.busy}>
        {state.busy ? "Saving…" : "Save settings"}
      </Button>
    </form></WriteGate>
  );
}

function SettingsScreen() {
  const [load, setLoad] = useState<Load<AccessSettings>>({ state: "loading" });
  useEffect(() => {
    getSettings()
      .then((data) => setLoad({ state: "ready", data }))
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, []);
  return (
    <PageBody>
      <PageHeader
        eyebrow="Excommunicado · Access reviews"
        title="Review settings"
        description="What the recommendation rules know about this tenant. The rules are described in docs/review-rules.md."
        actions={<LinkButton href="/access/campaigns">Back to campaigns</LinkButton>}
      />
      {load.state === "loading" && <LoadingRows label="Loading settings" />}
      {load.state === "error" && <ErrorState title="Can't load the review settings" message={load.message} />}
      {load.state === "ready" && <SettingsForm initial={load.data} onSaved={(data) => setLoad({ state: "ready", data })} />}
    </PageBody>
  );
}

export default function AccessSettingsPage() {
  return (
    <AppShell sectionLabel="Access reviews">
      <SettingsScreen />
    </AppShell>
  );
}
