/**
 * Identity-verified capture readiness (ported from The Continental's v0.3
 * capture scripts). Pure: tests feed it page states; the capture spec feeds it
 * what the browser reports. A screen is captured only when it is the expected
 * page, shows the expected fictional tenant and content, has finished loading
 * and shows no error.
 */
export type ScreenState = {
  path: string;
  heading: string;
  text: string;
  loading: number;
  alerts: string[];
};

export type ScreenExpectation = {
  path: string;
  heading: string;
  markers: string[];
};

export type Readiness = {
  ready: boolean;
  reason: "ready" | "wrong-page" | "explicit-ui-error" | "loading" | "missing-content";
  detail: string;
};

export function classifyReadiness(state: ScreenState, expected: ScreenExpectation): Readiness {
  if (state.path !== expected.path || state.heading.trim() !== expected.heading) {
    return {
      ready: false,
      reason: "wrong-page",
      detail: `Expected ${expected.path} "${expected.heading}", got ${state.path} "${state.heading}".`,
    };
  }
  if (state.alerts.length > 0) {
    return { ready: false, reason: "explicit-ui-error", detail: state.alerts.join(" | ").slice(0, 300) };
  }
  if (state.loading > 0) return { ready: false, reason: "loading", detail: `${state.loading} loading region(s).` };
  const missing = expected.markers.filter((marker) => !state.text.includes(marker));
  if (missing.length > 0) return { ready: false, reason: "missing-content", detail: `Missing: ${missing.join(", ")}` };
  return { ready: true, reason: "ready", detail: "" };
}

/** Runs in the page; kept as a plain function so Playwright can serialise it. */
export function readScreenState(): ScreenState {
  const alerts = Array.from(document.querySelectorAll('[role="alert"]'))
    .filter((node) => node.id !== "__next-route-announcer__")
    .map((node) => (node.textContent ?? "").trim())
    .filter(Boolean);
  return {
    path: location.pathname,
    heading: document.querySelector("h1")?.textContent ?? "",
    text: document.body?.innerText ?? "",
    loading: document.querySelectorAll('[data-loading="true"]').length,
    alerts,
  };
}
