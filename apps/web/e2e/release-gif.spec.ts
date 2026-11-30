import { execFileSync } from "node:child_process";
import os from "node:os";
import path from "node:path";

import { expect, type Page, test } from "@playwright/test";

// Frames for docs/excommunicado.gif (the v1.1 release): from the new Global Admin
// alert to a verified revocation, in the fictional demo. Run with
// `npm run release-gif`, then `scripts/demo/make_gif.py --release v1.1`.
// Not part of the e2e project: it adds a fictional day-95 snapshot to the
// throwaway database (scripts/demo/later_snapshot.py).

const OUT = path.join(__dirname, "..", "..", "..", "docs", "screenshots", "release-v1.1");
const STATE_FILE = path.join(os.tmpdir(), "adjudicator-e2e-8499.json");
const PYTHON =
  process.env.ADJ_E2E_PYTHON ??
  path.join(__dirname, "..", "..", "api", ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");

test.use({ viewport: { width: 1440, height: 1000 } });

async function frame(page: Page, name: string): Promise<void> {
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: path.join(OUT, `${name}.png`) });
}

test("from the new Global Admin alert to a verified revocation", async ({ page }) => {
  test.setTimeout(180_000);

  // 1. The alert: a Global Administrator appeared after the Autumn review.
  await page.goto("/alerts");
  const alert = page.getByRole("listitem").filter({ hasText: "Global Administrator (active role)" });
  await expect(alert).toContainText("Appeared after the access review completed on 20 Oct 2026.");
  const title = (await alert.locator("p, div, span").filter({ hasText: /^user-[0-9a-f]+: / }).first().textContent()) ?? "";
  const promoted = title.split(":")[0].trim();
  expect(promoted).toMatch(/^user-[0-9a-f]+$/);
  await frame(page, "01-alert");

  // 2. Coverage on the Campaigns page says the same.
  await page.goto("/access/campaigns");
  await expect(page.getByTestId("coverage-summary")).toHaveText("1 privileged grant unreviewed since the 20 Oct 2026 review.");
  await frame(page, "02-coverage");

  // 3. A privileged-roles review.
  await page.getByRole("link", { name: "New access review" }).click();
  await page.getByLabel("Name").fill("December privileged access");
  await page.getByRole("checkbox", { name: /^Guests/ }).uncheck();
  await page.getByRole("checkbox", { name: /^App permissions/ }).uncheck();
  await expect(page.getByTestId("campaign-preview")).toContainText("13 items: 13 privileged roles.");
  await frame(page, "03-new-review");
  await page.getByRole("button", { name: "Start access review" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "December privileged access" })).toBeVisible();

  // 4. Revoke: the disabled Global Admin (a rule recommends it), then the new one.
  await expect(page.getByText("This account is disabled but still holds Global Administrator.")).toBeVisible();
  await page.getByLabel(/^Justification/).fill("The account is disabled; it needs no role.");
  await page.getByRole("button", { name: "Revoke R" }).click();
  await expect(page.getByTestId("notice")).toHaveText("Revoke recorded for 1 item, added to the ledger.");

  await page.getByTestId("review-items").getByRole("button").filter({ hasText: promoted }).first().click();
  await page.getByLabel(/^Justification/).fill("Not approved: the reception lead needs Helpdesk Administrator at most.");
  await page.getByRole("button", { name: "Revoke R" }).click();
  await expect(page.getByTestId("notice")).toHaveText("Revoke recorded for 1 item, added to the ledger.");
  await page.getByTestId("review-items").getByRole("button").filter({ hasText: promoted }).first().click();
  await frame(page, "04-revoke");

  await page.getByRole("button", { name: "Undecided" }).click();
  await page.getByLabel(/^Select all \d+ shown/).check();
  await page.getByLabel(/^Justification/).fill("Current IT staff; confirmed with the practice owner.");
  await page.getByRole("button", { name: "Keep K" }).click();
  await expect(page.getByTestId("notice")).toHaveText("Keep recorded for 11 items, each added to the ledger.");

  // 5. Complete: the revocations are planned; the script is generated, never run.
  await page.getByRole("button", { name: "Complete review" }).click();
  await page.getByRole("button", { name: "Complete and freeze" }).click();
  await expect(page.getByRole("region", { name: /^Completed / })).toContainText("11 kept, 2 to revoke");
  const revocations = page.getByRole("region", { name: "Excommunication (approved revocations)" });
  await expect(revocations.getByText("Revoked (pending verification)")).toHaveCount(2);
  await revocations.scrollIntoViewIfNeeded();
  await frame(page, "05-pending");

  // 6. IT removes both roles; the next (fictional) snapshot verifies it.
  execFileSync(PYTHON, [path.join(__dirname, "..", "..", "..", "scripts", "demo", "later_snapshot.py")], {
    env: { ...process.env, ADJ_E2E_STATE_FILE: STATE_FILE },
    stdio: "pipe",
  });
  const review = new URL(page.url());
  await page.goto(`/access/campaigns/review?campaign=${review.searchParams.get("campaign")}`);
  const settled = page.getByRole("region", { name: "Excommunication (approved revocations)" });
  await expect(settled.getByText("Revoked (verified)")).toHaveCount(2);
  await settled.scrollIntoViewIfNeeded();
  await frame(page, "06-verified");

  // 7. The ledger records it, and nothing is left to alert on.
  await page.goto("/ledger");
  await expect(page.getByText(/^Revocation verified: /).first()).toBeVisible();
  await frame(page, "07-ledger");
  await page.goto("/alerts");
  await expect(page.getByText("Global Administrator (active role)")).toHaveCount(0);
});
