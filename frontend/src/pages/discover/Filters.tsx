import { useMemo } from "react";
import { LuListFilter, LuListMusic } from "react-icons/lu";
import type { DiscoverItem, DiscoverSourceStatus } from "../../types";
import { ViewToggle } from "../../components/RelView";
import { Button } from "../../components/ui/button";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "../../components/ui/dropdown-menu";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../../components/ui/select";
import { PAST_WEEK_CHOICES, RELEASE_TYPES, type SortMode, fmtAgo, releaseType, remember } from "../../lib/discover";
import type { DiscoverPrefs } from "./prefs";
import { Combobox, ComboboxChip, ComboboxChips, ComboboxChipsInput, ComboboxContent, ComboboxEmpty, ComboboxItem, ComboboxList, ComboboxValue, useComboboxAnchor } from "../../components/ui/combobox";

// The toolbar above the New Releases list, and its genre pickers.

// A multi-select of genre names, most common first, with how many rows carry each.
export function GenrePicker({
  anchor,
  options,
  counts,
  value,
  onChange,
  placeholder,
}: {
  anchor: ReturnType<typeof useComboboxAnchor>;
  options: string[];
  counts: Map<string, number>;
  value: string[];
  onChange: (v: string[]) => void;
  placeholder: string;
}) {
  // Chosen genres stay pickable even when no row carries them right now.
  const all = useMemo(() => Array.from(new Set([...value, ...options])), [value, options]);
  return (
    <Combobox multiple autoHighlight items={all} value={value} onValueChange={onChange}>
      <ComboboxChips ref={anchor} className="min-w-[160px]">
        <ComboboxValue>
          {(values: string[]) => (
            <>
              {values.map((v) => (
                <ComboboxChip key={v} className="capitalize">{v}</ComboboxChip>
              ))}
              <ComboboxChipsInput placeholder={values.length ? "" : placeholder} />
            </>
          )}
        </ComboboxValue>
      </ComboboxChips>
      <ComboboxContent anchor={anchor}>
        <ComboboxEmpty>No genres.</ComboboxEmpty>
        <ComboboxList>
          {(item: string) => (
            <ComboboxItem key={item} value={item}>
              <span className="capitalize">{item}</span>
              <span className="ml-2 text-muted-foreground">{counts.get(item) ?? 0}</span>
            </ComboboxItem>
          )}
        </ComboboxList>
      </ComboboxContent>
    </Combobox>
  );
}

