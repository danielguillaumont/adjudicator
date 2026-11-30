/**
 * "Now" for the UI. The read-only demo freezes it to the moment its data was recorded
 * (NEXT_PUBLIC_ADJ_DEMO_NOW), so default periods and "due in N days" match that data.
 */
const FROZEN = process.env.NEXT_PUBLIC_ADJ_DEMO_NOW || undefined;

export function now(): Date {
  return FROZEN ? new Date(FROZEN) : new Date();
}

/** The recording moment of the read-only demo, if this is one. */
export const DEMO_RECORDED_AT: string | null = FROZEN ?? null;
