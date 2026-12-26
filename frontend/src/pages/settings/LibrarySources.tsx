import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LuCopy } from "react-icons/lu";
import { useConfirm } from "../../components/ConfirmAction";
import { copyWithToast } from "../../lib/copy";
import { api } from "../../api";
import type { PluginInfo } from "../../types";
import { Button } from "../../components/ui/button";
import { Alert, AlertDescription } from "../../components/ui/alert";
import { ServiceIcon } from "../../components/ServiceIcon";
import { Hint, Legend, Nested, PluginFields, Section, Toggle, fmtAgo, pluginOn, usePluginTest } from "./shared";
import type { SettingsProps } from "./shared";
import { reason, toastError } from "../../lib/toastError";

// "· next in 4h" for a library on a schedule, nothing for one that only scans
// when asked.
function scheduleNote(p: PluginInfo): string {
  const hours = p.scan_interval_hours ?? 0;
  if (!hours) return "";
  if (!p.last_scanned) return " · scheduled";
  const left = Math.round(p.last_scanned + hours * 3600 - Date.now() / 1000);
  if (left <= 0) return " · due now";
  if (left < 3600) return ` · next in ${Math.max(1, Math.round(left / 60))}m`;
  if (left < 86400) return ` · next in ${Math.round(left / 3600)}h`;
  return ` · next in ${Math.round(left / 86400)}d`;
}

