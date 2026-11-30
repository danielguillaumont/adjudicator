"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { type Load, Tag, listClass } from "@/components/access/parts";
import { AppShell } from "@/components/shell/app-shell";
import { Button, LinkButton } from "@/components/ui/buttons";
import { PageBody, PageHeader, SectionTitle } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { type AccessCoverage, type CampaignList, getCoverage, listCampaigns } from "@/lib/campaigns";
import { CAMPAIGN_STATUS_META, COVERAGE_META, day, dueText, progressLine } from "@/lib/campaigns-format";
import { ASSIGNMENT_LABELS, KIND_LABELS } from "@/lib/identity-format";
import { now } from "@/lib/clock";

const SHOWN = 12;

function Coverage({ coverage }: { coverage: AccessCoverage }) {
  const [all, setAll] = useState(false);
  const counts = coverage.counts;
  const grants = all ? coverage.grants : coverage.grants.slice(0, SHOWN);
  return (
    <section aria-labelledby="coverage-title" className="space-y-3">
      <SectionTitle aside={coverage.snapshot ? `Latest snapshot ${day(coverage.snapshot.takenAt)}` : undefined}>
        <span id="coverage-title">Review coverage</span>
      </SectionTitle>
      <div className="rounded-[10px] border border-border-subtle bg-surface p-4">
        <p className="text-[15px] font-semibold text-text-primary" data-testid="coverage-summary">
          {coverage.summary}
        </p>
        {counts && (
          <p className="mt-1 text-[13px] text-text-secondary">
            {counts.privilegedUnreviewed} privileged new since the last review · {counts.stale} stale (changed after review) ·{" "}
            {counts.current} current · {counts.notCovered} never in a review&apos;s scope ({counts.privilegedNotCovered} privileged)
          </p>
        )}
        {coverage.lastReview && (
          <p className="mt-1 text-[12px] text-text-muted">
            Last completed:{" "}
            <Link href={`/access/campaigns/review?campaign=${encodeURIComponent(coverage.lastReview.id)}`} className="text-gold underline underline-offset-2">
              {coverage.lastReview.name}
            </Link>
            , {day(coverage.lastReview.completedAt)}.
          </p>
        )}
      </div>
      {coverage.grants.length > 0 && (
        <>
          <h3 className="text-[13px] font-semibold text-text-primary">
            Needs a review <span className="font-normal text-text-muted">· privileged grants not covered, and anything changed since its review</span>
          </h3>
          <ul className={listClass} aria-label="Grants that need a review">
            {grants.map((g) => (
              <li key={g.fingerprint} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-4 py-2.5">
                <span className="min-w-0">
                  <span className="font-technical text-text-primary">{g.principal.label}</span>{" "}
                  <span className="text-text-muted">{KIND_LABELS[g.principal.kind]}</span>
                  <span className="block text-text-secondary">
                    {ASSIGNMENT_LABELS[g.assignmentType]}: {g.resource.name}
                  </span>
                  <span className="block text-[12px] text-text-muted">{g.reason}</span>
                </span>
                <Tag tone={COVERAGE_META[g.status].tone}>{COVERAGE_META[g.status].label}</Tag>
              </li>
            ))}
          </ul>
          {coverage.grants.length > SHOWN && (
            <Button variant="ghost" onClick={() => setAll((v) => !v)}>
              {all ? "Show fewer" : `Show all ${coverage.grants.length}`}
            </Button>
          )}
        </>
      )}
    </section>
  );
}

function Campaigns({ list }: { list: CampaignList }) {
  if (list.campaigns.length === 0) {
    return (
      <EmptyState title="No access reviews yet" action={<LinkButton href="/access/campaigns/new" variant="primary">Start an access review</LinkButton>}>
        <p>
          An access review (campaign) freezes who holds what from the latest identity snapshot, and asks a named reviewer to keep or revoke each grant.
          Completing one makes its report evidence for access-review controls.
        </p>
      </EmptyState>
    );
  }
  return (
    <section aria-labelledby="campaigns-title">
      <SectionTitle aside={`${list.campaigns.length} in total`}>
        <span id="campaigns-title">Access reviews</span>
      </SectionTitle>
      <ul className={listClass}>
        {list.campaigns.map((c) => {
          const meta = CAMPAIGN_STATUS_META[c.status];
          return (
            <li key={c.id}>
              <Link href={`/access/campaigns/review?campaign=${encodeURIComponent(c.id)}`} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-4 py-3 hover:bg-surface-hover">
                <span className="min-w-0">
                  <span className="font-medium text-text-primary">{c.name}</span>
                  <span className="block text-text-secondary">
                    {progressLine(c.progress)} · {c.privilegedItems} privileged
                  </span>
                </span>
                <span className="flex items-center gap-2 text-[12px] text-text-muted">
                  {dueText(c.status, c.dueAt, c.completedAt, now())}
                  <Tag tone={meta.tone}>{meta.label}</Tag>
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function CampaignsScreen() {
  const [list, setList] = useState<Load<CampaignList>>({ state: "loading" });
  const [coverage, setCoverage] = useState<Load<AccessCoverage>>({ state: "loading" });

  const load = useCallback(() => {
    listCampaigns()
      .then((data) => setList({ state: "ready", data }))
      .catch((error: Error) => setList({ state: "error", message: error.message }));
    getCoverage()
      .then((data) => setCoverage({ state: "ready", data }))
      .catch((error: Error) => setCoverage({ state: "error", message: error.message }));
  }, []);
  useEffect(load, [load]);

  const noSnapshot = coverage.state === "ready" && coverage.data.snapshot === null;

  return (
    <PageBody>
      <PageHeader
        eyebrow="Excommunicado · Access reviews"
        title="Campaigns"
        description="Access reviews: a named reviewer keeps or revokes each grant, every decision goes into the ledger (evidence history), and a completed review becomes evidence."
        actions={
          <>
            <LinkButton href="/access/campaigns/settings">Review settings</LinkButton>
            {!noSnapshot && (
              <LinkButton href="/access/campaigns/new" variant="primary">
                New access review
              </LinkButton>
            )}
          </>
        }
      />
      <div className="space-y-10">
        {coverage.state === "loading" && <LoadingRows label="Loading review coverage" rows={2} />}
        {coverage.state === "error" && <ErrorState title="Can't load review coverage" message={coverage.message} action={<Button onClick={load}>Try again</Button>} />}
        {noSnapshot && (
          <EmptyState title="Take an identity snapshot first">
            <p>
              Access reviews are built from an identity snapshot. Take one with <span className="font-technical">adj collect identity</span> (read-only Microsoft Graph
              access), or load the demo with <span className="font-technical">adj demo seed</span>.
            </p>
          </EmptyState>
        )}
        {coverage.state === "ready" && !noSnapshot && <Coverage coverage={coverage.data} />}
        {list.state === "loading" && <LoadingRows label="Loading access reviews" />}
        {list.state === "error" && <ErrorState title="Can't load access reviews" message={list.message} action={<Button onClick={load}>Try again</Button>} />}
        {list.state === "ready" && !noSnapshot && <Campaigns list={list.data} />}
      </div>
    </PageBody>
  );
}

export default function CampaignsPage() {
  return (
    <AppShell sectionLabel="Access reviews">
      <CampaignsScreen />
    </AppShell>
  );
}
