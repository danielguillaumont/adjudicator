import { expect, test } from "@playwright/test";

test("a docket's timeline measures coverage and links each change to both runs", async ({ page }) => {
  await page.goto("/dockets?framework=nist-csf-2&control=PR.AA-03");
  const panel = page.getByRole("region", { name: "Over the period" });
  await expect(panel.getByRole("heading", { name: "Over the period" })).toBeVisible();

  // The fixture story's period. Setting the last day first keeps every intermediate period valid.
  await panel.getByLabel("Last day (UTC)").fill("2026-11-29");
  await panel.getByLabel("First day (UTC)").fill("2026-09-01");
  await expect(panel.getByTestId("coverage-line")).toHaveText(
    "Satisfied on 0 of 90 days · Partial 42 · Failing 43 · Unknown 5",
  );
  await expect(panel.getByRole("list", { name: "Daily status, 1 Sep to 29 Nov" }).getByRole("listitem")).toHaveCount(90);
  await expect(panel.getByText(/Unknown \(no run of a mapped tool\): 30 Oct to 3 Nov\./)).toBeVisible();

  // The MFA drift on day 31, linked to the run before and the run that changed.
  const mfa = panel.getByRole("listitem").filter({ hasText: "MT.1007" }).filter({ hasText: "Pass → Fail" });
  await expect(mfa.getByRole("link", { name: "Run on 2026-09-30" })).toBeVisible();
  await mfa.getByRole("link", { name: "run on 2026-10-01" }).click();
  await expect(page).toHaveURL(/\/runs\?run=/);
  await expect(page.getByRole("heading", { level: 1, name: "Runs" })).toBeVisible();
});
