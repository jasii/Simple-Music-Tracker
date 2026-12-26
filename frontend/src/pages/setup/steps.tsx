// The wizard's steps after the account. Each uses the same fields and tests
// as Settings, so the two can't drift apart; values save themselves as they
// do there.
import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { LuCheck, LuCircleDashed, LuLoaderCircle } from "react-icons/lu";
import { api } from "../../api";
import { Alert, AlertDescription } from "../../components/ui/alert";
import { Button } from "../../components/ui/button";
import { LibrarySources } from "../settings/LibrarySources";
import { LastfmFields } from "../settings/Metadata";
import { PluginList, usePluginTest } from "../settings/shared";
import type { SettingsProps } from "../settings/shared";
import { useSettingsForm } from "../settings/useSettingsForm";
import { SaveStatus, SettingsGate } from "../settings/SettingsGate";
import { reason, toastError } from "../../lib/toastError";

export interface StepProps {
  next: () => Promise<void>;
  back?: () => Promise<void>;
  finish: () => Promise<void>;
}

function Nav({ next, back, nextLabel = "Continue", skip }: StepProps & { nextLabel?: string; skip?: boolean }) {
  // Which button's request is running.
  const [running, setRunning] = useState("");
  const busy = !!running;
  const [error, setError] = useState("");
  const run = (which: string, fn: () => Promise<void>) => {
    setRunning(which);
    setError("");
    fn()
      .catch((err) => setError(reason(err)))
      .finally(() => setRunning(""));
  };
  const spinner = (which: string) =>
    running === which && <LuLoaderCircle className="animate-spin" aria-hidden />;
  return (
    <>
    {error && <p role="alert" className="mt-4 text-sm text-destructive">{error}</p>}
    <div className="mt-6 flex flex-wrap items-center gap-2 border-t pt-4">
      {back && <Button variant="ghost" disabled={busy} onClick={() => run("back", back)}>{spinner("back")}Back</Button>}
      <div className="flex-1" />
      {skip && <Button variant="outline" disabled={busy} onClick={() => run("skip", next)}>{spinner("skip")}Skip for now</Button>}
      <Button disabled={busy} onClick={() => run("next", next)}>{spinner("next")}{nextLabel}</Button>
    </div>
    </>
  );
}

function Heading({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <>
      <h1 className="text-xl font-semibold">{title}</h1>
      <p className="mt-1 mb-4 text-sm text-muted-foreground">{children}</p>
    </>
  );
}

/** Save what's queued before moving on, so the next step sees it. */
function saving(form: SettingsProps, fn: () => Promise<void>) {
  return () => form.flush().then(fn);
}

