import { expect, test } from "@playwright/test";

// The fictional demo's MS.AAD.1.1v1 (legacy authentication) is failing, and its
// earlier exception expired on 2026-11-21.
const CONTROL = "MS.AAD.1.1v1";

function isoDay(offsetDays: number): string {
  return new Date(Date.now() + offsetDays * 86_400_000).toISOString().slice(0, 10);
}

test("open a failing control, add an exception, see the status change and the ledger entry", async ({ page }) => {
  await page.goto("/dockets?framework=cisa-scuba&status=failing");

  const controls = page.getByRole("navigation", { name: "Controls" });
  await expect(controls.getByRole("button", { name: /Failing/ }).first()).toBeVisible();
  await controls.getByRole("button", { name: new RegExp(CONTROL.replaceAll(".", "\\.")) }).click();

  const status = page.getByTestId("docket-status");
  await expect(page.getByRole("heading", { level: 2, name: /Legacy authentication/ })).toBeVisible();
  await expect(status).toContainText("Failing");
  await expect(page.getByText(/Expired 2026-11-21/)).toBeVisible();

  const expiresOn = isoDay(30);
  await page.getByLabel("Justification").fill("Old practice scanner still needs legacy auth (fictional).");
  await page.getByLabel("Owner").fill("IT lead (fictional)");
  await page.getByLabel("Expires on (UTC)").fill(expiresOn);
  await page.getByRole("button", { name: "Add exception" }).click();

  await expect(status).toContainText("Excepted");
  await expect(status).not.toContainText("Failing");
  await expect(page.getByRole("status")).toContainText("added to the ledger");
  await expect(page.getByText(`Active until ${expiresOn}`)).toBeVisible();

  await page.getByRole("link", { name: "View the ledger" }).click();
  await expect(page).toHaveURL(/\/ledger/);
  await expect(page.getByText(`Exception for ${CONTROL} until ${expiresOn}`)).toBeVisible();
});

test("a bad expiry is explained before anything is sent", async ({ page }) => {
  await page.goto(`/dockets?framework=cisa-scuba&control=${CONTROL}`);
  const exceptions = page.getByText(/^(Active until|Expired) \d{4}-\d{2}-\d{2}$/);
  await expect(exceptions.first()).toBeVisible();
  const before = await exceptions.count();
  await page.getByLabel("Justification").fill("Testing validation (fictional).");
  await page.getByLabel("Owner").fill("IT lead (fictional)");
  await page.getByLabel("Expires on (UTC)").fill(isoDay(400));
  await page.getByRole("button", { name: "Add exception" }).click();
  await expect(page.getByText("An exception can last at most 365 days.")).toBeVisible();
  await expect(exceptions).toHaveCount(before);
});
