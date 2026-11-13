import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link as RouterLink } from "react-router-dom";
import { api } from "../api";
import { AlbumArt } from "../components/AlbumArt";
import type { UpcomingRelease } from "../types";
import { useNav } from "../nav";
import { Agenda, Calendar, ViewToggle } from "../components/RelView";
import { usePreviewPlayer } from "../components/PreviewPlayer";
import { ReleaseIcons, timeAgo } from "../lib/format";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "../components/ui/tooltip";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "../components/ui/dropdown-menu";
import { LuCheck, LuCircleAlert, LuCircleCheck, LuHistory, LuLoaderCircle, LuPause, LuPlay, LuRadio } from "react-icons/lu";
import { toast } from "sonner";
import { Label } from "../components/ui/label";
import { Switch } from "../components/ui/switch";
import { useRowPlayer, type PlayRow, type Starting } from "../lib/listPlay";
import { continueOn, setContinueOn } from "../lib/playPrefs";

const TYPES = [
  { value: "Album", label: "Albums" },
  { value: "EP", label: "EPs" },
  { value: "Single", label: "Singles" },
];

function albumHref(r: UpcomingRelease): string {
  const qs = new URLSearchParams({ artist: r.artist_name, title: r.title, from: "upcoming" });
  if (r.mbid) qs.set("mbid", r.mbid);
  if (r.normalized_date) qs.set("date", r.normalized_date);
  if (r.image_url) qs.set("img", r.image_url);
  return "/album?" + qs.toString();
}

/**
 * Build a playlist to get ready for the week's releases.
 *
 * None of the records on this page are out yet, so the playlist is made of
 * their artists' best-known songs -- the ones your own server already holds.
 * Only shown when a library that can take a playlist is set up.
 */
