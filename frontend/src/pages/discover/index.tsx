import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link as RouterLink } from "react-router";
import { toast } from "sonner";
import { api } from "../../api";
import type { DiscoverItem } from "../../types";
import { useNav } from "../../nav";
import { Agenda, Calendar } from "../../components/RelView";
import { useAppEvent } from "../../lib/events";
import { useRowPlayer } from "../../lib/listPlay";
import { weekStart } from "../../lib/weeks";
import { heardKey, heardReleases } from "../../lib/playPrefs";
import { Button } from "../../components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../../components/ui/tabs";
import { SavedReleases } from "../../components/WantedList";
import { type DiscoverCache, fetchFeed, genreKey, genreLabel, itemGenreKeys, itemSources, playKey, releaseKey, releaseKeys, releaseType, remember, skipHeard, srcDot, toPlayRow } from "../../lib/discover";
import { useDrawnRows } from "../../lib/useDrawnRows";
import { AgendaRow } from "./AgendaRow";
import { CalEvent } from "./CalEvent";
import { DiscoverToolbar } from "./Filters";
import { useDiscoverPrefs } from "./prefs";
import { Scrobbles } from "./LastfmTab";
import { SimilarRankings } from "./SimilarArtists";
import { toastError } from "../../lib/toastError";
import { optimistic } from "../../lib/optimistic";
import { releaseDate } from "../../lib/dates";
import { isoDay } from "../../lib/weeks";
import { PAST_ALL } from "../../components/PastWeeks";
import { PageState } from "../../components/PageState";
import { usePageTitle } from "../../lib/usePageTitle";
import { SourceStatus } from "./SourceStatus";

// While the server re-reads its sources: ask after 3 seconds, then less often.
const POLL_MS = 3000;
const POLL_STEP_MS = 2000;
const POLL_MAX_MS = 15_000;
const NONE: never[] = [];

