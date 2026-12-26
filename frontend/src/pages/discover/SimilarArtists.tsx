import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link as RouterLink } from "react-router";
import { LuLoaderCircle, LuPause, LuPlay } from "react-icons/lu";
import { api } from "../../api";
import { AlbumArt } from "../../components/AlbumArt";
import { ArtistLink } from "../../components/ArtistLink";
import type { SimilarRanking } from "../../types";
import { useRowPlayer, type PlayRow } from "../../lib/listPlay";
import { FollowControl } from "../../components/FollowControl";
import { Combobox, ComboboxChips, ComboboxChipsInput, ComboboxContent, ComboboxEmpty, ComboboxItem, ComboboxList, ComboboxValue, useComboboxAnchor } from "../../components/ui/combobox";
import { Badge } from "../../components/ui/badge";
import { Button } from "../../components/ui/button";
import { Label } from "../../components/ui/label";
import { Separator } from "../../components/ui/separator";
import { Switch } from "../../components/ui/switch";
import { toastError } from "../../lib/toastError";
import { optimistic } from "../../lib/optimistic";
import { PageState } from "../../components/PageState";
import { GenreChip } from "./Filters";

// Similar-artist ranking: artists suggested on many of your artists' pages but
// not in your library -- the stronger the overlap, the more worth checking out.
// Fills up passively as artist pages are browsed (suggestions are recorded
// server-side); hidden entirely until there's something to show.
// How many rows are added each time "Show more" is pressed (also the first page).
const SIMILAR_PAGE = 30;

