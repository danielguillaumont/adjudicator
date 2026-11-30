import { DEMO_NOT_RECORDED, DEMO_READ_ONLY, assetPath, demoKey, isReadOnlyPost } from "@/lib/demo-mode";
import { ApiError, errorMessage } from "@/lib/request";

/** Index written by the recorder: request key → file under demo-data/. */
type DemoIndex = { recordedAt: string; entries: Record<string, string> };
type Recorded = { status: number; body: unknown };

let index: Promise<DemoIndex> | null = null;

function loadIndex(): Promise<DemoIndex> {
  index ??= fetch(assetPath("/demo-data/index.json")).then((r) => {
    if (!r.ok) throw new ApiError("The demo's recorded data is missing from this build.", r.status);
    return r.json() as Promise<DemoIndex>;
  });
  return index;
}

/** Answer an API call from the recorded responses; refuse every write. */
export async function demoJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  if (method !== "GET" && !(method === "POST" && isReadOnlyPost(path))) {
    throw new ApiError(DEMO_READ_ONLY, 405);
  }
  const body = typeof init.body === "string" ? init.body : null;
  const file = (await loadIndex()).entries[demoKey(path, method, body)];
  if (!file) throw new ApiError(DEMO_NOT_RECORDED, 404);
  const response = await fetch(assetPath(`/demo-data/${file}`));
  if (!response.ok) throw new ApiError(DEMO_NOT_RECORDED, 404);
  const recorded = (await response.json()) as Recorded;
  if (recorded.status >= 400) throw new ApiError(errorMessage(recorded.status, recorded.body), recorded.status);
  return recorded.body as T;
}
