// The sign-in page: outside the app's layout, since nothing behind it may
// load until the server says who this is.
import { useState } from "react";
import { Navigate, useSearchParams } from "react-router";
import { LuLogIn } from "react-icons/lu";
import { Button } from "../components/ui/button";
import { Card, CardContent } from "../components/ui/card";
import { Checkbox } from "../components/ui/checkbox";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { Logo } from "../components/Logo";
import { PageState } from "../components/PageState";
import { SkipLink } from "../components/SkipLink";
import { authCall, safeNext, useAuth } from "../lib/auth";

// Messages the SSO callback sends back in ?error= (app/routes/oidc.py).
const SSO_ERRORS: Record<string, string> = {
  sso_failed: "Single sign-on didn't complete. Try again.",
  sso_unknown: "That single sign-on account isn't linked to this app. Sign in with your password and connect it in Settings > Security.",
  sso_off: "Single sign-on is turned off.",
  sso_taken: "That single sign-on account is connected to another account here.",
};

export function AuthPage({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="flex min-h-[100svh] items-center justify-center bg-background px-4 py-8">
      <SkipLink />
      <main id="content" tabIndex={-1} className="flex w-full justify-center focus:outline-none">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex items-center justify-center gap-2 font-[family-name:var(--font-display)] text-lg font-semibold tracking-tight">
          <Logo className="size-7" />
          Simple Music Tracker
        </div>
        <Card>
          <CardContent>
            <h1 className="mb-4 text-xl font-semibold">{title}</h1>
            {children}
          </CardContent>
        </Card>
      </div>
      </main>
    </div>
  );
}

export default function Login() {
  const auth = useAuth();
  const state = auth.data;
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [token, setToken] = useState("");
  const [remember, setRemember] = useState(true);
  const [error, setError] = useState(() => SSO_ERRORS[params.get("error") ?? ""] ?? "");
  const [busy, setBusy] = useState(false);

  // Nothing about how to sign in is said until the server has said it.
  if (!state) {
    return (
      <AuthPage title="Sign in">
        <PageState query={auth} empty={null} errorTitle="Couldn't load the sign-in options.">{null}</PageState>
      </AuthPage>
    );
  }
  if (state.needs_setup) return <Navigate to="/setup" replace />;
  if (state.signed_in) return <Navigate to={next} replace />;

  const tokenMode = state.mode === "token";
  const passwords = state.mode === "local" || state.mode === "local+oidc";
  const sso = !!state.oidc.enabled;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await authCall("/api/auth/login", "POST",
        tokenMode ? { token, remember } : { username, password, remember });
      // A full load, so nothing fetched while signed out lingers.
      window.location.assign(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed.");
      setBusy(false);
    }
  }

  return (
    <AuthPage title="Sign in">
      {(passwords || tokenMode) && (
        <form onSubmit={submit} className="grid gap-3">
          {tokenMode ? (
            <div className="grid gap-1.5">
              <Label htmlFor="token">Access token</Label>
              <Input id="token" type="password" autoComplete="current-password" autoFocus required
                value={token} onChange={(e) => setToken(e.target.value)} />
              <p className="text-sm text-muted-foreground">
                This app still uses its old access token. Once you're in, make an account in Settings &gt; Security.
              </p>
            </div>
          ) : (
            <>
              <div className="grid gap-1.5">
                <Label htmlFor="username">Username</Label>
                <Input id="username" autoComplete="username" autoCapitalize="none" autoFocus required
                  value={username} onChange={(e) => setUsername(e.target.value)} />
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="password">Password</Label>
                <Input id="password" type="password" autoComplete="current-password" required
                  value={password} onChange={(e) => setPassword(e.target.value)} />
              </div>
            </>
          )}
          <label className="flex items-center gap-2 text-sm">
            <Checkbox checked={remember} onCheckedChange={(v) => setRemember(v === true)} />
            Keep me signed in on this device
          </label>
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <Button type="submit" disabled={busy}>
            <LuLogIn /> {busy ? "Signing in..." : "Sign in"}
          </Button>
        </form>
      )}
      {sso && (
        <>
          {(passwords || tokenMode) && (
            <div className="my-4 flex items-center gap-3 text-xs text-muted-foreground">
              <span className="h-px flex-1 bg-border" /> or <span className="h-px flex-1 bg-border" />
            </div>
          )}
          {!passwords && !tokenMode && error && <p role="alert" className="mb-3 text-sm text-destructive">{error}</p>}
          <Button asChild variant={passwords ? "outline" : "default"} className="w-full">
            <a href={`/auth/oidc/start?next=${encodeURIComponent(next)}`}>{state.oidc.label || "Sign in with SSO"}</a>
          </Button>
        </>
      )}
      {!passwords && !tokenMode && !sso && (
        <p className="text-sm text-muted-foreground">
          No sign-in method is turned on. Set <code>SMT_AUTH_MODE=local</code> in the container's environment and restart it.
        </p>
      )}
    </AuthPage>
  );
}
