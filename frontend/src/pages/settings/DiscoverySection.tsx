import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LuRotateCw } from "react-icons/lu";
import { api } from "../../api";
import type { PluginInfo } from "../../types";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { ServiceIcon } from "../../components/ServiceIcon";
import { Tooltip, TooltipContent, TooltipTrigger } from "../../components/ui/tooltip";
import {
  fmtAgo,
  FoldedCard,
  GroupHeading,
  Nested,
  Hint,
  Label,
  Legend,
  PluginFields,
  PluginList,
  Section,
  SubHeading,
  Toggle,
  pluginOn,
  usePluginTest,
} from "./shared";
import type { SettingsProps } from "./shared";
import { PreloadAudio } from "./PreloadAudio";
import { toastError } from "../../lib/toastError";

// Discover sources are listed by what they are, in this order.
const DISCOVERY_GROUP_ORDER = ["Release calendars", "Radio and blogs", "Critics and reviews"];
const DISCOVERY_GROUP_NOTES: Record<string, string> = {
  "Release calendars": "What's coming out, and what's just out.",
  "Radio and blogs": "What a station is playing and blogs are posting now.",
  "Critics and reviews": "Records the critics are reviewing, and the ones being announced.",
};

function groupDiscovery(plugins: PluginInfo[]): [string, PluginInfo[]][] {
  const groups = new Map<string, PluginInfo[]>();
  for (const name of DISCOVERY_GROUP_ORDER) groups.set(name, []);
  for (const p of plugins) {
    const name = p.group || DISCOVERY_GROUP_ORDER[0]!;
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name)!.push(p);
  }
  return Array.from(groups.entries()).filter(([, list]) => list.length > 0);
}

// Start/stop the bulk similar-artist scan (feeds Discover's Similar Artists
// tab). Lives with the Discover sources it feeds.
function SimilarScanSection() {
  const qc = useQueryClient();
  const { data: scan } = useQuery({
    queryKey: ["similarScan"],
    queryFn: () => api.similarScanStatus(),
    refetchInterval: (query) => (query.state.data?.running ? 2000 : false),
  });
  function toggle() {
    (scan?.running ? api.similarScanStop() : api.similarScanStart())
      .then(() => qc.invalidateQueries({ queryKey: ["similarScan"] }))
      .catch((err) => toastError(err, "Couldn't change the scan"));
  }
  return (
    <Section>
      <Legend>Similar artists</Legend>
      <Hint
        more={
          <>
            Walk the owned library and record who each artist sounds like, from Last.fm.
            Feeds the Similar Artists tab on Discover, and fills in passively as artist
            pages are browsed. Rate-limited, so a big library takes a while.
          </>
        }
      >
        Records who each artist in your library sounds like, for the Similar Artists tab.
      </Hint>
      <div className="flex items-center gap-3">
        <Button variant="outline" onClick={toggle}>
          {scan?.running ? "Stop scan" : "Scan whole library"}
        </Button>
        <span className="text-sm text-muted-foreground">
          {scan?.running
            ? `Scanning ${scan.done}/${scan.total}${scan.current ? ` - ${scan.current}` : ""} · ${scan.recorded} suggestions`
            : scan?.message}
        </span>
      </div>
    </Section>
  );
}

