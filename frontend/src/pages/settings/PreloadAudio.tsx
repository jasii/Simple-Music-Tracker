import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../../api";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Progress } from "../../components/ui/progress";
import { Slider } from "../../components/ui/slider";
import { timeAgo } from "../../lib/format";
import { fmtBytes, Hint, Label, Legend, Section, Toggle } from "./shared";
import type { SettingsProps } from "./shared";
import { toastError } from "../../lib/toastError";

// The slider's far end: every song on the release (stored as 0).
const PER_RELEASE_ALL = 11;

// The background pre-load of this month's releases (app/prewarm.py): its
// switch, how often it runs, and a button to run it now.
export function PreloadAudio({ get, set }: Pick<SettingsProps, "get" | "set">) {
  const qc = useQueryClient();
  const { data } = useQuery({
    queryKey: ["prewarm"],
    queryFn: () => api.prewarmStatus(),
    refetchInterval: (query) => (query.state.data?.running ? 2000 : false),
  });
  const [busy, setBusy] = useState(false);
  function toggle() {
    setBusy(true);
    (data?.running ? api.prewarmStop() : api.prewarmStart())
      .then((state) => qc.setQueryData(["prewarm"], state))
      .catch((err) => toastError(err, "Couldn't change the pre-load"))
      .finally(() => setBusy(false));
  }
  const last = data?.last;
  const status = data?.running
    ? `Pre-loading ${data.done}/${data.total}${data.saved ? `, ${data.saved} saved` : ""}` +
      (data.current ? ` - ${data.current}` : "")
    : data?.message ||
      (last
        ? `Last run ${timeAgo(last.finished_at)}: ${last.playable} releases play their own tracks, ` +
          `${last.fallback} the artist's top tracks, ${last.silent} nothing yet` +
          (last.saved ? `; ${last.saved} new previews saved.` : ".")
        : "Not run yet.");
  const disk = data?.disk;
  const perRelease = Number(get("saved_audio_per_release")) || 0;
  return (
    <Section>
      <Legend>Pre-load audio</Legend>
      <Hint
        more={
          <>
            Looks up what every release from the start of this week to a month out
            plays from -- on Discover and on Upcoming -- so pressing play starts
            straight away. A record that isn't out yet gets the artist's top tracks
            instead, which is what Discover plays for it. The artists' genres come
            along for the Discover rows. While it runs, pages play only audio that's
            already been found and look nothing up themselves, so the two together
            stay inside every site's request limits.
          </>
        }
      >
        Finds playable audio for this month's releases ahead of time, so play starts straight away.
      </Hint>
      <Toggle
        checked={get("prewarm_audio_enabled") !== "false"}
        onChange={(c) => set("prewarm_audio_enabled", c ? "true" : "false")}
      >
        Pre-load in the background
      </Toggle>
      <Label htmlFor="prewarm_audio_hours">Run every (hours)</Label>
      <Input
        id="prewarm_audio_hours"
        type="number"
        min={1}
        step={1}
        value={get("prewarm_audio_hours")}
        onChange={(e) => set("prewarm_audio_hours", e.target.value)}
      />
      <Hint>Default 24. Releases already looked up are passed over, so a run after the first is quick.</Hint>
      <Toggle
        checked={get("save_preview_audio") !== "false"}
        onChange={(c) => set("save_preview_audio", c ? "true" : "false")}
      >
        Save the preview audio to disk
      </Toggle>
      <Hint
        more={
          <>
            Every sample the pre-load finds, and every one you play, is kept as a file named
            after the song (Artist / Artist - Title.mp3), so it plays after the catalogue's
            link has lapsed -- and the folder works in any music player.
          </>
        }
      >
        Keeps each preview as a file so it still plays after the catalogue's link lapses.
        {disk && (
          <>
            {" "}Now {disk.count.toLocaleString()} files, {fmtBytes(disk.bytes)}
            {disk.cap_bytes ? ` of ${fmtBytes(disk.cap_bytes)}` : ""}, in <code>{disk.dir}</code>.
          </>
        )}
      </Hint>
      <Label>Songs saved per release: {perRelease ? perRelease : "all"}</Label>
      <Slider
        aria-label="Songs saved per release"
        className="my-2 max-w-sm"
        min={1}
        max={PER_RELEASE_ALL}
        step={1}
        value={[perRelease || PER_RELEASE_ALL]}
        onValueChange={([n]) =>
          set("saved_audio_per_release", n >= PER_RELEASE_ALL ? "0" : String(n))
        }
      />
      <Hint>
        The songs KEXP aired or a blog posted come first, then Last.fm's most played. All the
        way right saves every song with a preview. Songs you play are always kept.
      </Hint>
      <Label htmlFor="saved_audio_cap_mb">Keep up to (MB)</Label>
      <Input
        id="saved_audio_cap_mb"
        type="number"
        min={0}
        step={100}
        value={get("saved_audio_cap_mb")}
        onChange={(e) => set("saved_audio_cap_mb", e.target.value)}
      />
      <Hint>
        Default 5000. Past it, the least recently played files go first. 0 keeps everything.
      </Hint>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="outline" disabled={busy} onClick={toggle}>
          {data?.running ? "Stop" : "Pre-load now"}
        </Button>
        <span className="text-sm text-muted-foreground">{status}</span>
      </div>
      {data?.running && data.total > 0 && (
        <Progress value={Math.round((data.done / data.total) * 100)} className="mt-3" />
      )}
      {!!data?.backing_off?.length && (
        <Hint>
          Asked to slow down, so left alone for now:{" "}
          {data.backing_off.map((b) => `${b.service} (${b.seconds}s)`).join(", ")}.
        </Hint>
      )}
    </Section>
  );
}