function HypeButtons() {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const { toggle } = usePreviewPlayer();
  const { data } = useQuery({
    queryKey: ["hypePlaylist"],
    queryFn: () => api.hypePlaylistState(),
    staleTime: 60_000,
  });
  if (!data?.available) return null;
  const state = data;

  // The choices stick: the menu shows what the weekly rebuild will use, so
  // changing one here changes both rather than being forgotten on close.
  async function choose(key: string, value: string) {
    await api.saveSettings({ [key]: value });
    qc.invalidateQueries({ queryKey: ["hypePlaylist"] });
    qc.invalidateQueries({ queryKey: ["settings"] });
  }

  async function build() {
    setBusy(true);
    try {
      const r = await api.buildHypePlaylist();
      if (r.error) {
        toast.error(r.error);
      } else if (r.playlist) {
        toast.success(r.message);
        qc.invalidateQueries({ queryKey: ["hypePlaylist"] });
      } else {
        // Nothing to put in it: say why rather than claiming success.
        toast.info(r.message);
      }
    } catch {
      toast.error(`Could not build the ${state.name} playlist.`);
    } finally {
      setBusy(false);
    }
  }

  // Straight into the app's own player: these are tracks the library holds,
  // so each one streams from there like anything else.
  function play() {
    const queue = state.tracks.map((t) => ({
      title: t.title,
      artist: t.artist,
      album: t.album,
      note: state.label,
      noteIcon: state.icon,
      src: null,
    }));
    if (!queue.length) {
      toast.info(`${state.name} is empty. Build it first.`);
      return;
    }
    toggle(queue, 0);
  }

  return (
    <div className="flex items-center gap-2">
      {/* The button opens its own settings rather than guessing: how many
          songs each artist gets, and how far ahead to look. */}
      <DropdownMenu modal={false}>
        <DropdownMenuTrigger asChild>
          <Button size="icon-sm" variant="outline" disabled={busy}
                  aria-label={`Build the ${state.name} playlist`}
                  title={`Build "${state.name}" on ${state.label}`}>
            {busy ? <LuLoaderCircle className="animate-spin" aria-hidden /> : <LuRadio aria-hidden />}
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="min-w-[15rem]">
          <DropdownMenuLabel className="text-sm text-foreground">
            {`"${state.name}" on ${state.label}`}
          </DropdownMenuLabel>
          <DropdownMenuLabel className="pt-0">
            {state.schedule.last_run
              ? `Last built ${timeAgo(state.schedule.last_run)}`
              : "Never built yet"}
            {state.schedule.next_run
              ? ` · next ${new Date(state.schedule.next_run).toLocaleString(undefined, {
                  weekday: "short", hour: "numeric", minute: "2-digit",
                })}`
              : ""}
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuLabel>Songs per artist</DropdownMenuLabel>
          <DropdownMenuRadioGroup
            value={String(state.schedule.per_artist)}
            onValueChange={(v) => choose("hype_playlist_per_artist", v)}
          >
            {state.schedule.per_artist_choices.map((n) => (
              <DropdownMenuRadioItem key={n} value={String(n)}
                                     onSelect={(e) => e.preventDefault()}>
                {n === 1 ? "1 song" : `${n} songs`}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
          <DropdownMenuSeparator />
          <DropdownMenuLabel>How far ahead</DropdownMenuLabel>
          <DropdownMenuRadioGroup
            value={String(state.schedule.days)}
            onValueChange={(v) => choose("hype_playlist_days", v)}
          >
            {state.schedule.windows.map((w) => (
              <DropdownMenuRadioItem key={w.days} value={String(w.days)}
                                     onSelect={(e) => e.preventDefault()}>
                {w.label}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => setTimeout(build, 0)} disabled={busy}>
            <LuRadio aria-hidden />
            {busy ? "Building..." : "Build it now"}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {state.tracks.length > 0 && (
        <Tooltip>
          <TooltipTrigger asChild>
            <Button size="icon-sm" variant="outline" onClick={play}
                    aria-label={`Play ${state.name}`}>
              <LuPlay aria-hidden />
            </Button>
          </TooltipTrigger>
          <TooltipContent>
            {`Play "${state.name}" (${state.tracks.length} tracks)`}
          </TooltipContent>
        </Tooltip>
      )}
    </div>
  );
}

// A release by two artists you follow ("Aesop Rock × Blockhead") arrives once
// per artist. Rows sharing a MusicBrainz release group (else title and date)
// show once, with the other artists alongside. The same artist's record listed
// twice (two release groups) shows once too.
type UpcomingRow = UpcomingRelease & { coArtists?: { id: number; name: string }[] };

function mergeShared(items: UpcomingRelease[]): UpcomingRow[] {
  const out: UpcomingRow[] = [];
  const seen = new Map<string, UpcomingRow>();
  for (const it of items) {
    // Either key finds it: MusicBrainz sometimes holds one record as two
    // release groups, which still share a title and a date.
    const keys = [it.mbid ? `mb:${it.mbid}` : "", `t:${it.title.toLowerCase()}|${it.normalized_date}`].filter(Boolean);
    const lead = keys.map((k) => seen.get(k)).find(Boolean);
    if (!lead) {
      const row: UpcomingRow = { ...it };
      keys.forEach((k) => seen.set(k, row));
      out.push(row);
    } else if (lead.artist_id !== it.artist_id && !lead.coArtists?.some((a) => a.id === it.artist_id)) {
      lead.coArtists = [...(lead.coArtists ?? []), { id: it.artist_id, name: it.artist_name }];
    }
  }
  return out;
}

function toPlayRow(r: UpcomingRelease): PlayRow {
  return {
    key: `upcoming:${r.artist_name.toLowerCase()}|${r.title.toLowerCase()}`,
    artist: r.artist_name,
    album: r.title,
    mbid: r.mbid,
    artistId: r.artist_id,
    image: r.image_url,
    date: r.normalized_date,
  };
}

function AgendaRow({
  r,
  onPlay,
  starting,
  active,
  playing,
}: {
  r: UpcomingRow;
  onPlay: () => void;
  starting: Starting | null;
  active: boolean;
  playing: boolean;
}) {
  const playLabel = active && playing ? "Pause" : active ? "Resume" : "Play this release";
  return (
    <div
      className={
        "-mx-2 flex items-center gap-3 rounded-lg px-2 py-2.5 transition-colors" +
        (active ? " bg-primary/10 ring-1 ring-primary/40" : "")
      }
    >
      <div className="relative flex-none">
        <AlbumArt src={r.image_url} boxSize="150px" rounded="md" />
        {/* Not out yet, usually: this plays the artist's top tracks then. */}
        <Button
          size="icon-sm"
          variant={active ? "default" : "secondary"}
          aria-label={playLabel}
          title={playLabel}
          disabled={!!starting}
          onClick={onPlay}
          className="absolute right-1.5 bottom-1.5 rounded-full shadow-md"
        >
          {starting ? <LuLoaderCircle className="animate-spin" /> : active && playing ? <LuPause /> : <LuPlay />}
        </Button>
      </div>
      <div className="min-w-0 flex-1">
        <p className="font-semibold">
          <RouterLink to={albumHref(r)} className="hover:underline">{r.title}</RouterLink>
        </p>
        <div>
          <RouterLink to={`/artist/${r.artist_id}`} className="hover:underline">{r.artist_name}</RouterLink>
          {r.coArtists?.map((a) => (
            <span key={a.id}>
              {" × "}
              <RouterLink to={`/artist/${a.id}`} className="hover:underline">{a.name}</RouterLink>
            </span>
          ))}
        </div>
        <div className="mt-1.5 flex flex-wrap items-center gap-2">
          {r.primary_type && <Badge variant="outline">{r.primary_type}</Badge>}
          {/* Out already: did it reach the library? */}
          {r.owned === true && (
            <span className="inline-flex items-center gap-1 text-xs text-success">
              <LuCheck aria-hidden className="size-3.5" /> In your library
            </span>
          )}
          {r.owned === false && (
            <span className="inline-flex items-center gap-1 text-xs text-warning">
              <LuCircleAlert aria-hidden className="size-3.5" /> Not in your library
            </span>
          )}
        </div>
      </div>
      <div className="flex-none self-start">
        <ReleaseIcons artist={r.artist_name} album={r.title} mbid={r.mbid} />
      </div>
    </div>
  );
}

// Row in the selected-day list under the calendar: "Artist -- Title".
function CalEvent({ r }: { r: UpcomingRow }) {
  // Each artist and the record are their own links.
  const artists = [{ id: r.artist_id, name: r.artist_name }, ...(r.coArtists ?? [])];
  return (
    <span className="flex items-center gap-1.5 text-sm">
      <span className="min-w-0">
        {artists.map((a, i) => (
          <span key={a.id}>
            {i > 0 && " × "}
            <RouterLink to={`/artist/${a.id}`} className="hover:underline">{a.name}</RouterLink>
          </span>
        ))}
        {" - "}
        <RouterLink to={albumHref(r)} className="hover:underline">{r.title}</RouterLink>
      </span>
      {/* Out and in the library: the same mark the agenda rows carry. */}
      {r.owned && (
        <LuCircleCheck aria-label="In your library" className="size-4 shrink-0 text-success" />
      )}
    </span>
  );
}

export default function Upcoming() {
  const nav = useNav();
  // Past weeks: off by default; on, the feed reaches back this many weeks so
  // a record that came out (and maybe never turned up) is still in view.
  const [pastWeeks, setPastWeeks] = useState<number>(() => {
    try { return Number(localStorage.getItem("upcomingPastWeeks") || "0") || 0; } catch { return 0; }
  });
  function changePastWeeks(n: number) {
    setPastWeeks(n);
    try { localStorage.setItem("upcomingPastWeeks", String(n)); } catch {}
  }
  const from = useMemo(() => {
    if (!pastWeeks) return null;
    const d = new Date();
    d.setHours(0, 0, 0, 0);
    d.setDate(d.getDate() - d.getDay() - pastWeeks * 7);
    return d.toISOString().slice(0, 10);
  }, [pastWeeks]);
  const [view, setView] = useState<"agenda" | "calendar">(() => {
    try {
      return (localStorage.getItem("upcomingView") as "agenda" | "calendar") || "agenda";
    } catch {
      return "agenda";
    }
  });
  // The calendar reaches back as far as History (Settings > Discovery) keeps,
  // so earlier months can be browsed; the list uses the past-weeks choice.
  const rangeFrom = view === "calendar" ? "history" : from;
  const { data: items } = useQuery({
    // The plain key is the one the nav prefetches; a past range is its own.
    queryKey: rangeFrom ? ["upcomingReleases", rangeFrom] : ["upcomingReleases"],
    queryFn: () =>
      (rangeFrom
        ? api.upcomingRange(rangeFrom, new Date(Date.now() + 366 * 86400000).toISOString().slice(0, 10))
        : api.upcomingReleases()
      ).then((d) => d.releases || []),
  });
  const [hiddenTypes, setHiddenTypes] = useState<Set<string>>(() => {
    try {
      return new Set(JSON.parse(localStorage.getItem("upcomingHiddenTypes") || "[]"));
    } catch {
      return new Set();
    }
  });

  function toggleType(value: string, checked: boolean) {
    setHiddenTypes((prev) => {
      const next = new Set(prev);
      if (checked) next.delete(value); else next.add(value);
      try { localStorage.setItem("upcomingHiddenTypes", JSON.stringify(Array.from(next))); } catch {}
      return next;
    });
  }

  function changeView(v: "agenda" | "calendar") {
    setView(v);
    try { localStorage.setItem("upcomingView", v); } catch {}
  }

  const visible = useMemo(
    () => mergeShared(items || []).filter((r) => !r.primary_type || !hiddenTypes.has(r.primary_type)),
    [items, hiddenTypes],
  );
  const rowPlayer = useRowPlayer();
  const playRows = useMemo(() => visible.map(toPlayRow), [visible]);
  const [continueNext, setContinueNext] = useState<boolean>(continueOn);

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold">Upcoming Releases</h1>
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <div className="flex flex-wrap gap-2">
            {TYPES.map((t) => {
              const on = !hiddenTypes.has(t.value);
              return (
                <Button
                  key={t.value}
                  size="sm"
                  variant={on ? "secondary" : "outline"}
                  onClick={() => toggleType(t.value, !on)}
                >
                  {t.label}
                </Button>
              );
            })}
          </div>
          <HypeButtons />
          {view === "agenda" && (
            <div className="flex items-center gap-2">
              <Switch
                id="upcoming-continue"
                checked={continueNext}
                onCheckedChange={(v) => { setContinueNext(v); setContinueOn(v); }}
              />
              <Label htmlFor="upcoming-continue">Continue to next artist</Label>
            </div>
          )}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button size="sm" variant={pastWeeks ? "secondary" : "outline"} aria-label="Past weeks">
                <LuHistory />
                <span className="hidden sm:inline">{pastWeeks ? `Past ${pastWeeks} wk` : "Past weeks"}</span>
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-56">
              <DropdownMenuLabel>Show releases from</DropdownMenuLabel>
              <DropdownMenuRadioGroup value={String(pastWeeks)} onValueChange={(v) => changePastWeeks(Number(v))}>
                <DropdownMenuRadioItem value="0">This week on</DropdownMenuRadioItem>
                {[1, 2, 4, 8].map((n) => (
                  <DropdownMenuRadioItem key={n} value={String(n)}>
                    {n} week{n === 1 ? "" : "s"} back
                  </DropdownMenuRadioItem>
                ))}
              </DropdownMenuRadioGroup>
              <DropdownMenuSeparator />
              <div className="flex items-center gap-2 px-2 py-1.5 text-sm">
                <label htmlFor="upcoming-past-n" className="text-muted-foreground">Weeks back</label>
                <input
                  id="upcoming-past-n"
                  type="number"
                  inputMode="numeric"
                  min={0}
                  max={52}
                  value={pastWeeks || ""}
                  placeholder="0"
                  onKeyDown={(e) => e.stopPropagation()}
                  onChange={(e) => changePastWeeks(Math.max(0, Math.min(52, Math.floor(Number(e.target.value) || 0))))}
                  className="h-7 w-14 rounded-md border bg-transparent px-1.5 text-center tabular-nums [appearance:textfield] focus-visible:outline-2 focus-visible:outline-ring [&::-webkit-inner-spin-button]:appearance-none"
                />
              </div>
            </DropdownMenuContent>
          </DropdownMenu>
          <ViewToggle view={view} onChange={changeView} />
        </div>
      </div>
      {!nav.hide_page_descriptions && (
        <p className="mt-1 mb-3 text-muted-foreground">New and upcoming albums from artists you follow.</p>
      )}

      {/* Its own spacing: with page descriptions hidden there's no paragraph
          above to hold the view off the toolbar. */}
      <div className="mt-4">
      {!items ? (
        <p className="text-muted-foreground">Loading...</p>
      ) : view === "calendar" ? (
        <Calendar items={visible} itemDots={() => ["bg-brand"]} renderEvent={(r, k) => <CalEvent key={k} r={r} />} />
      ) : (
        <Agenda
          items={visible}
          renderItem={(r, k) => {
            const row = toPlayRow(r);
            return (
              <AgendaRow
                key={k}
                r={r}
                onPlay={() => rowPlayer.play(row, playRows)}
                starting={rowPlayer.starting?.key === row.key ? rowPlayer.starting : null}
                active={rowPlayer.activeKey === row.key}
                playing={rowPlayer.activeKey === row.key && rowPlayer.playing}
              />
            );
          }}
          emptyMsg="No upcoming releases from artists you follow."
        />
      )}
      </div>
    </div>
  );
}
