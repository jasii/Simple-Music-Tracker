// First-run setup (app/setup.py): the setup code and the account on a new
// install, then the services the app needs. Each step after the account can
// be skipped, and the wizard resumes where it was left.
import { useState } from "react";
import { Navigate } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LuCheck } from "react-icons/lu";
import { Button } from "../components/ui/button";
import { Card, CardContent } from "../components/ui/card";
import { Checkbox } from "../components/ui/checkbox";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { RadioGroup, RadioGroupItem } from "../components/ui/radio-group";
import { Logo } from "../components/Logo";
import { PageState } from "../components/PageState";
import { SkipLink } from "../components/SkipLink";
import { AUTH_KEY, authCall, useAuth } from "../lib/auth";
import { SERVICE_STEPS } from "./setup/steps";
import { ProviderFields } from "./settings/SsoCard";

interface SetupState {
  new_install: boolean;
  pending: boolean;
  step: string;
  steps: string[];
  code_file: string | null;
  password_min: number;
}

const SETUP_KEY = ["setup", "state"] as const;

const STEP_LABELS: Record<string, string> = {
  account: "Sign-in",
  library: "Library",
  lastfm: "Last.fm",
  extras: "Extras",
  done: "Done",
};

function message(err: unknown) {
  return err instanceof Error ? err.message : "Something went wrong.";
}

function Progress({ steps, current }: { steps: string[]; current: string }) {
  const at = steps.indexOf(current);
  return (
    <ol className="mb-6 flex flex-wrap items-center gap-x-2 gap-y-1 text-sm" aria-label="Setup steps">
      {steps.map((s, i) => (
        <li key={s} className="flex items-center gap-2" aria-current={i === at ? "step" : undefined}>
          {i > 0 && <span aria-hidden className="h-px w-4 bg-border" />}
          <span className={i === at ? "font-semibold text-foreground" : i < at ? "text-muted-foreground" : "text-muted-foreground/70"}>
            {i < at && <LuCheck className="mr-1 inline size-3.5 text-success" aria-hidden />}
            {STEP_LABELS[s] ?? s}
          </span>
        </li>
      ))}
    </ol>
  );
}

export function SetupFrame({ steps, current, children }: { steps: string[]; current: string; children: React.ReactNode }) {
  return (
    <div className="flex min-h-[100svh] justify-center bg-background px-4 py-8 sm:items-center">
      <SkipLink />
      <main id="content" tabIndex={-1} className="w-full min-w-0 max-w-xl focus:outline-none">
        <div className="mb-4 flex items-center gap-2 font-[family-name:var(--font-display)] text-lg font-semibold tracking-tight">
          <Logo className="size-7" />
          Simple Music Tracker
        </div>
        {steps.length > 0 && <Progress steps={steps} current={current} />}
        <Card>
          <CardContent>{children}</CardContent>
        </Card>
      </main>
    </div>
  );
}