export default function Discover() {
  const nav = useNav();
  const qc = useQueryClient();
  usePageTitle("Discover");
  const prefs = useDiscoverPrefs();
  const { hidden, view, tab, pastWeeks, setHistoryMonths, hideFollowed, hideOwned, hiddenTypes, hideHeard, sort, genres, hideGenres, weeksBack, changeTab, addGenre } = prefs;
  const [justFollowed, setJustFollowed] = useState<Set<string>>(new Set());
  const [justHeard, setJustHeard] = useState<Set<string>>(new Set());
  // "New since your last visit" is measured from this (null: first visit).
  const [lastVisit, setLastVisit] = useState<number | null>(null);
  // Polls in a row, which sets how long to wait before the next.
  const polls = useRef(0);
  const rowPlayer = useRowPlayer();

  // The cache outlives the page, so returning to Discover paints at once.
  const feed = useQuery({
    queryKey: ["discover"],
    queryFn: async ({ signal }) => {
      const prev = qc.getQueryData<DiscoverCache>(["discover"]);
      polls.current = prev?.refreshing ? polls.current + 1 : 0;
      return fetchFeed({ prev, signal });
    },
    refetchInterval: (query) =>
      query.state.data?.refreshing ? Math.min(POLL_MS + polls.current * POLL_STEP_MS, POLL_MAX_MS) : false,
    refetchOnMount: "always",
    retry: false,
    meta: { quietErrors: true }, // PageState shows it
  });
  const items = feed.data?.items ?? NONE;
  const sources = feed.data?.sources ?? NONE;
  const historyMonths = feed.data?.history_months;
  useEffect(() => {
    if (historyMonths != null) setHistoryMonths(historyMonths);
  }, [historyMonths, setHistoryMonths]);

  useEffect(() => {
    // This look counts as a visit: what's new is measured from the one before.
    api
      .discoverVisit()
      .then((r) => {
        setLastVisit(r.last_visit);
        qc.setQueryData(["discoverUnseen"], { count: 0 });
      })
      .catch(() => {});
  }, [qc]);

  // Change the rows on screen ahead of the server's next answer. A fetch already
  // on its way predates the change, so it is dropped and asked again.
  function patchItems(change: (rows: DiscoverItem[]) => DiscoverItem[]) {
    const apply = () =>
      qc.setQueryData<DiscoverCache>(["discover"], (old) => old && { ...old, items: change(old.items), etag: null });
    const fetching = qc.isFetching({ queryKey: ["discover"] }) > 0;
    apply();
    if (fetching) {
      void qc.cancelQueries({ queryKey: ["discover"] }).then(() => {
        apply();
        return qc.refetchQueries({ queryKey: ["discover"] });
      });
    }
  }
  // Sets *next* on the matching rows; returns what puts them back.
  function changeRows(match: (it: DiscoverItem) => boolean, next: Partial<DiscoverItem>) {
    const fields = Object.keys(next) as (keyof DiscoverItem)[];
    const before = new Map(
      (qc.getQueryData<DiscoverCache>(["discover"])?.items ?? [])
        .filter(match)
        .map((it) => [releaseKey(it), Object.fromEntries(fields.map((f) => [f, it[f]]))]),
    );
    patchItems((rows) => rows.map((it) => (match(it) ? { ...it, ...next } : it)));
    return () =>
      patchItems((rows) => rows.map((it) => (match(it) ? { ...it, ...before.get(releaseKey(it)) } : it)));
  }
  // Takes rows off the list; returns what puts them back where they were.
  function dropRows(match: (it: DiscoverItem) => boolean) {
    const gone = (qc.getQueryData<DiscoverCache>(["discover"])?.items ?? [])
      .map((it, at) => ({ it, at }))
      .filter(({ it }) => match(it));
    patchItems((rows) => rows.filter((it) => !match(it)));
    return () =>
      patchItems((rows) => {
        const out = [...rows];
        const there = new Set(rows.map(releaseKey));
        for (const { it, at } of gone) if (!there.has(releaseKey(it))) out.splice(at, 0, it);
        return out;
      });
  }
  // The server's copy changed: fetch it whole.
  function reload() {
    patchItems((rows) => rows);
    void qc.invalidateQueries({ queryKey: ["discover"] });
  }
  function retrySource(key: string) {
    polls.current = 0;
    return fetchFeed({ refresh: key })
      .then(async (data) => {
        await qc.cancelQueries({ queryKey: ["discover"] });
        qc.setQueryData<DiscoverCache>(["discover"], data);
      })
      .catch((err) => toastError(err, "Couldn't try that source again"));
  }

  // What the player (or another page) did to a release, reflected here.
  const sameRelease = (it: DiscoverItem, artist: string, album?: string | null) =>
    (it.artist || "").toLowerCase() === artist.toLowerCase() &&
    (album == null || (it.album || "").toLowerCase() === album.toLowerCase());
  const byArtist = (artist: string) => (it: DiscoverItem) => sameRelease(it, artist);
  useAppEvent("heard", (e) => {
    const key = heardKey(e.artist, e.album);
    if (e.heard) heardReleases.add(key); else heardReleases.delete(key);
    if (e.heard) setJustHeard((prev) => new Set(prev).add(key));
    changeRows((it) => sameRelease(it, e.artist, e.album ?? ""), { heard: e.heard });
  });
  useAppEvent("saved", (e) => {
    changeRows((it) => sameRelease(it, e.artist, e.album ?? ""), { saved: e.saved });
    qc.invalidateQueries({ queryKey: ["wishlist"] });
  });
  useAppEvent("followed", (e) => {
    changeRows(byArtist(e.artist), { following: e.following });
    if (e.following) setJustFollowed((prev) => new Set(prev).add(e.artist.toLowerCase()));
  });
  useAppEvent("ignored", (e) => {
    dropRows((it) => sameRelease(it, e.artist, e.album ?? null));
    qc.invalidateQueries({ queryKey: ["discoverIgnores"] });
  });
  useAppEvent("unignored", () => {
    reload();
    qc.invalidateQueries({ queryKey: ["discoverIgnores"] });
  });

  function follow(artist: string) {
    return optimistic({
      apply: () => {
        // Exempt from the hide-followed filter until the next feed load.
        const key = artist.toLowerCase();
        const exempt = justFollowed.has(key);
        setJustFollowed((prev) => new Set(prev).add(key));
        const restore = changeRows(byArtist(artist), { following: true });
        return () => {
          restore();
          if (!exempt)
            setJustFollowed((prev) => {
              const next = new Set(prev);
              next.delete(key);
              return next;
            });
        };
      },
      request: () => api.trackByName(artist, "subscribed"),
      error: `Couldn't follow ${artist}`,
    }).then(() => {});
  }
  function unfollow(artist: string) {
    return optimistic({
      apply: () => changeRows(byArtist(artist), { following: false, notify: false }),
      request: () => api.trackByName(artist, "none"),
      error: `Couldn't unfollow ${artist}`,
    }).then(() => {});
  }
  function setNotify(artist: string, on: boolean) {
    return optimistic({
      apply: () => changeRows(byArtist(artist), { notify: on }),
      request: () => api.trackByName(artist, on ? "notify" : "subscribed"),
      error: "Couldn't change notifications",
    }).then(() => {});
  }
  // Persist an ignore rule; the rows go at once (the backend filters them out
  // of every future feed load).
  function ignore(artist: string, album?: string) {
    return optimistic({
      apply: () => dropRows((it) => sameRelease(it, artist, album || null)),
      request: () => api.addDiscoverIgnore(artist, album),
      error: `Couldn't ignore ${album || artist}`,
    }).then((ok) => {
      if (ok) qc.invalidateQueries({ queryKey: ["discoverIgnores"] });
    });
  }
  // Save for later, or take it off the list again.
  function toggleSaved(r: DiscoverItem) {
    if (!r.artist || !r.album) return Promise.resolve();
    const artist = r.artist;
    const album = r.album;
    return optimistic({
      apply: () => changeRows((it) => sameRelease(it, artist, album), { saved: !r.saved }),
      request: () =>
        r.saved
          ? api.wishlistRemove(artist, album)
          : api.wishlistAdd({ artist, album, mbid: r.mbid, release_date: r.normalized_date, image: r.image }),
      error: "Could not update the saved list",
    }).then((ok) => {
      if (!ok) return;
      qc.invalidateQueries({ queryKey: ["wishlist"] });
      if (!r.saved) toast.success(`Saved "${album}" for later`);
    });
  }
  function unheard(r: DiscoverItem) {
    if (!r.artist) return;
    const artist = r.artist;
    const album = r.album;
    void optimistic({
      apply: () => {
        const restore = changeRows((it) => sameRelease(it, artist, album ?? ""), { heard: false });
        heardReleases.delete(heardKey(artist, album));
        return () => {
          heardReleases.add(heardKey(artist, album));
          restore();
        };
      },
      request: () => api.markHeard(artist, album, false),
      error: "Couldn't mark it unheard",
    });
  }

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
    const cutoff = isoDay(weekStart(weeksBack));
    // A month or year counts until it ends: "-99" sorts after all its days.
    return visible.filter((r) => !r.normalized_date || releaseDate(r) + "-99" >= cutoff);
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

  const keys = useMemo(() => releaseKeys(items), [items]);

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
    if (enrichWasRunning.current && enrich && !enrich.running) reload();
    enrichWasRunning.current = !!enrich?.running;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enrich]);
  function lookUpGenres() {
    api
      .discoverGenres()
      .then((state) => {
        qc.setQueryData(["similarEnrich"], state);
        if (!state.started && !state.running) toast.info("Every artist here already has genre tags.");
      })
      .catch((err) => toastError(err, "Could not start the genre lookup"));
  }

  // Counts reflect the source checkboxes (client-side filter), so toggling a
  // source updates the number immediately.
  const configured = sources.filter((s) => s.configured);
  const shownCount = configured.filter((s) => !s.error && !hidden.has(s.key)).length;
  const busy = sources.filter((s) => s.refreshing);
  const newCount = lastVisit ? visible.filter((r) => (r.first_seen ?? 0) > lastVisit).length : 0;
  const statusLine = !visible.length
    ? ""
    : `${visible.length} releases` +
      (shownCount ? ` from ${shownCount} ${shownCount === 1 ? "source" : "sources"}` : "") +
      (newCount ? ` · ${newCount} new since your last visit` : "") +
      // Name at most two, then count the rest.
      (busy.length
        ? ` · refreshing ${busy.slice(0, 2).map((s) => s.label).join(", ")}` +
          (busy.length > 2 ? ` and ${busy.length - 2} more` : "") +
          "…"
        : "");

  function clearFilters() {
    prefs.changeHideFollowed(false);
    prefs.changeHideOwned(false);
    prefs.changeHideHeard(false);
    for (const type of hiddenTypes) prefs.toggleType(type, true);
    prefs.setHidden(new Set());
    remember("discoverHidden", "[]");
    prefs.changeGenres([]);
    prefs.changeHideGenres([]);
  }

  const settingsLink = (
    <RouterLink to="/settings?tab=discovery" className="underline underline-offset-4">Settings</RouterLink>
  );
  // Why there is no list: each cause says something else.
  let emptyState = null;
  if (!configured.length) {
    emptyState = (
      <p className="text-muted-foreground">No releases to show. Pick a source or add one in {settingsLink}.</p>
    );
  } else if (!items.length) {
    emptyState = configured.every((s) => !s.fetched_at) ? (
      <p className="text-muted-foreground">No source has answered yet.</p>
    ) : (
      <p className="text-muted-foreground">Nothing new.</p>
    );
  } else if (!visible.length) {
    emptyState = (
      <div className="flex flex-wrap items-center gap-2 text-muted-foreground">
        <p>These filters hide all {items.length.toLocaleString()} releases.</p>
        <Button size="sm" variant="outline" onClick={clearFilters}>Clear filters</Button>
      </div>
    );
  } else if (view === "agenda" && !agendaItems.length) {
    emptyState = (
      <div className="flex flex-wrap items-center gap-2 text-muted-foreground">
        <p>Nothing new from this week on.</p>
        <Button size="sm" variant="outline" onClick={() => prefs.changePastWeeks(PAST_ALL)}>Show past weeks</Button>
      </div>
    );
  }

  const { data: saved } = useQuery({
    queryKey: ["wishlist"],
    queryFn: () => api.wishlist(),
    staleTime: 60_000,
  });

  const renderRow = (r: DiscoverItem, ranked = false) => {
    const key = playKey(r);
    return (
      <AgendaRow
        key={keys.get(r)}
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
          <SourceStatus line={statusLine} sources={configured} onRetry={retrySource} />
          {filtering && untagged > 0 && (
            <p className="mb-3 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
              <span>
                {enrich?.running
                  ? `Looking up genres: ${enrich.done}/${enrich.total}${enrich.current ? ` - ${enrich.current}` : ""}`
                  : `${untagged} release${untagged === 1 ? " has" : "s have"} no genre tags yet${genres.length ? " and are hidden by the genre filter" : ""}.`}
              </span>
              {!enrich?.running && (
                <Button size="xs" variant="outline" className="pointer-coarse:h-8" onClick={lookUpGenres}>Look up genres</Button>
              )}
            </p>
          )}
          <PageState query={feed} empty={null} isEmpty={() => false} errorTitle="Couldn't load releases.">
            {emptyState ?? (view === "calendar" ? (
              <Calendar
                items={visible}
                itemDots={(r) =>
                  itemSources(r)
                    .filter((s) => !hidden.has(s.key as string))
                    .map((s) => srcDot(s.key as string))
                }
                renderEvent={(r) => <CalEvent key={keys.get(r)} r={r} hidden={hidden} />}
              />
            ) : sort === "date" ? (
              <>
                <Agenda items={agendaItems.slice(0, drawn.count)} renderItem={(r) => renderRow(r)} />
                {drawn.more && <div ref={drawn.sentinel} aria-hidden className="h-px" />}
              </>
            ) : (
              <div className="flex flex-col">
                {listed.slice(0, drawn.count).map((r) => renderRow(r, true))}
                {drawn.more && <div ref={drawn.sentinel} aria-hidden className="h-px" />}
              </div>
            ))}
          </PageState>
        </TabsContent>

        <TabsContent value="saved" className="mt-3">
          <SavedReleases />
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
