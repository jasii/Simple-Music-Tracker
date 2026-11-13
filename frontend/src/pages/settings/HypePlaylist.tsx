import { useQuery } from "@tanstack/react-query";
import { api } from "../../api";
import { Input } from "../../components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../../components/ui/select";
import { Skeleton } from "../../components/ui/skeleton";
import { timeAgo } from "../../lib/format";
import { Hint, Label, Legend, Section, SubHeading, Toggle } from "./shared";
import type { SettingsProps } from "./shared";

// The playlist built from the release calendar: how far ahead it looks, and
// whether it rebuilds itself. Its own card because it spans two things --
// what's coming, and what your library already holds.
export function HypePlaylist({ get, set }: Pick<SettingsProps, "get" | "set">) {
  const { data } = useQuery({
    queryKey: ["hypePlaylist"],
    queryFn: () => api.hypePlaylistState(),
    staleTime: 60_000,
  });
  const schedule = data?.schedule;
  const weekly = get("hype_playlist_weekly") === "true";

  return (
    <Section>
      <Legend>Get Hyped playlist</Legend>
      {!data ? (
        <Skeleton className="mt-3 h-[8rem] w-full rounded-md" />
      ) : !data.available ? (
        <Hint>
          Needs a library that can hold a playlist. Navidrome can; set it up under
          Where your music lives above.
        </Hint>
      ) : (
        <>
          <Hint
            more={
              <>
                A playlist on {data.label} to get ready for what's coming: the songs you
                already have by the artists with a release due. Built from the Upcoming
                page, or on a schedule here. Rebuilding replaces it, so it never grows
                a second copy.
              </>
            }
          >
            A playlist of the songs you own by artists with a release coming up.
          </Hint>

          <Label htmlFor="hype_playlist_days">How far ahead to look</Label>
          <Select value={get("hype_playlist_days") || "7"}
                  onValueChange={(v) => set("hype_playlist_days", v)}>
            <SelectTrigger id="hype_playlist_days" className="w-auto"><SelectValue /></SelectTrigger>
            <SelectContent>
              {(schedule?.windows ?? []).map((w) => (
                <SelectItem key={w.days} value={String(w.days)}>{w.label}</SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Hint>
            A wider window means more artists, so a longer playlist: up to three
            songs each, sixty in total.
          </Hint>

          <SubHeading note="Or leave it off and build it by hand when you want it.">
            Rebuild it every week
          </SubHeading>
          <div className="mt-3">
            <Toggle
              checked={weekly}
              onChange={(c) => set("hype_playlist_weekly", c ? "true" : "false")}
            >
              Rebuild on a schedule
            </Toggle>
          </div>

          {weekly && (
            <div className="mt-3 flex flex-wrap items-end gap-3">
              <div>
                <Label htmlFor="hype_playlist_day">Day</Label>
                <Select value={get("hype_playlist_day") || "4"}
                        onValueChange={(v) => set("hype_playlist_day", v)}>
                  <SelectTrigger id="hype_playlist_day" className="w-auto"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {["Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
                      "Saturday", "Sunday"].map((name, i) => (
                      <SelectItem key={name} value={String(i)}>{name}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
              <div>
                <Label htmlFor="hype_playlist_time">Time</Label>
                <Input
                  id="hype_playlist_time"
                  type="time"
                  className="w-auto"
                  value={get("hype_playlist_time") || "08:00"}
                  onChange={(e) => set("hype_playlist_time", e.target.value)}
                />
              </div>
            </div>
          )}
          <Hint>
            {weekly && schedule?.next_run
              ? `Next rebuild: ${new Date(schedule.next_run).toLocaleString()}.`
              : "Friday suits it: that's when most records come out."}
            {schedule?.last_run ? ` Last built ${timeAgo(schedule.last_run)}.` : ""}
          </Hint>
        </>
      )}
    </Section>
  );
}