/** The Discover toolbar: genre pickers, view, sort, Filters and Playback menus. */
export function DiscoverToolbar({
  prefs,
  items,
  sources,
  genreLabels,
  genreCount,
}: {
  prefs: DiscoverPrefs;
  items: DiscoverItem[];
  sources: DiscoverSourceStatus[];
  genreLabels: string[];
  genreCount: Map<string, number>;
}) {
  const { hidden, setHidden, view, showPast, pastWeeks, hideFollowed, hideOwned, hiddenTypes, hideHeard, sort, genres, hideGenres, continueNext, sampler, historyWeeks, changeView, changeShowPast, changePastWeeks, changeHideFollowed, toggleType, changeHideOwned, changeHideHeard, changeSort, changeGenres, changeHideGenres, changeContinue, changeSampler } = prefs;
  const genreAnchor = useComboboxAnchor();
  const hideGenreAnchor = useComboboxAnchor();
  const configuredSources = useMemo(() => sources.filter((s) => s.configured), [sources]);
  const filtering = genres.length > 0 || hideGenres.length > 0;
  // The source filter is a shadcn multi-select combobox where selected = visible.
  // Map the chosen labels back onto the `hidden` set (keyed by source key),
  // preserving any hidden entries for sources that aren't currently configured.
  function changeVisibleSources(labels: string[]) {
    const keep = new Set(labels);
    setHidden((prev) => {
      const next = new Set(prev);
      for (const s of sources) {
        if (!s.configured) continue;
        if (keep.has(s.label)) next.delete(s.key);
        else next.add(s.key);
      }
      remember("discoverHidden", JSON.stringify(Array.from(next)));
      return next;
    });
  }

  // How many of each release type the feed holds, beside each type in Filters.
  const typeCounts = useMemo(() => {
    const n: Record<string, number> = {};
    for (const r of items) n[releaseType(r)] = (n[releaseType(r)] ?? 0) + 1;
    return n;
  }, [items]);
  // Shown on the Filters trigger: how many of its options are off the default.
  const activeFilters =
    (hideFollowed ? 1 : 0) +
    (hideOwned ? 1 : 0) +
    (hideHeard ? 1 : 0) +
    RELEASE_TYPES.filter(([t]) => hiddenTypes.has(t)).length +
    (view === "agenda" && showPast ? 1 : 0) +
    configuredSources.filter((s) => hidden.has(s.key as string)).length;

  return (
    <div className="mb-2 flex flex-wrap items-center gap-2 text-sm sm:justify-end">
      {/* Genre pickers share one full-width row on a phone, so the
          toolbar is two rows there instead of three staggered ones. */}
      <div className="grid w-full grid-cols-2 gap-2 sm:flex sm:w-auto [&>*]:min-w-0">
      <GenrePicker
        anchor={genreAnchor}
        options={genreLabels}
        counts={genreCount}
        value={genres}
        onChange={changeGenres}
        placeholder="Genres"
      />
      <GenrePicker
        anchor={hideGenreAnchor}
        options={genreLabels}
        counts={genreCount}
        value={hideGenres}
        onChange={changeHideGenres}
        placeholder="Hide genres"
      />
      </div>
      {filtering && (
        <Button size="xs" variant="ghost" onClick={() => { changeGenres([]); changeHideGenres([]); }}>
          Clear genres
        </Button>
      )}
      <ViewToggle view={view} onChange={changeView} />
      {view === "agenda" && (
        <Select value={sort} onValueChange={(v) => changeSort(v as SortMode)}>
          <SelectTrigger size="sm" className="w-auto" aria-label="Sort">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="date">By date</SelectItem>
            <SelectItem value="foryou">For you</SelectItem>
            <SelectItem value="score">Critic score</SelectItem>
          </SelectContent>
        </Select>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button size="sm" variant="outline">
            <LuListFilter />
            Filters
            {activeFilters > 0 && (
              <span className="rounded-full bg-primary px-1.5 text-xs tabular-nums text-primary-foreground">
                {activeFilters}
              </span>
            )}
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent className="w-64">
          <DropdownMenuLabel>Hide</DropdownMenuLabel>
          <DropdownMenuCheckboxItem
            checked={hideFollowed}
            onCheckedChange={changeHideFollowed}
            onSelect={(e) => e.preventDefault()}
          >
            Followed artists
          </DropdownMenuCheckboxItem>
          <DropdownMenuCheckboxItem
            checked={hideOwned}
            onCheckedChange={changeHideOwned}
            onSelect={(e) => e.preventDefault()}
          >
            Releases I own
          </DropdownMenuCheckboxItem>
          <DropdownMenuCheckboxItem
            checked={hideHeard}
            onCheckedChange={changeHideHeard}
            onSelect={(e) => e.preventDefault()}
          >
            Releases I've heard
          </DropdownMenuCheckboxItem>
          {view === "agenda" && historyWeeks !== 0 && (
            <DropdownMenuCheckboxItem
              checked={showPast}
              onCheckedChange={changeShowPast}
              onSelect={(e) => e.preventDefault()}
            >
              Show past weeks
            </DropdownMenuCheckboxItem>
          )}
          {view === "agenda" && showPast && historyWeeks !== 0 && (
            // How far back, right under the switch. Plain buttons, so
            // picking one leaves the menu open.
            <div role="radiogroup" aria-label="Past weeks to show" className="flex flex-wrap items-center gap-0.5 pt-0.5 pr-2 pb-1.5 pl-7">
              {PAST_WEEK_CHOICES.filter(([n]) => n === 0 || historyWeeks == null || n < historyWeeks).map(([n, label]) => (
                <button
                  key={n}
                  type="button"
                  role="radio"
                  aria-checked={pastWeeks === n}
                  title={n === 0 && historyWeeks ? `All ${historyWeeks} weeks History keeps` : undefined}
                  onClick={() => changePastWeeks(n)}
                  className={
                    "min-w-7 whitespace-nowrap rounded-md border px-1.5 py-0.5 text-xs tabular-nums transition-colors focus-visible:outline-2 focus-visible:outline-ring " +
                    (pastWeeks === n
                      ? "border-foreground/40 bg-accent text-foreground"
                      : "border-transparent text-muted-foreground hover:text-foreground")
                  }
                >
                  {label}
                </button>
              ))}
              {/* Or any number, up to what History keeps. Keys typed
                  here mustn't reach the menu's own type-ahead. */}
              <input
                type="number"
                inputMode="numeric"
                min={1}
                max={historyWeeks ?? undefined}
                aria-label="Past weeks to show"
                placeholder="#"
                value={pastWeeks && !PAST_WEEK_CHOICES.some(([c]) => c === pastWeeks) ? pastWeeks : ""}
                onKeyDown={(e) => e.stopPropagation()}
                onChange={(e) => {
                  const n = Math.floor(Number(e.target.value));
                  if (n >= 1) changePastWeeks(historyWeeks ? Math.min(n, historyWeeks) : n);
                }}
                className="ml-0.5 h-6 w-10 rounded-md border bg-transparent px-1 text-center text-xs tabular-nums [appearance:textfield] focus-visible:outline-2 focus-visible:outline-ring [&::-webkit-inner-spin-button]:appearance-none"
              />
            </div>
          )}
          <DropdownMenuSeparator />
          <DropdownMenuLabel>Release types</DropdownMenuLabel>
          {RELEASE_TYPES.map(([type, label]) => (
            <DropdownMenuCheckboxItem
              key={type}
              checked={!hiddenTypes.has(type)}
              onCheckedChange={(c) => toggleType(type, !!c)}
              onSelect={(e) => e.preventDefault()}
            >
              <span className="flex-1">{label}</span>
              <span className="text-xs text-muted-foreground tabular-nums">{typeCounts[type] ?? 0}</span>
            </DropdownMenuCheckboxItem>
          ))}
          {configuredSources.length > 0 && (
            <>
              <DropdownMenuSeparator />
              <DropdownMenuLabel>Sources</DropdownMenuLabel>
              {configuredSources.map((s) => (
                <DropdownMenuCheckboxItem
                  key={s.key}
                  checked={!hidden.has(s.key as string)}
                  onCheckedChange={(on) =>
                    changeVisibleSources(
                      configuredSources
                        .filter((x) => (x.key === s.key ? on : !hidden.has(x.key as string)))
                        .map((x) => x.label),
                    )
                  }
                  onSelect={(e) => e.preventDefault()}
                >
                  <span className="flex-1">{s.label}</span>
                  <span className="text-xs text-muted-foreground">
                    {s.error ? "error" : s.refreshing ? "syncing…" : fmtAgo(s.fetched_at)}
                  </span>
                </DropdownMenuCheckboxItem>
              ))}
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      {view === "agenda" && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button size="sm" variant="outline" aria-label="Playback">
              <LuListMusic />
              {/* Icon only on a phone, so the toolbar stays two rows. */}
              <span className="hidden sm:inline">Playback</span>
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent className="w-64">
            <DropdownMenuCheckboxItem
              checked={continueNext}
              onCheckedChange={changeContinue}
              onSelect={(e) => e.preventDefault()}
            >
              Continue to next artist
            </DropdownMenuCheckboxItem>
            <DropdownMenuSeparator />
            <DropdownMenuLabel>Tracks per release</DropdownMenuLabel>
            <DropdownMenuRadioGroup value={String(sampler)} onValueChange={changeSampler}>
              <DropdownMenuRadioItem value="0">Every track</DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="1">1 track</DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="2">2 tracks</DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="3">3 tracks</DropdownMenuRadioItem>
              <DropdownMenuRadioItem value="5">5 tracks</DropdownMenuRadioItem>
            </DropdownMenuRadioGroup>
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  );
}
