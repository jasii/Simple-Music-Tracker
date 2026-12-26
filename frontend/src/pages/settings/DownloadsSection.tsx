import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { LuChevronDown, LuChevronUp } from "react-icons/lu";
import { api } from "../../api";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../../components/ui/select";
import {
  FoldedCard,
  Hint,
  Label,
  Legend,
  PluginList,
  Section,
  SubHeading,
  Toggle,
  usePluginTest,
} from "./shared";
import type { SettingsProps } from "./shared";
import { SearchLinksSection } from "./SearchLinks";

// An ordered, opt-in list: the chosen entries in priority order with move and
// remove controls, and whatever is left offered underneath. Used for the
// quality ladder and the download-client order -- both are "these, in this
// order, and nothing else".
function OrderedList({
  chosen,
  all,
  labels,
  onChange,
  emptyText,
}: {
  chosen: string[];
  all: string[];
  labels?: Record<string, string>;
  onChange: (next: string[]) => void;
  emptyText: string;
}) {
  const label = (key: string) => labels?.[key] ?? key;
  const rest = all.filter((item) => !chosen.includes(item));
  function move(index: number, by: number) {
    const next = [...chosen];
    const target = index + by;
    if (target < 0 || target >= next.length) return;
    [next[index], next[target]] = [next[target], next[index]];
    onChange(next);
  }
  return (
    <div className="mt-2">
      {chosen.length === 0 ? (
        <p className="text-sm text-muted-foreground">{emptyText}</p>
      ) : (
        <ol className="space-y-1">
          {chosen.map((item, i) => (
            <li key={item} className="flex items-center gap-2">
              <span className="w-6 text-right text-sm text-muted-foreground">{i + 1}.</span>
              <span className="flex-1">{label(item)}</span>
              <Button size="icon-xs" variant="ghost" className="max-sm:size-8" aria-label={`Move ${label(item)} up`}
                      disabled={i === 0} onClick={() => move(i, -1)}>
                <LuChevronUp />
              </Button>
              <Button size="icon-xs" variant="ghost" className="max-sm:size-8" aria-label={`Move ${label(item)} down`}
                      disabled={i === chosen.length - 1} onClick={() => move(i, 1)}>
                <LuChevronDown />
              </Button>
              <Button size="xs" variant="ghost" className="text-muted-foreground max-sm:h-8"
                      onClick={() => onChange(chosen.filter((x) => x !== item))}>
                Remove
              </Button>
            </li>
          ))}
        </ol>
      )}
      {rest.length > 0 && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <span className="text-sm text-muted-foreground">Add:</span>
          {rest.map((item) => (
            <Button key={item} size="xs" variant="outline" onClick={() => onChange([...chosen, item])}>
              {label(item)}
            </Button>
          ))}
        </div>
      )}
    </div>
  );
}

