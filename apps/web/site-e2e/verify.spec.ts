import { execFileSync } from "node:child_process";
import { mkdtempSync, readdirSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

// The in-browser verifier (/adjudicator/verify/, the same file as verify.html in every
// writ) must agree with verify.py, message for message, on the sample writ and on
// tampered copies of it, in a real browser.

const ROOT = path.join(__dirname, "..", "..", "..");
const PYTHON = process.env.ADJ_SITE_PYTHON ?? (process.platform === "win32" ? "python" : "python3");
const SAMPLE_DIR = path.join(ROOT, "docs", "sample-writ");
const V1_SAMPLE = path.join(ROOT, "fixtures", "contract", "writ", "v1", "sample-writ-v1.zip");

function sample(): { archive: string; keyId: string } {
  const archive = readdirSync(SAMPLE_DIR).find((name) => name.startsWith("writ-") && name.endsWith(".zip"));
  const keyId = readFileSync(path.join(SAMPLE_DIR, "README.md"), "utf8").match(/--key-id ([0-9a-f]{16})/);
  if (!archive || !keyId) throw new Error("docs/sample-writ has no writ or key ID");
  return { archive: path.join(SAMPLE_DIR, archive), keyId: keyId[1] };
}

function python(zip: string, keyId: string): { ok: boolean; message: string; notes: string[] } {
  const verifier = path.join(ROOT, "apps", "api", "adjudicator", "writ_verify.py");
  try {
    const out = execFileSync(PYTHON, ["-I", verifier, zip, "--key-id", keyId], { encoding: "utf8" }).trim().split("\n");
    return { ok: true, message: out[0], notes: out.slice(1).map((line) => line.replace(/^note: /, "")) };
  } catch (error) {
    const stderr = String((error as { stderr?: string }).stderr ?? "").trim();
    return { ok: false, message: stderr.replace(/^Writ verification FAILED\. /, ""), notes: [] };
  }
}

test("the in-browser verifier matches verify.py on the sample writ and tampered copies", async ({ page }) => {
  const { archive, keyId } = sample();
  const dir = mkdtempSync(path.join(tmpdir(), "writ-cases-"));
  execFileSync(PYTHON, [path.join(ROOT, "scripts", "writ", "tamper_cases.py"), archive, dir]);
  const cases = (JSON.parse(readFileSync(path.join(dir, "cases.json"), "utf8")) as string[]).map((name) => ({
    name,
    zip: path.join(dir, `${name}.zip`),
    keyId,
  }));
  cases.push({ name: "v1 sample", zip: V1_SAMPLE, keyId: "225b6e0849af2b32" });
  cases.push({ name: "wrong key", zip: archive, keyId: "0000000000000000" });

  const errors: string[] = [];
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  page.on("pageerror", (e) => errors.push(e.message));
  const foreign: string[] = [];
  page.on("request", (r) => { if (new URL(r.url()).origin !== "http://127.0.0.1:4173") foreign.push(r.url()); });

  await page.goto("/adjudicator/verify/");
  await expect(page.getByRole("heading", { level: 1, name: "Verify an Adjudicator writ" })).toBeVisible();
  const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa", "best-practice"]).analyze();
  expect(axe.violations.map((v) => v.id)).toEqual([]);

  for (const c of cases) {
    const want = python(c.zip, c.keyId);
    await page.getByLabel("Signing key ID you expect (recommended)").fill(c.keyId);
    await page.locator("#result").evaluate((el) => { delete (el as HTMLElement).dataset.state; });
    await page.getByLabel("Writ (.zip)").setInputFiles(c.zip);
    await expect(page.locator("#result[data-state]")).toBeVisible();
    await expect(page.locator("#verdict"), c.name).toHaveText(want.ok ? "Verified" : "Verification FAILED");
    await expect(page.locator("#message"), c.name).toHaveText(want.message);
    await expect(page.locator("#notes li"), c.name).toHaveText(want.notes);
    if (c.name === "untouched") expect(want.ok).toBe(true);
    else if (c.name !== "v1 sample") expect(want.ok, c.name).toBe(false);
  }
  expect(errors).toEqual([]);
  expect(foreign).toEqual([]);
});