export function SimilarRankings() {
  const qc = useQueryClient();
  const rankings = useQuery({
    queryKey: ["similarRankings"],
    queryFn: () => api.similarRankings(),
    staleTime: 5 * 60_000,
    meta: { quietErrors: true }, // PageState shows it
  });
  const { data } = rankings;
  // Scan progress: poll while running, refresh the ranking when it finishes.
  const { data: scan } = useQuery({
    queryKey: ["similarScan"],
    queryFn: () => api.similarScanStatus(),
    refetchInterval: (query) => (query.state.data?.running ? 2000 : false),
  });
  // Genre lookup progress: same deal, and the ranking is refreshed as it goes
  // so newly-tagged artists join the filter without a reload.
  const { data: enrich } = useQuery({
    queryKey: ["similarEnrich"],
    queryFn: () => api.similarEnrichStatus(),
    refetchInterval: (query) => (query.state.data?.running ? 3000 : false),
  });
  const wasRunning = useRef(false);
  useEffect(() => {
    if (wasRunning.current && scan && !scan.running) {
      qc.invalidateQueries({ queryKey: ["similarRankings"] });
    }
    wasRunning.current = !!scan?.running;
  }, [scan, qc]);
  const enrichWasRunning = useRef(false);
  const enrichDone = enrich?.done ?? 0;
  // How far the lookup was when the ranking was last refreshed.
  const refreshedAt = useRef(0);
  useEffect(() => {
    // While the lookup runs, pull fresh genres every 25 artists or more; and
    // once more when it stops, to pick up the tail.
    if (enrichDone < refreshedAt.current) refreshedAt.current = 0;
    const due = enrich?.running && enrichDone - refreshedAt.current >= 25;
    const ended = enrichWasRunning.current && enrich && !enrich.running;
    if (due || ended) {
      refreshedAt.current = enrichDone;
      qc.invalidateQueries({ queryKey: ["similarRankings"] });
    }
    enrichWasRunning.current = !!enrich?.running;
  }, [enrich, enrichDone, qc]);

  // Selected genres (empty = no genre filter) and whether a row has to carry
  // all of them or just one. Both persist like the other Discover preferences.
  const [genres, setGenres] = useState<string[]>(() => {
    try { return JSON.parse(localStorage.getItem("discoverSimilarGenres") || "[]"); } catch { return []; }
  });
  const [matchAll, setMatchAll] = useState<boolean>(() => {
    try { return localStorage.getItem("discoverSimilarGenreAll") === "true"; } catch { return false; }
  });
  const [limit, setLimit] = useState(SIMILAR_PAGE);
  const [enrichBusy, setEnrichBusy] = useState(false);
  const genreAnchor = useComboboxAnchor();
  const rowPlayer = useRowPlayer();

  const ranked = useMemo(() => data?.artists ?? [], [data]);
  // Genre -> how many ranked artists carry it, most common first: the filter
  // options, and a hint at what the list is actually made of.
  const genreCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const s of ranked) {
      for (const g of s.genres) counts.set(g, (counts.get(g) ?? 0) + 1);
    }
    return Array.from(counts.entries()).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }, [ranked]);
  const genreOptions = useMemo(() => genreCounts.map(([g]) => g), [genreCounts]);
  const countByGenre = useMemo(() => new Map(genreCounts), [genreCounts]);
  // Filter, keeping the server's order: most artist matches first.
  const filtered = useMemo(() => {
    if (!genres.length) return ranked;
    const want = genres.map((g) => g.toLowerCase());
    return ranked.filter((s) => {
      const have = new Set(s.genres.map((g) => g.toLowerCase()));
      return matchAll ? want.every((g) => have.has(g)) : want.some((g) => have.has(g));
    });
  }, [ranked, genres, matchAll]);

  function changeGenres(next: string[]) {
    setGenres(next);
    setLimit(SIMILAR_PAGE);
    try { localStorage.setItem("discoverSimilarGenres", JSON.stringify(next)); } catch {}
  }
  function changeMatchAll(v: boolean) {
    setMatchAll(v);
    setLimit(SIMILAR_PAGE);
    try { localStorage.setItem("discoverSimilarGenreAll", String(v)); } catch {}
  }
  function toggleEnrich() {
    setEnrichBusy(true);
    const call = enrich?.running ? api.similarEnrichStop() : api.similarEnrichStart();
    call
      .then((state) => qc.setQueryData(["similarEnrich"], state))
      .catch((err) => toastError(err, "Couldn't change the genre lookup"))
      .finally(() => setEnrichBusy(false));
  }

  if (!data) {
    return (
      <PageState query={rankings} empty={null} errorTitle="Couldn't load suggestions.">
        {null}
      </PageState>
    );
  }
  if (!ranked.length && !scan?.running) {
    // Nothing recorded yet: point at the scan (now in Settings) to seed it.
    return (
      <p className="text-muted-foreground">
        No suggestions yet. They come from Last.fm and build up as you browse
        artist pages - or run the library
        scan in{" "}
        <RouterLink to="/settings?tab=discovery" className="hover:underline">Settings</RouterLink>{" "}
        to cover the whole library at once.
      </p>
    );
  }
  const shown = filtered.slice(0, limit);
  // Play an artist's top tracks; with continue on, then the next one down.
  const playRows: PlayRow[] = shown.map((s) => ({
    key: "similar:" + s.name.toLowerCase(),
    artist: s.name,
    artistId: s.artist_id,
    topTracksOnly: true,
  }));
  const known = data?.genres_known ?? 0;
  const total = data?.genres_total ?? ranked.length;
  return (
    <div>
      {scan?.running && (
        <p className="text-sm text-muted-foreground">
          {`Scanning ${scan.done}/${scan.total}${scan.current ? ` - ${scan.current}` : ""} · ${scan.recorded} suggestions`}
        </p>
      )}
      <div className="mb-3 flex flex-wrap items-center gap-2 text-sm">
        {genres.length > 1 && (
          <>
            <div className="flex items-center gap-2">
              <Switch id="similar-genre-all" checked={matchAll} onCheckedChange={changeMatchAll} />
              <Label htmlFor="similar-genre-all">Match all genres</Label>
            </div>
            <Separator orientation="vertical" className="h-6" />
          </>
        )}
        {genres.length > 0 && (
          <Button size="xs" variant="ghost" onClick={() => changeGenres([])}>Clear genres</Button>
        )}
        {genreOptions.length > 0 && (
          <Combobox
            multiple
            autoHighlight
            items={genreOptions}
            value={genres}
            onValueChange={changeGenres}
          >
            <ComboboxChips ref={genreAnchor} className="min-w-[180px]">
              <ComboboxValue>
                {(values: string[]) => (
                  <>
                    {values.map((v) => (
                      <GenreChip key={v} label={v.replace(/[._]/g, " ")} />
                    ))}
                    <ComboboxChipsInput aria-label="Genres" placeholder={values.length ? "" : "Genres"} />
                  </>
                )}
              </ComboboxValue>
            </ComboboxChips>
            <ComboboxContent anchor={genreAnchor}>
              <ComboboxEmpty>No genres.</ComboboxEmpty>
              <ComboboxList>
                {(item: string) => (
                  <ComboboxItem key={item} value={item}>
                    <span className="capitalize">{item.replace(/[._]/g, " ")}</span>
                    <span className="ml-2 text-muted-foreground">{countByGenre.get(item)}</span>
                  </ComboboxItem>
                )}
              </ComboboxList>
            </ComboboxContent>
          </Combobox>
        )}
      </div>
      <p className="mb-2 text-sm text-muted-foreground">
        {genres.length
          ? `${filtered.length} of ${ranked.length} artists match ${matchAll ? "all" : "any"} of the chosen genres`
          : `${ranked.length} artists similar to the most artists you already have, but not in your library`}
        , most matches first. Builds up as you browse artist pages.
      </p>
      {/* Genres arrive one lookup per artist, so the filter only sees part of
          the list until the bulk lookup has run. */}
      {(known < total || enrich?.running) && (
        <p className="mb-3 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
          <span>
            {enrich?.running
              ? `Looking up genres: ${enrich.done}/${enrich.total}${enrich.current ? ` - ${enrich.current}` : ""}`
              : `Genres known for ${known} of ${total} suggestions.`}
          </span>
          <Button size="xs" variant="outline" className="pointer-coarse:h-8" disabled={enrichBusy} onClick={toggleEnrich}>
            {enrich?.running ? "Stop" : "Look up genres"}
          </Button>
          {!enrich?.running && enrich?.message && <span>{enrich.message}</span>}
        </p>
      )}
      <div className="divide-y">
        {shown.map((s, i) => {
          const row = playRows[i]!;
          return (
            <SimilarRow
              key={s.name}
              s={s}
              onPlay={() => rowPlayer.play(row, playRows)}
              starting={rowPlayer.starting?.key === row.key}
              active={rowPlayer.activeKey === row.key}
              playing={rowPlayer.activeKey === row.key && rowPlayer.playing}
            />
          );
        })}
      </div>
      {!shown.length && (
        <p className="text-muted-foreground">
          No suggestions carry {matchAll ? "all" : "any"} of those genres yet.
        </p>
      )}
      {filtered.length > shown.length && (
        <div className="mt-3">
          <Button size="sm" variant="outline" onClick={() => setLimit((n) => n + SIMILAR_PAGE)}>
            Show more ({filtered.length - shown.length} left)
          </Button>
        </div>
      )}
    </div>
  );
}

