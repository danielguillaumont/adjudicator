import { readFileSync } from "node:fs";

import { expect, test } from "@playwright/test";

/**
 * Times the access-review screen with the 2,000-identity Pemberton tenant's full review
 * (6,611 items). Skipped unless ADJ_BENCH_REVIEW_JSON points at the API response saved by
 * `ADJ_BENCH_DUMP_REVIEW=… python scripts/bench/identity_2k.py`; run with `npm run bench:review`
 * (docs/benchmarks.md).
 */
const source = process.env.ADJ_BENCH_REVIEW_JSON;

test("review screen renders the 2,000-identity review", async ({ page }) => {
  test.skip(!source, "Set ADJ_BENCH_REVIEW_JSON to run this benchmark.");
  const body = readFileSync(source!, "utf-8");
  const { id, itemList } = JSON.parse(body) as { id: string; itemList: unknown[] };
  await page.route(`**/api/access/campaigns/${id}`, (route) => route.fulfill({ status: 200, contentType: "application/json", body }));
  await page.route(`**/api/access/campaigns/${id}/quality`, (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ rules: {}, reviewers: [], rubberStamps: [], streaks: {} }) }),
  );
  const started = Date.now();
  await page.goto(`/access/campaigns/review?campaign=${id}`);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible({ timeout: 60_000 });
  await expect(page.locator("nav li").first()).toBeVisible({ timeout: 60_000 });
  const firstPaint = Date.now() - started;
  const shown = await page.locator("nav li").count();
  process.stdout.write(`BENCH review screen: ${itemList.length} items, ${shown} rows shown, ready in ${firstPaint} ms\n`);
});
