import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link as RouterLink, useSearchParams } from "react-router";
import { LuEllipsis } from "react-icons/lu";
import { toast } from "sonner";
import { api } from "../api";
import { AlbumArt } from "../components/AlbumArt";
import { DownloadsPanel } from "../components/DownloadsPanel";
import { SavedReleases } from "../components/WantedList";
import type { LibraryGap } from "../types";
import { useNav } from "../nav";
import { PageState } from "../components/PageState";
import { Button } from "../components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "../components/ui/dropdown-menu";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../components/ui/select";
import { Switch } from "../components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../components/ui/tabs";
import { Tooltip, TooltipContent, TooltipTrigger } from "../components/ui/tooltip";
import { toastError } from "../lib/toastError";

const PAGE = 50;
const TYPES = [
  { value: "album,ep,single", label: "All types" },
  { value: "album", label: "Albums" },
  { value: "ep", label: "EPs" },
  { value: "single", label: "Singles" },
];

function albumHref(r: LibraryGap): string {
  const qs = new URLSearchParams({ artist: r.artist, title: r.title, from: "missing" });
  if (r.mbid) qs.set("mbid", r.mbid);
  if (r.release_date) qs.set("date", r.release_date);
  if (r.image_url) qs.set("img", r.image_url);
  return "/album?" + qs.toString();
}

type Kind = "missing" | "wanted" | "incomplete" | "downloads";
const KINDS: Kind[] = ["missing", "wanted", "incomplete", "downloads"];

const DESCRIPTIONS: Record<Kind, string> = {
  missing: "Releases your artists put out that the library doesn't have, from their cached discographies.",
  wanted: "Albums you've marked Want: not out yet, or nowhere to get them for now. Announced on release day, and grabbed when automatic grabbing is on.",
  incomplete: "Albums the library holds fewer tracks of than MusicBrainz lists - a download that stopped short, usually.",
  downloads: "Soulseek downloads, followed file by file. Failed files are retried, then fetched from another peer.",
};

const DEFAULT_TYPES = "album,ep,single";
const SORTS = ["artist", "newest", "oldest"];

function stored(name: string): string | null {
  try { return localStorage.getItem(name); } catch { return null; }
}
function store(name: string, value: string) {
  try { localStorage.setItem(name, value); } catch { /* not kept */ }
}

// The tab and filters live in the address, so links, reload and Back keep them.
// What was stored is only the default for an address that says nothing.
function useFilters() {
  const [params, setParams] = useSearchParams();
  const asked = params.get("tab") as Kind;
  const saved = stored("missingTab") as Kind;
  const kind: Kind = KINDS.includes(asked) ? asked : KINDS.includes(saved) ? saved : "missing";

  function update(changes: Record<string, string | null>, { push = false } = {}) {
    const next = new URLSearchParams(params);
    for (const [name, value] of Object.entries(changes)) {
      if (value) next.set(name, value);
      else next.delete(name);
    }
    setParams(next, { replace: !push });
  }

  // Name the tab in the address, so Back to this entry can't pick another.
  useEffect(() => {
    if (asked !== kind) update({ tab: kind });
  });

  const types = TYPES.find((t) => t.value === params.get("types"))?.value ?? DEFAULT_TYPES;
  const sort = SORTS.find((v) => v === params.get("sort")) ?? "artist";
  // MusicBrainz files every reissue, live set and compilation as its own
  // release group, which is most of the list; they're hidden by default.
  const reissues = params.get("reissues");
  const withReissues = reissues ? reissues === "1" : stored("missingReissues") === "true";
  const page = Math.max(0, (Number(params.get("page")) || 1) - 1);
  return { kind, q: params.get("q") ?? "", types, sort, withReissues, page, update };
}

