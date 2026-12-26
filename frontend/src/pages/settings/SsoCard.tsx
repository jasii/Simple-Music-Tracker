// Single sign-on (app/oidc.py): the provider's details, a test, and
// connecting this account to it.
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { LuCopy } from "react-icons/lu";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { AUTH_KEY, authCall } from "../../lib/auth";
import type { AuthState } from "../../lib/auth";
import { Hint, Label, Legend, Secret, Section } from "./shared";
import { copyWithToast } from "../../lib/copy";

export interface OidcConfig {
  issuer: string;
  client_id: string;
  client_secret: string;
  client_secret__set: boolean;
  scopes: string;
  label: string;
  redirect_uri: string;
  configured: boolean;
  connected: boolean;
}

interface TestResult {
  ok: boolean;
  error?: string;
  issuer?: string;
  keys?: number;
  logout?: boolean;
}

export function describeTest(r: TestResult): string {
  if (!r.ok) return r.error || "Test failed.";
  return `Found ${r.issuer}: ${r.keys} signing key${r.keys === 1 ? "" : "s"}${r.logout ? ", sign-out supported" : ""}.`;
}

/** The provider fields, shared with the setup wizard. */
export function ProviderFields({ value, onChange, redirectUri, secretSaved }: {
  value: Record<string, string>;
  onChange: (k: string, v: string) => void;
  redirectUri: string;
  secretSaved?: boolean;
}) {
  const uriRef = useRef<HTMLElement>(null);
  return (
    <>
      <Label>Redirect URI to give the provider</Label>
      <div className="flex items-center gap-2">
        <code ref={uriRef} className="min-w-0 flex-1 truncate rounded bg-muted px-2 py-1.5 font-mono text-xs">{redirectUri}</code>
        <Button type="button" size="icon-sm" variant="outline" aria-label="Copy redirect URI"
          onClick={() => void copyWithToast(redirectUri, uriRef.current)}>
          <LuCopy />
        </Button>
      </div>
      <Hint>Make a confidential OpenID Connect client (authorization code) in your provider with this redirect URI.</Hint>
      <Label htmlFor="oidc-issuer">Issuer URL</Label>
      <Input id="oidc-issuer" placeholder="https://auth.example.com/application/o/music/" value={value.issuer ?? ""}
        onChange={(e) => onChange("issuer", e.target.value)} />
      <Hint>The address the provider publishes as its issuer; the app reads /.well-known/openid-configuration under it.</Hint>
      <Label htmlFor="oidc-client">Client ID</Label>
      <Input id="oidc-client" autoComplete="off" value={value.client_id ?? ""} onChange={(e) => onChange("client_id", e.target.value)} />
      <Label htmlFor="oidc-secret">Client secret</Label>
      <Secret id="oidc-secret" value={value.client_secret ?? ""} onChange={(v) => onChange("client_secret", v)} saved={secretSaved} />
      <Label htmlFor="oidc-label">Button text</Label>
      <Input id="oidc-label" placeholder="Sign in with SSO" value={value.label ?? ""} onChange={(e) => onChange("label", e.target.value)} />
    </>
  );
}

export function SsoCard({ state }: { state: AuthState }) {
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const { data, refetch } = useQuery({
    queryKey: ["auth", "oidc"],
    queryFn: () => authCall<OidcConfig>("/api/auth/oidc", "GET"),
  });
  const [form, setForm] = useState<Record<string, string>>({});
  const [result, setResult] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (data) setForm({ issuer: data.issuer, client_id: data.client_id, client_secret: "", label: data.label === "Sign in with SSO" ? "" : data.label });
  }, [data]);

  // Back from the provider: say how connecting went, once.
  useEffect(() => {
    const sso = params.get("sso");
    const err = params.get("error");
    if (!sso && !err) return;
    if (sso === "connected") setResult("Connected. You can now sign in with single sign-on.");
    if (err === "sso_taken") setError("That single sign-on account is already connected to another account here.");
    else if (err) setError("Connecting didn't complete. The app's log says why.");
    const next = new URLSearchParams(params);
    next.delete("sso");
    next.delete("error");
    setParams(next, { replace: true });
    void qc.invalidateQueries({ queryKey: AUTH_KEY });
  }, [params, setParams, qc]);

  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setError("");
    setResult("");
    try {
      await fn();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  }

  const save = () => run(async () => {
    await authCall("/api/auth/oidc", "POST", form);
    await refetch();
    await qc.invalidateQueries({ queryKey: AUTH_KEY });
    setResult("Saved.");
  });
  const test = () => run(async () => {
    await authCall("/api/auth/oidc", "POST", form);
    await refetch();
    const r = await authCall<TestResult>("/api/auth/oidc/test");
    if (r.ok) setResult(describeTest(r));
    else setError(describeTest(r));
  });
  const unlink = () => run(async () => {
    await authCall("/api/auth/oidc/unlink");
    await refetch();
    await qc.invalidateQueries({ queryKey: AUTH_KEY });
    setResult("Disconnected.");
  });

  if (!data) return null;
  return (
    <Section>
      <Legend>Single sign-on</Legend>
      <Hint more={<>Works with any OpenID Connect provider: Authentik, Authelia, Pocket ID, Keycloak, Zitadel and others. Behind a reverse proxy, set the address above (or <code>SMT_TRUSTED_PROXIES</code>) so the redirect URI is right.</>}>
        Sign in through your own identity provider instead of, or as well as, a password.
      </Hint>
      <ProviderFields value={form} onChange={(k, v) => setForm((f) => ({ ...f, [k]: v }))}
        redirectUri={data.redirect_uri} secretSaved={data.client_secret__set} />
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <Button variant="outline" disabled={busy} onClick={() => void save()}>Save</Button>
        <Button variant="outline" disabled={busy || !form.issuer} onClick={() => void test()}>Test</Button>
        {data.configured && !data.connected && (
          <Button disabled={busy} onClick={() => run(async () => {
            await authCall("/api/auth/oidc", "POST", form);
            window.location.assign("/auth/oidc/start?link=1");
          })}>
            Connect my account
          </Button>
        )}
        {data.connected && (
          <>
            <span className="text-sm text-success">Connected to your account</span>
            <Button variant="ghost" disabled={busy} onClick={() => void unlink()}>Disconnect</Button>
          </>
        )}
      </div>
      {result && <p role="status" className="mt-2 text-sm text-muted-foreground">{result}</p>}
      {error && <p role="alert" className="mt-2 text-sm text-destructive">{error}</p>}
      {data.connected && state.mode === "local" && (
        <Hint>Choose "Password or single sign-on" above to show the SSO button on the sign-in page.</Hint>
      )}
    </Section>
  );
}