// Quality profile + automatic grabbing, then the clients that do the
// downloading. The ladder decides what a grab is allowed to take and in what
// order.
export function DownloadsSection({ get, set, flush }: SettingsProps) {
  const { results, test } = usePluginTest(flush);
  const { data: profile } = useQuery({
    queryKey: ["quality"],
    queryFn: () => api.quality(),
    staleTime: 60_000,
  });
  const { data: autograb, refetch: refetchAutograb } = useQuery({
    queryKey: ["autograbStatus"],
    queryFn: () => api.autograbStatus(),
    staleTime: 30_000,
  });
  const [runResult, setRunResult] = useState("");
  const [running, setRunning] = useState(false);

  const csv = (key: string, fallback: string[]) => {
    const raw = get(key);
    if (raw === undefined || raw === "") return fallback;
    return raw.split(",").map((v) => v.trim()).filter(Boolean);
  };
  const qualities = csv("quality_order", profile?.quality_order ?? []);
  const clientLabels = Object.fromEntries((profile?.clients ?? []).map((c) => [c.key, c.label]));
  // A stored order can still name a client that no longer exists.
  const clientOrder = csv("downloader_priority", profile?.client_order ?? [])
    .filter((key) => key in clientLabels);

  function runNow() {
    setRunning(true);
    setRunResult("Looking for releases to grab...");
    api
      .autograbRun()
      .then((r) => {
        if (r.running) {
          setRunResult("A grab pass is already running.");
          return;
        }
        const skipped = r.skipped ? `, ${r.skipped} already had` : "";
        setRunResult(`Checked ${r.checked}, sent ${r.sent}${skipped}, failed ${r.failed}.`);
        refetchAutograb();
      })
      .catch(() => setRunResult("Run failed."))
      .finally(() => setRunning(false));
  }

  return (
    <>
      <Section>
        <Legend>What a grab may take</Legend>
        <SubHeading first note="Best first. Anything left off is never downloaded.">
          Quality
        </SubHeading>
        <Hint>Leaving MP3 V2 off means a V2 rip is simply skipped.</Hint>
        <OrderedList
          chosen={qualities}
          all={profile?.qualities ?? []}
          onChange={(next) => set("quality_order", next.join(","))}
          emptyText="Nothing accepted yet - add at least one quality."
        />

        <SubHeading note="First client that finds the release wins.">
          Download client
        </SubHeading>
        <OrderedList
          chosen={clientOrder}
          all={(profile?.clients ?? []).map((c) => c.key)}
          labels={clientLabels}
          onChange={(next) => set("downloader_priority", next.join(","))}
          emptyText="No explicit order - clients are tried as they're registered."
        />
      </Section>

      <Section>
        <Legend>Duplicate protection</Legend>
        <Hint
          more={
            <>
              Artist and album names are compared loosely, so "Bonnie 'Prince' Billy"
              and "Bonnie “Prince” Billy" count as the same artist.
            </>
          }
        >
          Checked before anything is sent: what the library already owns, and what
          the download client is already holding.
        </Hint>
        <Toggle checked={get("skip_in_client") !== "false"}
                onChange={(c) => set("skip_in_client", c ? "true" : "false")}>
          Skip releases the download client already has
        </Toggle>
        <Hint>Catches the gap between "still downloading" and "scanned into the library".</Hint>
      </Section>

      <Section>
        <Legend>Automatic grabbing</Legend>
        <Toggle checked={get("autograb_enabled") === "true"}
                onChange={(c) => set("autograb_enabled", c ? "true" : "false")}>
          Grab new releases automatically
        </Toggle>
        <Hint>
          Runs on a schedule and right after a refresh finds something, using the
          quality ladder above. Releases you already have are left alone.
        </Hint>

        <Label htmlFor="autograb_scope">Which artists</Label>
        <Select value={get("autograb_scope") || "notify"} onValueChange={(v) => set("autograb_scope", v)}>
          <SelectTrigger id="autograb_scope" className="w-auto"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="notify">Only artists set to Notify</SelectItem>
            <SelectItem value="following">Every followed artist</SelectItem>
          </SelectContent>
        </Select>
        <Hint>Release types follow each artist's own monitor settings.</Hint>

        <Label htmlFor="autograb_max_age_days">Only releases from the last (days)</Label>
        <Input id="autograb_max_age_days" type="number" min={1} step={1}
               value={get("autograb_max_age_days")}
               onChange={(e) => set("autograb_max_age_days", e.target.value)} />
        <Hint>Keeps switching this on from trying to fetch a decade of back catalogue.</Hint>

        <Label htmlFor="autograb_batch">Most releases per run</Label>
        <Input id="autograb_batch" type="number" min={1} step={1}
               value={get("autograb_batch")}
               onChange={(e) => set("autograb_batch", e.target.value)} />

        <Label htmlFor="autograb_interval_minutes">Check every (minutes)</Label>
        <Input id="autograb_interval_minutes" type="number" min={5} step={5}
               value={get("autograb_interval_minutes")}
               onChange={(e) => set("autograb_interval_minutes", e.target.value)} />

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <Button variant="outline" disabled={running} onClick={runNow}>Run now</Button>
          <span className="text-muted-foreground">
            {runResult || (autograb ? `${autograb.count} release${autograb.count === 1 ? "" : "s"} waiting` : "")}
          </span>
        </div>
        {(autograb?.pending?.length ?? 0) > 0 && (
          <ul className="mt-2 space-y-1 text-sm text-muted-foreground">
            {autograb!.pending.slice(0, 10).map((p) => (
              <li key={`${p.artist_id}-${p.title}`}>
                {p.artist} - {p.title}
                {p.release_date ? ` (${p.release_date})` : ""}
              </li>
            ))}
          </ul>
        )}
      </Section>

      <SearchLinksSection get={get} set={set} />

      <FoldedCard title="Set up the download clients">
        <PluginList
          kind="downloader"
          hint="What the Grab buttons on the Missing and album pages send a release to."
          more="The client searches for the release itself and downloads it."
          get={get}
          set={set}
          testResult={results}
          onTest={test}
        />
      </FoldedCard>
    </>
  );
}
