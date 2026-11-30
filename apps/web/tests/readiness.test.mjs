import test from "node:test";
import assert from "node:assert/strict";

import { classifyReadiness } from "../e2e/readiness.ts";

const expected = { path: "/dockets", heading: "Dockets", markers: ["Harbourline Dental Group (fictional)", "Ruling"] };
const ready = {
  path: "/dockets",
  heading: "Dockets",
  text: "Harbourline Dental Group (fictional) … Ruling (attestation)",
  loading: 0,
  alerts: [],
};

test("a finished, correct screen is ready", () => {
  assert.deepEqual(classifyReadiness(ready, expected), { ready: true, reason: "ready", detail: "" });
});

test("the wrong page is never captured, even if it looks finished", () => {
  assert.equal(classifyReadiness({ ...ready, path: "/ledger" }, expected).reason, "wrong-page");
  assert.equal(classifyReadiness({ ...ready, heading: "Page not found" }, expected).reason, "wrong-page");
});

test("an error alert blocks capture and is reported", () => {
  const result = classifyReadiness({ ...ready, alerts: ["Cannot reach the API"] }, expected);
  assert.equal(result.ready, false);
  assert.equal(result.reason, "explicit-ui-error");
  assert.match(result.detail, /Cannot reach the API/);
});

test("loading placeholders block capture", () => {
  assert.equal(classifyReadiness({ ...ready, loading: 2 }, expected).reason, "loading");
});

test("missing tenant or content markers block capture", () => {
  const result = classifyReadiness({ ...ready, text: "Ruling" }, expected);
  assert.equal(result.reason, "missing-content");
  assert.match(result.detail, /Harbourline/);
});