/** Step 1 and 2 on a new install: prove you hold the code, then pick how to sign in. */
function AccountStep({ state, onDone }: { state: SetupState; onDone: () => void }) {
  const [code, setCode] = useState("");
  const [codeOk, setCodeOk] = useState(false);
  const [choice, setChoice] = useState<"password" | "sso" | "none">("password");
  const [sso, setSso] = useState<Record<string, string>>({});
  const { data: redirect } = useQuery({
    queryKey: ["setup", "redirect-uri"],
    queryFn: () => authCall<{ redirect_uri: string }>("/api/setup/sso/redirect-uri", "GET"),
    enabled: codeOk,
  });
  const [username, setUsername] = useState("");
  const [pw, setPw] = useState("");
  const [again, setAgain] = useState("");
  const [understood, setUnderstood] = useState(false);
  const [error, setError] = useState(() =>
    new URLSearchParams(window.location.search).get("error") ? "Single sign-on didn't complete. Check the provider details and try again." : "");
  const [busy, setBusy] = useState(false);

  async function checkCode(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await authCall("/api/setup/code", "POST", { code });
      setCodeOk(true);
    } catch (err) {
      setError(message(err));
    } finally {
      setBusy(false);
    }
  }

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    if (choice === "password" && pw !== again) return setError("The two passwords don't match.");
    setBusy(true);
    try {
      if (choice === "sso") {
        // Checked and saved by the server, then off to the provider; the
        // account is made when it sends the browser back.
        const r = await authCall<{ start: string }>("/api/setup/sso", "POST", { code, ...sso });
        window.location.assign(r.start);
        return;
      }
      if (choice === "password") await authCall("/api/setup/account", "POST", { code, username, password: pw });
      else await authCall("/api/setup/skip-login", "POST", { code });
      onDone();
    } catch (err) {
      setError(message(err));
      setBusy(false);
    }
  }

  if (!codeOk) {
    return (
      <form onSubmit={checkCode} className="grid gap-3">
        <h1 className="text-xl font-semibold">Welcome</h1>
        <p className="text-sm text-muted-foreground">
          This app isn't set up yet. To prove it's yours, enter the setup code it printed when it started. Find it with{" "}
          <code className="rounded bg-muted px-1">docker logs &lt;container&gt;</code>
          {state.code_file ? <> or in <code className="rounded bg-muted px-1 break-all">{state.code_file}</code></> : null}.
        </p>
        <div className="grid gap-1.5">
          <Label htmlFor="setup-code">Setup code</Label>
          <Input id="setup-code" autoComplete="off" autoCapitalize="characters" spellCheck={false} autoFocus required
            placeholder="ABCD-EFGH" className="font-mono uppercase tracking-wider"
            value={code} onChange={(e) => setCode(e.target.value)} />
        </div>
        {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
        <Button type="submit" disabled={busy} className="justify-self-start">Continue</Button>
      </form>
    );
  }

  return (
    <form onSubmit={create} className="grid gap-3">
      <h1 className="text-xl font-semibold">How will you sign in?</h1>
      <RadioGroup value={choice} onValueChange={(v) => setChoice(v as "password" | "sso" | "none")} className="gap-3">
        <label className="flex items-start gap-3">
          <RadioGroupItem value="password" className="mt-0.5" />
          <span>
            <span className="font-medium">Username and password</span>
            <span className="block text-sm text-muted-foreground">Recommended.</span>
          </span>
        </label>
        <label className="flex items-start gap-3">
          <RadioGroupItem value="sso" className="mt-0.5" />
          <span>
            <span className="font-medium">Single sign-on</span>
            <span className="block text-sm text-muted-foreground">
              Your own OpenID Connect provider (Authentik, Authelia, Pocket ID, Keycloak...). You can add a password later.
            </span>
          </span>
        </label>
        <label className="flex items-start gap-3">
          <RadioGroupItem value="none" className="mt-0.5" />
          <span>
            <span className="font-medium">No login</span>
            <span className="block text-sm text-muted-foreground">
              Only if a reverse proxy in front of the app already signs people in, or the app never leaves this machine.
            </span>
          </span>
        </label>
      </RadioGroup>

      {choice === "sso" ? (
        <div className="border-t pt-1">
          <ProviderFields value={sso} onChange={(k, v) => setSso((f) => ({ ...f, [k]: v }))}
            redirectUri={redirect?.redirect_uri ?? ""} />
        </div>
      ) : choice === "password" ? (
        <div className="grid gap-3 border-t pt-3">
          <div className="grid gap-1.5">
            <Label htmlFor="setup-user">Username</Label>
            <Input id="setup-user" autoComplete="username" autoCapitalize="none" required
              value={username} onChange={(e) => setUsername(e.target.value)} />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="setup-pw">Password</Label>
            <Input id="setup-pw" type="password" autoComplete="new-password" required minLength={state.password_min}
              value={pw} onChange={(e) => setPw(e.target.value)} />
            <p className="text-sm text-muted-foreground">At least {state.password_min} characters.</p>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="setup-pw-again">Type it again</Label>
            <Input id="setup-pw-again" type="password" autoComplete="new-password" required
              value={again} onChange={(e) => setAgain(e.target.value)} />
          </div>
        </div>
      ) : (
        <label className="flex items-start gap-2 rounded-md border border-warning/40 p-3 text-sm">
          <Checkbox checked={understood} onCheckedChange={(v) => setUnderstood(v === true)} className="mt-0.5" />
          Anyone who can reach this app will be able to use it and change its settings. I have something else in front of it.
        </label>
      )}
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <Button type="submit" disabled={busy || (choice === "none" && !understood)} className="justify-self-start">
        {choice === "password" ? "Create account" : choice === "sso" ? "Continue with single sign-on" : "Continue without a login"}
      </Button>
    </form>
  );
}

export default function Setup() {
  const qc = useQueryClient();
  const authQuery = useAuth();
  const auth = authQuery.data;
  const stateQuery = useQuery({
    queryKey: SETUP_KEY,
    queryFn: () => authCall<SetupState>("/api/setup/state", "GET"),
    enabled: !!auth && (auth.needs_setup || auth.signed_in),
    meta: { quietErrors: true },
  });

  const { data: state, refetch } = stateQuery;

  const waiting = (query: typeof authQuery | typeof stateQuery) => (
    <SetupFrame steps={[]} current="">
      <h1 className="mb-3 text-xl font-semibold">Setup</h1>
      <PageState<unknown> query={query} empty={null} errorTitle="Couldn't load the setup.">{null}</PageState>
    </SetupFrame>
  );
  if (!auth) return waiting(authQuery);
  if (!auth.needs_setup && !auth.signed_in) return <Navigate to="/login?next=%2Fsetup" replace />;
  if (!state) return waiting(stateQuery);
  if (!state.pending) return <Navigate to="/" replace />;

  const steps = ["account", ...state.steps];
  const current = state.new_install ? "account" : state.step;

  async function go(step: string) {
    await authCall("/api/setup/step", "POST", { step });
    await refetch();
  }

  async function finish() {
    await authCall("/api/setup/finish");
    window.location.assign("/");
  }

  async function accountMade() {
    await qc.invalidateQueries({ queryKey: AUTH_KEY });
    await refetch();
  }

  const at = state.steps.indexOf(current);
  const next = state.steps[at + 1];
  const Step = SERVICE_STEPS[current] ?? SERVICE_STEPS.done;

  return (
    <SetupFrame steps={steps} current={current}>
      {current === "account" ? (
        <AccountStep state={state} onDone={() => void accountMade()} />
      ) : (
        <Step
          next={() => (next ? go(next) : finish())}
          back={at > 0 ? () => go(state.steps[at - 1]!) : undefined}
          finish={finish}
        />
      )}
    </SetupFrame>
  );
}
