import test from "node:test";
import assert from "node:assert/strict";

import { ApiError, RequestTimeoutError, errorMessage, withTimeout } from "../src/lib/request.ts";
import { pickHeaders, upstreamUrl } from "../src/lib/api-proxy.ts";

test("a timeout is reported as an unknown outcome, not a failure", async () => {
  await assert.rejects(
    withTimeout((signal) => new Promise((_r, reject) => signal.addEventListener("abort", () => reject(new Error("x")))), 10),
    (error) => error instanceof RequestTimeoutError && /may still have saved/.test(error.message),
  );
});

test("a completed operation returns its value", async () => {
  assert.equal(await withTimeout(async () => 42, 100), 42);
});

test("API error details become one specific sentence", () => {
  assert.equal(errorMessage(409, { detail: "This file was already imported." }), "This file was already imported.");
  assert.equal(errorMessage(422, { detail: [{ loc: ["body", "tenant"], msg: "Field required" }] }), "tenant: Field required");
  assert.match(errorMessage(500, null), /API logs/);
  assert.match(errorMessage(404, {}), /Not found/);
  assert.equal(new ApiError("x", 400).status, 400);
});

test("the proxy forwards plain API paths to the configured origin only", () => {
  assert.equal(upstreamUrl("http://127.0.0.1:8400", ["health"], ""), "http://127.0.0.1:8400/api/health");
  assert.equal(upstreamUrl("http://api:8000/", ["runs", "abc"], "?x=1"), "http://api:8000/api/runs/abc?x=1");
});

test("the proxy refuses traversal, encoded separators and odd schemes", () => {
  for (const segments of [[], [".."], ["a", ".."], ["a%2Fb"], ["a/b"], ["@evil.example"], ["a b"]]) {
    assert.equal(upstreamUrl("http://127.0.0.1:8400", segments, ""), null, JSON.stringify(segments));
  }
  assert.equal(upstreamUrl("file:///etc", ["x"], ""), null);
});

test("only allow-listed headers are forwarded", () => {
  const source = new Headers({ "content-type": "application/json", "x-forwarded-for": "192.0.2.10", host: "x" });
  const picked = pickHeaders(source, ["content-type", "accept"]);
  assert.deepEqual([...picked.keys()], ["content-type"]);
});
