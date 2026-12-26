// Settings > Security: the account, how people sign in, the browsers that
// are signed in, API tokens for scripts, and the address the app is reached at.
import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LuCopy, LuTrash2 } from "react-icons/lu";
import { useConfirm } from "../../components/ConfirmAction";
import { useConfirmPassword } from "../../components/ConfirmPassword";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { RadioGroup, RadioGroupItem } from "../../components/ui/radio-group";
import { AUTH_KEY, authCall, useAuth } from "../../lib/auth";
import type { AuthState } from "../../lib/auth";
import { fmtAgo, Hint, Label, Legend, Section, FieldError, useFieldError } from "./shared";
import type { SettingsProps } from "./shared";
import { SsoCard } from "./SsoCard";
import { copyWithToast } from "../../lib/copy";
import { toastError } from "../../lib/toastError";

function ErrorLine({ text }: { text: string }) {
  return text ? <p role="alert" className="mt-2 text-sm text-destructive">{text}</p> : null;
}

function OkLine({ text }: { text: string }) {
  return text ? <p role="status" className="mt-2 text-sm text-success">{text}</p> : null;
}

function message(err: unknown) {
  return err instanceof Error ? err.message : "Something went wrong.";
}

/** Password and confirm fields that check each other. */
function NewPassword({ id, min, value, confirm, onChange, onConfirm }: {
  id: string;
  min: number;
  value: string;
  confirm: string;
  onChange: (v: string) => void;
  onConfirm: (v: string) => void;
}) {
  return (
    <>
      <Label htmlFor={id}>New password</Label>
      <Input id={id} type="password" autoComplete="new-password" minLength={min} required
        value={value} onChange={(e) => onChange(e.target.value)} />
      <Hint>At least {min} characters. A few unrelated words is easier to remember than symbols.</Hint>
      <Label htmlFor={id + "-again"}>Type it again</Label>
      <Input id={id + "-again"} type="password" autoComplete="new-password" required
        value={confirm} onChange={(e) => onConfirm(e.target.value)} />
    </>
  );
}

function CreateAccount({ state }: { state: AuthState }) {
  const [username, setUsername] = useState("");
  const [pw, setPw] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (pw !== again) return setError("The two passwords don't match.");
    setBusy(true);
    setError("");
    try {
      await authCall("/api/auth/account", "POST", { username, password: pw });
      // Signed in as the new account: start fresh from the server's view.
      window.location.assign("/settings?tab=security");
    } catch (err) {
      setError(message(err));
      setBusy(false);
    }
  }

  return (
    <Section>
      <Legend>Set up a login</Legend>
      <p className="text-sm text-muted-foreground">
        {state.method === "token"
          ? "You signed in with the old access token. Make an account to sign in with a username and password instead; the token keeps working for scripts."
          : "Right now anyone who can reach this app can use it. Make an account and the app will ask for it."}
      </p>
      <form onSubmit={submit} className="max-w-sm">
        <Label htmlFor="acct-user">Username</Label>
        <Input id="acct-user" autoComplete="username" autoCapitalize="none" required
          value={username} onChange={(e) => setUsername(e.target.value)} />
        <NewPassword id="acct-pw" min={state.password_min} value={pw} confirm={again}
          onChange={setPw} onConfirm={setAgain} />
        <ErrorLine text={error} />
        <Button type="submit" className="mt-3" disabled={busy}>{busy ? "Creating..." : "Create account and sign in"}</Button>
      </form>
    </Section>
  );
}

