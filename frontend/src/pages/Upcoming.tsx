import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link as RouterLink } from "react-router";
import { api } from "../api";
import { AlbumArt } from "../components/AlbumArt";
import type { UpcomingRelease } from "../types";
import { mergeShared, type UpcomingRow } from "../lib/upcoming";
import { isoDay, weekStart } from "../lib/weeks";
import { useNav } from "../nav";
import { PAST_ALL, PastWeeks, PastWeeksChoices } from "../components/PastWeeks";
import { PageState } from "../components/PageState";
import { Agenda, Calendar, ViewToggle } from "../components/RelView";
import { usePreviewPlayer } from "../components/PreviewPlayer";
import { ReleaseIcons, timeAgo, useReleaseLinks } from "../lib/format";
import { releaseDate } from "../lib/dates";
import { useDrawnRows } from "../lib/useDrawnRows";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "../components/ui/tooltip";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "../components/ui/dropdown-menu";
import { LuCheck, LuCircleAlert, LuCircleCheck, LuEllipsis, LuListFilter, LuListMusic, LuLoaderCircle, LuPause, LuPlay, LuRadio } from "react-icons/lu";
import { toast } from "sonner";
import { useRowPlayer, type PlayRow, type Starting } from "../lib/listPlay";
import { continueOn, setContinueOn } from "../lib/playPrefs";
import { toastError } from "../lib/toastError";

const TYPES = [
  { value: "Album", label: "Albums" },
  { value: "EP", label: "EPs" },
  { value: "Single", label: "Singles" },
];

