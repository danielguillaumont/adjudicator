"use client";

import { type FormEvent, Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";

import { Notice, fieldClass, labelClass } from "@/components/access/parts";
import { BrandMark } from "@/components/shell/brand-mark";
import { Button } from "@/components/ui/buttons";
import { type AuthSession, getAuthSession, signIn } from "@/lib/auth";
import { safeNext } from "@/lib/auth-format";
import { WriteGate } from "@/components/ui/write-gate";

function SignInForm() {
  const next = safeNext(useSearchParams().get("next"));
  const [session, setSession] = useState<AuthSession | null>(null);
  const [username, setUsername] = useState("owner");
  const [password, setPassword] = useState("");
  const [state, setState] = useState<{ busy: boolean; error: string | null }>({ busy: false, error: null });

  useEffect(() => {
    getAuthSession()
      .then((current) => {
        if (!current.loginRequired || current.signedIn) window.location.replace(next);
        else setSession(current);
      })
      .catch((error: Error) => setState({ busy: false, error: error.message }));
  }, [next]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!password) {
      setState({ busy: false, error: "Enter the owner password." });
      return;
    }
    setState({ busy: true, error: null });
    try {
      await signIn(username, password);
      window.location.replace(next);
    } catch (error) {
      setPassword("");
      setState({ busy: false, error: (error as Error).message });
    }
  }

  return (
    <WriteGate><form onSubmit={submit} className="space-y-4" noValidate>
      {session && !session.ownerConfigured && (
        <Notice tone="warning">No owner account yet. On the server, run: adj owner set-password</Notice>
      )}
      <div>
        <label htmlFor="username" className={labelClass}>Username</label>
        <input id="username" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} className={fieldClass} />
      </div>
      <div>
        <label htmlFor="password" className={labelClass}>Password</label>
        <input
          id="password"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          className={fieldClass}
        />
      </div>
      {state.error && <Notice tone="danger">{state.error}</Notice>}
      <Button type="submit" variant="primary" disabled={state.busy || session === null} className="w-full">
        {state.busy ? "Signing in…" : "Sign in"}
      </Button>
    </form></WriteGate>
  );
}

export default function LoginPage() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-canvas px-4 text-text-primary">
      <div className="w-full max-w-[360px] rounded-[12px] border border-border-subtle bg-surface p-6">
        <BrandMark />
        <h1 className="mt-6 text-[20px] font-semibold">Sign in</h1>
        <p className="mb-5 mt-1 text-[13px] text-text-secondary">
          This Adjudicator requires the owner to sign in. Sessions end after 2 hours idle.
        </p>
        <Suspense fallback={null}>
          <SignInForm />
        </Suspense>
      </div>
    </main>
  );
}