export default function Missing() {
  const nav = useNav();
  const { kind, q, types, sort, withReissues, page, update } = useFilters();
  const isGaps = kind === "missing" || kind === "incomplete";
  const { data: wanted } = useQuery({
    queryKey: ["wishlist"],
    queryFn: () => api.wishlist(),
    staleTime: 60_000,
  });

  // What is in the box; the address follows it, and it follows the address
  // when that changes by itself (Back, a link).
  const [search, setSearch] = useState(q);
  const [seenQ, setSeenQ] = useState(q);
  if (q !== seenQ) {
    setSeenQ(q);
    setSearch(q);
  }
  // Debounced because this filter runs server-side over the whole sweep.
  useEffect(() => {
    if (search === q) return;
    const t = setTimeout(() => update({ q: search, page: null }), 250);
    return () => clearTimeout(t);
  });

  const params = useMemo(
    () => ({
      q: q.trim(),
      types,
      sort,
      include_secondary: withReissues ? 1 : 0,
      limit: PAGE,
      offset: page * PAGE,
    }),
    [q, types, sort, withReissues, page],
  );
  // The downloads tab has its own list; the counts in the tab labels still
  // come from whichever gaps list was open last.
  const gapKind = isGaps ? kind : "missing";
  const gaps = useQuery({
    queryKey: ["libraryGaps", gapKind, params],
    meta: { quietErrors: true }, // PageState shows it
    queryFn: () => api.libraryGaps(gapKind, params),
    // Hold the last page while a filter changes, but never the other tab's rows.
    placeholderData: (previous, query) => (query?.queryKey[1] === gapKind ? previous : undefined),
    staleTime: 60_000,
    refetchInterval: (query) => (query.state.data?.rebuilding ? 3000 : false),
  });
  const { data, refetch, isFetching } = gaps;
  // The tab counts stay put while the other list loads.
  const [counts, setCounts] = useState(data);
  if (data && data !== counts) setCounts(data);

  function changeKind(v: string) {
    update({ tab: v, q: search, page: null }, { push: true });
    store("missingTab", v);
  }

  function clearFilters() {
    setSearch("");
    update({ q: null, types: null, reissues: null, page: null });
    store("missingReissues", "false");
  }

  function scanLibrary() {
    api
      .scan(true)
      .then(() => toast.success("Library scan started. The list updates when it finishes."))
      .catch((err) => toastError(err, "Couldn't start a library scan"));
  }

  const filtersOn = !!search.trim() || types !== DEFAULT_TYPES || withReissues;
  const filtered = data ? data.filtered ?? data.rows.length : 0;
  const total = data
    ? data.total ?? (gapKind === "incomplete" ? data.incomplete_total : data.missing_total) ?? filtered
    : 0;
  const pages = Math.ceil(filtered / PAGE);
  const clearButton = (
    <Button size="sm" variant="outline" onClick={clearFilters}>
      Clear filters
    </Button>
  );

  function emptyState() {
    if (filtered > 0) {
      return (
        <div className="flex flex-wrap items-center gap-2 text-muted-foreground">
          Nothing on this page.
          <Button size="sm" variant="outline" onClick={() => update({ page: null })}>First page</Button>
        </div>
      );
    }
    if (data?.rebuilding) {
      return <p className="text-muted-foreground">Updating… the list is being worked out.</p>;
    }
    if (total > 0) {
      return <p className="text-muted-foreground">No releases match these filters.</p>;
    }
    return (
      <p className="text-muted-foreground">
        {kind === "missing"
          ? "Nothing missing - or no discographies cached yet. Open a few artist pages first."
          : "No short albums found. Track counts come from a library scan, and each album's tracklist is fetched from MusicBrainz a few at a time, so this fills in over the first hours."}
      </p>
    );
  }

  return (
    <div>
      <Tabs value={kind} onValueChange={changeKind}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h1 className="text-2xl font-bold">Missing</h1>
          {/* Four tabs don't fit a phone: the strip scrolls rather than the page. */}
          <div className="max-w-full overflow-x-auto">
          <TabsList>
            <TabsTrigger value="missing" className="tabular-nums">
              Not owned{counts ? ` (${counts.missing_total.toLocaleString()})` : ""}
            </TabsTrigger>
            {(kind === "incomplete" || counts?.incomplete_total !== 0) && (
              <TabsTrigger value="incomplete" className="tabular-nums">
                Incomplete{counts?.incomplete_total != null ? ` (${counts.incomplete_total.toLocaleString()})` : ""}
              </TabsTrigger>
            )}
            <TabsTrigger value="wanted" className="tabular-nums">
              Wanted{wanted?.items.length ? ` (${wanted.items.length.toLocaleString()})` : ""}
            </TabsTrigger>
            <TabsTrigger value="downloads">Downloads</TabsTrigger>
          </TabsList>
          </div>
        </div>
        {!nav.hide_page_descriptions && (
          <p className="text-muted-foreground">{DESCRIPTIONS[kind]}</p>
        )}

        {isGaps ? (<>
        <div className="my-3 flex flex-wrap items-center gap-2">
          <Input
            className="min-w-[14rem] flex-1"
            type="search"
            aria-label="Filter by artist or album"
            placeholder="Filter by artist or album..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <Select value={types} onValueChange={(v) => update({ types: v, q: search, page: null })}>
            <SelectTrigger className="w-auto" aria-label="Release type"><SelectValue /></SelectTrigger>
            <SelectContent>
              {TYPES.map((t) => (
                <SelectItem key={t.value} value={t.value}>{t.label}</SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={sort} onValueChange={(v) => update({ sort: v, q: search, page: null })}>
            <SelectTrigger className="w-auto" aria-label="Sort order"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="artist">Sort: Artist</SelectItem>
              <SelectItem value="newest">Sort: Newest</SelectItem>
              <SelectItem value="oldest">Sort: Oldest</SelectItem>
            </SelectContent>
          </Select>
          <div className="flex items-center gap-2">
            <Switch
              id="missing-reissues"
              checked={withReissues}
              onCheckedChange={(v) => {
                update({ reissues: v ? "1" : "0", q: search, page: null });
                store("missingReissues", String(v));
              }}
            />
            <Label htmlFor="missing-reissues">Compilations &amp; live</Label>
          </div>
          <Button variant="outline" disabled={isFetching} onClick={() => void refetch()}>
            Refresh list
          </Button>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="outline" size="icon" aria-label="More actions">
                <LuEllipsis aria-hidden />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onSelect={scanLibrary}>Scan library</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>

        <div className="mb-2 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
          {data && (
            <p role="status" className="tabular-nums">
              {`${filtered.toLocaleString()} of ${total.toLocaleString()} shown`}
              {data.rebuilding && " · Updating…"}
              {!data.grab_ready && " · configure a download client in Settings to grab"}
            </p>
          )}
          {filtersOn && clearButton}
        </div>

        <TabsContent value={kind} className="mt-0">
          <PageState
            query={gaps}
            errorTitle="Couldn't load this list."
            isEmpty={(d) => !d.rows.length}
            empty={emptyState()}
          >
            {(d) => (
              <div className="divide-y">
                {d.rows.map((r) => (
                  <GapRow
                    key={`${r.artist_id}-${r.mbid || r.title}`}
                    r={r}
                    grabbable={d.grab_ready}
                    incomplete={kind === "incomplete"}
                  />
                ))}
              </div>
            )}
          </PageState>
        </TabsContent>

        {pages > 1 && (
          <div className="mt-3 flex items-center gap-2">
            <Button size="sm" variant="outline" disabled={page === 0} onClick={() => update({ page: page > 1 ? String(page) : null })}>
              Previous
            </Button>
            <span className="text-sm tabular-nums text-muted-foreground">
              Page {(page + 1).toLocaleString()} of {pages.toLocaleString()}
            </span>
            <Button
              size="sm"
              variant="outline"
              disabled={page + 1 >= pages}
              onClick={() => update({ page: String(page + 2) })}
            >
              Next
            </Button>
          </div>
        )}
        </>) : kind === "wanted" ? (
          <TabsContent value="wanted" className="mt-3">
            <SavedReleases />
          </TabsContent>
        ) : (
          <TabsContent value="downloads" className="mt-3">
            <DownloadsPanel />
          </TabsContent>
        )}
      </Tabs>
    </div>
  );
}

const TYPE_NAMES: Record<string, string> = { album: "Album", ep: "EP", single: "Single" };

// One missing or incomplete release: art, what it is, and a one-click grab
// through the configured download client.
function GapRow({
  r,
  grabbable,
  incomplete,
}: {
  r: LibraryGap;
  grabbable: boolean;
  incomplete: boolean;
}) {
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  function grabMissing() {
    setBusy(true);
    api
      .grabMissing({
        artist: r.artist,
        title: r.title,
        mbid: r.mbid ?? undefined,
        owned_format: r.owned_format,
      })
      .then((res) => {
        setDone(true);
        toast.success(`${r.artist} - ${r.title}: ${res.message ?? "sent"}`);
      })
      .catch((err) => toastError(err, "Couldn't fetch the missing tracks"))
      .finally(() => setBusy(false));
  }

  function grab() {
    setBusy(true);
    api
      .grab(r.artist, r.title)
      .then((res) => {
        setDone(true);
        toast.success(`${r.artist} - ${r.title}: ${res.message ?? "sent"} (${res.client})`);
      })
      .catch((err) => toastError(err, "Grab failed"))
      .finally(() => setBusy(false));
  }

  return (
    <div className="flex items-center gap-3 py-2.5">
      <AlbumArt src={r.image_url} boxSize="64px" rounded="md" />
      <div className="min-w-0 flex-1">
        <p className="font-semibold">
          <RouterLink to={albumHref(r)} className="tap hover:underline">{r.title}</RouterLink>
        </p>
        <p className="text-sm text-muted-foreground">
          <RouterLink to={`/artist/${r.artist_id}`} className="tap hover:underline">{r.artist}</RouterLink>
          {r.year ? ` · ${r.year}` : ""}
          {` · ${TYPE_NAMES[r.type] ?? r.type}`}
          {r.owned_format ? ` · you have ${r.owned_format}` : ""}
          {r.total_tracks ? ` · ${r.have_tracks} of ${r.total_tracks} tracks` : ""}
        </p>
      </div>
      {grabbable && (
        <div className="flex-none">
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                size="xs"
                variant="outline"
                disabled={busy || done}
                onClick={incomplete ? grabMissing : grab}
              >
                {done
                  ? "Sent"
                  : busy
                    ? incomplete ? "Checking..." : "Searching..."
                    : incomplete ? "Get missing" : "Grab"}
              </Button>
            </TooltipTrigger>
            <TooltipContent>
              {incomplete
                ? "Find which tracks the library lacks and fetch just those"
                : "Search your download client for it and fetch it"}
            </TooltipContent>
          </Tooltip>
        </div>
      )}
    </div>
  );
}
