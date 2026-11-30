import type { NextConfig } from "next";

/**
 * ADJ_STATIC_DEMO=1 builds the read-only demo: a static export with no API proxy,
 * served under ADJ_BASE_PATH (default /adjudicator/demo, the GitHub Pages path).
 * It reads recorded responses from public/demo-data/ (scripts/site/README.md).
 */
const staticDemo = process.env.ADJ_STATIC_DEMO === "1";
const basePath = staticDemo ? (process.env.ADJ_BASE_PATH ?? "/adjudicator/demo") : "";

const nextConfig: NextConfig = staticDemo
  ? {
      output: "export",
      distDir: ".next-demo",
      basePath,
      trailingSlash: true,
      images: { unoptimized: true },
      // Only .tsx pages: leaves out the /api proxy (route.ts), which a static site can't run.
      pageExtensions: ["tsx"],
      poweredByHeader: false,
      env: {
        NEXT_PUBLIC_ADJ_STATIC_DEMO: "1",
        NEXT_PUBLIC_BASE_PATH: basePath,
        NEXT_PUBLIC_ADJ_DEMO_NOW: process.env.ADJ_DEMO_NOW ?? "",
      },
    }
  : {
      output: "standalone",
      poweredByHeader: false,
      env: { NEXT_PUBLIC_ADJ_DEMO_NOW: process.env.ADJ_DEMO_NOW ?? "" },
    };

export default nextConfig;
