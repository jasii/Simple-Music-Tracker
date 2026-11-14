import { useState } from "react";
import { continueOn, samplerSize, setContinueOn, setSamplerSize } from "../../lib/playPrefs";
import { PAST_ALL } from "../../components/PastWeeks";
import { type SortMode, genreKey, genreLabel, remember, stored, storedList } from "../../lib/discover";

/** The Discover page's remembered choices (filters, view, tab, playback) and their setters. */
export function useDiscoverPrefs() {
  const [hidden, setHidden] = useState<Set<string>>(() => new Set(storedList("discoverHidden")));
  const [view, setView] = useState<"agenda" | "calendar">(
    () => stored("discoverView", "agenda") as "agenda" | "calendar",
  );
  const [tab, setTab] = useState<string>(() => stored("discoverTab", "releases"));
  // Agenda only: how far before this week the list reaches (0 = from this
  // week on, PAST_ALL = everything History keeps). Without a choice saved
  // yet, the older "Show past weeks" switch and its count carry over.
  const [pastWeeks, setPastWeeks] = useState<number>(() => {
    const saved = stored("discoverPast", "");
    if (saved !== "") return Number(saved) || 0;
    if (stored("discoverShowPastWeeks", "false") !== "true") return 0;
    const n = Number(stored("discoverPastWeeks", "2")) || 0;
    return n === 0 ? PAST_ALL : n;
  });
  // Settings > Discovery "History (months)": the feed keeps nothing older, so
  // the past-weeks choice never reaches further back than this.
  const [historyMonths, setHistoryMonths] = useState<number | null>(null);
  const historyWeeks = historyMonths == null ? null : Math.ceil((historyMonths * 30.44) / 7);
  // What's actually applied: the choice clamped to the history ("All" is
  // it); null is everything, while the history isn't known yet.
  const weeksBack =
    pastWeeks === PAST_ALL ? historyWeeks : historyWeeks == null ? pastWeeks : Math.min(pastWeeks, historyWeeks);
  // Hide artists already followed. Artists followed *during this session* stay
  // visible (so the "Following" confirmation isn't yanked away mid-click);
  // they drop out on the next feed load.
  const [hideFollowed, setHideFollowed] = useState<boolean>(() => stored("discoverHideFollowed", "false") === "true");
  // Hide releases the library already owns (album-level, not just the artist).
  const [hideOwned, setHideOwned] = useState<boolean>(() => stored("discoverHideOwned", "false") === "true");
  // Release types switched off in Filters ("album" / "ep" / "single").
  const [hiddenTypes, setHiddenTypes] = useState<Set<string>>(() => new Set(storedList("discoverHiddenTypes")));
  // Hide releases already played. Like follows, ones heard this visit stay.
  const [hideHeard, setHideHeard] = useState<boolean>(() => stored("discoverHideHeard", "false") === "true");
  const [sort, setSort] = useState<SortMode>(() => stored("discoverSort", "date") as SortMode);
  // Genre filter: show rows carrying any of `genres`, hide any carrying
  // `hideGenres`. Labels as shown; matched loosely (see genreKey).
  const [genres, setGenres] = useState<string[]>(() => storedList("discoverGenres"));
  const [hideGenres, setHideGenres] = useState<string[]>(() => storedList("discoverHideGenres"));
  // When a release's tracks run out, carry on with the next one down the list.
  const [continueNext, setContinueNext] = useState<boolean>(continueOn);
  const [sampler, setSampler] = useState<number>(samplerSize);

  function changeView(v: "agenda" | "calendar") {
    setView(v);
    remember("discoverView", v);
  }
  function changeTab(v: string) {
    setTab(v);
    remember("discoverTab", v);
  }
  function changePastWeeks(n: number) {
    setPastWeeks(n);
    remember("discoverPast", String(n));
  }
  function changeHideFollowed(v: boolean) {
    setHideFollowed(v);
    remember("discoverHideFollowed", String(v));
  }
  function toggleType(type: string, shown: boolean) {
    setHiddenTypes((prev) => {
      const next = new Set(prev);
      if (shown) next.delete(type); else next.add(type);
      remember("discoverHiddenTypes", JSON.stringify([...next]));
      return next;
    });
  }
  function changeHideOwned(v: boolean) {
    setHideOwned(v);
    remember("discoverHideOwned", String(v));
  }
  function changeHideHeard(v: boolean) {
    setHideHeard(v);
    remember("discoverHideHeard", String(v));
  }
  function changeSort(v: SortMode) {
    setSort(v);
    remember("discoverSort", v);
  }
  function changeGenres(v: string[]) {
    setGenres(v);
    remember("discoverGenres", JSON.stringify(v));
  }
  function changeHideGenres(v: string[]) {
    setHideGenres(v);
    remember("discoverHideGenres", JSON.stringify(v));
  }
  function addGenre(g: string) {
    const label = genreLabel(g);
    if (!genres.some((x) => genreKey(x) === genreKey(label))) changeGenres([...genres, label]);
  }
  function changeContinue(v: boolean) {
    setContinueNext(v);
    setContinueOn(v);
  }
  function changeSampler(v: string) {
    const n = Number(v) || 0;
    setSampler(n);
    setSamplerSize(n);
  }

  return {
    hidden,
    setHidden,
    view,
    setView,
    tab,
    setTab,
    pastWeeks,
    setPastWeeks,
    historyMonths,
    setHistoryMonths,
    hideFollowed,
    setHideFollowed,
    hideOwned,
    setHideOwned,
    hiddenTypes,
    setHiddenTypes,
    hideHeard,
    setHideHeard,
    sort,
    setSort,
    genres,
    setGenres,
    hideGenres,
    setHideGenres,
    continueNext,
    setContinueNext,
    sampler,
    setSampler,
    historyWeeks,
    weeksBack,
    changeView,
    changeTab,
    changePastWeeks,
    changeHideFollowed,
    toggleType,
    changeHideOwned,
    changeHideHeard,
    changeSort,
    changeGenres,
    changeHideGenres,
    addGenre,
    changeContinue,
    changeSampler,
  };
}

export type DiscoverPrefs = ReturnType<typeof useDiscoverPrefs>;