// The new-release sources on the Discover page, with scrape progress.
function DiscoverySources({ get, set, flush }: SettingsProps) {
  const { results: testResult, test: onTest } = usePluginTest(flush);
  // While any source is mid-scrape, poll so "last scraped" and the spinner
  // update on their own, then stop.
  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ["plugins", "discovery"],
    meta: { quietErrors: true }, // shows its own error
    queryFn: () => api.plugins("discovery"),
    staleTime: 60_000,
    refetchInterval: (query) =>
      query.state.data?.plugins?.some((p) => p.refreshing) ? 3000 : false,
  });
  const plugins = data?.plugins ?? [];

  function refresh(kind: string, key: string) {
    api.pluginRefresh(kind, key)
      .catch((err) => toastError(err, "Couldn't refresh that source"))
      .finally(() => refetch());
  }

  return (
    <div>
      <GroupHeading>Sources</GroupHeading>
      <Hint>New-release sources for the Discover page. Turn one off to stop scraping it.</Hint>
      <Nested>

      {isLoading ? (
        <p className="text-muted-foreground">Loading plugins...</p>
      ) : isError ? (
        <p className="text-muted-foreground">Could not load plugins.</p>
      ) : plugins.length === 0 ? (
        <p className="text-muted-foreground">No plugins available.</p>
      ) : (
        groupDiscovery(plugins).map(([group, list]) => (
          <div key={group}>
            <SubHeading note={DISCOVERY_GROUP_NOTES[group]}>{group}</SubHeading>
            <div className="mt-3" />
            {list.map((p) => {
              const on = pluginOn(p, get);
              return (
                <Section key={p.key}>
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0 flex-1 basis-40">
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
                    <div className="ml-auto flex max-w-full flex-col items-end gap-1">
                      <div className="flex items-center gap-3">
                        {p.has_test && (
                          <Button size="xs" variant="outline" onClick={() => onTest(p.kind, p.key)}>
                            Test
                          </Button>
                        )}
                        {p.refreshable && (
                          <Tooltip>
                            <TooltipTrigger asChild>
                              <Button
                                aria-label={`Refresh ${p.label}`}
                                size="icon-xs"
                                variant="outline"
                                disabled={!!p.refreshing}
                                onClick={() => refresh(p.kind, p.key)}
                              >
                                <LuRotateCw className={p.refreshing ? "animate-spin" : undefined} />
                              </Button>
                            </TooltipTrigger>
                            <TooltipContent>Refresh {p.label}</TooltipContent>
                          </Tooltip>
                        )}
                        {p.enabled_setting && (
                          <Toggle checked={on} onChange={(c) => set(p.enabled_setting!, c ? "true" : "false")}>
                            Enabled
                          </Toggle>
                        )}
                      </div>
                      {p.has_test && testResult[p.key] && (
                        <p className="text-right text-sm text-muted-foreground">{testResult[p.key]}</p>
                      )}
                      {p.refreshable && (
                        <p className="text-right text-xs text-muted-foreground">
                          {p.refreshing
                            ? "Scraping..."
                            : `Last scraped: ${fmtAgo(p.last_scraped)}`}
                          {p.error
                            ? ` · ${p.error}`
                            : p.item_count != null
                              ? ` · ${p.item_count} releases`
                              : ""}
                        </p>
                      )}
                    </div>
                  </div>

                  {on && <PluginFields fields={p.config_fields} get={get} set={set} />}
                </Section>
              );
            })}
          </div>
        ))
      )}
      </Nested>
    </div>
  );
}

// The Discover page: how its feed refreshes, the Wanted list, the
// audio pre-load, and the sources behind it.
export function DiscoverySection({ get, set, flush }: SettingsProps) {
  const { results, test } = usePluginTest(flush);
  return (
    <>
      <Section>
        <Legend>Discover feed</Legend>
        <Label htmlFor="discover_refresh_hours">Refresh interval (hours)</Label>
        <Input id="discover_refresh_hours" type="number" min={1} step={1} value={get("discover_refresh_hours")} onChange={(e) => set("discover_refresh_hours", e.target.value)} />
        <Hint>How often the Discover scrape refreshes in the background (default 24).</Hint>

        <Label htmlFor="discover_enrich_workers">Enrichment workers</Label>
        <Input id="discover_enrich_workers" type="number" min={1} max={16} step={1} value={get("discover_enrich_workers")} onChange={(e) => set("discover_enrich_workers", e.target.value)} />
        <Hint>Parallel threads fetching art/genres per release (default 8, max 16). Higher = faster Metacritic refresh.</Hint>

        <Label htmlFor="discover_history_months">History (months)</Label>
        <Input id="discover_history_months" type="number" min={0} step={1} value={get("discover_history_months")} onChange={(e) => set("discover_history_months", e.target.value)} />
        <Hint>Keep previously-found releases on the Discover page for this many months after their release date (default 3). 0 = only current and upcoming.</Hint>
      </Section>

      <Section>
        <Legend>Wanted</Legend>
        <Hint
          more={
            <>
              Albums on your Wanted list (the bookmark on Discover, or thumbs up in the player)
              are announced on their release day to every notifier with "Wanted release out
              today" ticked under Notifications.
            </>
          }
        >
          Wanted albums are announced on their release day.
        </Hint>
        <Toggle
          checked={get("wishlist_autograb") === "true"}
          onChange={(c) => set("wishlist_autograb", c ? "true" : "false")}
        >
          Also send each one to the download client on its release day
        </Toggle>
        <Hint>Uses the quality profile and download client set under Downloads.</Hint>
      </Section>

      <PreloadAudio get={get} set={set} />

      <DiscoverySources get={get} set={set} flush={flush} />

      <SimilarScanSection />

      {/* Only in play when a source gets blocked, and configured once. */}
      <FoldedCard title="Challenge solvers">
        <PluginList
          kind="solver"
          hint="Fetches pages for sources that block plain requests, so they keep working without a pasted cookie."
          more={
            <>
              Shared by whichever source gets blocked - today that's Album of the Year,
              which sits behind Cloudflare and refuses plain server-side fetches. A solver
              runs a real browser elsewhere, fetches the page and hands back the clearance
              cookie, so those sources keep working without you pasting a cookie every
              time one expires. Set it up once; the sources that need it just use it.
            </>
          }
          get={get}
          set={set}
          testResult={results}
          onTest={test}
        />
      </FoldedCard>
    </>
  );
}
