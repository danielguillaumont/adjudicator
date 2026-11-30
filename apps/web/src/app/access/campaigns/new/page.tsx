"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useMemo, useState } from "react";

import { Notice, fieldClass, labelClass } from "@/components/access/parts";
import { AppShell } from "@/components/shell/app-shell";
import { Button, LinkButton } from "@/components/ui/buttons";
import { PageBody, PageHeader, SectionTitle } from "@/components/ui/page";
import { type CampaignPreview, type GroupChoice, createCampaign, listGroups, previewCampaign } from "@/lib/campaigns";
import {
  DEFAULT_REVIEWERS,
  GROUP_HINTS,
  GROUP_LABELS,
  GROUP_ORDER,
  type ItemGroup,
  campaignFormProblem,
  day,
  defaultDue,
  dueFromDate,
  previewLine,
} from "@/lib/campaigns-format";
import { now } from "@/lib/clock";
import { WriteGate } from "@/components/ui/write-gate";

type PreviewState = { state: "idle" } | { state: "loading" } | { state: "ready"; data: CampaignPreview } | { state: "error"; message: string };

function NewCampaignScreen() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [groups, setGroups] = useState<ItemGroup[]>(["privileged_roles", "guests", "app_permissions"]);
  const [groupKeys, setGroupKeys] = useState<string[]>([]);
  const [reviewers, setReviewers] = useState<Record<ItemGroup, string>>({ ...DEFAULT_REVIEWERS });
  const [due, setDue] = useState(() => defaultDue(now()));
  const [choices, setChoices] = useState<GroupChoice[] | null>(null);
  const [groupQuery, setGroupQuery] = useState("");
  const [preview, setPreview] = useState<PreviewState>({ state: "idle" });
  const [submit, setSubmit] = useState<{ state: "idle" | "saving" } | { state: "error"; message: string }>({ state: "idle" });

  useEffect(() => {
    listGroups()
      .then((data) => setChoices(data.groups))
      .catch(() => setChoices([]));
  }, []);

  const scopeKey = JSON.stringify({ groups, groupKeys });
  const scopeReady = groups.length > 0 && !(groups.includes("groups") && groupKeys.length === 0);
  useEffect(() => {
    if (!scopeReady) return;
    let cancelled = false;
    const timer = setTimeout(() => {
      setPreview({ state: "loading" });
      previewCampaign({ groups, groupKeys: groups.includes("groups") ? groupKeys : null })
        .then((data) => !cancelled && setPreview({ state: "ready", data }))
        .catch((error: Error) => !cancelled && setPreview({ state: "error", message: error.message }));
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
    // scopeKey captures groups and groupKeys.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scopeKey, scopeReady]);

  const shownChoices = useMemo(() => {
    const q = groupQuery.trim().toLowerCase();
    return (choices ?? []).filter((g) => !q || g.name.toLowerCase().includes(q));
  }, [choices, groupQuery]);

  function toggle(group: ItemGroup) {
    setGroups((current) => (current.includes(group) ? current.filter((g) => g !== group) : GROUP_ORDER.filter((g) => g === group || current.includes(g))));
  }

  function toggleKey(key: string) {
    setGroupKeys((current) => (current.includes(key) ? current.filter((k) => k !== key) : [...current, key]));
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const problem = campaignFormProblem({ name, groups, groupKeys, due }, now());
    if (problem) {
      setSubmit({ state: "error", message: problem });
      return;
    }
    setSubmit({ state: "saving" });
    try {
      const result = await createCampaign({
        name: name.trim(),
        scope: { groups, groupKeys: groups.includes("groups") ? groupKeys : null },
        reviewers: Object.fromEntries(groups.map((g) => [g, reviewers[g].trim() || DEFAULT_REVIEWERS[g]])),
        dueAt: dueFromDate(due) ?? "",
      });
      router.push(`/access/campaigns/review?campaign=${encodeURIComponent(result.campaign.id)}&started=1`);
    } catch (error) {
      setSubmit({ state: "error", message: (error as Error).message });
    }
  }

  return (
    <PageBody>
      <PageHeader
        eyebrow="Excommunicado · Access reviews"
        title="New access review"
        description="Choose what to review and who reviews it. Items are frozen from the latest identity snapshot when you start."
        actions={<LinkButton href="/access/campaigns">Cancel</LinkButton>}
      />
      <WriteGate><form onSubmit={onSubmit} className="max-w-[860px] space-y-8" noValidate>
        <div className="grid gap-4 sm:grid-cols-[1fr_200px]">
          <div>
            <label htmlFor="campaign-name" className={labelClass}>
              Name
            </label>
            <input id="campaign-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} placeholder="Q4 privileged access" className={fieldClass} />
          </div>
          <div>
            <label htmlFor="campaign-due" className={labelClass}>
              Due date
            </label>
            <input id="campaign-due" type="date" value={due} onChange={(e) => setDue(e.target.value)} className={fieldClass} />
          </div>
        </div>

        <fieldset>
          <legend className="mb-3">
            <SectionTitle aside="Each kind gets its own reviewer">What to review</SectionTitle>
          </legend>
          <div className="divide-y divide-border-subtle rounded-[10px] border border-border-subtle">
            {GROUP_ORDER.map((group) => {
              const on = groups.includes(group);
              return (
                <div key={group} className="grid gap-3 px-4 py-3 sm:grid-cols-[1fr_220px] sm:items-center">
                  <label className="flex cursor-pointer items-start gap-3">
                    <input type="checkbox" checked={on} onChange={() => toggle(group)} className="mt-1 size-4 accent-gold" />
                    <span>
                      <span className="block text-[13px] font-medium text-text-primary">{GROUP_LABELS[group]}</span>
                      <span className="block text-[12px] text-text-muted">{GROUP_HINTS[group]}</span>
                    </span>
                  </label>
                  {on && (
                    <div>
                      <label htmlFor={`reviewer-${group}`} className="sr-only">
                        Reviewer for {GROUP_LABELS[group]}
                      </label>
                      <input
                        id={`reviewer-${group}`}
                        value={reviewers[group]}
                        maxLength={80}
                        onChange={(e) => setReviewers((r) => ({ ...r, [group]: e.target.value }))}
                        className={`${fieldClass} mt-0`}
                        aria-describedby="reviewer-hint"
                      />
                    </div>
                  )}
                </div>
              );
            })}
          </div>
          <p id="reviewer-hint" className="mt-2 text-[12px] text-text-muted">
            Reviewers are names or roles, such as &ldquo;IT lead&rdquo;. They don&apos;t need an account: you can send them a sheet to fill in.
          </p>
        </fieldset>

        {groups.includes("groups") && (
          <fieldset>
            <legend className="mb-3">
              <SectionTitle aside={`${groupKeys.length} chosen`}>Which groups</SectionTitle>
            </legend>
            <label htmlFor="group-search" className="sr-only">
              Search groups
            </label>
            <input id="group-search" value={groupQuery} onChange={(e) => setGroupQuery(e.target.value)} placeholder="Search groups" className={`${fieldClass} mb-2 max-w-[320px]`} />
            {choices === null ? (
              <p className="text-[13px] text-text-secondary">Loading groups…</p>
            ) : (
              <ul className="max-h-[300px] divide-y divide-border-subtle overflow-y-auto rounded-[10px] border border-border-subtle text-[13px]">
                {shownChoices.map((g) => (
                  <li key={g.key}>
                    <label className="flex cursor-pointer items-center justify-between gap-3 px-4 py-2 hover:bg-surface-hover">
                      <span className="flex items-center gap-3">
                        <input type="checkbox" checked={groupKeys.includes(g.key)} onChange={() => toggleKey(g.key)} className="size-4 accent-gold" />
                        <span className="text-text-primary">{g.name}</span>
                      </span>
                      <span className="text-[12px] text-text-muted">
                        {g.members} member{g.members === 1 ? "" : "s"}
                      </span>
                    </label>
                  </li>
                ))}
              </ul>
            )}
          </fieldset>
        )}

        <div className="space-y-3">
          <div aria-live="polite" className="text-[13px] text-text-secondary" data-testid="campaign-preview">
            {!scopeReady && "Choose what to review to see how many items it holds."}
            {scopeReady && preview.state === "loading" && "Counting items…"}
            {scopeReady && preview.state === "error" && preview.message}
            {scopeReady && preview.state === "ready" && (
              <>
                {previewLine(preview.data.byGroup, preview.data.items, preview.data.withRecommendations)}{" "}
                <span className="text-text-muted">From the snapshot of {day(preview.data.takenAt)}.</span>
              </>
            )}
          </div>
          {submit.state === "error" && <Notice tone="danger">{submit.message}</Notice>}
          <Button type="submit" variant="primary" disabled={submit.state === "saving"}>
            {submit.state === "saving" ? "Starting…" : "Start access review"}
          </Button>
        </div>
      </form></WriteGate>
    </PageBody>
  );
}

export default function NewCampaignPage() {
  return (
    <AppShell sectionLabel="Access reviews">
      <NewCampaignScreen />
    </AppShell>
  );
}
