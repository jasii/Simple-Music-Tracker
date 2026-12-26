import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link as RouterLink } from "react-router";
import { toast } from "sonner";
import { api } from "../../api";
import type { DiscoverItem, DiscoverResponse, DiscoverSourceStatus } from "../../types";
import { useNav } from "../../nav";
import { Agenda, Calendar } from "../../components/RelView";
import { useAppEvent } from "../../lib/events";
import { useRowPlayer } from "../../lib/listPlay";
import { weekStart } from "../../lib/weeks";
import { heardKey, heardReleases } from "../../lib/playPrefs";
import { Button } from "../../components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../../components/ui/tabs";
import { SavedReleases } from "../../components/WantedList";
import { type DiscoverCache, genreKey, genreLabel, itemGenreKeys, itemSources, playKey, releaseType, skipHeard, srcDot, toPlayRow } from "../../lib/discover";
import { useDrawnRows } from "../../lib/useDrawnRows";
import { AgendaRow } from "./AgendaRow";
import { CalEvent } from "./CalEvent";
import { DiscoverToolbar } from "./Filters";
import { useDiscoverPrefs } from "./prefs";
import { Scrobbles } from "./LastfmTab";
import { SimilarRankings } from "./SimilarArtists";
import { toastError } from "../../lib/toastError";