// A whole error, wrapping, with a way to copy it.
function ErrorRow({ text, what }: { text: string; what: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  return (
    <Alert variant="destructive" className="mt-2">
      <AlertDescription className="flex items-start gap-2">
        <span ref={ref} className="min-w-0 flex-1 [overflow-wrap:anywhere] whitespace-pre-wrap">{text}</span>
        <Button type="button" size="icon-sm" variant="outline" aria-label={`Copy ${what}`}
          onClick={() => void copyWithToast(text, ref.current)}>
          <LuCopy />
        </Button>
      </AlertDescription>
    </Alert>
  );
}

// The libraries that tell the app which albums you already own.
export function LibrarySources({ get, set, flush }: SettingsProps) {
  const qc = useQueryClient();
  const { results: testResult, test: onTest } = usePluginTest(flush);
  const [scanResults, setScanResults] = useState<Record<string, string>>({});

  // Kick a scan for one library plugin. Persists config first (so the scan uses
  // values just typed), then the query below polls progress until done.
  function onScan(key: string, quick: boolean, confirmRemovals = false) {
    setScanResults((p) => ({ ...p, [key]: "Starting..." }));
    flush()
      .then(() => api.libraryScan(key, quick, confirmRemovals))
      .then((r) => {
        const message = r.state === "queued"
            ? `Queued behind ${r.position} scan${r.position === 1 ? "" : "s"}.`
            : r.state === "duplicate"
              ? "Already running or queued."
              : "Scan started.";
        setScanResults((p) => ({ ...p, [key]: message }));
        qc.invalidateQueries({ queryKey: ["scanQueue"] });
        qc.invalidateQueries({ queryKey: ["plugins", "library"] });
      })
      .catch((err) => setScanResults((p) => ({ ...p, [key]: `Scan failed to start. ${reason(err)}` })));
  }

  // Library metadata + live scan state via TanStack Query; poll while scanning.
  const { data, isLoading, isError } = useQuery({
    queryKey: ["plugins", "library"],
    meta: { quietErrors: true }, // shows its own error
    queryFn: () => api.plugins("library"),
    staleTime: 30_000,
    refetchInterval: (query) =>
      query.state.data?.plugins?.some((p) => p.scanning || p.state === "queued")
        ? 2000
        : false,
  });
  // Only one scan runs at a time; this is the shared queue behind them all.
  const { data: queue } = useQuery({
    queryKey: ["scanQueue"],
    queryFn: () => api.scanQueue(),
    refetchInterval: (query) =>
      query.state.data?.running || query.state.data?.queue.length ? 2000 : false,
  });
  function cancelScan(key: string) {
    api.libraryScanCancel(key).catch((err) => toastError(err, "Couldn't cancel the scan")).finally(() => {
      qc.invalidateQueries({ queryKey: ["scanQueue"] });
      qc.invalidateQueries({ queryKey: ["plugins", "library"] });
    });
  }
  function cancelEverything() {
    api.scanQueueCancel().catch((err) => toastError(err, "Couldn't cancel the scans")).finally(() => {
      qc.invalidateQueries({ queryKey: ["scanQueue"] });
      qc.invalidateQueries({ queryKey: ["plugins", "library"] });
    });
  }
  const { confirm, confirmDialog } = useConfirm();
  const removeAnyway = (p: PluginInfo) =>
    confirm({
      title: `Remove them from ${p.label}?`,
      description: "A full scan runs again, and albums it no longer finds are removed from your library in this app. Your files are not touched.",
      action: "Remove them",
      destructive: true,
      run: () => onScan(p.key, false, true),
    });
  const libraries = data?.plugins ?? [];
  const isOn = (p: PluginInfo) => pluginOn(p, get);
  const anyOn = libraries.some(isOn);

  return (
    <div>
      <h2 className="mb-1 text-lg font-semibold">Where your music lives</h2>
      <Hint
        more={
          <>
            Libraries tell the app which albums you already own (drives track counts and
            the "owned" badges). Enable any combination - a local folder, a music server,
            or none at all.
          </>
        }
      >
        Enable the folders and servers that hold your music.
      </Hint>
      {(queue?.running || (queue?.queue.length ?? 0) > 0) && (
        <Alert className="mb-3">
          <AlertDescription className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span>
              {queue?.current
                ? `Scanning ${queue.current.label}${queue.current.cancelling ? " (stopping)" : ""} · ${queue.current.elapsed ?? 0}s`
                : "Scan starting"}
            </span>
            {(queue?.queue.length ?? 0) > 0 && (
              <span className="text-muted-foreground">
                Waiting: {queue!.queue.map((j) => j.label).join(", ")}
              </span>
            )}
            <Button size="xs" variant="outline" onClick={cancelEverything}>Cancel all</Button>
          </AlertDescription>
        </Alert>
      )}

      {!isLoading && !isError && !anyOn && (
        <p className="mb-3 text-muted-foreground">No library enabled - the app runs without one. Turn one on below to track owned music.</p>
      )}

      {isLoading ? (
        <p className="text-muted-foreground">Loading libraries...</p>
      ) : isError ? (
        <p className="text-muted-foreground">Could not load libraries.</p>
      ) : (
        <Nested>
        {libraries.map((p) => {
          const on = isOn(p);
          const prog = (p.progress || {}) as Record<string, number | string | undefined>;
          const liveCounts = [
            prog.files_seen != null ? `${prog.files_seen} files` : null,
            prog.albums != null ? `${prog.albums} albums` : null,
            (prog.artists_found ?? prog.artists) != null
              ? `${prog.artists_found ?? prog.artists} artists`
              : null,
          ].filter(Boolean).join(", ");
          const queued = p.state === "queued";
          const busy = queued || !!p.scanning;
          // A full scan that stopped short of removing most of the library.
          const last = queue?.results?.[p.key];
          const warning = !busy && last?.status === "warning" ? last.message : "";
          const startError = scanResults[p.key]?.startsWith("Scan failed") ? scanResults[p.key]! : "";
          const scanError = busy ? "" : startError || (p.error && !warning ? `Error: ${p.error}` : "");
          const test = (p.has_test && testResult[p.key]) || "";
          const testFailed = /^(Failed|Check failed)/.test(test);
          const statusText = queued
            ? `Queued behind ${p.position} scan${p.position === 1 ? "" : "s"}...`
            : p.scanning
              ? `Scanning... ${liveCounts || prog.message || ""}`
              : (!startError && scanResults[p.key]) ||
                (p.last_scanned
                  ? `Last scanned: ${fmtAgo(p.last_scanned)} · ${p.artist_total ?? 0} artists · ${p.album_total ?? 0} albums${scheduleNote(p)}`
                  : `Never scanned.${scheduleNote(p)}`);
          return (
            <Section key={p.key}>
              <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between sm:gap-3">
                <div>
                  <Legend>
                    <span className="flex items-center gap-2">
                      <ServiceIcon name={p.icon} size={18} />
                      {p.label}
                    </span>
                  </Legend>
                  {p.description && (
                    <p className="mb-1 text-sm text-muted-foreground">{p.description}</p>
                  )}
                </div>
                <div className="flex min-w-0 flex-col gap-1 sm:shrink-0 sm:items-end">
                  <div className="flex flex-wrap items-center gap-2 sm:justify-end">
                    {p.has_test && (
                      <Button size="xs" variant="outline" onClick={() => onTest(p.kind, p.key)}>
                        Test
                      </Button>
                    )}
                    {on && (p.scanning || queued) ? (
                      <Button
                        size="xs"
                        variant="outline"
                        disabled={!!p.cancelling}
                        onClick={() => cancelScan(p.key)}
                      >
                        {p.cancelling ? "Stopping..." : queued ? "Cancel queued" : "Cancel"}
                      </Button>
                    ) : (
                      on && (
                        <Button size="xs" variant="outline" onClick={() => onScan(p.key, false)}>
                          Scan now
                        </Button>
                      )
                    )}
                    {on && p.supports_quick && !p.scanning && !queued && (
                      <Button size="xs" variant="outline" onClick={() => onScan(p.key, true)}>
                        Quick scan
                      </Button>
                    )}
                    {p.enabled_setting && (
                      <Toggle checked={on} onChange={(c) => set(p.enabled_setting!, c ? "true" : "false")}>
                        Enabled
                      </Toggle>
                    )}
                  </div>
                  {test && !testFailed && (
                    <p role="status" className="max-w-[22rem] text-sm [overflow-wrap:anywhere] text-muted-foreground sm:text-right">
                      {test}
                    </p>
                  )}
                  {on && (
                    <p className="max-w-[22rem] text-xs [overflow-wrap:anywhere] text-muted-foreground sm:text-right">
                      {statusText}
                    </p>
                  )}
                </div>
              </div>

              {testFailed && <ErrorRow text={test} what="test error" />}
              {on && scanError && <ErrorRow text={scanError} what="scan error" />}
              {on && warning && (
                <Alert className="mt-2">
                  <AlertDescription>
                    <p>{warning}</p>
                    {p.key === "filesystem" && (
                      <Button size="sm" variant="outline" className="mt-2" onClick={() => removeAnyway(p)}>
                        Remove them anyway
                      </Button>
                    )}
                  </AlertDescription>
                </Alert>
              )}

              {on && (
                <>
                  {/* The same renderer the other plugin cards use, so a
                      dropdown is a dropdown and a token stays masked. */}
                  <PluginFields fields={p.config_fields} get={get} set={set} />

                  {p.key === "filesystem" && (
                    <div className="mt-3">
                      <Toggle checked={get("prefer_album_artist") !== "false"} onChange={(c) => set("prefer_album_artist", c ? "true" : "false")}>
                        Use the album-artist tag (fall back to track artist)
                      </Toggle>
                      <Hint>When scanning, prefer each file's album artist over the per-track artist.</Hint>
                    </div>
                  )}
                </>
              )}
            </Section>
          );
        })}
        </Nested>
      )}
      {confirmDialog}
    </div>
  );
}
