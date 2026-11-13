import { Input } from "../../components/ui/input";
import { Check, Hint, Label, Legend, Section, SubHeading, Toggle } from "./shared";
import type { SettingsProps } from "./shared";
import { HypePlaylist } from "./HypePlaylist";
import { LibrarySources } from "./LibrarySources";
import { MetadataGroup } from "./Metadata";

const MTYPES = [
  ["album", "Albums"],
  ["ep", "EPs"],
  ["single", "Singles"],
];

// Which artists are watched and how: refresh cadence, release types, what
// counts as owned, and the upcoming playlist.
export function MonitoringSection({ get, set }: SettingsProps) {
  const csvHas = (k: string, value: string) => (get(k) || "").split(",").includes(value);
  function toggleCsv(k: string, value: string, checked: boolean) {
    const cur = new Set((get(k) || "").split(",").filter(Boolean));
    if (checked) cur.add(value); else cur.delete(value);
    set(k, Array.from(cur).join(","));
  }

  return (
    <>
      <Section>
        <Legend>Artist monitoring</Legend>
        <SubHeading first note="How often the app looks for new releases.">
          Refreshing
        </SubHeading>
        <Label htmlFor="check_interval_hours">Refresh interval (hours)</Label>
        <Input id="check_interval_hours" type="number" min={0.25} step={0.25} value={get("check_interval_hours")} onChange={(e) => set("check_interval_hours", e.target.value)} />
        <Hint>How often followed artists are checked for new releases in the background (default 12).</Hint>

        <Label htmlFor="artist_refresh_timeout">Per-artist refresh timeout (seconds)</Label>
        <Input id="artist_refresh_timeout" type="number" min={30} step={30} value={get("artist_refresh_timeout")} onChange={(e) => set("artist_refresh_timeout", e.target.value)} />
        <Hint>Give up on a single artist's refresh after this long, so one slow artist can't stall the queue (default 180).</Hint>

        <SubHeading note="Applied to artists you follow from now on.">
          What to watch
        </SubHeading>
        <Label>Release types to monitor for newly followed artists</Label>
        <div className="mt-1 flex flex-wrap gap-4">
          {MTYPES.map(([v, l]) => (
            <Check key={v} checked={csvHas("default_monitor_types", v)} onChange={(c) => toggleCsv("default_monitor_types", v, c)}>{l}</Check>
          ))}
        </div>
        <Hint>Change per-artist on each artist's page. New follows start with this.</Hint>

        <Label>Auto-hide these categories on artist pages</Label>
        <div className="mt-1 flex flex-wrap gap-4">
          {MTYPES.map(([v, l]) => (
            <Check key={v} checked={csvHas("discography_autohide", v)} onChange={(c) => toggleCsv("discography_autohide", v, c)}>{l}</Check>
          ))}
        </div>
        <Hint>Collapsed by default when you open an artist; you can still expand them per page.</Hint>

        <SubHeading note="What counts as already having a record.">
          EPs and singles
        </SubHeading>
        <div className="mt-3">
          <Toggle
            checked={get("own_covered_releases") === "true"}
            onChange={(c) => set("own_covered_releases", c ? "true" : "false")}
          >
            Count an EP or single as owned when you already have every song
          </Toggle>
          <Hint
            more={
              <>
                A single is usually one album track with a new cover. With this on, a
                release whose every song the library already has -- wherever it keeps
                them -- stops counting as missing. Uses the same tracklists as the tag
                below.
              </>
            }
          >
            A release whose every song is already in the library stops counting as missing.
          </Hint>
        </div>

        <div className="mt-3">
          <Toggle
            checked={get("show_unique_tags") !== "false"}
            onChange={(c) => set("show_unique_tags", c ? "true" : "false")}
          >
            Tag EPs and singles with their unique song count
          </Toggle>
          <Hint
            more={
              <>
                Marks how many songs a release carries that your library hasn't got, so
                a single you effectively already own is obvious. Reads one tracklist per
                release in the background the first time you open an artist; off means
                those lookups never happen.
              </>
            }
          >
            Shows how many songs a release has that your library lacks.
          </Hint>
        </div>
      </Section>

      <HypePlaylist get={get} set={set} />
    </>
  );
}

// Where things come from: the libraries that say what you own, and the
// metadata sources and accounts that describe it. Split from Monitoring,
// which on its own was a 4,000px scroll.
export function SourcesSection({ get, set, flush }: SettingsProps) {
  return (
    <>
      <LibrarySources get={get} set={set} flush={flush} />
      <MetadataGroup get={get} set={set} flush={flush} />
    </>
  );
}
