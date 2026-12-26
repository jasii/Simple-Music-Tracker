import { useEffect, useMemo, useRef, useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { createColumnHelper, type RowSelectionState, type SortingState } from "@tanstack/react-table";
import { Link as RouterLink } from "react-router";
import { toast } from "sonner";
import { api } from "../api";
import { BoxCheck } from "../components/BoxCheck";
import { DataTable, type PageSizeOption } from "../components/DataTable";
import { AlbumArt } from "../components/AlbumArt";
import {
  ArtworkReviewDialog,
  useArtworkReviewCount,
} from "../components/ArtworkReview";
import { MergeSuggestions, useDuplicateCount } from "../components/MergeSuggestions";
import { MergeSelectedDialog, MERGE_MAX } from "../components/MergeSelected";
import { FollowControl } from "../components/FollowControl";
import { PageState } from "../components/PageState";
import { TableActionBar } from "../components/TableActionBar";
import type { Artist, ArtistsPage, Stats, Subscription } from "../types";
import { type ArtistsQuery, artistsPageKey, fetchArtistsPage } from "../lib/artistsQuery";
import { Button } from "../components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "../components/ui/dropdown-menu";
import { ToolItem } from "../components/ToolItem";
import { Input } from "../components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../components/ui/select";
import { Tooltip, TooltipContent, TooltipTrigger } from "../components/ui/tooltip";
import {
  Check,
  CircleStop,
  FolderSearch,
  Info,
  ListFilter,
  GitMerge,
  ImageOff,
  RefreshCw,
  Settings2,
  TriangleAlert,
  Zap,
} from "lucide-react";
import { LuEllipsis, LuEyeOff, LuLoaderCircle, LuPlus } from "react-icons/lu";
import { ApiError } from "../lib/apiError";
import { reason, toastError } from "../lib/toastError";
import { optimistic } from "../lib/optimistic";
import { cn } from "../lib/utils";

const PAGE_SIZES: PageSizeOption[] = [
  { label: "25", value: "25" },
  { label: "50", value: "50" },
  { label: "100", value: "100" },
  { label: "200", value: "200" },
];

const col = createColumnHelper<Artist>();

const SCAN_KEY = ["scanStatus"];
const REFRESH_KEY = ["refreshStatus"];

/** What a status poll answers. *note* stands in until the first answer. */
type JobStatus = { running?: boolean; note?: string; [k: string]: any };
type Progress = { state: "running" | "done" | "error"; text: string };

function scanText(s: JobStatus): string {
  if (s.state === "queued") return `Waiting for the running scan to finish (${s.position} ahead)...`;
  return (s.mode === "quick" ? "Quick scan" : "Full scan") +
    `: ${s.files_seen} files seen, ${s.artists_found} artists. ${s.message || ""}`;
}

function refreshText(s: JobStatus): string {
  const now = s.current
    ? ` (on: ${s.current}${s.elapsed ? " " + s.elapsed + "s" : ""})`
    : s.message ? ` (last: ${s.message})` : "";
  return `Refreshing following: ${s.queued || 0} queued, ${s.processed || 0} done${now}`;
}

export default function Artists() {
  const qc = useQueryClient();
  const [rowSelection, setRowSelection] = useState<RowSelectionState>({});
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("");
  const [sort, setSort] = useState("name");
  const [onlyMissing, setOnlyMissing] = useState(false);
  // The one line about the background job: running, done or gone wrong.
  const [progress, setProgress] = useState<Progress | null>(null);
  // On a phone the filters, sort and scan tools sit behind one button.
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [artworkOpen, setArtworkOpen] = useState(false);
  const [selectedArtworkOpen, setSelectedArtworkOpen] = useState(false);
  const [mergeOpen, setMergeOpen] = useState(false);
  // What the Tools menu says about the artwork that needs a person.
  const artwork = useArtworkReviewCount();

  // Add-by-link state.
  const [mbLink, setMbLink] = useState("");
  const [mbState, setMbState] = useState<Subscription>("subscribed");
  const [mbResult, setMbResult] = useState("");
  // The add-by-MusicBrainz row and the duplicate review stay out of the way
  // until asked for: they used to sit above the table on every visit.
  const [adding, setAdding] = useState(false);
  const [reviewingDups, setReviewingDups] = useState(false);
  const dups = useDuplicateCount();
  const [mbBusy, setMbBusy] = useState(false);

  // The list is paged, searched and sorted on the server (see
  // lib/artistsQuery.ts): only the page on screen is downloaded.
  const [colSorting, setColSorting] = useState<SortingState>([]);
  const [pageIndex, setPageIndex] = useState(0);
  const [pageSize, setPageSize] = useState("50");
  // Typing waits for a pause before asking the server.
  const [q, setQ] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setQ(search.trim().toLowerCase()), 250);
    return () => clearTimeout(t);
  }, [search]);
  // A different filter, search or sort starts again from the first page.
  const listShape = JSON.stringify([filter, q, onlyMissing, sort, colSorting, pageSize]);
  const [shownShape, setShownShape] = useState(listShape);
  const reshaped = shownShape !== listShape;
  if (reshaped) {
    setShownShape(listShape);
    setPageIndex(0);
  }
  const query: ArtistsQuery = {
    filter,
    q,
    onlyMissing,
    sort,
    col: colSorting[0]?.id ?? "",
    desc: colSorting[0]?.desc ?? false,
    page: reshaped ? 0 : pageIndex,
    size: pageSize,
  };
  const artistsKey = artistsPageKey(query);
  const list = useQuery({
    meta: { quietErrors: true }, // PageState shows it
    queryKey: artistsKey,
    queryFn: () => fetchArtistsPage(query),
    // Keep the previous page visible while the next one loads -- no blank
    // flash when changing the filter or the page.
    placeholderData: keepPreviousData,
  });
  const { data, isPlaceholderData } = list;
  const artists = useMemo(() => data?.artists ?? [], [data]);
  const matchingIds = useMemo(() => data?.ids ?? [], [data]);
  // The server keeps the page in range when the list shrinks.
  useEffect(() => {
    if (data && !isPlaceholderData && data.page !== pageIndex) setPageIndex(data.page);
  }, [data, isPlaceholderData, pageIndex]);
  const { data: stats } = useQuery({ queryKey: ["stats"], queryFn: () => api.stats() });

  const reloadArtists = () => qc.invalidateQueries({ queryKey: ["artists"] });
  const reloadStats = () => qc.invalidateQueries({ queryKey: ["stats"] });

  // Both jobs are polled only while they run: a failed poll keeps the last
  // answer, so polling goes on, and leaving the page ends it. Asking on mount
  // picks up a job that was already running.
  const scan = useQuery({
    queryKey: SCAN_KEY,
    queryFn: () => api.scanStatus() as Promise<JobStatus>,
    refetchInterval: (query) => (query.state.data?.running ? 1000 : false),
    staleTime: 0,
    gcTime: 0,
    retry: false,
    meta: { quietErrors: true }, // the progress line says so
  });
  const refresh = useQuery({
    queryKey: REFRESH_KEY,
    queryFn: () => api.refreshStatus() as Promise<JobStatus>,
    refetchInterval: (query) => (query.state.data?.running ? 2000 : false),
    staleTime: 0,
    gcTime: 0,
    retry: false,
    meta: { quietErrors: true },
  });
  // Only one library scan runs at a time, so the buttons become a Cancel.
  const scanning = !!scan.data?.running;
  // True while the followed-artist refresh is working, so the menu can say so.
  const refreshing = !!refresh.data?.running;

  const scanSeen = useRef(false);
  const scanTick = useRef(0);
  useEffect(() => {
    const s = scan.data;
    if (!s) return;
    if (s.running) {
      scanSeen.current = true;
      setProgress({ state: "running", text: s.note ?? scanText(s) });
      scanTick.current += 1;
      if (scanTick.current % 3 === 0) { reloadArtists(); reloadStats(); }
    } else if (scanSeen.current) {
      scanSeen.current = false;
      scanTick.current = 0;
      const ok = !s.message || s.message === "done";
      setProgress({ state: ok ? "done" : "error", text: "Scan finished: " + (s.message || "") });
      reloadArtists();
      reloadStats();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scan.data, scan.dataUpdatedAt]);

  const refreshSeen = useRef(false);
  useEffect(() => {
    const s = refresh.data;
    if (!s) return;
    if (s.running) {
      refreshSeen.current = true;
      setProgress({ state: "running", text: s.note ?? refreshText(s) });
    } else if (refreshSeen.current) {
      refreshSeen.current = false;
      setProgress({ state: "done", text: "Refresh finished." });
      reloadArtists();
      reloadStats();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refresh.data, refresh.dataUpdatedAt]);

  const pollFailed = (scanning && scan.isError) || (refreshing && refresh.isError);
  useEffect(() => {
    if (pollFailed) setProgress({ state: "error", text: "Couldn't check on progress. Trying again…" });
  }, [pollFailed, scan.errorUpdatedAt, refresh.errorUpdatedAt]);

  // A success clears itself; a failure stays until the next job.
  useEffect(() => {
    if (progress?.state !== "done") return;
    const t = setTimeout(() => setProgress(null), 4000);
    return () => clearTimeout(t);
  }, [progress]);

  // Starts polling a job that has just been asked for, saying *note* until the
  // first answer.
  async function watch(queryKey: typeof SCAN_KEY, note: string) {
    await qc.cancelQueries({ queryKey });
    qc.setQueryData<JobStatus>(queryKey, { running: true, note });
  }

  // Changes the page on screen; returns how to put it back.
  function patchPage(key: typeof artistsKey, change: (page: ArtistsPage) => ArtistsPage) {
    const before = qc.getQueryData<ArtistsPage>(key);
    qc.setQueryData<ArtistsPage>(key, (prev) => prev && change(prev));
    return () => qc.setQueryData<ArtistsPage>(key, before);
  }

  const withSubscription = (ids: number[], state: Subscription) => (page: ArtistsPage) => ({
    ...page,
    artists: page.artists.map((a) => (ids.includes(a.id) ? { ...a, subscription: state } : a)),
  });

  // Everything else that shows who is followed or ignored.
  function reloadRelated() {
    reloadStats();
    for (const queryKey of [["artist"], ["subscriptions"], ["ignored"], ["upcoming"], ["duplicates"]]) {
      qc.invalidateQueries({ queryKey });
    }
  }

  async function setSubscription(a: Artist, state: Subscription, error: string) {
    const key = artistsKey;
    await qc.cancelQueries({ queryKey: key });
    const ok = await optimistic({
      apply: () => {
        patchPage(key, withSubscription([a.id], state));
        return () => patchPage(key, withSubscription([a.id], a.subscription));
      },
      request: () => api.setSubscription(a.id, state),
      error,
    });
    // Only marked stale on success, so a row unfollowed by mistake under the
    // "Following" filter stays there to be followed again.
    qc.invalidateQueries({ queryKey: ["artists"], refetchType: ok ? "none" : "active" });
    reloadRelated();
  }

  function toggleSub(a: Artist, checked: boolean) {
    const notify = a.subscription === "notify";
    const state: Subscription = checked ? (notify ? "notify" : "subscribed") : "none";
    setSubscription(a, state, `Couldn't ${checked ? "follow" : "unfollow"} ${a.name}`);
  }

  function toggleNotify(a: Artist, checked: boolean) {
    const subbed = a.subscription === "subscribed" || a.subscription === "notify";
    const state: Subscription = checked ? "notify" : subbed ? "subscribed" : "none";
    setSubscription(a, state, `Couldn't change notifications for ${a.name}`);
  }

  function deselect(id: number) {
    setRowSelection((prev) => {
      const next = { ...prev };
      delete next[String(id)];
      return next;
    });
  }

  const without = (ids: number[]) => (page: ArtistsPage) => ({
    ...page,
    artists: page.artists.filter((x) => !ids.includes(x.id)),
    ids: page.ids.filter((x) => !ids.includes(x)),
    total: page.total - ids.length,
  });

  function reloadAll() {
    reloadArtists();
    reloadRelated();
  }

  // Ignoring is instant, so the toast carries an Undo that calls the same
  // endpoint with ignored=false and refetches the list.
  async function ignoreOne(id: number, name: string) {
    const key = artistsKey;
    await qc.cancelQueries({ queryKey: key });
    const ok = await optimistic({
      apply: () => patchPage(key, without([id])),
      request: () => api.setIgnore(id, true),
      error: `Couldn't ignore ${name}`,
    });
    reloadAll();
    if (!ok) return;
    deselect(id);
    toast(`Ignored ${name}`, {
      action: {
        label: "Undo",
        onClick: () =>
          api.setIgnore(id, false)
            .catch((err) => toastError(err, `Couldn't restore ${name}`))
            .finally(reloadAll),
      },
    });
  }

  const selectedIds = Object.keys(rowSelection).map(Number);
  const selCount = selectedIds.length;

  async function bulkSubscription(state: Subscription) {
    const ids = selectedIds;
    const count = ids.length;
    const key = artistsKey;
    await qc.cancelQueries({ queryKey: key });
    let previous = new Map<Subscription, number[]>();
    const ok = await optimistic({
      apply: () => patchPage(key, withSubscription(ids, state)),
      request: async () => {
        const r = await api.bulkSubscription(ids, state);
        // Unfollow drops each artist's Follow/Notify choice; the server says
        // what each was (selected rows may be on other pages), so Undo can put
        // every artist back the way it was.
        previous = new Map();
        if (state !== "none") return;
        for (const [id, was] of Object.entries(r.previous ?? {})) {
          if (was !== "none") previous.set(was, [...(previous.get(was) ?? []), Number(id)]);
        }
      },
      error: `Couldn't ${state === "none" ? "unfollow" : "follow"} the selected artists`,
    });
    reloadAll();
    if (!ok) return;
    setRowSelection({});
    if (state === "none" && previous.size) {
      toast(`Unfollowed ${count} artist${count === 1 ? "" : "s"}`, {
        action: {
          label: "Undo",
          onClick: () =>
            Promise.all([...previous].map(([s, ids]) => api.bulkSubscription(ids, s)))
              .catch((err) => toastError(err, "Couldn't restore them"))
              .finally(reloadAll),
        },
      });
    }
  }
  async function bulkIgnore() {
    const ids = selectedIds;
    const key = artistsKey;
    await qc.cancelQueries({ queryKey: key });
    const ok = await optimistic({
      apply: () => patchPage(key, without(ids.filter((id) => artists.some((a) => a.id === id)))),
      request: () => api.bulkIgnore(ids, true),
      error: "Couldn't ignore the selected artists",
    });
    reloadAll();
    if (!ok) return;
    setRowSelection({});
    toast(`Ignored ${ids.length} artist${ids.length === 1 ? "" : "s"}`, {
      action: {
        label: "Undo",
        onClick: () =>
          api.bulkIgnore(ids, false)
            .catch((err) => toastError(err, "Couldn't restore them"))
            .finally(reloadAll),
      },
    });
  }

  // The same jobs the page-wide Tools menu offers, aimed at the selection.
  const [bulkBusy, setBulkBusy] = useState("");
  function refreshSelected() {
    setBulkBusy("refresh");
    api.refreshArtists(selectedIds)
      .then((r) => watch(REFRESH_KEY, `Queued ${r.queued} artist${r.queued === 1 ? "" : "s"} for refresh...`))
      .catch((err) => toastError(err, "Couldn't queue the refresh"))
      .finally(() => setBulkBusy(""));
  }
  function rescanSelected() {
    setBulkBusy("scan");
    setProgress({ state: "running", text: `Rescanning ${selCount} artist${selCount === 1 ? "" : "s"}...` });
    api.scanArtists(selectedIds)
      .then((r) => {
        setProgress({
          state: r.failed ? "error" : "done",
          text: `Rescanned ${r.scanned} artist${r.scanned === 1 ? "" : "s"}` +
            (r.failed ? `, ${r.failed} failed` : "") + ".",
        });
        reloadAll();
      })
      .catch((err) => {
        setProgress({ state: "error", text: "Couldn't rescan." });
        toastError(err, "Couldn't rescan");
      })
      .finally(() => setBulkBusy(""));
  }

  function startScan(quick: boolean) {
    api.scan(quick).then((r: any) =>
      watch(
        SCAN_KEY,
        r.state === "queued"
          ? `Queued behind ${r.position} scan${r.position === 1 ? "" : "s"}...`
          : `${quick ? "Quick" : "Full"} scan started...`,
      ),
    ).catch((err) => {
      // Already queued or running elsewhere: follow that one instead.
      if (err instanceof ApiError && err.body?.state) {
        toast(reason(err));
        watch(SCAN_KEY, reason(err));
      } else {
        toastError(err, "Couldn't start the scan");
      }
    });
  }
  function cancelScan() {
    setProgress({ state: "running", text: "Cancelling scan..." });
    api.scanCancel()
      .catch((err) => toastError(err, "Couldn't cancel the scan"))
      .finally(() => scan.refetch());
  }
  function startRefresh() {
    api.refreshAll()
      .then(() => watch(REFRESH_KEY, "Refresh started..."))
      .catch((err) => toastError(err, "Couldn't start the refresh"));
  }

  function addByLink() {
    const link = mbLink.trim();
    if (!link || mbBusy) return;
    setMbBusy(true);
    setMbResult("Looking up...");
    api
      .addByLink(link, mbState)
      .then((r) => {
        setMbResult(
          r.status === "already"
            ? `You already follow ${r.name}.`
            : `${r.created ? "Added " : "Now following "}${r.name}. Fetching releases...`,
        );
        setMbLink("");
        reloadAll();
      })
      .catch((err) => {
        setMbResult("");
        toastError(err, "Couldn't add that artist");
      })
      .finally(() => setMbBusy(false));
  }

  const activeFilters = (filter ? 1 : 0) + (onlyMissing ? 1 : 0);
  const tucked = filtersOpen ? undefined : "max-md:hidden";

  const stat = (k: keyof Stats) => (stats ? stats[k] : "—");

  // TanStack column defs. Sorting/filtering stay server-side (the toolbar below
  // drives the query), so columns are not click-sortable here.
  const columns = [
    col.display({
      id: "select",
      // Every artist matching the filters, not just this page's.
      header: () => (
        <BoxCheck
          checked={matchingIds.length > 0 && matchingIds.every((id) => rowSelection[String(id)])}
          onChange={(v) =>
            setRowSelection((prev) => {
              const next = { ...prev };
              for (const id of matchingIds) {
                if (v) next[String(id)] = true;
                else delete next[String(id)];
              }
              return next;
            })
          }
          label="Select all"
        />
      ),
      cell: ({ row }) => (
        <BoxCheck
          checked={row.getIsSelected()}
          onChange={(v) => row.toggleSelected(v)}
          label={`Select ${row.original.name}`}
        />
      ),
      meta: { width: "3rem", align: "center" },
    }),
    col.accessor("name", {
      header: "Artist",
      enableSorting: false,
      // Takes what the other columns leave, and cuts long names short.
      meta: { cellClass: "w-full max-w-0" },
      cell: ({ row }) => (
        // Same 40px thumbnail the Following page uses, so an artist looks the
        // same wherever they're listed. AlbumArt keeps its vinyl placeholder
        // when the photo is missing or its link has gone dead.
        <div className="flex items-center gap-3">
          <AlbumArt src={row.original.image_url} boxSize="40px" rounded="md" />
          <div className="min-w-0 flex-1">
            <RouterLink to={`/artist/${row.original.id}`} className="block truncate leading-6 hover:underline max-md:leading-8">
              {row.original.name}
            </RouterLink>
            {/* The count columns fold in here on a phone (they're hidden
                there), so the table fits without scrolling sideways. */}
            <PhoneCounts a={row.original} />
          </div>
        </div>
      ),
    }),
    col.accessor((a) => (monitorsType(a, "album") ? missingOf(a.owned_albums, a.disc_albums) : undefined), {
      id: "albums",
      header: "Albums",
      sortUndefined: "last",
      sortDescFirst: true,
      cell: ({ row }) => (
        <OwnedTotal owned={row.original.owned_albums} total={row.original.disc_albums} monitored={monitorsType(row.original, "album")} />
      ),
      meta: { width: "5.5rem", align: "end", phoneHidden: true, help: <CountHeader label="Albums" /> },
    }),
    col.accessor((a) => (monitorsType(a, "ep") ? missingOf(a.owned_eps, a.disc_eps) : undefined), {
      id: "eps",
      header: "EPs",
      sortUndefined: "last",
      sortDescFirst: true,
      cell: ({ row }) => (
        <OwnedTotal owned={row.original.owned_eps} total={row.original.disc_eps} monitored={monitorsType(row.original, "ep")} />
      ),
      meta: { width: "5rem", align: "end", phoneHidden: true, help: <CountHeader label="EPs" /> },
    }),
    col.accessor((a) => (monitorsType(a, "single") ? missingOf(a.owned_singles, a.disc_singles) : undefined), {
      id: "singles",
      header: "Singles",
      sortUndefined: "last",
      sortDescFirst: true,
      cell: ({ row }) => (
        <OwnedTotal owned={row.original.owned_singles} total={row.original.disc_singles} monitored={monitorsType(row.original, "single")} />
      ),
      meta: { width: "5.5rem", align: "end", phoneHidden: true, help: <CountHeader label="Singles" /> },
    }),
    col.display({
      id: "follow",
      header: "Follow",
      cell: ({ row }) => {
        const a = row.original;
        const following = a.subscription === "subscribed" || a.subscription === "notify";
        const notifying = a.subscription === "notify";
        return (
          <FollowControl
            className="justify-end"
            compact
            name={a.name}
            following={following}
            notifying={notifying}
            onToggleFollow={() => toggleSub(a, !following)}
            onToggleNotify={() => toggleNotify(a, !notifying)}
          />
        );
      },
      meta: { width: "14rem", align: "end", cellClass: "max-md:w-px" },
    }),
    col.display({
      // Ignore lives behind "…": it's rare, and a visible button on every
      // one of thousands of rows sat right beside Follow.
      id: "more",
      header: () => <span className="sr-only">More</span>,
      cell: ({ row }) => (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              size="icon-xs"
              variant="ghost"
              className="text-muted-foreground pointer-coarse:size-9"
              aria-label={`More actions for ${row.original.name}`}
            >
              <LuEllipsis />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onSelect={() => ignoreOne(row.original.id, row.original.name)}>
              <LuEyeOff />
              Ignore artist
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      ),
      meta: { width: "2.5rem", align: "center" },
    }),
  ];

  return (
    <div>
      <h1 className="mb-2 text-2xl font-bold">Artists</h1>

      <p className="mb-3 text-muted-foreground">
        {stat("visible")} artists <Sep /> {stat("following")} following <Sep />{" "}
        {stat("upcoming_month")} upcoming this month <Sep />{" "}
        <RouterLink to="/ignored" className="inline-flex min-h-6 items-center hover:underline max-md:min-h-8">{stat("ignored")} ignored</RouterLink>
        {(dups.count > 0 || dups.dismissed > 0) && (
          <>
            {" "}<Sep />{" "}
            <button
              type="button"
              className="min-h-6 text-foreground underline-offset-4 hover:underline max-md:min-h-8"
              aria-expanded={reviewingDups}
              onClick={() => setReviewingDups((v) => !v)}
            >
              {dups.count > 0
                ? `${dups.count} possible duplicate${dups.count === 1 ? "" : "s"}`
                : `${dups.dismissed} duplicates set aside`}
            </button>
          </>
        )}
      </p>

      <MergeSuggestions
        shown={reviewingDups}
        onClose={() => setReviewingDups(false)}
        onMerged={() => { reloadArtists(); reloadStats(); }}
      />
      {/* Opened from the Tools menu; appears there once an artwork pass has run. */}
      <ArtworkReviewDialog open={artworkOpen} onOpenChange={setArtworkOpen} />
      {/* The same review, narrowed to the rows that are ticked. */}
      <ArtworkReviewDialog
        open={selectedArtworkOpen}
        onOpenChange={setSelectedArtworkOpen}
        ids={selectedIds}
      />
      <MergeSelectedDialog
        open={mergeOpen}
        onOpenChange={setMergeOpen}
        ids={selectedIds}
        onMerged={() => {
          setRowSelection({});
          reloadArtists();
          reloadStats();
          qc.invalidateQueries({ queryKey: ["duplicates"] });
          // Deleted rows would 404 on a refetch: drop the cached ones instead.
          qc.removeQueries({ queryKey: ["artist"] });
        }}
      />

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Input
          className="min-w-[14rem] flex-1 max-md:basis-full"
          type="search"
          aria-label="Filter artists"
          placeholder="Filter artists..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <Button
          variant="outline"
          className="md:hidden"
          aria-expanded={filtersOpen}
          onClick={() => setFiltersOpen((v) => !v)}
        >
          <ListFilter aria-hidden /> Filters
          {activeFilters > 0 && <span className="tabular-nums">({activeFilters})</span>}
        </Button>
        <Select value={filter || "all"} onValueChange={(v) => setFilter(v === "all" ? "" : v)}>
          <SelectTrigger className={cn("w-auto", tucked)} aria-label="Filter by following"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All</SelectItem>
            <SelectItem value="following">Following</SelectItem>
            <SelectItem value="subscribed">Follow only</SelectItem>
            <SelectItem value="notify">Notify</SelectItem>
            <SelectItem value="none">Not followed</SelectItem>
          </SelectContent>
        </Select>
        <Select value={sort} onValueChange={setSort}>
          <SelectTrigger className={cn("w-auto", tucked)} aria-label="Sort artists"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="name">Sort: Name</SelectItem>
            <SelectItem value="recent">Sort: Last checked</SelectItem>
          </SelectContent>
        </Select>
        <Button
          variant={onlyMissing ? "secondary" : "outline"}
          aria-pressed={onlyMissing}
          className={tucked}
          onClick={() => setOnlyMissing((v) => !v)}
        >
          Has missing
        </Button>
        <Button variant="outline" aria-expanded={adding} onClick={() => setAdding((v) => !v)}>
          <LuPlus aria-hidden /> Add artist
        </Button>
        {/* One menu for the jobs this page can start, each saying what it
            actually touches: two of them read local files and the third is the
            one that goes looking for missing artist information online. */}
        <DropdownMenu modal={false}>
          <DropdownMenuTrigger asChild>
            <Button variant="outline" className={tucked}>
              <Settings2 aria-hidden /> Tools
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="max-w-[22rem]">
            <DropdownMenuLabel>Artist information</DropdownMenuLabel>
            <ToolItem
              icon={<RefreshCw size={15} aria-hidden />}
              title={refreshing ? "Refreshing following..." : "Refresh following"}
              description="Asks MusicBrainz and Last.fm about every artist you follow: new releases, bios, images, genres. This is the one that fills in missing artist information."
              disabled={refreshing}
              onSelect={startRefresh}
            />
            {artwork.ready && (artwork.total > 0 || artwork.dismissed > 0) && (
              <>
                <DropdownMenuSeparator />
                <DropdownMenuLabel>Artwork</DropdownMenuLabel>
                <ToolItem
                  icon={<ImageOff size={15} aria-hidden />}
                  title={artwork.total ? `Find artwork (${artwork.total})` : "Find artwork"}
                  description={
                    artwork.total
                      ? `${artwork.total} ${artwork.total === 1 ? "artist has" : "artists have"} no artwork the app can load - pick one by hand, or set them aside.`
                      : "Nothing left to find, but the ones you set aside are here."
                  }
                  onSelect={() => setTimeout(() => setArtworkOpen(true), 0)}
                />
              </>
            )}
            <DropdownMenuSeparator />
            <DropdownMenuLabel>Music folder</DropdownMenuLabel>
            {scanning ? (
              <ToolItem
                icon={<CircleStop size={15} aria-hidden />}
                title="Cancel scan"
                description="Stop the running folder scan, or drop it from the queue."
                onSelect={cancelScan}
              />
            ) : (
              <>
                <ToolItem
                  icon={<FolderSearch size={15} aria-hidden />}
                  title="Full scan"
                  description="Re-reads every audio file in your music directory and rebuilds artist and track counts. Navidrome and Plex are scanned from Settings, not here."
                  onSelect={() => startScan(false)}
                />
                <ToolItem
                  icon={<Zap size={15} aria-hidden />}
                  title="Quick scan"
                  description="Same walk, but only files added or changed since the last scan - the fast one after dropping in a new album."
                  onSelect={() => startScan(true)}
                />
              </>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      {(adding || mbResult) && (
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Input
          autoFocus
          className="min-w-[18rem] flex-1"
          aria-label="MusicBrainz link or ID"
          placeholder="Monitor an artist by MusicBrainz link or ID..."
          value={mbLink}
          onChange={(e) => setMbLink(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addByLink(); } }}
        />
        <Select value={mbState} onValueChange={(v) => setMbState(v as Subscription)}>
          <SelectTrigger className="w-auto" aria-label="Follow or notify"><SelectValue /></SelectTrigger>
          <SelectContent>
            <SelectItem value="subscribed">Follow</SelectItem>
            <SelectItem value="notify">Follow + Notify</SelectItem>
          </SelectContent>
        </Select>
        <Button onClick={addByLink} disabled={mbBusy}>Add</Button>
        <span className="text-muted-foreground" role="status">{mbResult}</span>
      </div>
      )}

      {/* A background job's progress: one quiet line, not a banner. The status
          element stays put so that changes to it are announced. */}
      <div role="status">
        {progress && (
          <p className="mb-3 flex items-center gap-2 text-sm text-muted-foreground">
            {progress.state === "running" ? (
              <LuLoaderCircle aria-hidden className="size-3.5 shrink-0 motion-safe:animate-spin" />
            ) : progress.state === "done" ? (
              <Check aria-hidden className="size-3.5 shrink-0" />
            ) : (
              <TriangleAlert aria-hidden className="size-3.5 shrink-0 text-warning" />
            )}
            <span className="min-w-0 truncate" title={progress.text}>{progress.text}</span>
          </p>
        )}
      </div>

      <TableActionBar open={selCount > 0} count={selCount} onClear={() => setRowSelection({})}>
        <Button size="sm" variant="outline" onClick={() => bulkSubscription("subscribed")}>Follow</Button>
        <Button size="sm" variant="outline" onClick={() => bulkSubscription("notify")}>Follow + Notify</Button>
        <Button size="sm" variant="outline" onClick={() => bulkSubscription("none")}>Unfollow</Button>
        <Button size="sm" variant="outline" onClick={bulkIgnore}>Ignore</Button>
        {/* The page's own tools, narrowed to what's ticked. */}
        <DropdownMenu modal={false}>
          <DropdownMenuTrigger asChild>
            <Button size="sm" variant="outline">
              <Settings2 aria-hidden /> Tools
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="max-w-[22rem]">
            <DropdownMenuLabel>
              For the {selCount} selected
            </DropdownMenuLabel>
            <ToolItem
              icon={<RefreshCw size={15} aria-hidden />}
              title={bulkBusy === "refresh" ? "Queueing..." : "Refresh these artists"}
              description="Asks MusicBrainz and Last.fm about just these: new releases, bios, images, genres."
              disabled={!!bulkBusy}
              onSelect={refreshSelected}
            />
            <ToolItem
              icon={<FolderSearch size={15} aria-hidden />}
              title={bulkBusy === "scan" ? "Rescanning..." : "Rescan what you own"}
              description="Re-checks your libraries for these artists' albums and track counts. Scoped to their own folders, so it's quick."
              disabled={!!bulkBusy}
              onSelect={rescanSelected}
            />
            <ToolItem
              icon={<ImageOff size={15} aria-hidden />}
              title="Find artwork for these"
              description="Shows whatever the sources offer for the ones without a working picture, to pick by hand."
              onSelect={() => setTimeout(() => setSelectedArtworkOpen(true), 0)}
            />
            <DropdownMenuSeparator />
            <ToolItem
              icon={<GitMerge size={15} aria-hidden />}
              title="Merge into one artist"
              description={
                selCount < 2
                  ? "Select two or more artists that are really the same one."
                  : selCount > MERGE_MAX
                    ? `Merges up to ${MERGE_MAX} at a time.`
                    : "For when one artist shows up under several names. You pick which to keep and what it's called."
              }
              disabled={selCount < 2 || selCount > MERGE_MAX}
              onSelect={() => setTimeout(() => setMergeOpen(true), 0)}
            />
          </DropdownMenuContent>
        </DropdownMenu>
      </TableActionBar>

      <PageState query={list} empty={null} isEmpty={() => false} errorTitle="Couldn't load your artists.">
        <DataTable
          data={artists}
          columns={columns}
          getRowId={(a) => String(a.id)}
          enableRowSelection
          rowSelection={rowSelection}
          onRowSelectionChange={setRowSelection}
          compactPhone
          emptyText={onlyMissing ? "No followed artists are missing releases." : "No artists. Run a library scan from the toolbar."}
          initialPageSize={50}
          pageSizeOptions={PAGE_SIZES}
          summary={(shown, total) => (total ? `Showing ${shown} of ${total} artists` : "")}
          server={{
            total: data?.total ?? 0,
            pageIndex,
            onPageIndexChange: setPageIndex,
            pageSize,
            onPageSizeChange: setPageSize,
            sorting: colSorting,
            onSortingChange: setColSorting,
          }}
        />
      </PageState>
    </div>
  );
}

function Sep() {
  return <span className="mx-1.5 text-muted-foreground">/</span>;
}

// Whether an artist monitors a release type (monitor_types is a comma list of
// album,ep,single). Unmonitored types are shown as a dash, not owned/total.
function monitorsType(a: Artist, type: string): boolean {
  return (a.monitor_types || "").split(",").includes(type);
}

// Missing count for a type: total - owned. Undefined until owned/total are
// synced (owned is null even on rows whose disc_* was cached by older code),
// so those rows sort last and read as unknown rather than "owns none".
function missingOf(owned?: number | null, total?: number | null): number | undefined {
  if (owned == null || total == null) return undefined;
  return total - owned;
}

// The Albums / EPs / Singles counts as one line under the name, for phones.
// Only the monitored types that have a discography yet.
function PhoneCounts({ a }: { a: Artist }) {
  const parts = (
    [
      ["album", "Albums", a.owned_albums, a.disc_albums],
      ["ep", "EPs", a.owned_eps, a.disc_eps],
      ["single", "Singles", a.owned_singles, a.disc_singles],
    ] as const
  ).filter(([type, , , total]) => monitorsType(a, type) && !!total);
  if (!parts.length) return null;
  return (
    <p className="truncate text-sm text-muted-foreground md:hidden">
      {parts.map(([type, label, owned, total], i) => (
        <span key={type}>
          {i > 0 && " · "}
          {label} <OwnedTotal owned={owned} total={total} monitored />
        </span>
      ))}
    </p>
  );
}

// "owned/total" cell. Muted em dash when the type isn't monitored or isn't
// synced yet (owned null); warning-coloured and semibold with a "N missing" title and
// screen-reader text when something's missing (colour is not the only signal),
// muted once fully owned.
function OwnedTotal({
  owned,
  total,
  monitored,
}: {
  owned?: number | null;
  total?: number | null;
  monitored: boolean;
}) {
  if (!monitored || owned == null || total == null)
    return <span className="text-muted-foreground" aria-label="Not tracked">{"\u2014"}</span>;
  const missing = total - owned;
  if (missing > 0)
    return (
      <span className="font-semibold text-warning" title={`${missing} missing`}>
        {owned}/{total}
        <span className="sr-only"> ({missing} missing)</span>
      </span>
    );
  return <span className="text-muted-foreground">{owned}/{total}</span>;
}

// The legend for an owned/total column: a button, so that a tap opens it too
// (tooltips otherwise stay shut on touch screens).
function CountHeader({ label }: { label: string }) {
  const [open, setOpen] = useState(false);
  return (
    <Tooltip open={open} onOpenChange={setOpen}>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label={`About the ${label} column`}
          className="inline-flex size-6 shrink-0 cursor-help items-center justify-center rounded-sm align-middle outline-none focus-visible:ring-2 focus-visible:ring-ring pointer-coarse:size-8"
          // Both default to closing the tooltip.
          onPointerDown={(e) => e.preventDefault()}
          onClick={(e) => { e.preventDefault(); setOpen(true); }}
          onBlur={() => setOpen(false)}
        >
          <Info aria-hidden className="size-3.5" />
        </button>
      </TooltipTrigger>
      <TooltipContent>
        owned / released. Highlighted when some are missing; {"\u2014"} means not monitored or not synced yet.
      </TooltipContent>
    </Tooltip>
  );
}
