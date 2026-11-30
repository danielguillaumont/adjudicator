"use client";

import { useEffect, useState, type ReactNode } from "react";

import { AppSidebar } from "@/components/shell/app-sidebar";
import { ContextBar } from "@/components/shell/context-bar";
import { MobileNavigation } from "@/components/shell/mobile-navigation";
import { redirectToSignIn } from "@/lib/api";
import { getAuthSession } from "@/lib/auth";

export function AppShell({
  sectionLabel,
  children,
}: {
  sectionLabel: string;
  children: ReactNode;
}) {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [owner, setOwner] = useState<string | null>(null);

  // With sign-in on (ADJ_REQUIRE_LOGIN=1), send a signed-out visitor to /login.
  useEffect(() => {
    let live = true;
    getAuthSession()
      .then((session) => {
        if (!live) return;
        if (session.loginRequired && !session.signedIn) redirectToSignIn();
        else setOwner(session.signedIn ? session.username : null);
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setMobileMenuOpen(false);
      }
    }

    document.addEventListener("keydown", handleKeyDown);

    if (mobileMenuOpen) {
      document.body.style.overflow = "hidden";
    } else {
      document.body.style.overflow = "";
    }

    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      document.body.style.overflow = "";
    };
  }, [mobileMenuOpen]);

  return (
    <div className="min-h-screen bg-canvas text-text-primary">
      <AppSidebar />

      <MobileNavigation
        open={mobileMenuOpen}
        onClose={() => setMobileMenuOpen(false)}
      />

      <ContextBar
        sectionLabel={sectionLabel}
        mobileMenuOpen={mobileMenuOpen}
        onOpenMobileMenu={() => setMobileMenuOpen(true)}
        owner={owner}
      />

      <main className="lg:ml-[232px]">{children}</main>
    </div>
  );
}