function ChangePassword({ state }: { state: AuthState }) {
  const [current, setCurrent] = useState("");
  const [pw, setPw] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState("");
  const [ok, setOk] = useState("");
  const [busy, setBusy] = useState(false);
  const qc = useQueryClient();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setOk("");
    if (pw !== again) return setError("The two passwords don't match.");
    setBusy(true);
    setError("");
    try {
      const r = await authCall<{ ended: number }>("/api/auth/password", "POST", { current, new: pw });
      setCurrent(""); setPw(""); setAgain("");
      setOk(r.ended ? `Password changed. ${r.ended} other device${r.ended === 1 ? " was" : "s were"} signed out.` : "Password changed.");
      void qc.invalidateQueries({ queryKey: AUTH_KEY });
      void qc.invalidateQueries({ queryKey: ["auth", "sessions"] });
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Section>
      <Legend>Your account</Legend>
      <p className="text-sm text-muted-foreground">Signed in as <span className="font-medium text-foreground">{state.username}</span>.</p>
      <form onSubmit={submit} className="max-w-sm">
        {state.has_password && (
          <>
            <Label htmlFor="pw-current">Current password</Label>
            <Input id="pw-current" type="password" autoComplete="current-password" required
              value={current} onChange={(e) => setCurrent(e.target.value)} />
          </>
        )}
        <NewPassword id="pw-new" min={state.password_min} value={pw} confirm={again}
          onChange={setPw} onConfirm={setAgain} />
        <ErrorLine text={error} />
        <OkLine text={ok} />
        <Button type="submit" className="mt-3" disabled={busy}>
          {state.has_password ? "Change password" : "Set password"}
        </Button>
      </form>
    </Section>
  );
}

const MODES = [
  { value: "local", label: "Password", note: "Username and password." },
  { value: "local+oidc", label: "Password or single sign-on", note: "Either works.", sso: true },
  { value: "oidc", label: "Single sign-on only", note: "Passwords stop working. Sign in with SSO once first.", sso: true },
  { value: "none", label: "No login", note: "Anyone who can reach the app can use it. Only for a reverse proxy that signs people in itself, or an app that never leaves this machine." },
];

