import assert from "node:assert/strict";
import { test } from "node:test";

import { chooseTenant, isTenantScoped, withTenant } from "../src/lib/tenant-scope.ts";

const A = "3c9e1f47-8b2d-4e6a-9f05-7d1a2b4c6e80";
const B = "d5ffead2-0555-4abc-b5f0-734ccd124d13";

test("tenant-scoped paths gain tenantId", () => {
  assert.equal(withTenant("/tcm/drifts", A), `/tcm/drifts?tenantId=${A}`);
  assert.equal(withTenant("/runs?limit=50", A), `/runs?limit=50&tenantId=${A}`);
  assert.equal(withTenant("/dockets/nist-csf-2/controls/PR.AA-03", A), `/dockets/nist-csf-2/controls/PR.AA-03?tenantId=${A}`);
});

test("an explicit tenantId is kept", () => {
  assert.equal(withTenant(`/overview?tenantId=${B}`, A), `/overview?tenantId=${B}`);
});

test("unscoped paths and missing or bad selections are left alone", () => {
  for (const path of ["/auth/session", "/health", "/tenants", "/portfolio", "/frameworks", "/frameworks/nist-csf-2"]) {
    assert.equal(isTenantScoped(path), false, path);
    assert.equal(withTenant(path, A), path);
  }
  assert.equal(withTenant("/runs", null), "/runs");
  assert.equal(withTenant("/runs", "not-a-uuid"), "/runs");
  assert.equal(isTenantScoped("/healthy-things"), true);
});

test("a ?tenant= link wins over the stored choice; junk is ignored", () => {
  assert.equal(chooseTenant(A, B), A);
  assert.equal(chooseTenant(null, B), B);
  assert.equal(chooseTenant("junk", B), B);
  assert.equal(chooseTenant("junk", "junk"), null);
});

