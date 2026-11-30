import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  // Override default ignores of eslint-config-next.
  globalIgnores([
    // Default ignores of eslint-config-next:
    ".next/**",
    "out/**",
    "build/**",
    "next-env.d.ts",
    // The read-only demo's static export and its recorded data (build outputs).
    ".next-demo/**",
    "public/demo-data/**",
    "playwright-report*/**",
    "test-results/**",
  ]),
]);

export default eslintConfig;
