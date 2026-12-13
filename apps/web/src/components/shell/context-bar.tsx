"use client";

import { Menu } from "lucide-react";

import { TenantSwitcher } from "@/components/shell/tenant-switcher";
import { signOut } from "@/lib/auth";
import { PRODUCT_NAME, PRODUCT_VERSION } from "@/lib/branding";

export function ContextBar({
  sectionLabel,
  mobileMenuOpen,
  onOpenMobileMenu,
  owner = null,
}: {
  sectionLabel: string;
  mobileMenuOpen: boolean;
  onOpenMobileMenu: () => void;
  owner?: string | null;
}) {
  return (
    <header className="sticky top-0 z-10 flex h-[52px] items-center border-b border-border-subtle bg-canvas/95 px-4 backdrop-blur-md sm:px-6 lg:ml-[232px] lg:px-8">
      <div className="flex w-full items-center justify-between gap-4">
        <div className="flex min-w-0 flex-1 items-center gap-3 lg:hidden">
          <button
            type="button"
            aria-label="Open navigation"
            aria-expanded={mobileMenuOpen}
            aria-controls="mobile-navigation"
            onClick={onOpenMobileMenu}
            className="flex size-8 shrink-0 items-center justify-center rounded-md border border-border bg-surface text-text-secondary transition-colors duration-150 hover:border-border-strong hover:bg-surface-hover hover:text-text-primary"
          >
            <Menu aria-hidden="true" className="size-[17px]" strokeWidth={1.8} />
          </button>
          <div className="min-w-0">
            <div className="truncate font-display text-[15px] font-semibold uppercase tracking-[0.06em] text-text-primary">
              {PRODUCT_NAME}
            </div>
            <div className="truncate text-[10px] uppercase tracking-[0.15em] text-text-muted">{sectionLabel}</div>
          </div>
        </div>
        <div className="hidden min-w-0 items-center gap-2 text-[12px] text-text-muted lg:flex">
          <span className="font-medium text-text-secondary">{PRODUCT_NAME}</span>
          <span aria-hidden="true" className="text-border-strong">/</span>
          <span className="truncate">{sectionLabel}</span>
        </div>
        {/* Never squeezed: on narrow screens the section label truncates instead. */}
        <div className="flex shrink-0 items-center gap-3">
          <TenantSwitcher />
          {owner && (
            <button
              type="button"
              onClick={() => {
                signOut()
                  .catch(() => undefined)
                  .finally(() => window.location.replace("/login"));
              }}
              className="rounded-md px-2 py-1 text-[12px] text-text-secondary transition-colors hover:bg-surface-hover hover:text-text-primary"
            >
              Sign out <span className="sr-only">{owner}</span>
            </button>
          )}
          <div className="font-technical text-[10px] uppercase tracking-[0.1em] text-text-muted">v{PRODUCT_VERSION}</div>
        </div>
      </div>
    </header>
  );
}
