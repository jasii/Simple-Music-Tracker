import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api";
import { Alert, AlertDescription } from "../../components/ui/alert";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Progress } from "../../components/ui/progress";
import { Check, fmtAgo, fmtBytes, GroupHeading, Hint, Label, Legend, Nested, Section, SubHeading, Toggle } from "./shared";
import type { SettingsProps } from "./shared";
import { About } from "./About";
import { useConfirm } from "../../components/ConfirmAction";
import { useConfirmPassword } from "../../components/ConfirmPassword";
import { authCall } from "../../lib/auth";
import { copyWithToast } from "../../lib/copy";
import { toastError } from "../../lib/toastError";

// Artist pictures are served from disk; anything not yet fetched is downloaded
// while a page waits for it, so this reports the gap and fills it.
function ArtworkSection() {
  const { data, refetch } = useQuery({
    queryKey: ["artworkStatus"],
    queryFn: () => api.artworkStatus(),
    refetchInterval: (query) => (query.state.data?.running ? 2000 : false),
  });
  const [busy, setBusy] = useState(false);
  function warm(force: boolean) {
    setBusy(true);
    api.artworkWarm(force).catch((err) => toastError(err, "Couldn't fetch the artwork")).finally(() => { setBusy(false); refetch(); });
  }
  function stop() {
    api.artworkWarmStop().catch((err) => toastError(err, "Couldn't stop the fetch")).finally(() => refetch());
  }
  return (
    <Section>
      <Legend>Artist artwork</Legend>
      <p className="mb-2 text-muted-foreground">
        {data
          ? data.running
            ? `Fetching artwork: ${data.done}/${data.total} artists, ${data.warmed} downloaded${data.filled ? `, ${data.filled} found for artists that had none` : ""}...`
            : `${data.followed} followed artists · ${data.on_disk} of ${data.with_image} pictures saved on disk${data.missing_image ? ` · ${data.missing_image} have none` : ""}.`
          : "Checking..."}
      </p>
      {data?.running && !!data.total && (
        <Progress
          className="mb-2"
          value={Math.round((data.done / Math.max(data.total, 1)) * 100)}
        />
      )}
      {!data?.running && !!data?.with_image && (
        // How much of the library's artwork is already on disk.
        <Progress
          className="mb-2"
          value={Math.round((data.on_disk / Math.max(data.with_image, 1)) * 100)}
        />
      )}
      {!data?.running && data?.message && (
        <p className="mb-2 text-sm text-muted-foreground">{data.message}</p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {data?.running ? (
          <Button variant="outline" onClick={stop}>Stop</Button>
        ) : (
          <>
            <Button variant="outline" disabled={busy} onClick={() => warm(false)}>
              Download missing artwork
            </Button>
            <Button variant="outline" disabled={busy} onClick={() => warm(true)}>
              Re-fetch everything
            </Button>
          </>
        )}
      </div>
      <Hint
        more={
          <>
            Pages show a thumbnail per artist, and anything not already saved is
            downloaded while the page waits for it. This fetches them all ahead of time
            and keeps them, and finds a sleeve for artists Last.fm has no photo of.
          </>
        }
      >
        Fetch every artist picture ahead of time and keep it.
      </Hint>
    </Section>
  );
}

// What a restore does with the ticked sections (app/routes/backup.py): artists
// and settings are replaced, lists and artwork are added to.
function importWarning(sections: Set<string>): string {
  const replaced = ["artists", "settings"].filter((v) => sections.has(v));
  return [
    replaced.length ? `This replaces your ${replaced.join(" and ")}.` : "",
    sections.has("artwork") ? "The backup's artwork is added to yours." : "",
    sections.has("lists") ? "The backup's Wanted list and other lists are added to yours." : "Your Wanted list stays.",
  ].filter(Boolean).join(" ");
}

// The last database check, repair and snapshot.
function DatabaseHealthLine() {
  // Same query as the About pane, so the page asks once.
  const { data } = useQuery({
    queryKey: ["system"],
    meta: { quietErrors: true },
    queryFn: () => api.system(),
    refetchInterval: 30_000,
  });
  const health = data?.database_health;
  if (!health) return null;
  const snapshot = health.last_snapshot ? fmtAgo(health.last_snapshot) : "none yet";
  return (
    <>
      {health.damaged.length > 0 ? (
        <Alert variant="destructive" className="mt-2">
          <AlertDescription>
            The database is damaged: {health.damaged.join(", ")}. Snapshots are in {health.backup_dir}.
          </AlertDescription>
        </Alert>
      ) : (
        <p className="mt-2 text-muted-foreground">
          {health.checked_at
            ? `Database: healthy, last checked ${fmtAgo(health.checked_at)}, last snapshot ${snapshot}.`
            : "Database: not checked yet."}
        </p>
      )}
      {health.repaired.length > 0 && (
        <p className="mt-2 text-muted-foreground">
          Repaired at startup: {health.repaired.join(", ")}. A copy of the damaged database is in {health.backup_dir}.
        </p>
      )}
      {health.snapshot_error && (
        <Alert variant="destructive" className="mt-2">
          <AlertDescription>Last snapshot failed: {health.snapshot_error}.</AlertDescription>
        </Alert>
      )}
    </>
  );
}

// Stored data, the calendar link, backups, and what's running.
export function SystemSection({ get, set }: Pick<SettingsProps, "get" | "set">) {
  const [cacheStats, setCacheStats] = useState("Measuring stored data...");
  const [staleBytes, setStaleBytes] = useState(0);
  const [purgeResult, setPurgeResult] = useState("");
  const [compactResult, setCompactResult] = useState("");
  const [calendarUrl, setCalendarUrl] = useState("");
  const [calendarResult, setCalendarResult] = useState("");
  const calendarRef = useRef<HTMLInputElement>(null);
  const [backupSections, setBackupSections] = useState(new Set(["settings", "artists", "lists", "artwork"]));
  const [importSections, setImportSections] = useState(new Set(["settings", "artists", "lists", "artwork"]));
  const [importResult, setImportResult] = useState("");
  const [noSecrets, setNoSecrets] = useState(false);
  const [backupError, setBackupError] = useState("");
  const { guard, dialog } = useConfirmPassword();
  const fileRef = useRef<HTMLInputElement>(null);
  const { confirm, confirmDialog } = useConfirm();
  // Which of the slow requests is running.
  const [running, setRunning] = useState(new Set<string>());
  const mark = (name: string, on: boolean) =>
    setRunning((prev) => {
      const next = new Set(prev);
      if (on) next.add(name); else next.delete(name);
      return next;
    });

  function loadCacheStats() {
    api
      .cacheStats()
      .then((s: any) => {
        setStaleBytes(s.stale_bytes || 0);
        setCacheStats(
          `${fmtBytes(s.total_bytes)} stored · ${fmtBytes(s.stale_bytes)} of it belongs to artists you no longer follow (${s.stale_json_entries} records, ${s.stale_art_files} images).`,
        );
      })
      .catch(() => setCacheStats("Could not measure stored data."));
  }

  useEffect(() => {
    loadCacheStats();
    api.calendarUrl().then((r) => setCalendarUrl(r.url)).catch(() => {});
  }, []);

  function purge() {
    confirm({
      title: "Delete unfollowed artists' data?",
      description: "Stored data for artists you no longer follow is deleted. Everything for artists you follow or have ignored is kept.",
      action: "Delete data",
      destructive: true,
      run: () => {
        mark("purge", true);
        setPurgeResult("Purging...");
        return api.cachePurge().then((r: any) => {
          setPurgeResult(`Freed ${fmtBytes(r.freed_bytes)} (${r.art_files_removed} images, ${r.json_entries_removed} records).`);
          loadCacheStats();
        }).catch((err) => {
          setPurgeResult("");
          toastError(err, "Couldn't delete the data");
        }).finally(() => mark("purge", false));
      },
    });
  }

  function resetCalendar() {
    confirm({
      title: "Reset the calendar link?",
      description: "A new calendar link is issued. Calendars subscribed to the current link stop updating.",
      action: "Reset link",
      destructive: true,
      run: () => {
        mark("calendar", true);
        return api.calendarReset().then((r) => {
          setCalendarUrl(r.url);
          setCalendarResult("New link issued.");
          setTimeout(() => setCalendarResult(""), 4000);
        }).catch((err) => toastError(err, "Couldn't reset the link"))
          .finally(() => mark("calendar", false));
      },
    });
  }

  function restartSetup() {
    mark("setup", true);
    authCall("/api/setup/restart").then(
      () => window.location.assign("/setup"),
      (err) => {
        toastError(err, "Couldn't start the setup again");
        mark("setup", false);
      },
    );
  }

  function compactDb() {
    setCompactResult("Compacting...");
    mark("compact", true);
    api
      .dbCompact()
      .then((r) =>
        setCompactResult(
          r.freed_bytes
            ? `Freed ${fmtBytes(r.freed_bytes)}; database is now ${fmtBytes(r.size_bytes)}.`
            : `Nothing to reclaim; database is ${fmtBytes(r.size_bytes)}.`,
        ),
      )
      .catch((err) => {
        setCompactResult("");
        toastError(err, "Couldn't compact the database");
      })
      .finally(() => mark("compact", false));
  }

  function downloadBackup() {
    const sections = Array.from(backupSections);
    if (!sections.length) return;
    const url = "/api/backup?sections=" + encodeURIComponent(sections.join(",")) + (noSecrets ? "&secrets=0" : "");
    setBackupError("");
    // Ask first: a refusal on the download itself would replace the page.
    guard(async () => {
      await authCall(url + "&check=1", "GET");
      window.location.href = url;
    }).catch((err) => setBackupError(err instanceof Error ? err.message : "Backup failed."));
  }

  function doImport() {
    const file = fileRef.current?.files?.[0];
    if (!file) { setImportResult("Choose a backup file first."); return; }
    const sections = Array.from(importSections);
    if (!sections.length) { setImportResult("Pick at least one section."); return; }
    setImportResult("");
    const replaces = sections.includes("artists") || sections.includes("settings");
    confirm({
      title: `Import ${file.name}?`,
      description: importWarning(importSections),
      action: replaces ? "Import and replace" : "Import",
      destructive: replaces,
      run: () => runImport(file, sections),
    });
  }

  function runImport(file: File, sections: string[]) {
    mark("import", true);
    setImportResult("Importing...");
    const fd = new FormData();
    fd.append("file", file);
    fd.append("sections", sections.join(","));
    return fetch("/api/import", { method: "POST", body: fd })
      .then(async (res) => {
        const r = await res.json().catch(() => ({}));
        if (!res.ok || r.error) throw new Error(r.error || `The server could not do that (${res.status}).`);
        return r;
      })
      .then((r) => {
        const c = r.imported || {};
        const parts: string[] = [];
        if ("settings" in c) parts.push(c.settings + " settings");
        if ("artists" in c) parts.push(c.artists + " artists");
        if ("releases" in c) parts.push(c.releases + " releases");
        if ("lists" in c) {
          const l = c.lists as Record<string, number>;
          const n = Object.values(l).reduce((a, b) => a + b, 0);
          parts.push(`${n} list entries${l.wishlist ? ` (${l.wishlist} wanted)` : ""}`);
        }
        if ("artwork" in c) parts.push(c.artwork + " artwork files");
        const summary = `Imported ${parts.join(", ") || "nothing"}.`;
        const warnings: string[] = r.warnings || [];
        // Leave warnings on screen rather than reloading them away.
        if (warnings.length) {
          setImportResult(`${summary} ${warnings.join(" ")} Reload the page to see the restored data.`);
          return;
        }
        setImportResult(`${summary} Reloading...`);
        setTimeout(() => window.location.reload(), 1000);
      })
      .catch((err) => {
        setImportResult("");
        toastError(err, "Couldn't import the backup");
      })
      .finally(() => mark("import", false));
  }

  function toggleSet(setter: typeof setBackupSections, value: string, checked: boolean) {
    setter((prev) => {
      const next = new Set(prev);
      if (checked) next.add(value); else next.delete(value);
      return next;
    });
  }

  return (
    <>
      <Section>
        <Legend>Stored data</Legend>
        <SubHeading first note="What the app keeps on disk, and for how long.">
          What to keep
        </SubHeading>
        <div className="mt-3">
          <Toggle checked={get("cache_images") !== "false"} onChange={(c) => set("cache_images", c ? "true" : "false")}>Keep images on disk</Toggle>
          <Hint
            more={
              <>
                Album art and artist pictures are saved under the data folder and stay
                there: instant to load, available offline, and unaffected by a restart.
                Turning this off makes every page fetch them from the internet again.
              </>
            }
          >
            Saves album art and artist pictures so pages load them instantly.
          </Hint>
        </div>
        <div className="mt-3">
          <Toggle checked={get("purge_cache_on_unfollow") !== "false"} onChange={(c) => set("purge_cache_on_unfollow", c ? "true" : "false")}>
            Delete an artist's data when you unfollow them
          </Toggle>
          <Hint>
            Removes their discography, album details, tracked releases and pictures as
            soon as you unfollow. Artists you ignore keep everything, so their page
            still opens instantly.
          </Hint>
        </div>
        <SubHeading note="0 means forever, which is usually what you want.">
          How long scraped answers last
        </SubHeading>
        <Label htmlFor="store_keep_days">Keep scraped data for (days)</Label>
        <Input id="store_keep_days" type="number" min={0} step={1}
               value={get("store_keep_days")}
               onChange={(e) => set("store_keep_days", e.target.value)} />
        <Hint
          more={
            <>
              How long anything read from MusicBrainz, Last.fm, iTunes or Deezer
              stays usable: discographies, tracklists, covers, bios, top tracks,
              similar artists, previews. <strong>0 means forever</strong>, which is the
              point of storing it - the more you browse, the less the app goes online
              and the faster pages open. New releases are still found either way: the
              refresh cycle re-reads a followed artist on its own interval.
            </>
          }
        >
          How long anything read from MusicBrainz, Last.fm, iTunes or Deezer stays usable.
        </Hint>

        <Label htmlFor="store_miss_days">Retry a dead end after (days)</Label>
        <Input id="store_miss_days" type="number" min={0} step={1}
               value={get("store_miss_days")}
               onChange={(e) => set("store_miss_days", e.target.value)} />
        <Hint
          more={
            <>
              "Nothing found" is stored too, so the same fruitless lookup isn't repeated
              all week - but for less time than a hit, since a release nobody had
              indexed yet may turn up. 0 remembers a dead end forever.
            </>
          }
        >
          How long "nothing found" is remembered before looking again.
        </Hint>

        <Label htmlFor="store_marker_days">Re-check library track matches after (days)</Label>
        <Input id="store_marker_days" type="number" min={0} step={1}
               value={get("store_marker_days")}
               onChange={(e) => set("store_marker_days", e.target.value)} />
        <Hint
          more={
            <>
              Shorter notices deleted music sooner; pressing play always looks again
              for real, so a stale yes costs nothing.
            </>
          }
        >
          How long "this server has that track" is trusted, which drives the play
          buttons and the unique tags.
        </Hint>

        <Label htmlFor="store_scrobble_hours">Re-read your scrobbles after (hours)</Label>
        <Input id="store_scrobble_hours" type="number" min={0} step={1}
               value={get("store_scrobble_hours")}
               onChange={(e) => set("store_scrobble_hours", e.target.value)} />
        <Hint>Your own Last.fm listening on the Discover page - the one thing here that changes hourly.</Hint>

        <SubHeading note="Reclaiming space, once you've decided what to drop.">
          Clearing up
        </SubHeading>
        <p className="mt-2 mb-2 text-muted-foreground">{cacheStats}</p>
        <div className="flex items-center gap-2">
          <Button variant="outline" onClick={purge} disabled={!staleBytes || running.has("purge")}>Delete unfollowed artists' data</Button>
          <span className="text-muted-foreground">{purgeResult}</span>
        </div>
        <div className="mt-2 flex items-center gap-2">
          <Button variant="outline" onClick={compactDb} disabled={running.has("compact")}>Compact database</Button>
          <span className="text-muted-foreground">{compactResult}</span>
        </div>
        <Hint>Rewrites the database file to give back space left by anything deleted.</Hint>

        <SubHeading note="A dated copy of the database is written once a day.">
          Database health
        </SubHeading>
        <DatabaseHealthLine />
        <Label htmlFor="db_snapshots_keep">Daily snapshots to keep</Label>
        <Input id="db_snapshots_keep" type="number" min={0} step={1}
               value={get("db_snapshots_keep")}
               onChange={(e) => set("db_snapshots_keep", e.target.value)} />
        <Hint>0 turns snapshots off.</Hint>
      </Section>

      {/* Its own card: a background pass with its own progress, not a
          setting about stored data. */}
      <ArtworkSection />

      <Section>
        <Legend>Release calendar</Legend>
        <Hint>
          Subscribe to this URL in any calendar app to see upcoming releases for
          the artists you follow. Anyone with the link can read it, so reset it if
          it leaks.
        </Hint>
        <Label htmlFor="calendar_url">Calendar address</Label>
        <div className="flex flex-wrap items-center gap-2">
          <Input id="calendar_url" ref={calendarRef} readOnly value={calendarUrl} onFocus={(e) => e.currentTarget.select()}
                 className="min-w-0 basis-72 flex-1 font-mono text-xs" />
          <Button variant="outline" aria-label="Copy calendar address" disabled={!calendarUrl}
            onClick={() => void copyWithToast(calendarUrl, calendarRef.current)}>Copy</Button>
          <Button variant="outline" onClick={resetCalendar} disabled={running.has("calendar")}>Reset link</Button>
          <span className="text-muted-foreground">{calendarResult}</span>
        </div>
      </Section>

      <Section>
        <Legend>Backup &amp; restore</Legend>
        <Hint>A backup is a ZIP file. Choose what to include (default: everything).</Hint>
        <div className="flex flex-wrap gap-4">
          {[["settings", "Settings"], ["artists", "Artist information"], ["lists", "Lists (Wanted, ignores, not interested, matches)"], ["artwork", "Artwork"]].map(([v, l]) => (
            <Check key={v} checked={backupSections.has(v)} onChange={(c) => toggleSet(setBackupSections, v, c)}>{l}</Check>
          ))}
        </div>
        {backupSections.has("settings") && (
          <div className="mt-3">
            {!noSecrets && (
              <p className="mb-2 text-sm">This file contains your saved passwords and tokens. Keep it somewhere private.</p>
            )}
            <Toggle checked={noSecrets} onChange={setNoSecrets}>Leave out passwords and tokens</Toggle>
          </div>
        )}
        <div className="my-3">
          <Button variant="outline" onClick={downloadBackup}>Download backup</Button>
          {backupError && <p role="alert" className="mt-2 text-sm text-destructive">{backupError}</p>}
        </div>
        {dialog}

        <Label htmlFor="backup-file">Restore from a backup file</Label>
        <div className="mt-1"><input ref={fileRef} id="backup-file" type="file" accept=".zip,application/zip,application/json,.json" /></div>
        <div className="mt-2 flex flex-wrap gap-4">
          {[["settings", "Settings"], ["artists", "Artist information"], ["lists", "Lists (Wanted, ignores, not interested, matches)"], ["artwork", "Artwork"]].map(([v, l]) => (
            <Check key={v} checked={importSections.has(v)} onChange={(c) => toggleSet(setImportSections, v, c)}>{l}</Check>
          ))}
        </div>
        <div className="mt-3 flex items-center gap-2">
          <Button variant="outline" onClick={doImport} disabled={running.has("import")}>Import &amp; replace</Button>
          <span className="text-muted-foreground">{importResult}</span>
        </div>
        <Hint>Only the ticked sections that exist in the file are restored. Older JSON backups still work.</Hint>
      </Section>

      <Section>
        <Legend>Setup</Legend>
        <Hint>Walk through the library, Last.fm and optional services again. Your account and data stay as they are.</Hint>
        <Button variant="outline" onClick={restartSetup} disabled={running.has("setup")}>
          {running.has("setup") ? "Starting..." : "Run setup again"}
        </Button>
      </Section>

      {confirmDialog}

      <GroupHeading>About</GroupHeading>
      <Nested>
        <About />
      </Nested>
    </>
  );
}
