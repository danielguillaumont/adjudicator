import { expect, test } from "@playwright/test";

test("identity snapshots show privileged access, its changes and what is unknown, all redacted", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("link", { name: /Snapshots/ }).click();
  await expect(page).toHaveURL(/\/access\/snapshots/);
  await expect(page.getByRole("heading", { level: 1, name: "Identity snapshots" })).toBeVisible();

  // The newest snapshot, compared with the one before it: a new Global Admin appeared.
  const diff = page.getByRole("region", { name: /Access changes/ });
  await expect(diff.getByRole("heading", { name: "Access changes, 15 Oct 2026 → 27 Nov 2026" })).toBeVisible();
  const added = diff.getByRole("listitem").filter({ hasText: "Active role: Global Administrator" });
  await expect(added).toHaveCount(1);
  await expect(added).toContainText(/user-[0-9a-f]{12}/);

  // PIM needs P2: shown as unknown with the reason, not as "no eligible assignments".
  await expect(page.getByRole("note").filter({ hasText: "Unknown, not assumed" })).toContainText(
    "PIM eligibility: PIM eligible assignments need Microsoft Entra ID P2",
  );

  const roles = page.getByRole("region", { name: "Privileged roles" });
  await expect(roles.getByRole("heading", { name: "Global Administrator · 7" })).toBeVisible();
  await expect(roles.getByText("Disabled")).toHaveCount(1);

  const apps = page.getByRole("region", { name: "Apps and their permissions" });
  await expect(apps.getByRole("listitem").filter({ hasText: "Legacy backup agent" })).toContainText("No owner");
  await expect(apps.getByRole("listitem").filter({ hasText: "Payroll export (fictional)" })).toContainText(
    "Credential expires 6 Dec 2026 (9 days after the snapshot)",
  );

  await expect(page.getByRole("region", { name: "Guests by home domain" })).toContainText("oldvendor-imaging.example");

  // No UPN of the fictional tenant reaches the page.
  await expect(page.locator("body")).not.toContainText("@harbourline.example");

  // Compare the newest with the first snapshot instead.
  await page.getByLabel("Compare with").selectOption({ label: "1 Sep 2026" });
  await expect(diff.getByRole("heading", { name: "Access changes, 1 Sep 2026 → 27 Nov 2026" })).toBeVisible();
  await expect(diff.getByRole("listitem").filter({ hasText: "Microsoft Graph: Mail.Send" })).toHaveCount(1);
});
