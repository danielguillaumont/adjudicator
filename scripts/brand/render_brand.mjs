// Render the brand PNGs from the SVGs in docs/brand/ with Playwright's Chromium:
// the 1280x640 social preview and the favicon/app-icon PNGs. Run after
// build_brand.py, from the repository root:
//
//   node scripts/brand/render_brand.mjs            (writes docs/brand/*.png)
//   node scripts/brand/render_brand.mjs --sheet F  (also a preview sheet to F)
//
// Uses apps/web's Playwright and fonts (run `npm ci` and `npx playwright install chromium` there).
import { copyFileSync, readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const WEB = path.join(ROOT, "apps", "web");
const BRAND = path.join(ROOT, "docs", "brand");
const require = createRequire(path.join(WEB, "package.json"));
const { chromium } = require("playwright");

// Embedded as data URLs: a page set from a string can't load file:// fonts.
const fontUrl = (pkg, file) =>
  `data:font/woff2;base64,${readFileSync(path.join(WEB, "node_modules", pkg, "files", file)).toString("base64")}`;
const svg = (name) => readFileSync(path.join(BRAND, name), "utf8");

const FONTS = `
@font-face { font-family: "Cormorant Garamond"; font-weight: 600; src: url("${fontUrl("@fontsource/cormorant-garamond", "cormorant-garamond-latin-600-normal.woff2")}") format("woff2"); }
@font-face { font-family: "Geist"; font-weight: 100 900; src: url("${fontUrl("@fontsource-variable/geist", "geist-latin-wght-normal.woff2")}") format("woff2"); }
@font-face { font-family: "Geist Mono"; font-weight: 100 900; src: url("${fontUrl("@fontsource-variable/geist-mono", "geist-mono-latin-wght-normal.woff2")}") format("woff2"); }
`;

const SOCIAL = `<!doctype html><html><head><meta charset="utf-8"><style>${FONTS}
  html, body { margin: 0; width: 1280px; height: 640px; background: #0b0d0e; color: #f1eee7; overflow: hidden; }
  body { font-family: "Geist", sans-serif; position: relative; }
  .frame { position: absolute; inset: 28px; border: 1px solid #2c3237; border-radius: 18px; }
  .seal { position: absolute; left: 92px; top: 150px; width: 340px; height: 340px; }
  .seal svg { width: 100%; height: 100%; }
  .copy { position: absolute; left: 500px; right: 84px; top: 150px; }
  .word svg { height: 58px; width: auto; display: block; }
  .promise { margin-top: 34px; font-family: "Cormorant Garamond", serif; font-weight: 600; font-size: 50px; line-height: 1.08; }
  .sub { margin-top: 22px; font-size: 22px; line-height: 1.45; color: #b8b3aa; }
  .ticker { position: absolute; left: 92px; right: 84px; bottom: 70px; display: flex; gap: 34px;
            font-family: "Geist Mono", monospace; font-size: 17px; letter-spacing: .14em; color: #948f87;
            border-top: 1px solid #22272b; padding-top: 22px; }
  .ticker b { color: #b89a5b; font-weight: 500; }
</style></head><body>
  <div class="frame"></div>
  <div class="seal">${svg("mark.svg")}</div>
  <div class="copy">
    <div class="word">${svg("wordmark-light.svg")}</div>
    <div class="promise">Prove it was secure all quarter,<br>not just today.</div>
    <div class="sub">Tamper-evident security evidence for Microsoft 365, and Entra access reviews without P2.</div>
  </div>
  <div class="ticker"><span>LEDGER · <b>SIGNED</b></span><span>HASH · <b>CHAINED</b></span><span>LICENCE · <b>MIT</b></span><span>DATA · <b>FICTIONAL DEMO</b></span></div>
</body></html>`;

const SHEET = `<!doctype html><html><head><meta charset="utf-8"><style>${FONTS}
  body { margin: 0; padding: 24px; display: grid; grid-template-columns: repeat(4, 220px); gap: 20px; background: #0b0d0e; }
  .tile { height: 220px; display: grid; place-items: center; border: 1px solid #2c3237; border-radius: 12px; color: #b89a5b; }
  .light { background: #f1ece1; color: #26231e; }
  .tile svg { width: 160px; height: 160px; }
  .wide { grid-column: span 4; height: 140px; }
  .wide svg { width: 860px; height: 110px; }
  .small svg { width: 16px; height: 16px; } .mid svg { width: 32px; height: 32px; }
</style></head><body>
  <div class="tile">${svg("mark.svg")}</div>
  <div class="tile">${svg("excommunicado.svg")}</div>
  <div class="tile">${svg("mark-mono.svg")}</div>
  <div class="tile light">${svg("mark-mono.svg")}</div>
  <div class="tile small">${svg("favicon.svg")}</div>
  <div class="tile mid">${svg("favicon.svg")}</div>
  <div class="tile light mid">${svg("favicon.svg")}</div>
  <div class="tile light">${svg("mark.svg")}</div>
  <div class="tile wide">${svg("lockup-light.svg")}</div>
  <div class="tile wide light">${svg("lockup-dark.svg")}</div>
</body></html>`;

const ICON = (size, file) => `<!doctype html><html><head><style>
  html, body { margin: 0; width: ${size}px; height: ${size}px; background: transparent; }
  svg { width: ${size}px; height: ${size}px; display: block; }
</style></head><body>${svg(file)}</body></html>`;

/** An .ico holding PNG images (supported by every current browser). */
function writeIco(out, pngs) {
  const header = Buffer.alloc(6 + 16 * pngs.length);
  header.writeUInt16LE(0, 0);
  header.writeUInt16LE(1, 2);
  header.writeUInt16LE(pngs.length, 4);
  let offset = header.length;
  pngs.forEach(({ size, data }, i) => {
    const entry = 6 + 16 * i;
    header.writeUInt8(size >= 256 ? 0 : size, entry);
    header.writeUInt8(size >= 256 ? 0 : size, entry + 1);
    header.writeUInt16LE(1, entry + 4);
    header.writeUInt16LE(32, entry + 6);
    header.writeUInt32LE(data.length, entry + 8);
    header.writeUInt32LE(offset, entry + 12);
    offset += data.length;
  });
  writeFileSync(out, Buffer.concat([header, ...pngs.map((p) => p.data)]));
}

async function shot(browser, html, width, height, out, transparent = false) {
  const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: 1 });
  await page.setContent(html, { waitUntil: "load" });
  await page.evaluate(() => document.fonts.ready);
  const data = await page.screenshot({ path: out ?? undefined, omitBackground: transparent });
  await page.close();
  return data;
}

const args = process.argv.slice(2);
const browser = await chromium.launch();
try {
  await shot(browser, SOCIAL, 1280, 640, path.join(BRAND, "social-preview.png"));
  for (const size of [32, 180, 192, 512]) {
    const file = size <= 32 ? "favicon.svg" : "mark.svg";
    await shot(browser, ICON(size, file), size, size, path.join(BRAND, `icon-${size}.png`), true);
  }
  const ico = [];
  for (const size of [16, 32, 48]) ico.push({ size, data: await shot(browser, ICON(size, "favicon.svg"), size, size, null, true) });
  writeIco(path.join(BRAND, "favicon.ico"), ico);
  // The web app's icons (Next metadata files).
  copyFileSync(path.join(BRAND, "favicon.ico"), path.join(WEB, "src", "app", "favicon.ico"));
  copyFileSync(path.join(BRAND, "icon-180.png"), path.join(WEB, "src", "app", "apple-icon.png"));
  const sheet = args.indexOf("--sheet");
  if (sheet >= 0) await shot(browser, SHEET, 980, 730, args[sheet + 1]);
  console.log("Wrote docs/brand/social-preview.png, icon-{32,180,192,512}.png and favicon.ico");
} finally {
  await browser.close();
}