export default function Discover() {
  const nav = useNav();
  const qc = useQueryClient();
  // Seed from the cross-navigation cache so returning to Discover paints
  // instantly instead of re-blanking to "Loading...".
  const cached = qc.getQueryData<DiscoverCache>(["discover"]);
  const prefs = useDiscoverPrefs();
  const { hidden, view, tab, pastWeeks, setHistoryMonths, hideFollowed, hideOwned, hiddenTypes, hideHeard, sort, genres, hideGenres, weeksBack, changeTab, addGenre } = prefs;
  const [items, setItems] = useState<DiscoverItem[]>(cached?.items ?? []);
  const [sources, setSources] = useState<DiscoverSourceStatus[]>(cached?.sources ?? []);
  const [loaded, setLoaded] = useState(!!cached);
  const [loadingMsg, setLoadingMsg] = useState<string | null>(cached ? null : "Loading...");
  const [justFollowed, setJustFollowed] = useState<Set<string>>(new Set());
  const [justHeard, setJustHeard] = useState<Set<string>>(new Set());
  // "New since your last visit" is measured from this (null: first visit).
  const [lastVisit, setLastVisit] = useState<number | null>(null);
  const pollTimer = useRef<ReturnType<typeof setTimeout>>();
  // ETag of the feed last shown: a poll that gets 304 back changed nothing.
  const feedTag = useRef<string | null>(null);
  const feedRefreshing = useRef(false);
  const rowPlayer = useRowPlayer();

  const load = useCallback(
    (refresh?: string | false, poll = false, timer = false) => {
      // Only blank the list on the very first load. Refreshes keep the current
      // items on screen (status line shows progress) so the window doesn't flash.
      if (!poll && !loaded) setLoadingMsg("Loading...");
      const q = refresh ? "?refresh=" + encodeURIComponent(refresh) : "";
      const headers: Record<string, string> = { Accept: "application/json" };
      // Only the refresh poll asks "changed?": other reloads (after an
      // un-ignore, a genre lookup) must replace what's on screen even when
      // the server's copy is the one last fetched.
      if (timer && feedTag.current) headers["If-None-Match"] = feedTag.current;
      fetch("/api/discover/releases" + q, { headers, cache: "no-store" })
        .then(async (res) => {
          if (res.status === 304) {
            // Same feed as on screen, so its refreshing flag hasn't changed.
            if (pollTimer.current) clearTimeout(pollTimer.current);
            if (feedRefreshing.current) pollTimer.current = setTimeout(() => load(undefined, true, true), 5000);
            return;
          }
          if (!res.ok) throw new Error("request failed: " + res.status);
          const data = (await res.json()) as DiscoverResponse;
          feedTag.current = res.headers.get("ETag");
          feedRefreshing.current = !!data.refreshing;
          const srcs = data.sources || [];
          const its = data.items || [];
          for (const it of its) {
            if (it.heard && it.artist) heardReleases.add(heardKey(it.artist, it.album));
          }
          setSources(srcs);
          setItems(its);
          if (data.history_months != null) setHistoryMonths(data.history_months);
          setLoaded(true);
          setLoadingMsg(null);
          // Persist across navigation so the next visit shows cached results.
          qc.setQueryData<DiscoverCache>(["discover"], { sources: srcs, items: its });
          if (pollTimer.current) clearTimeout(pollTimer.current);
          if (data.refreshing) pollTimer.current = setTimeout(() => load(undefined, true, true), 5000);
        })
        .catch(() => {
          if (!poll && !loaded) setLoadingMsg("Failed to load.");
        });
    },
    [loaded, qc, setHistoryMonths],
  );

  useEffect(() => {
    // Refresh in the background; stay silent when we already have cached data.
    load(false, !!cached);
    // This look counts as a visit: what's new is measured from the one before.
    api
      .discoverVisit()
      .then((r) => {
        setLastVisit(r.last_visit);
        qc.setQueryData(["discoverUnseen"], { count: 0 });
      })
      .catch(() => {});
    return () => { if (pollTimer.current) clearTimeout(pollTimer.current); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // What the player (or another page) did to a release, reflected here.
  const sameRelease = (it: DiscoverItem, artist: string, album?: string | null) =>
    (it.artist || "").toLowerCase() === artist.toLowerCase() &&
    (album == null || (it.album || "").toLowerCase() === album.toLowerCase());
  useAppEvent("heard", (e) => {
    const key = heardKey(e.artist, e.album);
    if (e.heard) heardReleases.add(key); else heardReleases.delete(key);
    if (e.heard) setJustHeard((prev) => new Set(prev).add(key));
    setItems((prev) => prev.map((it) => (sameRelease(it, e.artist, e.album ?? "") ? { ...it, heard: e.heard } : it)));
  });
  useAppEvent("saved", (e) => {
    setItems((prev) => prev.map((it) => (sameRelease(it, e.artist, e.album ?? "") ? { ...it, saved: e.saved } : it)));
    qc.invalidateQueries({ queryKey: ["wishlist"] });
  });
  useAppEvent("followed", (e) => {
    setFollowing(e.artist, e.following);
    if (e.following) setJustFollowed((prev) => new Set(prev).add(e.artist.toLowerCase()));
  });
  useAppEvent("ignored", (e) => {
    setItems((prev) => prev.filter((it) => !sameRelease(it, e.artist, e.album ?? null)));
    qc.invalidateQueries({ queryKey: ["discoverIgnores"] });
  });
  useAppEvent("unignored", () => {
    load(false, true);
    qc.invalidateQueries({ queryKey: ["discoverIgnores"] });
  });

  function setFollowing(artist: string, following: boolean) {
    setItems((prev) =>
      prev.map((it) => ((it.artist || "").toLowerCase() === artist.toLowerCase() ? { ...it, following } : it)),
    );
  }
  function follow(artist: string) {
    return api.trackByName(artist, "subscribed").then(() => {
      setFollowing(artist, true);
      // Exempt from the hide-followed filter until the next feed load.
      setJustFollowed((prev) => new Set(prev).add(artist.toLowerCase()));
    }).catch((err) => toastError(err, `Couldn't follow ${artist}`));
  }
  function unfollow(artist: string) {
    return api.trackByName(artist, "none")
      .then(() => setFollowing(artist, false))
      .catch((err) => toastError(err, `Couldn't unfollow ${artist}`));
  }
  function setNotify(artist: string, on: boolean) {
    return api.trackByName(artist, on ? "notify" : "subscribed").then(() => {});
  }
  // Persist an ignore rule and drop matching rows immediately (the backend
  // filters them out of every future feed load).
  function ignore(artist: string, album?: string) {
    return api.addDiscoverIgnore(artist, album).then(() => {
      const a = artist.toLowerCase();
      const b = (album || "").toLowerCase();
      setItems((prev) =>
        prev.filter((it) => {
          const ia = (it.artist || "").toLowerCase();
          if (ia !== a) return true;
          return album ? (it.album || "").toLowerCase() !== b : false;
        }),
      );
      qc.invalidateQueries({ queryKey: ["discoverIgnores"] });
    }).catch((err) => toastError(err, `Couldn't ignore ${album || artist}`));
  }
  // Save for later, or take it off the list again.
  function toggleSaved(r: DiscoverItem) {
    if (!r.artist || !r.album) return Promise.resolve();
    const artist = r.artist;
    const album = r.album;
    const call = r.saved
      ? api.wishlistRemove(artist, album)
      : api.wishlistAdd({ artist, album, mbid: r.mbid, release_date: r.normalized_date, image: r.image });
    return call
      .then(() => {
        setItems((prev) => prev.map((it) => (sameRelease(it, artist, album) ? { ...it, saved: !r.saved } : it)));
        qc.invalidateQueries({ queryKey: ["wishlist"] });
        if (!r.saved) toast.success(`Saved "${album}" for later`);
      })
      .catch((err) => toastError(err, "Could not update the saved list"));
  }
  function unheard(r: DiscoverItem) {
    if (!r.artist) return;
    const artist = r.artist;
    api.markHeard(artist, r.album, false).then(() => {
      heardReleases.delete(heardKey(artist, r.album));
      setItems((prev) => prev.map((it) => (sameRelease(it, artist, r.album ?? "") ? { ...it, heard: false } : it)));
    }).catch((err) => toastError(err, "Couldn't mark it unheard"));
  }

  const configuredAny = sources.some((s) => s.configured);
  // Everything but the genre filter: what the genre options are counted over.
  const unfiltered = useMemo(
    () =>
      items
        .filter((r) => itemSources(r).some((s) => !hidden.has(s.key as string)))
        .filter(
          (r) =>
            !hideFollowed ||
            !r.following ||
            justFollowed.has((r.artist || "").toLowerCase()),
        )
        .filter((r) => !hideOwned || !r.owned)
        .filter((r) => !hiddenTypes.has(releaseType(r)))
        .filter((r) => !hideHeard || !r.heard || justHeard.has(heardKey(r.artist || "", r.album))),
    [items, hidden, hideFollowed, hideOwned, hiddenTypes, hideHeard, justFollowed, justHeard],
  );
  // Genre -> how many rows carry it, most common first.
  const genreOptions = useMemo(() => {
    const counts = new Map<string, { label: string; n: number }>();
    for (const r of unfiltered) {
      const seen = new Set<string>();
      for (const g of [...(r.artist_genres ?? []), ...(r.genres ?? [])]) {
        const k = genreKey(g);
        if (!k || seen.has(k)) continue;
        seen.add(k);
        const entry = counts.get(k) ?? { label: genreLabel(g).toLowerCase(), n: 0 };
        entry.n += 1;
        counts.set(k, entry);
      }
    }
    return Array.from(counts.values()).sort((a, b) => b.n - a.n || a.label.localeCompare(b.label));
  }, [unfiltered]);
  const genreLabels = useMemo(() => genreOptions.map((g) => g.label), [genreOptions]);
  const genreCount = useMemo(() => new Map(genreOptions.map((g) => [g.label, g.n])), [genreOptions]);
  const untagged = useMemo(() => unfiltered.filter((r) => itemGenreKeys(r).size === 0).length, [unfiltered]);
  const visible = useMemo(() => {
    const want = genres.map(genreKey);
    const avoid = hideGenres.map(genreKey);
    if (!want.length && !avoid.length) return unfiltered;
    return unfiltered.filter((r) => {
      const have = itemGenreKeys(r);
      if (avoid.some((g) => have.has(g))) return false;
      return !want.length || want.some((g) => have.has(g));
    });
  }, [unfiltered, genres, hideGenres]);
  // Agenda list with past weeks dropped, or all but the last *pastWeeks* of
  // them. Undated ("TBA") items stay; the cutoff is the start of a week,
  // matching the Agenda buckets.
  const agendaItems = useMemo(() => {
    if (weeksBack == null) return visible;
    const cutoff = weekStart(weeksBack);
    return visible.filter(
      (r) => !r.normalized_date || new Date(r.normalized_date + "T00:00:00") >= cutoff,
    );
  }, [visible, weeksBack]);
  // The list in the order it's shown: by date (the agenda's order), or ranked.
  const listed = useMemo(() => {
    if (sort === "date") return agendaItems;
    const byDate = (a: DiscoverItem, b: DiscoverItem) =>
      (a.normalized_date || "9999").localeCompare(b.normalized_date || "9999");
    return [...agendaItems].sort((a, b) =>
      sort === "score"
        ? (b.score ?? -1) - (a.score ?? -1) || (b.for_you ?? 0) - (a.for_you ?? 0) || byDate(a, b)
        : (b.for_you ?? 0) - (a.for_you ?? 0) || byDate(a, b),
    );
  }, [agendaItems, sort]);
  const playRows = useMemo(() => listed.filter((r) => r.artist).map(toPlayRow), [listed]);
  // Draw the list a batch at a time (see useDrawnRows).
  const shownList = sort === "date" ? agendaItems : listed;
  const playingAt = useMemo(() => {
    const key = rowPlayer.activeKey;
    return key ? shownList.findIndex((r) => toPlayRow(r).key === key) : -1;
  }, [shownList, rowPlayer.activeKey]);
  const drawn = useDrawnRows(
    shownList.length,
    `${sort}|${genres.join(",")}|${hideGenres.join(",")}|${[...hidden].join(",")}|${[...hiddenTypes].join(",")}|${hideFollowed}|${hideOwned}|${hideHeard}|${pastWeeks}|${weeksBack}`,
    playingAt,
  );

  // Genre lookup for the rows that have none, when a genre filter is in use.
  const filtering = genres.length > 0 || hideGenres.length > 0;
  const { data: enrich } = useQuery({
    queryKey: ["similarEnrich"],
    queryFn: () => api.similarEnrichStatus(),
    enabled: filtering,
    refetchInterval: (query) => (query.state.data?.running ? 3000 : false),
  });
  const enrichWasRunning = useRef(false);
  useEffect(() => {
    // A finished lookup: reload so the new tags reach the rows.
    if (enrichWasRunning.current && enrich && !enrich.running) load(false, true);
    enrichWasRunning.current = !!enrich?.running;
  }, [enrich, load]);
  function lookUpGenres() {
    api
      .discoverGenres()
      .then((state) => {
        qc.setQueryData(["similarEnrich"], state);
        if (!state.started && !state.running) toast.info("Every artist here already has genre tags.");
      })
      .catch((err) => toastError(err, "Could not start the genre lookup"));
  }

  const noSources = loaded && !configuredAny;

  // Live status line: counts reflect the source checkboxes (client-side filter),
  // so toggling Last.fm / Metacritic updates the number immediately.
  const shownCount = sources.filter((s) => s.configured && !s.error && !hidden.has(s.key)).length;
  const busy = sources.filter((s) => s.refreshing);
  const errs = sources.filter((s) => s.error);
  const newCount = lastVisit ? visible.filter((r) => (r.first_seen ?? 0) > lastVisit).length : 0;
  const statusLine =
    shownCount === 0
      ? "" // empty state below carries the (linked) message instead
      : `${visible.length} releases from ${shownCount} ${shownCount === 1 ? "source" : "sources"}` +
        (newCount ? ` · ${newCount} new since your last visit` : "") +
        // Name at most two, then count the rest: the line is one row and the
        // full list just got cut off mid-name.
        (busy.length
          ? ` · refreshing ${busy.slice(0, 2).map((s) => s.label).join(", ")}` +
            (busy.length > 2 ? ` and ${busy.length - 2} more` : "") +
            "…"
          : "") +
        (errs.length ? ` · ${errs.map((s) => `${s.label}: ${s.error}`).join("; ")}` : "");

  const emptyState = (
    <p className="text-muted-foreground">
      No releases to show. Pick a source or add one in{" "}
      <RouterLink to="/settings?tab=discovery" className="hover:underline">Settings</RouterLink>.
    </p>
  );

  const { data: saved } = useQuery({
    queryKey: ["wishlist"],
    queryFn: () => api.wishlist(),
    staleTime: 60_000,
  });

  const renderRow = (r: DiscoverItem, k: number, ranked = false) => {
    const key = playKey(r);
    return (
      <AgendaRow
        key={k}
        r={r}
        hidden={hidden}
        onFollow={follow}
        onUnfollow={unfollow}
        onNotify={setNotify}
        onIgnore={ignore}
        onSave={toggleSaved}
        onUnheard={unheard}
        onGenre={addGenre}
        onPlay={(row) => rowPlayer.play(toPlayRow(row), playRows, skipHeard)}
        starting={rowPlayer.starting?.key === key ? rowPlayer.starting : null}
        active={rowPlayer.activeKey === key}
        playing={rowPlayer.activeKey === key && rowPlayer.playing}
        isNew={!!lastVisit && (r.first_seen ?? 0) > lastVisit}
        showDate={ranked}
        showReasons={sort === "foryou"}
      />
    );
  };

  return (
    <div>
      <Tabs value={tab} onValueChange={changeTab}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-2xl font-bold">Discover</h1>
          {/* On a phone the tabs get their own row and scroll sideways, with
              the edges faded so the cut-off tab reads as "more this way". */}
          <div className="-mx-4 w-[calc(100%+2rem)] overflow-x-auto px-4 [mask-image:linear-gradient(to_right,transparent,black_1rem,black_calc(100%-1.5rem),transparent)] [scrollbar-width:none] sm:mx-0 sm:w-auto sm:overflow-visible sm:px-0 sm:[mask-image:none] [&::-webkit-scrollbar]:hidden">
          <TabsList className="w-max">
            <TabsTrigger value="releases">New Releases</TabsTrigger>
            <TabsTrigger value="saved">
              Wanted{saved?.items.length ? ` (${saved.items.length})` : ""}
            </TabsTrigger>
            <TabsTrigger value="similar">Similar Artists</TabsTrigger>
            <TabsTrigger value="scrobbles">What you play</TabsTrigger>
          </TabsList>
          </div>
        </div>
        {!nav.hide_page_descriptions && (
          <p className="text-muted-foreground">Find new music to track that may not be in your library yet.</p>
        )}

        <TabsContent value="releases" className="mt-1">
          <DiscoverToolbar
            prefs={prefs}
            items={items}
            sources={sources}
            genreLabels={genreLabels}
            genreCount={genreCount}
          />
          {statusLine && (
            <p className="mb-3 truncate text-sm text-muted-foreground" title={statusLine}>{statusLine}</p>
          )}
          {filtering && untagged > 0 && (
            <p className="mb-3 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
              <span>
                {enrich?.running
                  ? `Looking up genres: ${enrich.done}/${enrich.total}${enrich.current ? ` - ${enrich.current}` : ""}`
                  : `${untagged} release${untagged === 1 ? " has" : "s have"} no genre tags yet${genres.length ? " and are hidden by the genre filter" : ""}.`}
              </span>
              {!enrich?.running && (
                <Button size="xs" variant="outline" onClick={lookUpGenres}>Look up genres</Button>
              )}
            </p>
          )}
          {loadingMsg ? (
            <p className="text-muted-foreground">{loadingMsg}</p>
          ) : noSources || shownCount === 0 ? (
            emptyState
          ) : view === "calendar" ? (
            <Calendar
              items={visible}
              itemDots={(r) =>
                itemSources(r)
                  .filter((s) => !hidden.has(s.key as string))
                  .map((s) => srcDot(s.key as string))
              }
              renderEvent={(r, k) => <CalEvent key={k} r={r} hidden={hidden} />}
            />
          ) : sort === "date" ? (
            <>
              <Agenda
                items={agendaItems.slice(0, drawn.count)}
                renderItem={(r, k) => renderRow(r, k)}
                emptyMsg={emptyState}
              />
              {drawn.more && <div ref={drawn.sentinel} aria-hidden className="h-px" />}
            </>
          ) : listed.length ? (
            <div className="flex flex-col">
              {listed.slice(0, drawn.count).map((r, k) => renderRow(r, k, true))}
              {drawn.more && <div ref={drawn.sentinel} aria-hidden className="h-px" />}
            </div>
          ) : (
            emptyState
          )}
        </TabsContent>

        <TabsContent value="saved" className="mt-3">
          <SavedReleases items={saved?.items} autograb={!!saved?.autograb} />
        </TabsContent>

        <TabsContent value="similar" className="mt-3">
          <SimilarRankings />
        </TabsContent>

        <TabsContent value="scrobbles" className="mt-3">
          <Scrobbles />
        </TabsContent>
      </Tabs>
    </div>
  );
}