// Row details (image, genres, bio) are fetched a few at a time: each
// server-side cache miss asks the metadata sources in turn, and a page of rows
// firing at once would be a burst of lookups at Last.fm. A lookup that hangs is
// given up on, so it can't hold the queue.
const INFO_AT_ONCE = 3;
const INFO_TIMEOUT_MS = 10_000;
let infoRunning = 0;
const infoWaiting: (() => void)[] = [];

export async function queuedSimilarInfo(name: string) {
  if (infoRunning < INFO_AT_ONCE) infoRunning++;
  // Woken by a finished lookup, which hands its place over.
  else await new Promise<void>((go) => infoWaiting.push(go));
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), INFO_TIMEOUT_MS);
  try {
    return await api.similarArtistInfo(name, abort.signal);
  } finally {
    clearTimeout(timer);
    const next = infoWaiting.shift();
    if (next) next();
    else infoRunning--;
  }
}

// One ranked artist, styled like the New Releases agenda rows: art, linked
// name, why they're suggested, genres, and a follow button.
function SimilarRow({
  s,
  onPlay,
  starting,
  active,
  playing,
}: {
  s: SimilarRanking;
  onPlay: () => void;
  starting: boolean;
  active: boolean;
  playing: boolean;
}) {
  const { data: info } = useQuery({
    queryKey: ["similarInfo", s.name.toLowerCase()],
    queryFn: () => queuedSimilarInfo(s.name),
    staleTime: Infinity,
    retry: false,
    meta: { quietErrors: true }, // a row without details still reads
  });
  const [following, setFollowing] = useState(s.subscription === "subscribed" || s.subscription === "notify");
  const [busy, setBusy] = useState(false);
  const qc = useQueryClient();
  function toggleFollow() {
    setBusy(true);
    void optimistic({
      apply: () => {
        setFollowing(!following);
        return () => setFollowing(following);
      },
      request: () => api.trackByName(s.name, following ? "none" : "subscribed"),
      error: `Couldn't ${following ? "unfollow" : "follow"} ${s.name}`,
    }).then((ok) => {
      // Read again next time the tab opens, not under the reader now.
      if (ok) qc.invalidateQueries({ queryKey: ["similarRankings"], refetchType: "none" });
      setBusy(false);
    });
  }
  const external = s.url || info?.lastfm_url;
  const rowGenres = info?.genres?.length ? info.genres : s.genres;
  const sources = s.sources.slice(0, 6).join(", ");
  const more = s.sources.length > 6 ? ` +${s.sources.length - 6} more` : "";
  const playLabel = active && playing ? "Pause" : active ? "Resume" : `Play ${s.name}'s top tracks`;
  return (
    <div
      className={
        "relative -mx-2 flex items-start gap-3 rounded-lg px-2 py-2.5 sm:items-center transition-colors" +
        (active ? " bg-brand-muted" : "")
      }
    >
      {active && <span aria-hidden className="absolute inset-y-2 left-0 w-0.5 rounded-full bg-brand" />}
      <div className="relative flex-none [--art:--spacing(18)] sm:[--art:150px]">
        <AlbumArt src={info?.image_url} boxSize="var(--art)" rounded="md" />
        <Button
          size="icon-sm"
          variant={active ? "default" : "secondary"}
          aria-label={playLabel}
          title={playLabel}
          disabled={starting}
          onClick={onPlay}
          className="absolute right-1.5 bottom-1.5 rounded-full"
        >
          {starting ? <LuLoaderCircle className="animate-spin" /> : active && playing ? <LuPause /> : <LuPlay />}
        </Button>
      </div>
      <div className="min-w-0 flex-1">
        <p className="font-semibold">
          <ArtistLink name={s.name} artistId={s.artist_id} className="inline-flex min-h-6 items-center hover:underline pointer-coarse:min-h-8" />
        </p>
        <p className="text-sm text-muted-foreground">
          Similar to {s.count} of your {s.count === 1 ? "artist" : "artists"}: {sources}
          {more}
          {s.site &&
            (external ? (
              <>
                {" · via "}
                <a href={external} target="_blank" rel="noopener noreferrer" className="hover:underline">
                  {s.site}
                </a>
              </>
            ) : (
              ` · via ${s.site}`
            ))}
        </p>
        {rowGenres.length > 0 && (
          <div className="mt-1 flex flex-wrap gap-1.5">
            {rowGenres.map((g) => (
              <Badge key={g} variant="outline" className="capitalize text-muted-foreground">{g}</Badge>
            ))}
          </div>
        )}
        {info?.bio && <p className="mt-1 line-clamp-2 text-sm text-muted-foreground">{info.bio}</p>}
        <div className="mt-2 flex items-center gap-1.5">
          <FollowControl name={s.name} following={following} busy={busy} onToggleFollow={toggleFollow} />
        </div>
      </div>
    </div>
  );
}
