import { expect, test } from "@playwright/test";

test("an access review from creation to completion, with every decision in the ledger", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("link", { name: /Campaigns/ }).click();
  await expect(page).toHaveURL(/\/access\/campaigns$/);
  await expect(page.getByRole("heading", { level: 1, name: "Campaigns" })).toBeVisible();

  // The demo's completed review, and the Global Admin that appeared after it.
  await expect(page.getByTestId("coverage-summary")).toHaveText("1 privileged grant unreviewed since the 20 Oct 2026 review.");
  const needs = page.getByRole("list", { name: "Grants that need a review" });
  await expect(needs.getByRole("listitem").filter({ hasText: "Appeared after the access review completed on 20 Oct 2026." })).toContainText(
    "Active role: Global Administrator",
  );

  // Create: privileged roles only.
  await page.getByRole("link", { name: "New access review" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "New access review" })).toBeVisible();
  await page.getByLabel("Name").fill("Year-end privileged access");
  await page.getByRole("checkbox", { name: /^Guests/ }).uncheck();
  await page.getByRole("checkbox", { name: /^App permissions/ }).uncheck();
  await expect(page.getByTestId("campaign-preview")).toContainText("13 items: 13 privileged roles.");
  await page.getByRole("button", { name: "Start access review" }).click();

  await expect(page).toHaveURL(/\/access\/campaigns\/review\?campaign=/);
  await expect(page.getByRole("heading", { level: 1, name: "Year-end privileged access" })).toBeVisible();
  await expect(page.getByTestId("notice")).toContainText("Access review started");

  // The first item is the one a rule says to revoke: the disabled Global Administrator.
  await expect(page.getByText("This account is disabled but still holds Global Administrator.")).toBeVisible();
  await expect(page.getByText("The account is disabled.")).toBeVisible();

  // R without a justification is refused before anything is saved.
  await page.getByRole("heading", { level: 1 }).click();
  await page.keyboard.press("r");
  await expect(page.getByTestId("notice")).toHaveText("A justification is required for every revocation.");
  await expect(page.getByLabel(/^Justification/)).toBeFocused();
  await page.getByLabel(/^Justification/).fill("Left the IT team in June; the account needs no role.");
  await page.getByRole("button", { name: "Revoke R" }).click();
  await expect(page.getByTestId("notice")).toHaveText("Revoke recorded for 1 item, added to the ledger.");

  // N on the next item needs no justification.
  await page.getByRole("heading", { level: 1 }).click();
  await page.keyboard.press("n");
  await expect(page.getByTestId("notice")).toHaveText("Needs info recorded for 1 item, added to the ledger.");

  // Bulk: keep everything still undecided; each item still gets its own ledger entry.
  await page.getByRole("button", { name: "Undecided" }).click();
  await page.getByLabel(/^Select all \d+ shown/).check();
  await expect(page.getByRole("heading", { name: "11 items selected" })).toBeVisible();
  await page.getByRole("button", { name: "Keep K" }).click();
  await expect(page.getByTestId("notice")).toHaveText("A justification is required for keeping privileged access.");
  await page.getByLabel(/^Justification/).fill("Current IT staff; confirmed with the practice owner.");
  await page.getByRole("button", { name: "Keep K" }).click();
  await expect(page.getByTestId("notice")).toHaveText("Keep recorded for 11 items, each added to the ledger.");

  // Completion waits for the needs-info item.
  await expect(page.getByText("1 item still needs a keep or revoke decision.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Complete review" })).toBeDisabled();
  await page.getByRole("button", { name: "Needs info", exact: true }).click();
  await page.getByTestId("review-items").getByRole("button").first().click();
  await page.getByLabel(/^Justification/).fill("Confirmed: still needed for the helpdesk rota.");
  await page.getByRole("heading", { level: 1 }).click();
  await page.keyboard.press("k");
  await expect(page.getByTestId("notice")).toHaveText("Keep recorded for 1 item, added to the ledger.");

  // An offline sheet can be downloaded for a reviewer; the export is ledgered.
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download sheet" }).click();
  expect((await download).suggestedFilename()).toMatch(/\.xlsx$/);

  // Complete: decisions freeze, and the report becomes evidence.
  await page.getByRole("button", { name: "Complete review" }).click();
  await page.getByRole("button", { name: "Complete and freeze" }).click();
  const summary = page.getByRole("region", { name: /^Completed / });
  await expect(summary).toContainText("12 kept, 1 to revoke");
  await expect(page.getByRole("button", { name: "Keep K" })).toHaveCount(0);

  // Excommunication: the revocation is planned; the script needs an explicit opt-in.
  const revocations = page.getByRole("region", { name: "Excommunication (approved revocations)" });
  await expect(revocations).toContainText("Revoked (pending verification)");
  await expect(revocations).toContainText("Remove the role assignment.");
  const scriptButton = revocations.getByRole("button", { name: "Download revocation script (.ps1)" });
  await expect(scriptButton).toBeDisabled();
  await revocations.getByRole("checkbox", { name: /real object IDs/ }).check();
  const script = page.waitForEvent("download");
  await scriptButton.click();
  expect((await script).suggestedFilename()).toBe("excommunication-year-end-privileged-access.ps1");
  await expect(revocations.getByTestId("notice")).toContainText("recorded in the ledger");

  await summary.getByRole("link", { name: "PR.AA-05" }).click();

  await expect(page).toHaveURL(/\/dockets\?framework=nist-csf-2&control=PR\.AA-05/);
  await expect(page.getByText("Access review “Year-end privileged access”", { exact: false })).toBeVisible();

  // The ledger tells the story; no UPN of the fictional tenant ever appears.
  await page.goto("/ledger");
  await expect(page.getByText("Access review “Year-end privileged access” completed, 1 to revoke")).toBeVisible();
  await expect(page.getByText("Revocation script downloaded, 1 revocation in it")).toBeVisible();
  await expect(page.locator("body")).not.toContainText("@harbourline.example");
});
