import { API_PREFIX, apiJson, refuseInDemo, writeHeaders } from "@/lib/api";
import { ApiError, errorMessage, withTimeout } from "@/lib/request";

export type AuthSession = {
  loginRequired: boolean;
  ownerConfigured: boolean;
  signedIn: boolean;
  username: string | null;
  csrfToken: string | null;
};

export function getAuthSession(): Promise<AuthSession> {
  return apiJson<AuthSession>("/auth/session", {}, 5_000);
}

export function signIn(username: string, password: string): Promise<AuthSession> {
  return apiJson<AuthSession>("/auth/login", {
    method: "POST",
    headers: writeHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ username, password }),
  });
}

export async function signOut(): Promise<void> {
  await withTimeout(async (signal) => {
    refuseInDemo();
    const response = await fetch(`${API_PREFIX}/auth/logout`, { method: "POST", headers: writeHeaders(), signal });
    if (!response.ok && response.status !== 401) {
      throw new ApiError(errorMessage(response.status, null), response.status);
    }
  });
}
