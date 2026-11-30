// Build the read-only demo: a static export of apps/web with ADJ_STATIC_DEMO=1, into
// apps/web/.next-demo/. Record its data first (npm run record-demo) with the same
// ADJ_DEMO_NOW, so the frozen clock matches the recording. Run from apps/web:
//   npm run build:demo
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..", "apps", "web");
if (!process.env.ADJ_DEMO_NOW) {
  console.error("Set ADJ_DEMO_NOW to the moment the demo data was recorded (as for npm run record-demo).");
  process.exit(1);
}
if (!existsSync(path.join(WEB, "public", "demo-data", "index.json"))) {
  console.error("No recorded data in apps/web/public/demo-data/: run npm run record-demo first.");
  process.exit(1);
}
const result = spawnSync("npx", ["next", "build"], {
  cwd: WEB,
  stdio: "inherit",
  shell: process.platform === "win32",
  env: { ...process.env, ADJ_STATIC_DEMO: "1" },
});
process.exit(result.status ?? 1);
