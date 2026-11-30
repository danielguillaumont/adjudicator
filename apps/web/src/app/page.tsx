"use client";

import { useEffect, useState } from "react";

import { AppShell } from "@/components/shell/app-shell";
import { LinkButton } from "@/components/ui/buttons";
import { PageBody, PageHeader } from "@/components/ui/page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/states";
import { getHealth } from "@/lib/api";
import { PRODUCT_NAME } from "@/lib/branding";

type Load = { state: "loading" } | { state: "ready" } | { state: "error"; message: string };

export default function OverviewPage() {
  const [load, setLoad] = useState<Load>({ state: "loading" });

  useEffect(() => {
    getHealth()
      .then((health) =>
        setLoad(
          health.database === "ok"
            ? { state: "ready" }
            : { state: "error", message: "The API is running but cannot reach its database. Check the database service." },
        ),
      )
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, []);

  return (
    <AppShell sectionLabel="Overview">
      <PageBody>
        <PageHeader
          eyebrow="Overview"
          title="Security evidence for Microsoft 365"
          description="Every imported check result is kept, hashed and mapped to the controls an auditor asks about."
        />
        {load.state === "loading" && <LoadingRows label="Checking the API" />}
        {load.state === "error" && <ErrorState title="Cannot load the Overview" message={load.message} />}
        {load.state === "ready" && (
          <EmptyState
            title="No evidence yet"
            action={
              <LinkButton href="/import" variant="primary">
                Import results
              </LinkButton>
            }
          >
            <p>
              {PRODUCT_NAME} builds a tamper-evident history from ScubaGear and Maester results. Nothing has been
              imported for any tenant yet.
            </p>
            <p className="mt-2">
              To explore with fictional data, restart with <code className="font-technical text-text-primary">ADJ_DEMO=1</code>.
            </p>
          </EmptyState>
        )}
      </PageBody>
    </AppShell>
  );
}