function albumHref(r: UpcomingRelease): string {
  const qs = new URLSearchParams({ artist: r.artist_name, title: r.title, from: "upcoming" });
  if (r.mbid) qs.set("mbid", r.mbid);
  const date = releaseDate(r);
  if (date) qs.set("date", date);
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
    try {
      await api.saveSettings({ [key]: value });
    } catch (err) {
      return toastError(err, "Couldn't save that choice");
    }
    qc.invalidateQueries({ queryKey: ["hypePlaylist"] });
    qc.invalidateQueries({ queryKey: ["settings"] });
  }

  async function build() {
    setBusy(true);
    try {
      const r = await api.buildHypePlaylist();
      if (r.playlist) {
        toast.success(r.message);
        qc.invalidateQueries({ queryKey: ["hypePlaylist"] });
      } else {
        // Nothing to put in it: say why rather than claiming success.
        toast.info(r.message);
      }
    } catch (err) {
      toastError(err, `Could not build the ${state.name} playlist`);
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
    <div role="group" aria-label="Play previews of upcoming releases" className="flex items-center gap-2">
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

function toPlayRow(r: UpcomingRelease): PlayRow {
  return {
    key: `upcoming:${r.artist_name.toLowerCase()}|${r.title.toLowerCase()}`,
    artist: r.artist_name,
    album: r.title,
    mbid: r.mbid,
    artistId: r.artist_id,
    image: r.image_url,
    date: releaseDate(r),
  };
}

// The service links on a phone, where there is no room for the row of icons.
function RowMenu({ r }: { r: UpcomingRow }) {
  const links = useReleaseLinks(r.artist_name, r.title, r.mbid);
  return (
    <DropdownMenu modal={false}>
      <DropdownMenuTrigger asChild>
        <Button size="icon-sm" variant="ghost" aria-label={`More for ${r.title}`} className="sm:hidden">
          <LuEllipsis aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56">
        <DropdownMenuLabel>Open on</DropdownMenuLabel>
        {links.map((l) => (
          <DropdownMenuItem key={l.key} asChild>
            <a href={l.href} target="_blank" rel="noopener noreferrer">
              {l.icon}
              {l.label}
            </a>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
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
  // Drawn twice, one of them hidden: on the cover from sm up, beside the menu
  // on a phone. Not out yet, usually: it plays the artist's top tracks then.
  const playButton = (className: string) => (
    <Button
      size="icon-sm"
      variant={active ? "default" : "secondary"}
      aria-label={`${playLabel}: ${r.title}`}
      title={playLabel}
      disabled={!!starting}
      onClick={onPlay}
      className={"rounded-full " + className}
    >
      {starting ? <LuLoaderCircle className="animate-spin" /> : active && playing ? <LuPause /> : <LuPlay />}
    </Button>
  );
  return (
    <div
      data-row="release"
      className={
        "-mx-2 flex items-center gap-3 rounded-lg px-2 py-2.5 transition-colors" +
        (active ? " bg-primary/10 ring-1 ring-primary/40" : "")
      }
    >
      <div className="relative flex-none [--art:--spacing(18)] sm:[--art:150px]">
        <AlbumArt src={r.image_url} boxSize="var(--art)" rounded="md" />
        {playButton("absolute right-1.5 bottom-1.5 shadow-sm max-sm:hidden")}
      </div>
      <div className="min-w-0 flex-1">
        <p className="font-semibold wrap-break-word">
          <RouterLink to={albumHref(r)} className="tap align-bottom hover:underline">
            <span className="line-clamp-2">{r.title}</span>
          </RouterLink>
        </p>
        <div className="wrap-break-word">
          <RouterLink to={`/artist/${r.artist_id}`} className="tap hover:underline">{r.artist_name}</RouterLink>
          {r.coArtists?.map((a) => (
            <span key={a.id}>
              {" × "}
              <RouterLink to={`/artist/${a.id}`} className="tap hover:underline">{a.name}</RouterLink>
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
      <div className="flex flex-none items-center gap-1 sm:hidden">
        {playButton("")}
        <RowMenu r={r} />
      </div>
      <div className="flex-none self-start max-sm:hidden">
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
    <span className="flex items-center gap-1.5 text-sm/6 max-sm:leading-8">
      <span className="min-w-0 wrap-break-word">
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
  // Past weeks: off by default; on, the feed reaches back this many weeks (or
  // all History keeps) so a record that came out, and maybe never turned
  // up, is still in view.
  const [pastWeeks, setPastWeeks] = useState<number>(() => {
    try { return Number(localStorage.getItem("upcomingPastWeeks") || "0") || 0; } catch { return 0; }
  });
  function changePastWeeks(n: number) {
    setPastWeeks(n);
    try { localStorage.setItem("upcomingPastWeeks", String(n)); } catch {}
  }
  const from = useMemo(() => {
    if (!pastWeeks) return null;
    if (pastWeeks === PAST_ALL) return "history";
    return isoDay(weekStart(pastWeeks));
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
  const query = useQuery({
    // The plain key is the one the nav prefetches; a past range is its own.
    queryKey: rangeFrom ? ["upcomingReleases", rangeFrom] : ["upcomingReleases"],
    queryFn: () =>
      (rangeFrom
        ? api.upcomingFrom(rangeFrom)
        : api.upcomingReleases()
      ).then((d) => d.releases || []),
    meta: { quietErrors: true }, // PageState shows it
  });
  const items = query.data;
  const [hiddenTypes, setHiddenTypes] = useState<Set<string>>(() => {
    try {
      return new Set(JSON.parse(localStorage.getItem("upcomingHiddenTypes") || "[]"));
    } catch {
      return new Set();
    }
  });

  // Live sets and compilations: one artist can drop a dozen concert
  // recordings on a single day, so they're hidden unless asked for.
  const [withSecondary, setWithSecondary] = useState(() => {
    try { return localStorage.getItem("upcomingSecondary") === "true"; } catch { return false; }
  });
  function toggleSecondary() {
    setWithSecondary((v) => {
      try { localStorage.setItem("upcomingSecondary", String(!v)); } catch {}
      return !v;
    });
  }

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
    () =>
      mergeShared(items || []).filter(
        (r) => (!r.primary_type || !hiddenTypes.has(r.primary_type)) && (withSecondary || !r.secondary),
      ),
    [items, hiddenTypes, withSecondary],
  );
  const rowPlayer = useRowPlayer();
  const playRows = useMemo(() => visible.map(toPlayRow), [visible]);
  const [continueNext, setContinueNext] = useState<boolean>(continueOn);
  // Draw the list a batch at a time (see useDrawnRows), always as far as the
  // row that is playing.
  const playingAt = rowPlayer.activeKey ? playRows.findIndex((r) => r.key === rowPlayer.activeKey) : -1;
  const drawn = useDrawnRows(
    visible.length,
    `${[...hiddenTypes].join(",")}|${withSecondary}|${pastWeeks}`,
    playingAt,
    "upcoming",
  );
  const activeFilters =
    TYPES.filter((t) => hiddenTypes.has(t.value)).length + (withSecondary ? 1 : 0) + (pastWeeks ? 1 : 0);

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold">Upcoming Releases</h1>
        {/* One row on a phone: view, Filters, playback and play. */}
        <div className="flex flex-wrap items-center gap-1.5 text-sm sm:gap-3">
          <div className="flex flex-wrap gap-2 max-sm:hidden">
            {TYPES.map((t) => {
              const on = !hiddenTypes.has(t.value);
              return (
                <Button
                  key={t.value}
                  size="sm"
                  variant={on ? "secondary" : "outline"}
                  aria-pressed={on}
                  onClick={() => toggleType(t.value, !on)}
                >
                  {t.label}
                </Button>
              );
            })}
            <Button
              size="sm"
              variant={withSecondary ? "secondary" : "outline"}
              aria-pressed={withSecondary}
              title="Live albums, compilations and remix albums"
              onClick={toggleSecondary}
            >
              Live &amp; comps
            </Button>
          </div>
          <DropdownMenu modal={false}>
            <DropdownMenuTrigger asChild>
              <Button size="sm" variant="outline" className="sm:hidden">
                <LuListFilter aria-hidden />
                Filters
                {activeFilters > 0 && (
                  <span className="rounded-full bg-primary px-1.5 text-xs tabular-nums text-primary-foreground">
                    {activeFilters}
                  </span>
                )}
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent className="w-64">
              <DropdownMenuLabel>Release types</DropdownMenuLabel>
              {TYPES.map((t) => (
                <DropdownMenuCheckboxItem
                  key={t.value}
                  checked={!hiddenTypes.has(t.value)}
                  onCheckedChange={(on) => toggleType(t.value, !!on)}
                  onSelect={(e) => e.preventDefault()}
                >
                  {t.label}
                </DropdownMenuCheckboxItem>
              ))}
              <DropdownMenuCheckboxItem
                checked={withSecondary}
                onCheckedChange={toggleSecondary}
                onSelect={(e) => e.preventDefault()}
              >
                Live &amp; comps
              </DropdownMenuCheckboxItem>
              <DropdownMenuSeparator />
              <PastWeeksChoices value={pastWeeks} onChange={changePastWeeks} id="upcoming-past-n-phone" />
            </DropdownMenuContent>
          </DropdownMenu>
          <HypeButtons />
          {view === "agenda" && (
            <DropdownMenu modal={false}>
              <DropdownMenuTrigger asChild>
                <Button size="sm" variant="outline" aria-label="Playback">
                  <LuListMusic aria-hidden />
                  <span className="hidden sm:inline">Playback</span>
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent className="w-64">
                <DropdownMenuCheckboxItem
                  checked={continueNext}
                  onCheckedChange={(v) => { setContinueNext(!!v); setContinueOn(!!v); }}
                  onSelect={(e) => e.preventDefault()}
                >
                  Continue to next artist
                </DropdownMenuCheckboxItem>
              </DropdownMenuContent>
            </DropdownMenu>
          )}
          <div className="max-sm:hidden">
            <PastWeeks value={pastWeeks} onChange={changePastWeeks} id="upcoming-past-n" />
          </div>
          <div className="max-sm:order-first">
            <ViewToggle view={view} onChange={changeView} />
          </div>
        </div>
      </div>
      {!nav.hide_page_descriptions && (
        <p className="mt-1 mb-3 text-muted-foreground">New and upcoming albums from artists you follow.</p>
      )}

      {/* Its own spacing: with page descriptions hidden there's no paragraph
          above to hold the view off the toolbar. */}
      <div className="mt-4">
      <PageState
        query={query}
        errorTitle="Couldn't load upcoming releases."
        // The calendar is worth showing with nothing on it.
        isEmpty={(data) => view === "agenda" && data.length === 0}
        empty={<p className="text-muted-foreground">No upcoming releases from artists you follow.</p>}
      >
        {view === "calendar" ? (
          <Calendar items={visible} itemDots={() => ["bg-brand"]} renderEvent={(r, k) => <CalEvent key={k} r={r} />} />
        ) : (
          <>
            <Agenda
              items={visible.slice(0, drawn.count)}
              renderItem={(r) => {
                const row = toPlayRow(r);
                return (
                  <AgendaRow
                    key={r.id}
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
            {drawn.more && <div ref={drawn.sentinel} aria-hidden className="h-px" />}
          </>
        )}
      </PageState>
      </div>
    </div>
  );
}
