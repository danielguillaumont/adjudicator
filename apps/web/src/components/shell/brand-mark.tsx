import { PRODUCT_NAME } from "@/lib/branding";
import { assetPath } from "@/lib/demo-mode";

export function BrandMark() {
  return (
    <div className="flex items-center gap-3">
      {/* The seal: three chain links pressed in wax (docs/brand/brand.md). Decorative next to the name. */}
      {/* eslint-disable-next-line @next/next/no-img-element -- a static SVG; next/image adds nothing here */}
      <img src={assetPath("/brand/mark.svg")} alt="" width={34} height={34} className="size-[34px] shrink-0" />
      <div className="min-w-0">
        <div className="font-display text-[17px] font-semibold uppercase tracking-[0.08em] text-text-primary">
          {PRODUCT_NAME}
        </div>
        <div className="mt-0.5 text-[10px] font-medium uppercase tracking-[0.18em] text-text-muted">
          Microsoft 365 evidence
        </div>
      </div>
    </div>
  );
}
