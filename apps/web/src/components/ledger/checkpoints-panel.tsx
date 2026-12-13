"use client";

import { useCallback, useEffect, useState } from "react";

import { Button } from "@/components/ui/buttons";
import { SectionTitle } from "@/components/ui/page";
import { WriteGate } from "@/components/ui/write-gate";
import { type CheckpointList, createCheckpoint, createTimestamp, getCheckpoints } from "@/lib/ledger";
import { formatUtc, shortHash } from "@/lib/runs-format";

type Load = { state: "loading" } | { state: "ready"; data: CheckpointList } | { state: "error"; message: string };

/**
 * Checkpoints: signed Merkle tree heads, so one entry can be proved without the rest of
 * the ledger. Creating one appends an entry; it's the ledger page's only write.
 */
export function CheckpointsPanel({ onCreated }: { onCreated: () => void }) {
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const refresh = useCallback(() => {
    getCheckpoints()
      .then((data) => setLoad({ state: "ready", data }))
      .catch((error: Error) => setLoad({ state: "error", message: error.message }));
  }, []);
  useEffect(refresh, [refresh]);

  async function create() {
    setBusy(true);
    setNote(null);
    try {
      const made = await createCheckpoint();
      setNote(
        made.created
          ? `Checkpoint ${made.seq} covers entries 1 to ${made.treeSize}.`
          : `Nothing new since checkpoint ${made.seq}.`,
      );
      refresh();
      onCreated();
    } catch (error) {
      setNote((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function stamp() {
    setBusy(true);
    setNote(null);
    try {
      const made = await createTimestamp();
      setNote(`Checkpoint ${made.checkpointSeq} timestamped by ${made.tsa} at ${formatUtc(made.genTime)}.`);
      refresh();
      onCreated();
    } catch (error) {
      setNote((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const list = load.state === "ready" ? load.data.checkpoints : [];
  const latest = list.length ? list[list.length - 1] : null;
  const stamps = load.state === "ready" ? (load.data.timestamps ?? []) : [];
  const lastStamp = stamps.length ? stamps[stamps.length - 1] : null;
  const stampsOn = load.state === "ready" && Boolean(load.data.timestampsEnabled);
  return (
    <section aria-labelledby="checkpoints-title" className="mb-6">
      <SectionTitle aside="Merkle tree heads (RFC 9162)">
        <span id="checkpoints-title">Checkpoints</span>
      </SectionTitle>
      <div className="flex flex-wrap items-start justify-between gap-4 rounded-[10px] border border-border-subtle px-4 py-3 text-[13px]">
        <div className="min-w-0 space-y-1 text-text-secondary">
          {load.state === "loading" && <p>Loading checkpoints…</p>}
          {load.state === "error" && <p>{load.message}</p>}
          {load.state === "ready" && !latest && (
            <p>No checkpoint yet. A checkpoint lets an auditor check one entry without receiving the whole ledger.</p>
          )}
          {latest && (
            <>
              <p>
                <span className="text-text-primary">Latest: entry {latest.seq}</span>, covering entries 1 to {latest.treeSize}, on{" "}
                {formatUtc(latest.createdAt)}.
              </p>
              <p>
                Root <span className="font-technical">{shortHash(latest.rootHash)}</span> · {list.length} checkpoint
                {list.length === 1 ? "" : "s"} · proof for any entry: <span className="font-technical">adj ledger proof SEQ</span>
              </p>
            </>
          )}
          {lastStamp && (
            <p className={lastStamp.verified ? "text-success-text" : "text-danger-text"}>
              {lastStamp.verified ? "✓" : "✕"} Checkpoint {lastStamp.checkpointSeq} timestamped by {lastStamp.tsa} at{" "}
              {formatUtc(lastStamp.genTime)} (RFC 3161){lastStamp.verified ? ", verified offline." : `: ${lastStamp.message}`}
            </p>
          )}
          {note && <p role="status">{note}</p>}
        </div>
        <WriteGate>
          <div className="flex flex-wrap gap-2">
            <Button onClick={create} disabled={busy}>
              {busy ? "Working…" : "Create checkpoint"}
            </Button>
            {stampsOn && (
              <Button onClick={stamp} disabled={busy} title="Sends only the checkpoint's 32-byte hash to your TSA">
                Get a timestamp
              </Button>
            )}
          </div>
        </WriteGate>
      </div>
    </section>
  );
}