function Restore({ onRestored }: { onRestored: (summary: string) => void }) {
  const file = useRef<HTMLInputElement>(null);
  const [result, setResult] = useState("");
  const [busy, setBusy] = useState(false);
  // Set once a restore worked but left something to act on.
  const [warned, setWarned] = useState<{ summary: string; warnings: string[] } | null>(null);

  async function restore() {
    const chosen = file.current?.files?.[0];
    if (!chosen) return setResult("Choose a backup file first.");
    setBusy(true);
    setWarned(null);
    setResult("Restoring...");
    const fd = new FormData();
    fd.append("file", chosen);
    try {
      const res = await fetch("/api/import", { method: "POST", body: fd });
      const r = await res.json();
      if (!res.ok || r.error) throw new Error(r.error || `Restore failed (${res.status}).`);
      const c = r.imported || {};
      const summary = `Restored ${c.artists ?? 0} artists and ${c.settings ?? 0} settings.`;
      // Setup moves on at once, so anything to act on has to stop here.
      if (r.warnings?.length) {
        setResult("");
        setWarned({ summary, warnings: r.warnings });
      } else {
        onRestored(summary);
      }
    } catch (err) {
      setResult(err instanceof Error ? err.message : "Restore failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className="mb-4 rounded-md border px-3 py-2 text-sm">
      <summary className="cursor-pointer py-0.5 font-medium max-sm:py-1.5">Moving from another install? Restore a backup instead</summary>
      <p className="mt-2 text-muted-foreground">
        A backup from Settings &gt; System brings its artists, lists, artwork and settings. It doesn't carry the
        other install's login.
      </p>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <input ref={file} type="file" accept=".zip,.json,application/zip,application/json" aria-label="Backup file"
          className="max-w-full text-sm file:mr-2 file:rounded-md file:border file:bg-transparent file:px-2 file:py-1 file:text-foreground" />
        <Button size="sm" variant="outline" disabled={busy} onClick={() => void restore()}>Restore</Button>
      </div>
      {result && <p role="status" className="mt-2 text-muted-foreground">{result}</p>}
      {warned && (
        <Alert className="mt-2">
          <AlertDescription>
            <p>{warned.summary}</p>
            {warned.warnings.map((w) => <p key={w}>{w}</p>)}
            <Button size="sm" className="mt-2" onClick={() => onRestored(warned.summary)}>Finish setup</Button>
          </AlertDescription>
        </Alert>
      )}
    </details>
  );
}

function Library(props: StepProps) {
  const form = useSettingsForm();
  return (
    <>
      <Heading title="Your music library">
        The app compares every artist's releases against what you already have. Pick where your music lives,
        fill in its details, press <strong>Test</strong>, then <strong>Scan now</strong>. The scan carries on in the
        background while you continue.
      </Heading>
      <Restore onRestored={() => void props.finish().catch((err) => toastError(err, "Restored, but couldn't finish setup"))} />
      <SettingsGate form={form}>
        <LibrarySources get={form.get} set={form.set} flush={form.flush} />
      </SettingsGate>
      <p className="text-sm text-muted-foreground">
        A music folder has to be mounted into the container first, for example{" "}
        <code className="rounded bg-muted px-1">-v /path/to/music:/music:ro</code>.
      </p>
      <SaveStatus form={form} className="mt-3" />
      <Nav {...props} next={saving(form, props.next)} skip />
    </>
  );
}

function Lastfm(props: StepProps) {
  const form = useSettingsForm();
  return (
    <>
      <Heading title="ListenBrainz and Last.fm">
        Your ListenBrainz username (no key needed) powers the Discover tab of the artists you play. A Last.fm API key
        is optional and, since December 2026, only works if its owner has Last.fm Pro.{" "}
        <a href="https://www.last.fm/api/account/create" target="_blank" rel="noreferrer" className="underline underline-offset-4">
          Create a key
        </a>{" "}
        (any app name; the callback URL can stay blank).
      </Heading>
      <SettingsGate form={form}>
        <LastfmFields get={form.get} set={form.set} flush={form.flush} />
      </SettingsGate>
      <SaveStatus form={form} className="mt-3" />
      <Nav {...props} next={saving(form, props.next)} skip />
    </>
  );
}

function Extras(props: StepProps) {
  const form = useSettingsForm();
  const { results, test } = usePluginTest(form.flush);
  const lists: [string, string, string][] = [
    ["downloader", "Downloads", "Fetch missing albums with a download client."],
    ["notifier", "Notifications", "Hear about new releases on your phone."],
    ["solver", "Challenge solver", "Lets some Discover sources get past bot checks."],
  ];
  return (
    <>
      <Heading title="Optional extras">
        None of these are needed. Open the ones you use; everything here is also in Settings later.
      </Heading>
      <SettingsGate form={form}>
        {lists.map(([kind, title, note]) => (
          <details key={kind} className="mb-3 rounded-md border px-3 py-2">
            <summary className="cursor-pointer max-sm:py-1">
              <span className="font-medium">{title}</span>
              <span className="ml-2 text-sm text-muted-foreground">{note}</span>
            </summary>
            <div className="mt-2">
              <PluginList kind={kind} get={form.get} set={form.set} testResult={results} onTest={test} />
            </div>
          </details>
        ))}
      </SettingsGate>
      <SaveStatus form={form} className="mt-3" />
      <Nav {...props} next={saving(form, props.next)} />
    </>
  );
}

function Row({ ok, children }: { ok: boolean; children: React.ReactNode }) {
  return (
    <li className="flex items-start gap-2">
      {ok ? <LuCheck className="mt-0.5 size-4 shrink-0 text-success" aria-label="Done" />
        : <LuCircleDashed className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-label="Skipped" />}
      <span>{children}</span>
    </li>
  );
}

function Done(props: StepProps) {
  const form = useSettingsForm();
  const { data: libraries } = useQuery({
    queryKey: ["plugins", "library"],
    queryFn: () => api.plugins("library"),
    refetchInterval: (q) => (q.state.data?.plugins?.some((p) => p.scanning || p.state === "queued") ? 2000 : false),
  });
  const { data: stats } = useQuery({ queryKey: ["stats"], queryFn: () => api.stats(), refetchInterval: 5000 });
  const on = (libraries?.plugins ?? []).filter((p) => p.enabled);
  const scanning = on.find((p) => p.scanning || p.state === "queued");
  const lastfm = String(form.get("lastfm_api_key__set")) === "true";
  const artists = stats?.artists;

  return (
    <>
      <Heading title="You're set up">Here's where things stand. Anything skipped is in Settings whenever you want it.</Heading>
      <ul className="grid gap-2 text-sm">
        <Row ok={on.some((p) => p.last_scanned || p.scanning)}>
          {on.length ? <>Library: {on.map((p) => p.label).join(", ")}</> : <>No library yet: Settings &gt; Sources</>}
          {on.length > 0 && !on.some((p) => p.last_scanned || p.scanning) && (
            <span className="text-muted-foreground"> · not scanned yet</span>
          )}
          {scanning && <span className="text-muted-foreground"> · scanning{scanning.progress?.message ? `: ${scanning.progress.message}` : "..."}</span>}
        </Row>
        <Row ok={lastfm}>{lastfm ? "Last.fm key saved" : "No Last.fm key: Settings > Sources > Keys & accounts"}</Row>
        {typeof artists === "number" && <Row ok={artists > 0}>{artists} artist{artists === 1 ? "" : "s"} so far</Row>}
      </ul>
      <Nav {...props} next={props.finish} nextLabel="Open the app" />
    </>
  );
}

export const SERVICE_STEPS: Record<string, (props: StepProps) => React.ReactElement> = {
  library: Library,
  lastfm: Lastfm,
  extras: Extras,
  done: Done,
};
