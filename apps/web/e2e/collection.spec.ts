import { expect, test } from "@playwright/test";

// Ingest tokens are shown once and revocable; alert channels refuse bad URLs,
// never show their URL again, and report a failed test send plainly.

test("an ingest token is shown once, reads nothing, and can be revoked", async ({ page, request }) => {
  await page.goto("/collection");
  await expect(page.getByRole("heading", { name: "Collection" })).toBeVisible();
  await page.getByLabel("Name (which collector uses it)").fill("E2E collector");
  await page.getByRole("button", { name: "Create token" }).click();
  const shown = page.getByTestId("new-token");
  await expect(shown).toContainText("adj_ingest_");
  const token = (await shown.textContent())?.trim() ?? "";
  await expect(page.getByText("Copy this token now. It is shown only once.")).toBeVisible();

  // The token can only upload runs: reading with it is refused.
  const read = await request.get("/api/runs", { headers: { Authorization: `Bearer ${token}` } });
  expect(read.status()).toBe(403);

  await page.getByRole("button", { name: "I've stored it" }).click();
  await expect(page.getByTestId("new-token")).toHaveCount(0);
  const row = page.getByRole("listitem").filter({ hasText: "E2E collector" });
  await expect(row).toContainText("runs:write");
  page.once("dialog", (dialog) => void dialog.accept());
  await row.getByRole("button", { name: "Revoke E2E collector" }).click();
  await expect(row).toContainText("Revoked");

  await page.goto("/ledger");
  await expect(page.getByText("Ingest token “E2E collector” revoked")).toBeVisible();
});

test("alert channels: a bad URL is refused, a failed test is explained, the URL stays secret", async ({ page }) => {
  await page.goto("/alerts");
  await expect(page.getByRole("heading", { name: "Current alerts" })).toBeVisible();
  await expect(page.getByText("A dry run: nothing is sent from this list")).toBeVisible();

  await page.getByLabel("Name", { exact: true }).fill("E2E webhook");
  await page.getByLabel("Type").selectOption("generic");
  await page.getByLabel(/Webhook URL/).fill("http://hooks.example/secret-path");
  await page.getByRole("button", { name: "Add channel" }).click();
  await expect(page.getByTestId("notice")).toContainText("Plain http:// is allowed only to 127.0.0.1 or localhost.");

  // Nothing listens on port 9, so the test send fails with a plain reason.
  await page.getByLabel(/Webhook URL/).fill("http://127.0.0.1:9/secret-path");
  await page.getByRole("button", { name: "Add channel" }).click();
  await expect(page.getByText("Channel added and recorded in the ledger (without its URL).")).toBeVisible();
  const row = page.getByRole("listitem").filter({ hasText: "E2E webhook" });
  await expect(row).toContainText("http://127.0.0.1/…");
  await expect(row).toContainText(/would be sent|Nothing new to send/);
  await expect(page.getByText("secret-path")).toHaveCount(0);
  await row.getByRole("button", { name: "Send test to E2E webhook" }).click();
  await expect(row.getByRole("alert")).toContainText("The test failed: Couldn't reach the webhook");

  page.once("dialog", (dialog) => void dialog.accept());
  await row.getByRole("button", { name: "Remove E2E webhook" }).click();
  await expect(page.getByRole("listitem").filter({ hasText: "E2E webhook" })).toHaveCount(0);
});

test("with sign-in off (the loopback default), the sign-in page goes straight to the app", async ({ page }) => {
  await page.goto("/login?next=%2Falerts");
  await expect(page).toHaveURL(/\/alerts$/);
  await expect(page.getByRole("button", { name: "Sign out" })).toHaveCount(0);
});
