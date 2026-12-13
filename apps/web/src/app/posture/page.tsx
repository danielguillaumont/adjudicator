"use client";

import { useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { Button } from "@/components/ui/buttons";
import { PageBody, PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { daysKept } from "@/lib/ca-format";
import { TONE_CLASSES } from "@/lib/dockets-format";
import { type PostureOverview, getPosture } from "@/lib/posture";
import { formatUtc } from "@/lib/runs-format";

type Load = { state: "loading" } | { state: "ready"; data: PostureOverview } | { state: "error"; message: string };
const card = "min-w-0 rounded-[10px] border border-border bg-surface-raised px-4 py-3 text-[13px] [overflow-wrap:anywhere]";

export default function PosturePage() {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const refresh = useCallback(() => {
    getPosture()
      .then((data) => setLoad({ state: "ready", data }))
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, []);
  useEffect(refresh, [refresh]);
  const data = load.state === "ready" ? load.data : null;

  return (
    <AppShell sectionLabel="Sign-in methods">
      <PageBody>
        <PageHeader
          eyebrow="Evidence · authentication methods and Microsoft Secure Score"
          title="Sign-in methods and Secure Score"
          description="Which sign-in methods are allowed, for whom, and every change; and Microsoft Secure Score kept for as long as you collect it. Collected read-only with adj collect auth-methods and adj collect secure-score."
        />
        {load.state === "loading" && <LoadingRows label="Loading sign-in methods" />}
        {load.state === "error" && (
          <ErrorState title="Can't load sign-in methods" message={load.message} action={<Button onClick={refresh}>Try again</Button>} />
        )}
        {data && (
          <>
            <h2 className="mb-2 text-[15px] font-semibold">Authentication methods</h2>
            {data.methods.length === 0 ? (
              <EmptyState title="No authentication methods snapshot yet">
                <p>Collect one with adj collect auth-methods (read-only Policy.Read.AuthenticationMethod).</p>
              </EmptyState>
            ) : (
              <>
                <p className="mb-2 text-[12px] text-text-muted">
                  As of {data.methodsTakenAt ? formatUtc(data.methodsTakenAt) : "the latest snapshot"}. {data.migration}
                </p>
                <ul className="mb-4 space-y-2">
                  {data.methods.map((method) => (
                    <li key={method.name} className={card}>
                      <p className="flex flex-wrap items-center gap-2">
                        <span>{method.text}</span>
                        {method.weak && method.enabled && (
                          <span className={`rounded-full border px-2 py-0.5 text-[12px] ${TONE_CLASSES.warning}`}>Can be intercepted</span>
                        )}
                      </p>
                    </li>
                  ))}
                </ul>
                {data.methodChanges.length > 0 && (
                  <ol className="mb-8 space-y-2">
                    {data.methodChanges.map((change) => (
                      <li key={change.at} className={card}>
                        <p className="text-[12px] text-text-muted">Seen in the snapshot of {formatUtc(change.at)}</p>
                        <ul className="mt-1 list-disc pl-5 text-text-secondary">
                          {change.lines.map((line) => (
                            <li key={line}>{line}</li>
                          ))}
                        </ul>
                      </li>
                    ))}
                  </ol>
                )}
              </>
            )}
            <h2 className="mb-2 text-[15px] font-semibold">Microsoft Secure Score</h2>
            {!data.score ? (
              <EmptyState title="No Secure Score yet">
                <p>Collect it with adj collect secure-score (read-only SecurityEvents.Read.All).</p>
              </EmptyState>
            ) : (
              <>
                <p className="text-[14px] font-semibold">{data.score}</p>
                <p className="mb-3 text-[12px] text-text-muted">
                  {daysKept(data.days)} Microsoft&apos;s own number, shown as reported; it never sets a control&apos;s status.
                </p>
                <ol className="space-y-1 text-[13px] text-text-secondary">
                  {data.scoreChanges.map((line) => (
                    <li key={line} className="[overflow-wrap:anywhere]">
                      {line}
                    </li>
                  ))}
                </ol>
              </>
            )}
          </>
        )}
      </PageBody>
    </AppShell>
  );
}
