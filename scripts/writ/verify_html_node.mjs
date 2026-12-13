// Run verify.html's verifier under Node (20+) and print one JSON report per writ.
//   node scripts/writ/verify_html_node.mjs [--key-id ID] writ1.zip [writ2.zip ...]
// Used by tests to compare verify.html with verify.py without a browser.
import { readFileSync } from "node:fs";
import { basename, dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "../../apps/api/adjudicator/writ_verify.html"), "utf8");
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const element = () => ({ addEventListener() {}, classList: { add() {}, remove() {} }, dataset: {} });
const window = {};
const document = { getElementById: element };
new Function("window", "document", script)(window, document);

const args = process.argv.slice(2);
let keyId = null;
if (args[0] === "--key-id") { keyId = args[1]; args.splice(0, 2); }
for (const path of args) {
  const report = await window.verifyWrit(new Uint8Array(readFileSync(path)), keyId, basename(path));
  console.log(JSON.stringify(report));
}
