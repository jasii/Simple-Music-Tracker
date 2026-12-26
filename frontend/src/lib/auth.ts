// Sign-in state and calls (app/routes/auth.py). The server decides who is
// signed in; the app only asks, and shows the sign-in or setup page when the
// answer says so.
import { useQuery } from "@tanstack/react-query";
import { toastError } from "./toastError";

export interface AuthState {
  mode: "none" | "token" | "local" | "oidc" | "local+oidc" | "setup";
  mode_locked: boolean;
  mode_chosen: boolean;
  needs_setup: boolean;
  setup_pending: boolean;
  signed_in: boolean;
  username: string | null;
  method: "password" | "oidc" | "token" | null;
  has_password: boolean;
  has_sso: boolean;
  accounts: number;
  password_min: number;
  oidc: { enabled: boolean; configured: boolean; label: string; logout_url?: string | null };
}

export const AUTH_KEY = ["auth", "state"] as const;

export class AuthError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

/** A sign-in call: JSON in and out, throwing the server's own message. */
export async function authCall<T = { ok: boolean }>(
  url: string,
  method: "GET" | "POST" | "DELETE" = "POST",
  body?: unknown,
): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: { Accept: "application/json", ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  }).catch(() => {
    throw new AuthError("Can't reach the server.", 0);
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new AuthError(data.error || `Request failed (${res.status}).`, res.status);
  return data as T;
}

export function useAuth() {
  return useQuery({
    queryKey: AUTH_KEY,
    queryFn: () => authCall<AuthState>("/api/auth/state", "GET"),
    staleTime: 5 * 60_000,
    retry: 2,
    meta: { quietErrors: true },
  });
}

/** Where to go after signing in: only a path on this site. */
export function safeNext(value: string | null): string {
  // Browsers drop control characters from URLs ("/\t/x" becomes "//x").
  // eslint-disable-next-line no-control-regex
  if (value && value.startsWith("/") && !value.startsWith("//") && !value.includes("\\") && !/[\u0000-\u001f\u007f]/.test(value)) return value;
  return "/";
}

export function loginPath(next: string): string {
  return next && next !== "/" ? `/login?next=${encodeURIComponent(next)}` : "/login";
}

/**
 * Any API answer of 401 means the session ended (signed out elsewhere,
 * expired, password changed): re-read the sign-in state, which sends the
 * app to its sign-in page. Wraps fetch so every caller is covered, not only
 * the ones that go through api.ts.
 */
export function watchForSignOut(onSignedOut: () => void) {
  const original = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const res = await original(input, init);
    if (res.status === 401) {
      const href = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const url = new URL(href, window.location.href);
      if (
        url.origin === window.location.origin &&
        url.pathname.startsWith("/api/") &&
        !url.pathname.startsWith("/api/auth/") &&
        !url.pathname.startsWith("/api/setup/")
      ) {
        onSignedOut();
      }
    }
    return res;
  };
}

/**
 * Sign out, then load the sign-in page fresh (no cached data survives), or
 * the provider's own sign-out page when ending the SSO session too.
 */
export async function signOut(providerLogout?: string) {
  try {
    await authCall("/api/auth/logout");
  } catch (err) {
    // 401: the session had already ended, which is what was asked for.
    if (!(err instanceof AuthError && err.status === 401)) {
      toastError(err, "Couldn't sign out. You are still signed in.");
      return;
    }
  }
  window.location.assign(providerLogout || "/login");
}