function SignInMode({ state }: { state: AuthState }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const qc = useQueryClient();
  const { confirm, confirmDialog } = useConfirm();
  const current = state.mode === "token" ? "" : state.mode;
  const ssoReady = state.oidc.configured && state.has_sso;
  const { guard, dialog } = useConfirmPassword();

  function choose(mode: string) {
    if (mode === current) return;
    if (mode !== "none") return void change(mode);
    confirm({
      title: "Turn off sign-in?",
      description: "Anyone who can reach this app will be able to use it and change its settings.",
      action: "Turn off sign-in",
      destructive: true,
      run: () => change(mode),
    });
  }

  async function change(mode: string) {
    setError("");
    setBusy(true);
    try {
      await guard(async () => {
        await authCall("/api/auth/mode", "POST", { mode });
        await qc.invalidateQueries({ queryKey: AUTH_KEY });
      });
    } catch (err) {
      setError(message(err));
      toastError(err, "Couldn't change how people sign in");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Section>
      <Legend>How people sign in</Legend>
      {state.mode_locked && (
        <p className="mb-3 text-sm text-muted-foreground">
          Set by <code>SMT_AUTH_MODE</code> in the container's environment; change it there.
        </p>
      )}
      <RadioGroup value={current} onValueChange={choose} disabled={state.mode_locked || busy} className="gap-3">
        {MODES.map((m) => {
          const off = state.mode_locked || (m.sso && !ssoReady) || (m.value.startsWith("local") && !state.has_password);
          return (
            <label key={m.value} className={"flex items-start gap-3" + (off ? " opacity-60" : "")}>
              <RadioGroupItem value={m.value} disabled={off} className="mt-0.5" />
              <span>
                <span className="font-medium">{m.label}</span>
                <span className="block text-sm text-muted-foreground">{m.note}</span>
              </span>
            </label>
          );
        })}
      </RadioGroup>
      {!ssoReady && (
        <Hint>The single sign-on choices open up once SSO is set up and connected to your account below.</Hint>
      )}
      <ErrorLine text={error} />
      {dialog}
      {confirmDialog}
    </Section>
  );
}

interface SessionRow {
  id: number;
  created_at: number;
  last_seen_at: number;
  user_agent: string;
  ip: string;
  method: string;
  remember: number;
  current: boolean;
}

// "Firefox on macOS" from a user agent, close enough to tell devices apart.
function deviceName(ua: string): string {
  const browser = /Edg\//.test(ua) ? "Edge" : /Firefox\//.test(ua) ? "Firefox" : /Chrome\//.test(ua) ? "Chrome" : /Safari\//.test(ua) ? "Safari" : /curl\//.test(ua) ? "curl" : "Browser";
  const os = /iPhone|iPad/.test(ua) ? "iOS" : /Android/.test(ua) ? "Android" : /Mac OS X/.test(ua) ? "macOS" : /Windows/.test(ua) ? "Windows" : /Linux/.test(ua) ? "Linux" : "";
  return os ? `${browser} on ${os}` : browser;
}

function Sessions() {
  const qc = useQueryClient();
  const { data } = useQuery({
    queryKey: ["auth", "sessions"],
    queryFn: () => authCall<{ sessions: SessionRow[] }>("/api/auth/sessions", "GET"),
  });
  const rows = data?.sessions ?? [];
  const refresh = () => qc.invalidateQueries({ queryKey: ["auth", "sessions"] });
  // Which request is running: a session id, or "others".
  const [ending, setEnding] = useState<number | "others" | null>(null);

  function end(which: number | "others") {
    setEnding(which);
    const request = which === "others"
      ? authCall("/api/auth/sessions/others")
      : authCall(`/api/auth/sessions/${which}`, "DELETE");
    void request
      .catch((err) => toastError(err, which === "others" ? "Couldn't sign the other devices out" : "Couldn't sign that device out"))
      .then(refresh)
      .finally(() => setEnding(null));
  }

  return (
    <Section>
      <Legend>Signed-in devices</Legend>
      <ul className="divide-y">
        {rows.map((s) => (
          <li key={s.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm">
            <span className="min-w-0 flex-1">
              <span className="font-medium">{deviceName(s.user_agent || "")}</span>
              {s.current && <span className="ml-2 text-xs text-brand">This device</span>}
              <span className="block text-xs text-muted-foreground">
                {s.ip || "unknown address"} · {s.method === "oidc" ? "single sign-on" : s.method} · active {fmtAgo(s.last_seen_at)}
              </span>
            </span>
            {!s.current && (
              <Button size="sm" variant="outline" disabled={ending !== null} onClick={() => end(s.id)}>
                {ending === s.id ? "Signing out..." : "Sign out"}
              </Button>
            )}
          </li>
        ))}
      </ul>
      {rows.length > 1 && (
        <Button size="sm" variant="outline" className="mt-2" disabled={ending !== null} onClick={() => end("others")}>
          {ending === "others" ? "Signing out..." : "Sign out everywhere else"}
        </Button>
      )}
    </Section>
  );
}

interface TokenRow {
  id: number;
  name: string;
  created_at: number;
  last_used_at: number | null;
}

function ApiTokens() {
  const qc = useQueryClient();
  const { data } = useQuery({
    queryKey: ["auth", "tokens"],
    queryFn: () => authCall<{ tokens: TokenRow[]; env_token: boolean }>("/api/auth/tokens", "GET"),
  });
  const [name, setName] = useState("");
  const [made, setMade] = useState<string | null>(null);
  const madeRef = useRef<HTMLElement>(null);
  const [creating, setCreating] = useState(false);
  const [deleting, setDeleting] = useState<number | null>(null);
  const { guard, dialog } = useConfirmPassword();
  const { confirm, confirmDialog } = useConfirm();
  const refresh = () => qc.invalidateQueries({ queryKey: ["auth", "tokens"] });

  function remove(t: TokenRow) {
    setDeleting(t.id);
    void authCall(`/api/auth/tokens/${t.id}`, "DELETE")
      .catch((err) => toastError(err, "Couldn't delete the token"))
      .then(refresh)
      .finally(() => setDeleting(null));
  }

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setCreating(true);
    try {
      await guard(async () => {
        const r = await authCall<{ token: string }>("/api/auth/tokens", "POST", { name });
        setMade(r.token);
        setName("");
        void refresh();
      });
    } catch (err) {
      toastError(err, "Couldn't create the token");
    } finally {
      setCreating(false);
    }
  }

  return (
    <Section>
      <Legend>API tokens</Legend>
      <Hint more={<>Send it as <code>Authorization: Bearer &lt;token&gt;</code>. A token can read and change everything the app can, but can't manage sign-in.</>}>
        For scripts and other apps that use the JSON API.
      </Hint>
      {made && (
        <div className="mb-3 rounded-md border bg-muted/40 p-3 text-sm">
          <p className="mb-2">Copy this now; it won't be shown again.</p>
          <div className="flex items-center gap-2">
            <code ref={madeRef} className="min-w-0 flex-1 truncate rounded bg-background px-2 py-1 font-mono text-xs">{made}</code>
            <Button size="icon-sm" variant="outline" aria-label="Copy token"
              onClick={() => void copyWithToast(made, madeRef.current)}>
              <LuCopy />
            </Button>
          </div>
        </div>
      )}
      <ul className="divide-y">
        {(data?.tokens ?? []).map((t) => (
          <li key={t.id} className="flex items-center gap-3 py-2 text-sm">
            <span className="min-w-0 flex-1">
              <span className="font-medium">{t.name}</span>
              <span className="block text-xs text-muted-foreground">
                made {fmtAgo(t.created_at)} · last used {fmtAgo(t.last_used_at)}
              </span>
            </span>
            <Button size="icon-sm" variant="ghost" aria-label={`Delete ${t.name}`} disabled={deleting === t.id}
              onClick={() => confirm({
                title: `Delete "${t.name}"?`,
                description: `Anything using the token "${t.name}" stops working.`,
                action: "Delete token",
                destructive: true,
                run: () => remove(t),
              })}>
              <LuTrash2 />
            </Button>
          </li>
        ))}
        {data?.env_token && (
          <li className="py-2 text-sm text-muted-foreground"><code>SMT_AUTH_TOKEN</code> from the environment also works.</li>
        )}
      </ul>
      <form onSubmit={create} className="mt-3 flex max-w-sm gap-2">
        <Input aria-label="Token name" placeholder="Name, e.g. Home Assistant" value={name} onChange={(e) => setName(e.target.value)} />
        <Button type="submit" variant="outline" disabled={creating}>{creating ? "Creating..." : "Create"}</Button>
      </form>
      {dialog}
      {confirmDialog}
    </Section>
  );
}

function Address({ get, set }: SettingsProps) {
  const { invalid } = useFieldError("base_url");
  return (
    <Section>
      <Legend>Address</Legend>
      <Label htmlFor="base_url">Address people use to reach the app</Label>
      <Input id="base_url" placeholder="https://music.example.com" value={get("base_url")}
        {...invalid}
        onChange={(e) => set("base_url", e.target.value.trim(), { commit: "blur" })} />
      <FieldError id="base_url" />
      <Hint more={<>Behind a reverse proxy, also set <code>SMT_TRUSTED_PROXIES=1</code> (one proxy) so the app believes the address and visitor IP the proxy passes on. Without it those headers are ignored, because anyone could send them.</>}>
        Used for single sign-on, calendar links and links in notifications. Blank uses whatever address each visit came in on, and sends notifications without links.
      </Hint>
    </Section>
  );
}

export function SecuritySection(props: SettingsProps) {
  const { data: state } = useAuth();
  if (!state) return null;
  // No account yet, or only the placeholder an old access token signs into.
  const noAccount = state.accounts === 0 || state.method === "token";
  // A person signed in (with the login off there's no session to manage).
  const signedIn = !!state.method && state.method !== "token";
  return (
    <>
      {noAccount ? <CreateAccount state={state} /> : signedIn ? <ChangePassword state={state} /> : null}
      {!noAccount && <SignInMode state={state} />}
      {signedIn && <SsoCard state={state} />}
      {signedIn && <Sessions />}
      {(state.mode === "none" || signedIn) && <ApiTokens />}
      <Address {...props} />
    </>
  );
}
