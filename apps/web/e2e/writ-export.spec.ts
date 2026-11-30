import { expect, test } from "@playwright/test";

test("export a writ: download a signed zip and see it in the ledger", async ({ page }) => {
  await page.goto("/writs");
  await expect(page.getByRole("heading", { level: 1, name: "Writs" })).toBeVisible();
  await page.getByLabel("Framework").selectOption("nist-csf-2");
  await page.getByLabel("First day (UTC)").fill("2026-09-01");
  await page.getByLabel("Last day (UTC)").fill("2026-11-29");
  await expect(page.getByText("90 days, 2026-09-01 to 2026-11-29 inclusive.")).toBeVisible();

  // Raw output stays off unless asked for, and asking shows the warning.
  const raw = page.getByLabel(/Include raw tool output/);
  await expect(raw).not.toBeChecked();
  await raw.check();
  await expect(page.getByText(/Raw output is not redacted/)).toBeVisible();
  await raw.uncheck();

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Download writ" }).click(),
  ]);
  expect(download.suggestedFilename()).toBe("writ-harbourline.example-nist-csf-2-2026-09-01-to-2026-11-29.zip");
  const stream = await download.createReadStream();
  const chunks: Buffer[] = [];
  for await (const chunk of stream) chunks.push(chunk as Buffer);
  expect(Buffer.concat(chunks).subarray(0, 2).toString()).toBe("PK");

  await expect(page.getByText(/Downloaded writ-harbourline\.example-nist-csf-2/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Exported writs, newest first" })).toContainText("2026-09-01 to 2026-11-29");

  await page.goto("/ledger");
  await expect(page.getByText("Writ for nist-csf-2, 2026-09-01 to 2026-11-29").first()).toBeVisible();
});
