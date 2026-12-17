"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Scale, BellRing, Bot, Crown, Split, ShieldCheck, Fingerprint, GitBranch, FileCheck, ListChecks, Building2, Camera, ClipboardCheck, FileArchive, FileUp, FolderOpen, GitCompareArrows, History, KeyRound, LayoutDashboard, Library, ScrollText, type LucideIcon } from "lucide-react";

import { BrandMark } from "@/components/shell/brand-mark";
import { PRODUCT_VERSION } from "@/lib/branding";
import { STATIC_DEMO } from "@/lib/demo-mode";
import { activeDestination, destinations, navigationGroups, type Destination } from "@/lib/primary-navigation";

const icons: Record<Destination, LucideIcon> = {
  overview: LayoutDashboard,
  import: FileUp,
  runs: History,
  portfolio: Building2,
  dockets: FolderOpen,
  drift: GitCompareArrows,
  ca: ShieldCheck,
  posture: Fingerprint,
  policy: GitBranch,
  documents: FileCheck,
  witnesses: Scale,
  writs: FileArchive,
  requests: ListChecks,
  ledger: ScrollText,
  frameworks: Library,
  snapshots: Camera,
  campaigns: ClipboardCheck,
  workloads: Bot,
  tier0: Crown,
  sod: Split,
  collection: KeyRound,
  alerts: BellRing,
};

function SidebarItem({
  destination,
  active,
  onSelect,
}: {
  destination: Destination;
  active: boolean;
  onSelect?: () => void;
}) {
  const item = destinations[destination];
  const Icon = icons[destination];
  return (
    <Link
      href={item.href}
      onClick={onSelect}
      aria-current={active ? "page" : undefined}
      className={[
        "relative flex min-h-12 w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left transition-colors",
        active
          ? "bg-surface-active text-text-primary"
          : "text-text-secondary hover:bg-surface-hover hover:text-text-primary",
      ].join(" ")}
    >
      {active && <span aria-hidden="true" className="absolute inset-y-2.5 left-0 w-[2px] rounded-full bg-gold" />}
      <Icon aria-hidden="true" className={active ? "size-[18px] shrink-0 text-gold" : "size-[18px] shrink-0"} strokeWidth={1.8} />
      <span className="min-w-0">
        <span className="block text-[13px] font-semibold">{item.label}</span>
        <span className="mt-0.5 block text-[11px] leading-4 text-text-muted">{item.description}</span>
      </span>
    </Link>
  );
}

export function SidebarNavigation({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const active = activeDestination(pathname);
  return (
    <nav aria-label="Primary navigation" className="flex min-h-0 flex-1 flex-col overflow-y-auto px-3 py-5">
      {navigationGroups.map((group, index) => (
        <div key={group.label} className={index > 0 ? "mt-6 border-t border-border-subtle pt-5" : undefined}>
          <p className="mb-2 px-3 text-[10px] font-semibold uppercase tracking-[0.16em] text-text-muted">{group.label}</p>
          <div className="space-y-1">
            {group.items.map((destination) => (
              <SidebarItem key={destination} destination={destination} active={active === destination} onSelect={onNavigate} />
            ))}
          </div>
        </div>
      ))}
    </nav>
  );
}

export function SidebarFooter() {
  return (
    <div className="border-t border-border-subtle px-5 py-4">
      <div className="flex items-center gap-2 text-[11px] text-text-muted">
        <span aria-hidden="true" className="size-1.5 rounded-full bg-gold-muted" />
        <span className="font-technical">v{PRODUCT_VERSION}</span>
        <span>{STATIC_DEMO ? "· read-only demo" : "· runs on 127.0.0.1"}</span>
      </div>
    </div>
  );
}

export function AppSidebar() {
  return (
    <aside className={`fixed ${STATIC_DEMO ? "top-0 bottom-10" : "inset-y-0"} left-0 z-10 hidden w-[232px] flex-col border-r border-border-subtle bg-sidebar lg:flex`}>
      <div className="border-b border-border-subtle px-5 py-[18px]">
        <BrandMark />
      </div>
      <SidebarNavigation />
      <SidebarFooter />
    </aside>
  );
}
