"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader, SectionTitle } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { TONE_CLASSES } from "@/lib/dockets-format";
import { type IdentityGrant, type SnapshotDetail, type SnapshotDiff, type SnapshotList, type SnapshotSummary, diffSnapshots, getSnapshot, listSnapshots } from "@/lib/identity";
import {
  ASSIGNMENT_LABELS,
  KIND_LABELS,
  UNKNOWN_LABELS,
  countsLine,
  credentialText,
  dayLabel,
  diffLine,
  ownerText,
  signInText,
} from "@/lib/identity-format";
import { formatUtc, shortHash } from "@/lib/runs-format";

type Load<T> = { state: "loading" } | { state: "ready"; data: T } | { state: "error"; message: string };

const fieldClass = "mt-1.5 block h-9 w-full rounded-[7px] border border-border bg-surface px-3 text-[13px] text-text-primary";
const labelClass = "text-[12px] font-medium text-text-secondary";
const listClass = "divide-y divide-border-subtle rounded-[10px] border border-border-subtle text-[13px]";
const tag = "inline-flex h-5 items-center rounded-full border px-1.5 text-[11px] font-medium leading-none";

function Gaps({ snapshot }: { snapshot: SnapshotSummary }) {
  const unknowns = Object.entries(snapshot.unknowns);
  if (snapshot.missing.length === 0 && unknowns.length === 0) return null;
  return (
    <div className="space-y-2">
      {snapshot.missing.length > 0 && (
        <div role="note" className={`rounded-[10px] border px-4 py-3 text-[13px] ${TONE_CLASSES.warning}`}>
          <p className="font-semibold">Partial snapshot: some data couldn&apos;t be read.</p>
          <ul className="mt-1 space-y-0.5">
            {snapshot.missing.map((gap) => (
              <li key={gap.section}>
                <span className="font-technical">{gap.permission}</span>: {gap.reason}
              </li>
            ))}
          </ul>
        </div>
      )}
      {unknowns.length > 0 && (
        <div role="note" className={`rounded-[10px] border px-4 py-3 text-[13px] ${TONE_CLASSES.neutral}`}>
          <p className="font-semibold">Unknown, not assumed:</p>
          <ul className="mt-1 space-y-0.5">
            {unknowns.map(([key, reason]) => (
              <li key={key}>
                {UNKNOWN_LABELS[key] ?? key}: {reason}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function PrivilegedRoles({ snapshot }: { snapshot: SnapshotDetail }) {
  return (
    <section aria-labelledby="roles-title">
      <SectionTitle aside="Microsoft's privileged directory roles.">
        <span id="roles-title">Privileged roles</span>
      </SectionTitle>
      {snapshot.privilegedRoles.length === 0 ? (
        <p className="text-[13px] text-text-secondary">Nobody holds a privileged role in this snapshot.</p>
      ) : (
        <div className="space-y-4">
          {snapshot.privilegedRoles.map(({ role, holders }) => (
            <div key={role.key}>
              <h3 className="mb-2 text-[13px] font-semibold text-text-primary">
                {role.name} <span className="font-normal text-text-muted">· {holders.length}</span>
              </h3>
              <ul className={listClass}>
                {holders.map((h) => (
                  <li key={`${h.principal.key}-${h.assignmentType}-${h.scope}`} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-4 py-2.5">
                    <span className="min-w-0">
                      <span className="font-technical text-text-primary">{h.principal.label}</span>{" "}
                      <span className="text-text-muted">{KIND_LABELS[h.principal.kind]}</span>
                      {h.principal.enabled === false && <span className={`${tag} ml-2 ${TONE_CLASSES.warning}`}>Disabled</span>}
                      {h.assignmentType === "eligible" && <span className={`${tag} ml-2 ${TONE_CLASSES.info}`}>Eligible (PIM)</span>}
                    </span>
                    <span className="text-text-secondary">{signInText(h.principal, snapshot.takenAt) ?? (h.scope === "/" ? "Whole directory" : h.scope)}</span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function Apps({ snapshot }: { snapshot: SnapshotDetail }) {
  const apps = snapshot.apps.filter((a) => a.registeredHere || a.permissions.length > 0);
  return (
    <section aria-labelledby="apps-title">
      <SectionTitle aside="High-privilege permissions first.">
        <span id="apps-title">Apps and their permissions</span>
      </SectionTitle>
      <ul className={listClass}>
        {apps.map((app) => {
          const privileged = app.permissions.filter((p) => p.privileged);
          const credential = credentialText(app, snapshot.takenAt);
          return (
            <li key={app.key} className="px-4 py-2.5">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <span className="font-medium text-text-primary">{app.label}</span>
                <span className={app.registeredHere && app.ownerCount === 0 ? "text-warning-text" : "text-text-muted"}>{ownerText(app)}</span>
              </div>
              <p className="mt-0.5 text-text-secondary">
                {app.permissions.length === 0
                  ? "No Graph permissions"
                  : `${app.permissions.length} permission${app.permissions.length === 1 ? "" : "s"}`}
                {privileged.length > 0 && (
                  <>
                    {" · "}
                    <span className="text-danger-text">high privilege: {privileged.map((p) => p.name.replace(/^Microsoft Graph: /, "")).join(", ")}</span>
                  </>
                )}
              </p>
              {credential && <p className={app.credentialExpiringSoon ? "mt-0.5 text-warning-text" : "mt-0.5 text-text-muted"}>{credential}</p>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function Guests({ snapshot }: { snapshot: SnapshotDetail }) {
  return (
    <section aria-labelledby="guests-title">
      <SectionTitle aside={`${snapshot.counts.guests} guests`}>
        <span id="guests-title">Guests by home domain</span>
      </SectionTitle>
      {snapshot.guestDomains.length === 0 ? (
        <p className="text-[13px] text-text-secondary">No guests in this snapshot.</p>
      ) : (
        <ul className={listClass}>
          {snapshot.guestDomains.map((d) => (
            <li key={d.domain} className="flex flex-wrap items-baseline justify-between gap-x-4 px-4 py-2">
              <span className="font-technical text-text-primary">{d.domain}</span>
              <span className="text-text-secondary">
                {d.guests} guest{d.guests === 1 ? "" : "s"}
                {d.disabled > 0 ? `, ${d.disabled} disabled` : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function GrantRow({ grant, takenAt }: { grant: IdentityGrant; takenAt: string }) {
  return (
    <li className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 px-4 py-2.5">
      <span className="min-w-0">
        <span className="font-technical text-text-primary">{grant.principal.label}</span>{" "}
        <span className="text-text-muted">{KIND_LABELS[grant.principal.kind]}</span>
        <span className="block text-text-secondary">
          {ASSIGNMENT_LABELS[grant.assignmentType]}: {grant.resource.name}
          {grant.resource.privileged && <span className={`${tag} ml-2 ${TONE_CLASSES.danger}`}>Privileged</span>}
        </span>
      </span>
      <span className="text-text-muted">{signInText(grant.principal, takenAt) ?? ""}</span>
    </li>
  );
}

function DiffView({ diff }: { diff: SnapshotDiff }) {
  const order = (a: IdentityGrant, b: IdentityGrant) => Number(b.resource.privileged) - Number(a.resource.privileged);
  return (
    <section aria-labelledby="diff-title">
      <SectionTitle aside={diffLine(diff.added, diff.removed)}>
        <span id="diff-title">
          Access changes, {dayLabel(diff.from.takenAt)} → {dayLabel(diff.to.takenAt)}
        </span>
      </SectionTitle>
      {diff.added.length === 0 && diff.removed.length === 0 ? (
        <p className="text-[13px] text-text-secondary">Both snapshots hold exactly the same access.</p>
      ) : (
        <div className="space-y-5">
          {(
            [
              ["Added", diff.added],
              ["Removed", diff.removed],
            ] as const
          )
            .filter(([, grants]) => grants.length > 0)
            .map(([title, grants]) => (
              <div key={title}>
                <h3 className="mb-2 text-[13px] font-semibold text-text-primary">
                  {title} <span className="font-normal text-text-muted">· {grants.length}</span>
                </h3>
                <ul className={listClass}>
                  {[...grants].sort(order).map((g) => (
                    <GrantRow key={g.fingerprint} grant={g} takenAt={diff.to.takenAt} />
                  ))}
                </ul>
              </div>
            ))}
        </div>
      )}
    </section>
  );
}

function SnapshotsScreen() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const selected = params.get("snapshot");
  const against = params.get("against");
  const [list, setList] = useState<Load<SnapshotList>>({ state: "loading" });
  const [detail, setDetail] = useState<Load<SnapshotDetail> | null>(null);
  const [diff, setDiff] = useState<Load<SnapshotDiff> | null>(null);

  const setParam = useCallback(
    (changes: Record<string, string | null>) => {
      const next = new URLSearchParams(params.toString());
      for (const [key, value] of Object.entries(changes)) {
        if (value) next.set(key, value);
        else next.delete(key);
      }
      router.replace(`${pathname}?${next.toString()}`, { scroll: false });
    },
    [params, pathname, router],
  );

  const load = useCallback(() => {
    listSnapshots()
      .then((data) => setList({ state: "ready", data }))
      .catch((error: Error) => setList({ state: "error", message: error.message }));
  }, []);
  useEffect(load, [load]);

  const snapshots = list.state === "ready" ? list.data.snapshots : [];
  const current = selected ?? snapshots[0]?.id ?? null;
  const index = snapshots.findIndex((s) => s.id === current);
  const previous = against ?? (index >= 0 ? snapshots[index + 1]?.id : undefined) ?? null;

  useEffect(() => {
    if (!current) return;
    getSnapshot(current)
      .then((data) => setDetail({ state: "ready", data }))
      .catch((error: Error) => setDetail({ state: "error", message: error.message }));
    if (!previous) return;
    diffSnapshots(previous, current)
      .then((data) => setDiff({ state: "ready", data }))
      .catch((error: Error) => setDiff({ state: "error", message: error.message }));
  }, [current, previous]);

  function open(id: string) {
    setDetail({ state: "loading" });
    setDiff({ state: "loading" });
    setParam({ snapshot: id, against: null });
  }

  return (
    <PageBody>
      <PageHeader
        eyebrow="Excommunicado · Access reviews"
        title="Identity snapshots"
        description="Who held which access on a given day, read from Microsoft Graph, and what changed between snapshots. People are shown as redacted tokens."
      />
      <div className="grid grid-cols-1 gap-8 lg:grid-cols-[minmax(260px,320px)_minmax(0,1fr)]">
        <nav aria-label="Snapshots" className="min-w-0">
          {list.state === "loading" && <LoadingRows label="Loading snapshots" />}
          {list.state === "error" && <ErrorState title="Can't load snapshots" message={list.message} action={<Button onClick={load}>Try again</Button>} />}
          {list.state === "ready" && snapshots.length > 0 && (
            <ul className="max-h-[70vh] divide-y divide-border-subtle overflow-y-auto rounded-[10px] border border-border-subtle">
              {snapshots.map((s) => (
                <li key={s.id}>
                  <button
                    type="button"
                    onClick={() => open(s.id)}
                    aria-current={s.id === current ? "true" : undefined}
                    className={["block w-full px-4 py-2.5 text-left hover:bg-surface-hover", s.id === current ? "bg-surface-active" : ""].join(" ")}
                  >
                    <span className="flex items-baseline justify-between gap-2">
                      <span className="text-[13px] font-medium text-text-primary">{dayLabel(s.takenAt)}</span>
                      <span className={s.completeness === "partial" ? "text-[12px] text-warning-text" : "text-[12px] text-text-muted"}>
                        {s.completeness === "partial" ? "Partial" : "Complete"}
                      </span>
                    </span>
                    <span className="block text-[12px] text-text-secondary">
                      {s.counts.globalAdmins} Global Admin{s.counts.globalAdmins === 1 ? "" : "s"} · {s.counts.privilegedGrants} privileged grants
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </nav>
        <div className="min-w-0 space-y-8">
          {list.state === "ready" && snapshots.length === 0 && (
            <EmptyState title="No identity snapshots yet">
              <p>
                A snapshot records who holds roles, group memberships and app permissions in a tenant. Take one with{" "}
                <span className="font-technical">adj collect identity</span> (read-only Microsoft Graph access; see the permissions guide in{" "}
                <span className="font-technical">docs/graph-permissions.md</span>), or load the demo with{" "}
                <span className="font-technical">adj demo seed</span>.
              </p>
            </EmptyState>
          )}
          {detail?.state === "loading" && <LoadingRows label="Loading the snapshot" />}
          {detail?.state === "error" && <ErrorState title="Can't load this snapshot" message={detail.message} />}
          {detail?.state === "ready" && (
            <>
              <header>
                <p className="text-[13px] text-text-muted">{list.state === "ready" ? list.data.tenant?.displayName : ""}</p>
                <h2 className="mt-1 text-[18px] font-semibold text-text-primary">Snapshot of {formatUtc(detail.data.takenAt)}</h2>
                <p className="mt-1 text-[13px] text-text-secondary">{countsLine(detail.data.counts)}</p>
                <p className="mt-1 text-[12px] text-text-muted">
                  <Link href="/ledger" className="text-gold underline underline-offset-2">
                    Recorded in the ledger
                  </Link>{" "}
                  (evidence history)
                </p>
              </header>
              <Gaps snapshot={detail.data} />
              {snapshots.length > 1 && (
                <div className="max-w-[320px]">
                  <label htmlFor="compare-with" className={labelClass}>
                    Compare with
                  </label>
                  <select
                    id="compare-with"
                    value={against ?? ""}
                    onChange={(event) => {
                      setDiff({ state: "loading" });
                      setParam({ snapshot: current, against: event.target.value || null });
                    }}
                    className={fieldClass}
                  >
                    <option value="">The snapshot before it</option>
                    {snapshots
                      .filter((s) => s.id !== current)
                      .map((s) => (
                        <option key={s.id} value={s.id}>
                          {dayLabel(s.takenAt)}
                        </option>
                      ))}
                  </select>
                </div>
              )}
              {previous && diff?.state === "loading" && <LoadingRows label="Comparing snapshots" rows={2} />}
              {previous && diff?.state === "error" && <p className="text-[13px] text-text-secondary">{diff.message}</p>}
              {previous && diff?.state === "ready" && <DiffView diff={diff.data} />}
              {!previous && <p className="text-[13px] text-text-secondary">This is the oldest snapshot, so there is nothing to compare it with.</p>}
              <PrivilegedRoles snapshot={detail.data} />
              <Apps snapshot={detail.data} />
              <Guests snapshot={detail.data} />
              <p className="text-[12px] text-text-muted">
                Snapshot <span className="font-technical">{shortHash(detail.data.id.replaceAll("-", ""))}</span>. To see who a token is, run{" "}
                <span className="font-technical">adj identity whois TOKEN</span> on this machine.
              </p>
            </>
          )}
        </div>
      </div>
    </PageBody>
  );
}

export default function SnapshotsPage() {
  return (
    <AppShell sectionLabel="Access reviews">
      <Suspense
        fallback={
          <PageBody>
            <LoadingRows label="Loading" />
          </PageBody>
        }
      >
        <SnapshotsScreen />
      </Suspense>
    </AppShell>
  );
}
