import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createColumnHelper, type RowSelectionState } from "@tanstack/react-table";
import { Link as RouterLink, useNavigate, useParams } from "react-router";
import { toast } from "sonner";
import {
  LuArrowLeft,
  LuBan,
  LuBookmark,
  LuBookmarkCheck,
  LuEllipsis,
  LuFolderSearch,
  LuGitMerge,
  LuLink,
  LuLoaderCircle,
  LuRefreshCw,
  LuSettings2,
  LuSquareLibrary,
} from "react-icons/lu";
import { AlbumArt } from "../components/AlbumArt";
import { useOpenArtist } from "../components/ArtistLink";
import { AlbumLinks } from "../components/AlbumLinks";
import { ArtistArtwork } from "../components/ArtistArtwork";
import { ServiceIcon } from "../components/ServiceIcon";
import { ToolItem } from "../components/ToolItem";
import { PreviewPlayButton, type PreviewTrack } from "../components/PreviewPlayer";
import { UniqueSparkle } from "../components/UniqueSparkle";
import { BoxCheck } from "../components/BoxCheck";
import { useWanted } from "../components/Wanted";
import { DataTable } from "../components/DataTable";
import { TableActionBar } from "../components/TableActionBar";
import { FollowControl } from "../components/FollowControl";
import { NotFound, PageState } from "../components/PageState";
import { api, art } from "../api";
import type {
  Artist,
  ArtistDetail as ArtistDetailT,
  DiscographyItem,
  DiscographyResponse,
  Subscription,
  SimilarArtist,
} from "../types";
import { formatDate, shortQuality, timeAgo } from "../lib/format";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "../components/ui/accordion";
import { Badge } from "../components/ui/badge";
import { Button, buttonVariants } from "../components/ui/button";
import { ButtonGroup } from "../components/ui/button-group";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "../components/ui/alert-dialog";
import { Input } from "../components/ui/input";
import { RadioGroup, RadioGroupItem } from "../components/ui/radio-group";
import { Skeleton } from "../components/ui/skeleton";
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "../components/ui/dropdown-menu";
import { Progress } from "../components/ui/progress";
import { Tooltip, TooltipContent, TooltipTrigger } from "../components/ui/tooltip";
import { useBackLink } from "../components/ScrollMemory";
import { statusBadge } from "../lib/status";
import { titleKey } from "@/lib/titleKey";
import { optimistic } from "../lib/optimistic";
import { reason, toastError } from "../lib/toastError";
import { usePageTitle } from "../lib/usePageTitle";

const greenBadge = "bg-success/10 text-success";

// One suggested artist. Clicking it opens their page whether or not they're in
// the library yet: an artist we've never seen is created on the way there and
// filled in from Last.fm and MusicBrainz.
function SimilarChip({
  s,
  busy,
  onOpen,
}: {
  s: SimilarArtist;
  busy: boolean;
  onOpen: (name: string, artistId: number | null) => void;
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          disabled={busy}
          onClick={() => onOpen(s.name, s.artist_id ?? null)}
          className="inline-flex min-h-6 items-center disabled:opacity-60 max-sm:min-h-8"
        >
          <Badge variant="secondary" className={s.owned ? greenBadge : undefined}>
            {s.name}
            {busy && <LuLoaderCircle aria-label="Opening" className="ml-1 animate-spin" />}
          </Badge>
        </button>
      </TooltipTrigger>
      <TooltipContent>
        {s.owned ? "Owned" : s.artist_id ? "Open their page" : `Open ${s.name}`}
      </TooltipContent>
    </Tooltip>
  );
}

// The artist's best-known tracks, playable right under the header: the full
// song when one of your libraries has it, a 30-second sample otherwise. Every
// track plays through the one docked player (see components/PreviewPlayer).
function TopTracks({ artistId }: { artistId: number }) {
  const { data } = useQuery({
    queryKey: ["topTracks", artistId],
    queryFn: () => api.artistTopTracks(artistId, 5),
    staleTime: 60 * 60_000,
  });
  const tracks = data?.tracks ?? [];
  const queue: PreviewTrack[] = tracks.map((t) => ({
    title: t.name,
    artist: data?.artist,
    artistId,
    album: t.album,
    url: t.url,
    // t.library is the server when it's ours, the catalogue when it's a
    // sample; either way it's where the audio comes from.
    note: t.library ?? null,
    noteUrl: t.library_url ?? null,
    noteIcon: t.library_icon ?? null,
    src: t.stream,
  }));
  if (!tracks.length) return null;

  return (
    <div className="my-4">
      <p className="mb-1.5 text-muted-foreground">Top tracks</p>
      <div className="flex flex-wrap gap-2">
        {tracks.map((t, i) => (
          <div
            key={t.name}
            className={
              "relative flex max-w-[18rem] items-center gap-2 rounded-md border px-2 py-1.5" +
              (t.full ? " pr-7" : "")
            }
          >
            <PreviewPlayButton queue={queue} index={i} />
            <div className="min-w-0">
              <p className="truncate text-sm">
                {t.url ? (
                  <a href={t.url} target="_blank" rel="noopener noreferrer" className="inline-block min-h-6 max-w-full truncate align-middle hover:underline max-sm:min-h-8 max-sm:leading-8">
                    {t.name}
                  </a>
                ) : (
                  t.name
                )}
              </p>
              {typeof t.playcount === "number" && (
                <p className="truncate text-xs text-muted-foreground">
                  {t.playcount.toLocaleString()} plays
                </p>
              )}
            </div>
            {/* A corner mark for "this one plays in full from your library" --
                which library it is belongs in the tooltip, not five times over
                in the list. */}
            {t.full && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <span className="absolute top-1.5 right-1.5 text-muted-foreground">
                    <LuSquareLibrary aria-label={`In your ${t.library} library`} />
                  </span>
                </TooltipTrigger>
                <TooltipContent>In your {t.library} library</TooltipContent>
              </Tooltip>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

// Every quality you hold it in; older responses only carried the best.
function heldFormats(it: DiscographyItem): string[] {
  if (it.owned_formats?.length) return it.owned_formats;
  return it.owned_format ? [it.owned_format] : [];
}

// The second line of a phone row: the year, and what you have it as.
function PhoneDetails({ it }: { it: DiscographyItem }) {
  const d = it.release_date;
  const parts = [
    // A full date is cut to its year; a partial one says what is known.
    !d ? "TBA" : d.length > 7 ? d.slice(0, 4) : formatDate(d),
    ...heldFormats(it).map((f) => shortQuality(f)),
    ...(it.owned_sources ?? []).map((src) => shortSource(src.label)),
    ...(it.owned_covered ? ["covered"] : []),
  ];
  return <span className="text-xs text-muted-foreground">{parts.join(" · ")}</span>;
}

// Compact source label for the owned tags. The server reports which software
// it runs, so the label is already its real name ("Navidrome"); this only
// trims a still-generic "Subsonic / Navidrome" down to one word.
function shortSource(label: string): string {
  return label.split("/").pop()!.trim();
}
const grayBadge = "bg-muted text-muted-foreground";

// The service marks in the header: greyed back until the pointer is on them,
// matching the row of links on an album page.
const SERVICE_ICON =
  "grayscale opacity-45 transition group-hover:grayscale-0 group-hover:opacity-100";
const SERVICE_LINK = "group inline-flex size-6 items-center justify-center max-sm:size-8";

const CATS: [keyof DiscographyResponse["groups"], string][] = [
  ["album", "Albums"],
  ["ep", "EPs"],
  ["single", "Singles"],
];

// One flattened discography row, tagged with its release type.
type DiscoRow = { it: DiscographyItem; type: string; label: string };
const dcol = createColumnHelper<DiscoRow>();

// How many similar-artist chips to show before the "show more".
const SIMILAR_SHOWN = 10;

// The most albums one bulk request takes.
const BULK_MAX = 1000;

const rowKey = (it: DiscographyItem) => it.mbid || it.title;

// Below Tailwind's `sm`: the discography table drops to title and ownership.
const WIDE = "(min-width: 40rem)";
function usePhone() {
  const [phone, setPhone] = useState(() => window.matchMedia?.(WIDE).matches === false);
  useEffect(() => {
    const query = window.matchMedia?.(WIDE);
    if (!query) return;
    const update = () => setPhone(!query.matches);
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  return phone;
}

// The server keeps UTC times as "2026-11-14 21:05:01".
function CheckedAt({ at }: { at: string }) {
  const date = new Date(at.replace(" ", "T") + "Z");
  if (isNaN(date.getTime())) return <>checked {at}</>;
  return (
    <>
      checked{" "}
      <time dateTime={date.toISOString()} title={date.toLocaleString()}>
        {timeAgo(date.getTime() / 1000)}
      </time>
    </>
  );
}

// Four lines of biography, so it doesn't push the albums off the screen.
function Bio({ text }: { text: string }) {
  const box = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [cut, setCut] = useState(false);
  useEffect(() => {
    const el = box.current;
    if (!el || open) return;
    const measure = () => setCut(el.scrollHeight > el.clientHeight + 1);
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [text, open]);
  return (
    <div className="my-4 text-muted-foreground">
      <div ref={box} id="artist-bio" className={"whitespace-pre-line" + (open ? "" : " line-clamp-4")}>
        {text}
      </div>
      {(cut || open) && (
        <Button
          size="xs"
          variant="ghost"
          className="mt-1 max-sm:h-8"
          aria-expanded={open}
          aria-controls="artist-bio"
          onClick={() => setOpen((v) => !v)}
        >
          {open ? "Show less" : "Read more"}
        </Button>
      )}
    </div>
  );
}

// The shape of the header, with the picture's space held.
const headerSkeleton = (
  <div className="flex flex-wrap items-start gap-4" aria-hidden>
    <Skeleton className="size-[120px]" />
    <div className="flex flex-col gap-2">
      <Skeleton className="h-8 w-56" />
      <Skeleton className="h-4 w-40" />
      <Skeleton className="h-6 w-24" />
    </div>
  </div>
);

const notFound = { title: "Artist not found", message: "There is no artist at this address.", backTo: "/artists", backLabel: "All artists" };

export default function ArtistDetail() {
  const { id: idParam = "" } = useParams();
  const id = /^\d+$/.test(idParam) ? Number(idParam) : null;

  // An artist created by clicking their name is at the front of the refresh
  // queue, so poll until that pass stamps last_checked: the page fills itself
  // in (MusicBrainz id, releases, counts) instead of needing a reload.
  const query = useQuery({
    queryKey: ["artist", id],
    meta: { quietErrors: true }, // PageState shows it
    queryFn: () => api.artist(id!),
    enabled: id !== null,
    refetchInterval: (q) => (q.state.data && !q.state.data.last_checked ? 3000 : false),
  });
  const missing = id === null || (!query.data && (query.error as { status?: number } | null)?.status === 404);
  usePageTitle(missing ? "Artist not found" : (query.data?.name ?? "Artist"));

  if (id === null) return <NotFound {...notFound} />;
  return (
    <PageState query={query} empty={null} notFound={notFound} skeleton={headerSkeleton} errorTitle="Couldn't load this artist." errorIsHeading>
      {/* Keyed: nothing chosen on one artist carries over to the next. */}
      {(artist) => <ArtistView key={id} id={id} artist={artist} />}
    </PageState>
  );
}

function ArtistView({ id, artist }: { id: number; artist: ArtistDetailT }) {
  const qc = useQueryClient();
  const phone = usePhone();
  // Back to the page you came from (Discover, an album, the artist list),
  // where you left it; the artist list when you arrived from outside.
  const back = useBackLink("/artists", "All artists", true);

  const { data: settings } = useQuery({
    queryKey: ["settings"],
    queryFn: () => api.settings(),
    // Settings barely move; without this every artist page opened re-fetched
    // the whole settings payload.
    staleTime: 5 * 60_000,
  });
  // Similar-artist suggestions, from every source in the user's order.
  const { data: similar } = useQuery({
    queryKey: ["similarArtists", artist.name],
    queryFn: () => api.similarArtists(artist.name),
    enabled: !!artist.name,
    staleTime: 10 * 60_000,
  });

  // The genre tags stored on the artist row, without repeats.
  const genreTags = useMemo(() => {
    const seen = new Set<string>();
    const out: string[] = [];
    for (const raw of (artist.genres || "").split(",")) {
      const t = raw.trim();
      if (!t || seen.has(t.toLowerCase())) continue;
      seen.add(t.toLowerCase());
      out.push(t);
    }
    return out;
  }, [artist.genres]);

  const {
    data: discoData,
    isError: discoError,
    error: discoFailure,
    isFetching: discoFetching,
    refetch: refetchDisco,
  } = useQuery({
    queryKey: ["discography", id],
    meta: { quietErrors: true }, // shows its own error
    queryFn: () => api.discography(id),
  });

  // How many songs each EP/single keeps off the albums. The first request for
  // an artist starts that pass server-side (it reads tracklists one release at
  // a time), so poll while it runs and show stale counts meanwhile.
  // Off by setting: no badge, and the tracklists behind it are never read.
  const showUnique = settings ? settings.show_unique_tags !== "false" : true;
  const { data: exclusives } = useQuery({
    queryKey: ["exclusives", id],
    queryFn: () => api.artistExclusives(id),
    enabled: !!artist.mbid && showUnique,
    refetchInterval: (q) => (q.state.data?.running ? 4000 : false),
    staleTime: 60 * 60_000,
  });
  const uniqueProgress = exclusives?.progress?.total
    ? Math.round(((exclusives.progress.done ?? 0) / exclusives.progress.total) * 100)
    : 0;
  function uniqueCount(it: DiscographyItem) {
    const counts = showUnique ? exclusives?.counts : null;
    if (!counts) return null;
    return counts[it.mbid || "t:" + titleKey(it.title)] ?? null;
  }

  const [hiddenCats, setHiddenCats] = useState<Set<string>>(new Set());
  const [subBusy, setSubBusy] = useState(false);
  const [mtypes, setMtypes] = useState<Set<string>>(new Set());
  const [mtypeResult, setMtypeResult] = useState("");
  const [refreshLabel, setRefreshLabel] = useState("Refresh now");
  const [toolsOpen, setToolsOpen] = useState(false);
  const [linksOpen, setLinksOpen] = useState(false);
  const [scanBusy, setScanBusy] = useState(false);
  const [scanResult, setScanResult] = useState("");

  // Discography table: search / owned filter / row selection (shared across the
  // three per-type tables via the rowKey-keyed selection record).
  // Opening a suggested artist creates their library row (seeded with whatever
  // is already known about them) and goes there, so a name is always a page.
  const { open: openSimilar, opening: openingSimilar } = useOpenArtist();

  const [showAllSimilar, setShowAllSimilar] = useState(false);
  const similarArtists = similar?.artists ?? [];

  const [discoSearch, setDiscoSearch] = useState("");
  const [ownedFilter, setOwnedFilter] = useState<"all" | "owned" | "unowned">("all");
  const [rowSelection, setRowSelection] = useState<RowSelectionState>({});

  // A refresh that finds the MusicBrainz id after the page opened (a brand-new
  // artist, or one MusicBrainz was down for) should fill the discography in.
  const discoMbid = discoData?.mbid;
  useEffect(() => {
    if (artist.mbid && !discoMbid) refetchDisco();
  }, [artist.mbid, discoMbid, refetchDisco]);

  // Seed editable local state from the fetched artist / settings.
  useEffect(() => {
    setMtypes(new Set((artist.monitor_types ?? "album,ep").split(",").filter(Boolean)));
  }, [artist]);
  useEffect(() => {
    if (!settings) return;
    setHiddenCats(new Set((settings.discography_autohide || "").split(",").filter(Boolean)));
  }, [settings]);

  // Derive discography display state from the query result.
  const disco: DiscographyResponse | null = discoData && discoData.mbid ? discoData : null;
  const discoSource = disco ? "(from MusicBrainz)" : "";
  const discoMsg = !discoData
    ? "Loading from MusicBrainz..."
    : "No MusicBrainz match for this artist yet. Use Tools above to match a MusicBrainz URL.";

  // Flatten the grouped discography into typed rows.
  const tagged: DiscoRow[] = disco
    ? CATS.flatMap(([key, label]) => (disco.groups[key] || []).map((it) => ({ it, type: key as string, label })))
    : [];
  // The headline count reflects only the release types you're monitoring.
  // Releases marked "not interested" stay listed but count for nothing.
  const monitored = tagged.filter((t) => mtypes.has(t.type) && !t.it.not_interested);
  const totalCount = monitored.length;
  const ownedCount = monitored.filter((t) => t.it.owned).length;

  const { isWanted, setWanted } = useWanted();
  const wantRef = (it: DiscographyItem) => ({
    artist: artist.name,
    album: it.title,
    mbid: it.mbid,
    release_date: it.release_date,
    image: it.image_url,
  });
  const q = discoSearch.trim().toLowerCase();
  const matches = tagged
    .filter((t) => !q || t.it.title.toLowerCase().includes(q))
    .filter(
      (t) =>
        ownedFilter === "all" ||
        (ownedFilter === "owned" ? !!t.it.owned : !t.it.owned && !t.it.not_interested),
    );
  const rowsFor = (type: string) =>
    matches.filter((t) => t.type === type).sort((a, b) => (b.it.release_date || "").localeCompare(a.it.release_date || ""));
  const statFor = (type: string) => {
    const all = tagged.filter((t) => t.type === type && !t.it.not_interested);
    return { owned: all.filter((t) => t.it.owned).length, total: all.length };
  };
  // Accordions start open unless the type is auto-hidden in settings.
  const openCats = ["album", "ep", "single"].filter((k) => !hiddenCats.has(k));
  const selCount = Object.keys(rowSelection).length;

  function albumHref(it: DiscographyItem) {
    const qs = new URLSearchParams({ artist: artist.name, title: it.title, from: "artist", artist_id: String(id) });
    if (it.mbid) qs.set("mbid", it.mbid);
    if (it.release_date) qs.set("date", it.release_date);
    if (it.image_url) qs.set("img", it.image_url);
    return "/album?" + qs.toString();
  }
  // Flags are flipped in the cached discography first, then saved.
  function patchItems(keys: Set<string>, patch: Partial<DiscographyItem>) {
    void qc.cancelQueries({ queryKey: ["discography", id] });
    qc.setQueryData<DiscographyResponse>(["discography", id], (prev) => {
      if (!prev) return prev;
      const groups = { ...prev.groups };
      (Object.keys(groups) as (keyof typeof groups)[]).forEach((k) => {
        groups[k] = groups[k].map((it) => (keys.has(rowKey(it)) ? { ...it, ...patch } : it));
      });
      return { ...prev, groups };
    });
  }

  // The Artists list and Missing read cached counts, and the server may see
  // ownership differently (a library copy can't be unmarked): ask again.
  function ownershipChanged() {
    for (const queryKey of [["discography", id], ["artists"], ["libraryGaps"], ["wishlist"]]) {
      void qc.invalidateQueries({ queryKey });
    }
  }

  function saveOwned(items: DiscographyItem[], owned: boolean, error: string) {
    const keys = new Set(items.map(rowKey));
    return optimistic({
      apply: () => {
        patchItems(keys, { owned });
        return () => patchItems(keys, { owned: !owned });
      },
      request: async () => {
        if (items.length === 1) return api.setAlbumOwned(id, items[0]!.title, owned, items[0]!.mbid);
        for (let i = 0; i < items.length; i += BULK_MAX) {
          const part = items.slice(i, i + BULK_MAX).map((it) => ({ title: it.title, mbid: it.mbid }));
          await api.setAlbumsOwned(id, part, owned);
        }
      },
      error,
    }).then((ok) => {
      ownershipChanged();
      return ok;
    });
  }

  function bulkOwned(owned: boolean) {
    // Only what changes, so that Undo puts back exactly that.
    const items = tagged.map((t) => t.it).filter((it) => rowSelection[rowKey(it)] && !!it.owned !== owned);
    setRowSelection({});
    if (!items.length) return;
    const what = items.length === 1 ? items[0]!.title : `${items.length.toLocaleString()} releases`;
    void saveOwned(items, owned, `Couldn't change ${what}`).then((ok) => {
      if (!ok) return;
      toast.success(`Marked ${what} ${owned ? "owned" : "not owned"}`, {
        action: { label: "Undo", onClick: () => void saveOwned(items, !owned, `Couldn't undo ${what}`) },
      });
    });
  }
  function bulkWant() {
    tagged
      .filter((t) => rowSelection[rowKey(t.it)] && !isWanted(wantRef(t.it)))
      .forEach((t) => setWanted(wantRef(t.it), true, true));
    setRowSelection({});
  }
  function bulkNotInterested(on: boolean) {
    tagged.filter((t) => rowSelection[rowKey(t.it)]).forEach((t) => setNotInterested(t.it, on));
    setRowSelection({});
  }

  // Columns shared by the three per-type tables. Selection is keyed by rowKey
  // (unique across types), so a single rowSelection record drives them all.
  const discoColumns = [
    dcol.display({
      id: "select",
      header: ({ table }) => (
        <BoxCheck checked={table.getIsAllRowsSelected()} onChange={(v) => table.toggleAllRowsSelected(v)} label="Select all" />
      ),
      cell: ({ row }) => (
        <BoxCheck checked={row.getIsSelected()} onChange={(v) => row.toggleSelected(v)} label={`Select ${row.original.it.title}`} />
      ),
      meta: { width: "2.5rem", align: "center" as const },
    }),
    dcol.accessor((r) => r.it.title, {
      id: "title",
      header: "Title",
      enableSorting: false,
      cell: ({ row }) => {
        const it = row.original.it;
        return (
          <div className={"flex min-w-0 items-center gap-2" + (it.not_interested ? " text-muted-foreground *:first:opacity-50" : "")}>
            <AlbumArt
              src={it.image_url}
              boxSize={phone ? "48px" : "100px"}
              resolve={{ artist: artist.name, title: it.title, mbid: it.mbid }}
            />
            <div className="flex min-w-0 flex-col items-start gap-0.5 sm:flex-row sm:items-center sm:gap-2">
              <RouterLink to={albumHref(it)} className="inline-flex min-h-6 items-center break-words hover:underline max-sm:min-h-8 max-md:wrap-anywhere">{it.title}</RouterLink>
              {it.not_interested && (
                <Badge variant="outline" className="whitespace-nowrap text-muted-foreground">
                  Not interested
                </Badge>
              )}
              {!it.owned && isWanted(wantRef(it)) && (
                <Badge variant="outline" className="gap-1 whitespace-nowrap border-brand/40 text-brand">
                  <LuBookmarkCheck aria-hidden /> Wanted
                </Badge>
              )}
              {/* EPs and singles: how much of this record the library hasn't
                  got. Nothing missing earns no tag -- the absence is the
                  answer. */}
              {row.original.type !== "album" && (uniqueCount(it)?.unique ?? 0) > 0 && (
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Badge variant="outline" className="gap-1 whitespace-nowrap">
                      <UniqueSparkle />
                      {uniqueCount(it)!.unique}
                    </Badge>
                  </TooltipTrigger>
                  <TooltipContent>
                    {uniqueCount(it)!.unique} of {uniqueCount(it)!.total}{" "}
                    {uniqueCount(it)!.total === 1 ? "song" : "songs"} here{" "}
                    {uniqueCount(it)!.unique === 1 ? "isn't" : "aren't"} in your library
                  </TooltipContent>
                </Tooltip>
              )}
              {phone && <PhoneDetails it={it} />}
            </div>
          </div>
        );
      },
      meta: { cellClass: "max-sm:w-full max-sm:whitespace-normal" },
    }),
    dcol.accessor((r) => r.it.release_date, {
      id: "released",
      header: "Released",
      enableSorting: false,
      cell: ({ row }) => {
        const d = row.original.it.release_date;
        return <span className="text-muted-foreground">{d ? formatDate(d) : "TBA"}</span>;
      },
      meta: { width: "9rem" },
    }),
    dcol.display({
      id: "owned",
      header: "Owned",
      cell: ({ row }) => {
        const it = row.original.it;
        const sources = it.owned_sources ?? [];
        const held = heldFormats(it);
        return (
          <div className="flex flex-col items-center gap-1">
            <BoxCheck
              checked={!!it.owned}
              onChange={(v) => toggleOwned(it, v)}
              label={it.owned ? `Mark ${it.title} not owned` : `Mark ${it.title} owned`}
            />
            {!phone && it.owned_covered && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <Badge variant="outline" className="px-1 py-0 text-xs leading-4 text-muted-foreground">
                    covered
                  </Badge>
                </TooltipTrigger>
                <TooltipContent>Every song on it is in your library</TooltipContent>
              </Tooltip>
            )}
            {!phone && (sources.length > 0 || held.length > 0) && (
              <div className="flex flex-wrap justify-center gap-1">
                {/* What you've got, in shorthand: FLAC24, 320... */}
                {held.map((fmt) => (
                  <Badge
                    key={fmt}
                    variant="outline"
                    className={`whitespace-nowrap px-1 py-0 text-xs leading-4 ${statusBadge("ok")}`}
                    title={`You have this in ${fmt}`}
                  >
                    {shortQuality(fmt)}
                  </Badge>
                ))}
                {sources.map((s) => (
                  <Badge
                    key={s.key}
                    variant="secondary"
                    className={`${greenBadge} whitespace-nowrap px-1 py-0 text-xs leading-4`}
                  >
                    {shortSource(s.label)}
                  </Badge>
                ))}
              </div>
            )}
          </div>
        );
      },
      meta: { width: phone ? "2.5rem" : "10.5rem", align: "center" as const },
    }),
    dcol.display({
      id: "more",
      header: () => <span className="sr-only">More</span>,
      cell: ({ row }) => {
        const it = row.original.it;
        return (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                size="icon-xs"
                variant="ghost"
                className="text-muted-foreground max-sm:size-8 pointer-coarse:size-9"
                aria-label={`More actions for ${it.title}`}
              >
                <LuEllipsis />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {/* Can't get it yet (not out, or nowhere to download it) but
                  don't want to forget it: Missing > Wanted. */}
              <DropdownMenuItem onSelect={() => setWanted(wantRef(it), !isWanted(wantRef(it)))}>
                {isWanted(wantRef(it)) ? <LuBookmarkCheck /> : <LuBookmark />}
                {isWanted(wantRef(it)) ? "Remove from Wanted" : "Want"}
              </DropdownMenuItem>
              {/* A remix album, instrumentals, a live record: not one to
                  chase, so it leaves the counts and Missing. */}
              {it.mbid && (
                <DropdownMenuItem onSelect={() => setNotInterested(it, !it.not_interested)}>
                  <LuBan />
                  {it.not_interested ? "Interested again" : "Not interested"}
                </DropdownMenuItem>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        );
      },
      meta: { width: "2.5rem", align: "center" as const },
    }),
  ];

  // A phone has no room for the date column: it goes under the title.
  const columns = phone ? discoColumns.filter((c) => c.id !== "released") : discoColumns;

  function renderTable(rows: DiscoRow[]) {
    return (
      <div className="mt-2">
        <DataTable
          data={rows}
          columns={columns}
          compactPhone
          getRowId={(r) => rowKey(r.it)}
          enableRowSelection
          rowSelection={rowSelection}
          onRowSelectionChange={setRowSelection}
          initialPageSize={25}
          prefetchUrl={(r) => (r.it.image_url ? art(r.it.image_url) : null)}
          emptyText="No albums match."
        />
      </div>
    );
  }

  function changeSub(state: Subscription) {
    const set = (subscription: Subscription) =>
      qc.setQueryData<ArtistDetailT>(["artist", id], (prev) => prev && { ...prev, subscription });
    const previous = artist.subscription;
    setSubBusy(true);
    void optimistic({
      apply: () => {
        void qc.cancelQueries({ queryKey: ["artist", id] });
        set(state);
        return () => set(previous);
      },
      request: () => api.setSubscription(id, state),
      error: "Couldn't change following",
    }).then((ok) => {
      setSubBusy(false);
      if (!ok) return;
      for (const queryKey of [["artists"], ["subscriptions"], ["stats"], ["upcoming"]]) {
        void qc.invalidateQueries({ queryKey });
      }
    });
  }

  const following = artist.subscription === "subscribed" || artist.subscription === "notify";
  const notifyOn = artist.subscription === "notify";

  function setNotInterested(item: DiscographyItem, on: boolean) {
    const mbid = item.mbid;
    if (!mbid) return;
    const keys = new Set([rowKey(item)]);
    void optimistic({
      apply: () => {
        patchItems(keys, { not_interested: on });
        return () => patchItems(keys, { not_interested: !on });
      },
      request: () => api.setNotInterested(mbid, on),
      error: `Couldn't change ${item.title}`,
    }).then(ownershipChanged);
  }

  function toggleOwned(item: DiscographyItem, owned: boolean) {
    void saveOwned([item], owned, `Couldn't change ${item.title}`);
  }

  // Rescan only this artist's folders (fast), then refresh owned flags. The scan
  // runs inline server-side, so we show a busy state and report the summary it
  // returns rather than streaming progress.
  function rescanOwned() {
    setScanBusy(true);
    setScanResult("");
    api.scanArtist(id)
      .then((r) => {
        const parts = [`Filesystem: ${r.files} files, ${r.albums} albums`];
        for (const s of r.sources ?? []) parts.push(`${s.label}: ${s.albums} albums`);
        setScanResult(parts.join(" · "));
        return qc.invalidateQueries({ queryKey: ["artist", id] });
      })
      .then(() => refetchDisco())
      .catch((err) => setScanResult(`Scan failed. ${reason(err)}`))
      .finally(() => setScanBusy(false));
  }

  function toggleMtype(value: string, checked: boolean) {
    const previous = mtypes;
    const next = new Set(mtypes);
    if (checked) next.add(value); else next.delete(value);
    let kept = Array.from(next);
    setMtypeResult("Saving...");
    void optimistic({
      apply: () => {
        setMtypes(next);
        return () => setMtypes(previous);
      },
      request: async () => {
        const r = (await api.setMonitorTypes(id, kept)) as { monitor_types?: string[] };
        kept = r.monitor_types || kept;
      },
      error: "Couldn't change what is monitored",
    }).then((ok) => {
      if (!ok) return setMtypeResult("");
      setMtypes(new Set(kept));
      // Keep the cached artist in sync so navigating back doesn't re-seed the
      // old monitor types (which would revert the headline count).
      qc.setQueryData<ArtistDetailT>(["artist", id], (prev) =>
        prev ? { ...prev, monitor_types: kept.join(",") } : prev,
      );
      setMtypeResult(kept.length ? `Saved (${kept.join(", ")})` : "Saved");
      setTimeout(() => setMtypeResult(""), 2500);
    });
  }

  function refresh() {
    setRefreshLabel("Refreshing...");
    api.refreshArtist(id)
      .then(() => setTimeout(() => setRefreshLabel("Refresh now"), 3000))
      .catch((err) => {
        setRefreshLabel("Refresh now");
        toastError(err, "Couldn't refresh this artist");
      });
  }

  const lastfmHref = artist.lastfm_url || "https://www.last.fm/music/" + encodeURIComponent(artist.name);

  return (
    <div>
      <div className="mb-3 flex items-start justify-between gap-3">
        <RouterLink to={back.to} onClick={back.onClick} className="inline-flex min-h-6 items-center gap-1.5 hover:underline max-sm:min-h-8">
          <LuArrowLeft aria-hidden />
          {back.label}
        </RouterLink>
        {/* Everything that acts on this artist lives here rather than in four
            buttons scattered down the page. */}
        {/* Not modal: a modal menu locks pointer events on the body while it
            closes, which fights the dialogs its own items open. */}
        <DropdownMenu modal={false}>
          <DropdownMenuTrigger asChild>
            <Button size="sm" variant="outline">
              <LuSettings2 aria-hidden /> Tools
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="max-w-[22rem]">
            {/* Each tool says what it does: the four of them were four verbs
                with no way to tell which one touched what. */}
            <ToolItem
              icon={<LuRefreshCw aria-hidden />}
              title={refreshLabel}
              description="Ask MusicBrainz and Last.fm about this artist again: new releases, bio, image, genres."
              disabled={refreshLabel !== "Refresh now"}
              onSelect={refresh}
            />
            <ToolItem
              icon={<LuFolderSearch aria-hidden />}
              title={scanBusy ? "Scanning..." : "Rescan owned"}
              description="Re-check your libraries for which of these releases you have, and in what quality."
              disabled={scanBusy || !disco}
              onSelect={rescanOwned}
            />
            <ToolItem
              icon={<LuLink aria-hidden />}
              title="Match albums"
              description="Connect a library album to a release here, or disconnect one the matcher got wrong."
              onSelect={() => setTimeout(() => setLinksOpen(true), 0)}
            />
            <ToolItem
              icon={<LuGitMerge aria-hidden />}
              title="Match / merge artist"
              description="Point this artist at a MusicBrainz URL, or fold a duplicate artist row into this one."
              onSelect={() => setTimeout(() => setToolsOpen(true), 0)}
            />
            <DropdownMenuSeparator />
            <DropdownMenuLabel>Monitor for new releases</DropdownMenuLabel>
            {[["album", "Albums"], ["ep", "EPs"], ["single", "Singles"]].map(([value, label]) => (
              <DropdownMenuCheckboxItem
                key={value}
                checked={mtypes.has(value)}
                // Kept open: picking two of the three is one trip, not two.
                onSelect={(e) => e.preventDefault()}
                onCheckedChange={(v) => toggleMtype(value, v === true)}
              >
                {label}
              </DropdownMenuCheckboxItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      <div className="flex flex-wrap items-start gap-4">
        {/* Shows a stand-in tile when there's no usable photo, and hides the
            artwork picker behind a hover button. */}
        <ArtistArtwork
          artistId={artist.id}
          name={artist.name}
          imageUrl={artist.image_url}
          locked={!!artist.image_locked}
        />
        <div>
          <h1 className="text-2xl font-bold">{artist.name}</h1>
          <div className="my-1 flex items-center gap-3">
            {/* Each service's own mark, in the version that suits the theme
                (see ServiceIcon). Quiet until hovered, like the ones on an
                album page: they're a way out of the app, not the subject. */}
            {artist.mbid && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <a aria-label="MusicBrainz" className={SERVICE_LINK} href={`https://musicbrainz.org/artist/${artist.mbid}`} target="_blank" rel="noopener noreferrer">
                    <ServiceIcon name="musicbrainz" size={22} className={SERVICE_ICON} />
                  </a>
                </TooltipTrigger>
                <TooltipContent>MusicBrainz</TooltipContent>
              </Tooltip>
            )}
            <Tooltip>
              <TooltipTrigger asChild>
                <a aria-label="Last.fm" className={SERVICE_LINK} href={lastfmHref} target="_blank" rel="noopener noreferrer">
                  <ServiceIcon name="last-fm" size={22} className={SERVICE_ICON} />
                </a>
              </TooltipTrigger>
              <TooltipContent>Last.fm</TooltipContent>
            </Tooltip>
            <Tooltip>
              <TooltipTrigger asChild>
                <a aria-label="YouTube Music" className={SERVICE_LINK} href={`https://music.youtube.com/search?q=${encodeURIComponent(artist.name)}`} target="_blank" rel="noopener noreferrer">
                  <ServiceIcon name="youtube" size={22} className={SERVICE_ICON} />
                </a>
              </TooltipTrigger>
              <TooltipContent>YouTube Music</TooltipContent>
            </Tooltip>
          </div>
          <p className="text-muted-foreground">
            {artist.track_count} tracks in library
            {artist.last_checked && <> <span className="mx-1">/</span> <CheckedAt at={artist.last_checked} /></>}
          </p>
          {genreTags.length > 0 && (
            <div className="mt-1 flex flex-wrap gap-1.5">
              {genreTags.map((t) => (
                <Badge key={t} variant="outline" className="capitalize text-muted-foreground">
                  {t.replace(/[._]/g, " ")}
                </Badge>
              ))}
            </div>
          )}
          <FollowControl
            className="my-2"
            name={artist.name}
            following={following}
            notifying={notifyOn}
            busy={subBusy}
            notifyBusy={subBusy}
            onToggleFollow={() => changeSub(following ? "none" : "subscribed")}
            onToggleNotify={() => changeSub(notifyOn ? "subscribed" : "notify")}
          />
          <p role="status" className="text-muted-foreground">{mtypeResult}</p>
        </div>
      </div>

      <TopTracks artistId={id} />

      {artist.listeners ? (
        <p className="my-2 text-sm text-muted-foreground">
          {artist.listeners.toLocaleString()} listeners
        </p>
      ) : null}

      {artist.bio && <Bio text={artist.bio} />}

      {similarArtists.length > 0 && (
        <div className="my-4 flex flex-wrap items-center gap-2">
          <span className="text-muted-foreground">
            Similar artists{similar?.source ? ` (via ${similar.source})` : ""}:
          </span>
          {/* Best matches first; the long tail is one click away, so a
              well-connected artist doesn't push the page down. */}
          {(showAllSimilar ? similarArtists : similarArtists.slice(0, SIMILAR_SHOWN)).map((s) => (
            <SimilarChip key={s.name} s={s} busy={openingSimilar === s.name} onOpen={openSimilar} />
          ))}
          {similarArtists.length > SIMILAR_SHOWN && (
            <Button size="xs" variant="ghost" className="max-sm:h-8" onClick={() => setShowAllSimilar((v) => !v)}>
              {showAllSimilar
                ? "Show fewer"
                : `Show ${similarArtists.length - SIMILAR_SHOWN} more`}
            </Button>
          )}
        </div>
      )}

      {/* Both tools are modals now, opened from the menu above. */}
      <MergeTools
        artistId={id}
        name={artist.name}
        mbid={artist.mbid}
        open={toolsOpen}
        onOpenChange={setToolsOpen}
        onMatched={() => {
          void qc.invalidateQueries({ queryKey: ["artist", id] });
          void refetchDisco();
        }}
      />
      <AlbumLinks
        artistId={id}
        open={linksOpen}
        onOpenChange={setLinksOpen}
        onChange={() => refetchDisco()}
      />

      <div className="mt-6 mb-2 flex flex-wrap items-center gap-3">
        <h2 className="text-xl font-semibold">
          Discography <span className="text-muted-foreground">{discoSource}</span>
        </h2>
        {disco && totalCount > 0 && (
          <Badge variant="secondary" className={ownedCount ? greenBadge : grayBadge}>
            {ownedCount}/{totalCount} owned
          </Badge>
        )}
        {/* The unique-song pass, while it reads one tracklist per release. */}
        {exclusives?.running && (
          <div className="ml-auto flex min-w-[10rem] items-center gap-2">
            <Progress value={uniqueProgress} className="w-24" />
            <span className="text-sm font-normal text-muted-foreground">
              {exclusives.progress?.total
                ? `checking releases ${exclusives.progress.done ?? 0}/${exclusives.progress.total}`
                : "checking releases"}
            </span>
          </div>
        )}
        {scanResult && !scanBusy && (
          <span className="text-sm font-normal text-muted-foreground">{scanResult}</span>
        )}
      </div>
      {discoError && (
        <div role="alert" className="mb-3 flex flex-col items-start gap-2">
          <p className="text-muted-foreground">
            {disco ? "Couldn't refresh the discography." : "Couldn't load the discography."} {reason(discoFailure)}
          </p>
          <Button size="sm" variant="outline" disabled={discoFetching} onClick={() => void refetchDisco()}>
            Try again
          </Button>
        </div>
      )}
      {!disco ? (
        !discoError && <p className="text-muted-foreground" aria-busy={!discoData}>{discoMsg}</p>
      ) : (
        <>
          <div className="mb-3 flex flex-wrap items-center gap-3">
            <Input
              className="h-8 min-w-[14rem] flex-1"
              type="search"
              aria-label="Filter albums"
              placeholder="Filter albums..."
              value={discoSearch}
              onChange={(e) => setDiscoSearch(e.target.value)}
            />
            <ButtonGroup aria-label="Show releases">
              {(["all", "owned", "unowned"] as const).map((f) => (
                <Button
                  key={f}
                  size="xs"
                  variant={ownedFilter === f ? "secondary" : "outline"}
                  className="max-sm:h-8"
                  aria-pressed={ownedFilter === f}
                  onClick={() => setOwnedFilter(f)}
                >
                  {f === "all" ? "All" : f === "owned" ? "Owned" : "Not owned"}
                </Button>
              ))}
            </ButtonGroup>
          </div>

          <TableActionBar open={selCount > 0} count={selCount} onClear={() => setRowSelection({})}>
            <Button size="sm" variant="outline" onClick={() => bulkOwned(true)}>Mark owned</Button>
            <Button size="sm" variant="outline" onClick={() => bulkOwned(false)}>Mark not owned</Button>
            <Button size="sm" variant="outline" onClick={bulkWant}>Want</Button>
            <Button size="sm" variant="outline" onClick={() => bulkNotInterested(true)}>Not interested</Button>
          </TableActionBar>

          <Accordion type="multiple" defaultValue={openCats}>
            {([["album", "Albums"], ["ep", "EPs"], ["single", "Singles"]] as const).map(([key, label]) => {
              const st = statFor(key);
              return (
                <AccordionItem key={key} value={key}>
                  <AccordionTrigger>
                    <span className="flex-1 text-left text-sm font-semibold">
                      {label} <span className="font-normal text-muted-foreground">({st.total})</span>
                    </span>
                    {st.total > 0 && (
                      <Badge variant="secondary" className={"mr-2 " + (st.owned ? greenBadge : grayBadge)}>
                        {st.owned}/{st.total} owned
                      </Badge>
                    )}
                  </AccordionTrigger>
                  <AccordionContent>{renderTable(rowsFor(key))}</AccordionContent>
                </AccordionItem>
              );
            })}
          </Accordion>
        </>
      )}
    </div>
  );
}

function MergeTools({
  artistId,
  name,
  mbid,
  open,
  onOpenChange,
  onMatched,
}: {
  artistId: number;
  name: string;
  mbid: string | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onMatched: () => void;
}) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [matchLink, setMatchLink] = useState(mbid ? `https://musicbrainz.org/artist/${mbid}` : "");
  const [matchResult, setMatchResult] = useState("");
  const [mergeSearch, setMergeSearch] = useState("");
  const [matches, setMatches] = useState<Artist[]>([]);
  const [compare, setCompare] = useState<{ target: ArtistDetailT; source: ArtistDetailT } | null>(null);
  const [keepName, setKeepName] = useState<"target" | "source">("target");
  const [mergeResult, setMergeResult] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [merging, setMerging] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>();
  // Only the answer to the latest search, and the latest chosen artist, counts.
  const searchAsked = useRef(0);
  const compareAsked = useRef(0);
  useEffect(() => () => clearTimeout(timer.current), []);

  function doMatch() {
    const link = matchLink.trim();
    if (!link) return;
    setMatchResult("Matching...");
    api.setMbid(artistId, link).then((r: any) => {
      setMatchResult("Matched: " + r.matched_name);
      onMatched();
    }).catch((err) => setMatchResult(reason(err)));
  }

  function onSearch(q: string) {
    setMergeSearch(q);
    cancelCompare();
    setMergeResult("");
    clearTimeout(timer.current);
    const asked = ++searchAsked.current;
    if (q.trim().length < 2) { setMatches([]); return; }
    timer.current = setTimeout(() => {
      api.artists({ ignored: "all", q: q.trim() }).then((d) => {
        if (asked === searchAsked.current) setMatches(d.artists.filter((a) => a.id !== artistId).slice(0, 20));
      }).catch((err) => {
        if (asked === searchAsked.current) setMergeResult(reason(err));
      });
    }, 250);
  }

  function cancelCompare() {
    compareAsked.current++;
    setCompare(null);
  }

  function showCompare(sourceId: number) {
    cancelCompare();
    const asked = compareAsked.current;
    Promise.all([api.artist(artistId), api.artist(sourceId)]).then(([target, source]) => {
      if (asked !== compareAsked.current) return;
      setCompare({ target, source });
      setKeepName("target");
    }).catch((err) => {
      if (asked === compareAsked.current) setMergeResult(reason(err));
    });
  }

  const keptName = compare ? (keepName === "source" ? compare.source.name : compare.target.name) : name;

  function confirmMerge() {
    if (!compare) return;
    setMerging(true);
    setMergeResult("Merging...");
    api.merge(artistId, [compare.source.id], keptName).then(() => {
      toast.success(`Merged ${compare.source.name} into ${keptName}`);
      onOpenChange(false);
      setMergeSearch("");
      setMatches([]);
      setCompare(null);
      setMergeResult("");
      // A merge moves records everywhere: ask again for all of it, without
      // reloading the page, which would stop the music.
      void qc.invalidateQueries();
      navigate(`/artist/${artistId}`, { replace: true });
    }).catch((err) => {
      setMergeResult("");
      toastError(err, `Couldn't merge ${compare.source.name}`);
    }).finally(() => setMerging(false));
  }

  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent className="w-[min(92vw,42rem)] max-w-none">
        <AlertDialogHeader>
          <AlertDialogTitle>Match / merge artist</AlertDialogTitle>
          <AlertDialogDescription>
            Point this artist at the right MusicBrainz entry, or fold a duplicate of
            them into this one.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <div className="max-h-[70vh] overflow-y-auto">
      <div className="mt-1">
        <p className="mb-1 font-semibold">Match to a MusicBrainz artist URL or ID</p>
        <div className="flex flex-wrap items-center gap-2">
          <Input className="min-w-0 flex-1 basis-64" aria-label="MusicBrainz artist URL or ID" value={matchLink} onChange={(e) => setMatchLink(e.target.value)} placeholder="https://musicbrainz.org/artist/..." />
          <Button variant="outline" onClick={doMatch}>Match</Button>
          <span role="status" className="text-muted-foreground">{matchResult}</span>
        </div>
        <p className="mt-1 text-sm text-muted-foreground">Sets the MusicBrainz id used to fetch this artist's releases.</p>
      </div>

      <div className="mt-4">
        <p className="mb-1 font-semibold">Merge another artist into this one</p>
        <div className="flex flex-wrap items-center gap-2">
          <Input className="min-w-0 flex-1 basis-64" aria-label="Search your library for an artist to merge" type="search" value={mergeSearch} onChange={(e) => onSearch(e.target.value)} placeholder="Search your library..." />
          <span role="status" className="text-muted-foreground">{mergeResult}</span>
        </div>
        {matches.length > 0 && (
          <div className="mt-2 flex flex-col gap-1">
            {matches.map((a) => (
              <Button key={a.id} variant="ghost" className="justify-start" size="sm" onClick={() => showCompare(a.id)}>
                {a.name} <span className="ml-1 text-muted-foreground">({a.track_count || 0} tracks)</span>
              </Button>
            ))}
          </div>
        )}
        {compare && (
          <div className="mt-3">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <CompareCard a={compare.target} role="Keep (this artist)" />
              <CompareCard a={compare.source} role="Merge in & remove" />
            </div>
            <RadioGroup className="my-3 flex flex-wrap items-center gap-4" value={keepName} onValueChange={(v) => setKeepName(v as "target" | "source")}>
              <span className="font-semibold">Keep name:</span>
              <label className="flex cursor-pointer items-center gap-2">
                <RadioGroupItem value="target" />
                <span>{compare.target.name}</span>
              </label>
              {compare.source.name.toLowerCase() !== compare.target.name.toLowerCase() && (
                <label className="flex cursor-pointer items-center gap-2">
                  <RadioGroupItem value="source" />
                  <span>{compare.source.name}</span>
                </label>
              )}
            </RadioGroup>
            <div className="flex gap-2">
              <Button disabled={merging} onClick={() => setConfirming(true)}>Merge these</Button>
              <Button variant="outline" onClick={cancelCompare}>Cancel</Button>
            </div>
          </div>
        )}
        <p className="mt-2 text-sm text-muted-foreground">The other artist's tracks and releases move here; it is then removed.</p>
        {compare && (
          <AlertDialog open={confirming} onOpenChange={setConfirming}>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Merge {compare.source.name} into {compare.target.name}?</AlertDialogTitle>
                <AlertDialogDescription>
                  The tracks, releases and owned albums of {compare.source.name} move to {compare.target.name},
                  and {compare.source.name} is removed. The artist is then named {keptName}. This cannot be undone.
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Cancel</AlertDialogCancel>
                <AlertDialogAction className={buttonVariants({ variant: "destructive" })} onClick={confirmMerge}>
                  Merge artists
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        )}
      </div>
        </div>
        <AlertDialogFooter>
          <AlertDialogCancel>Close</AlertDialogCancel>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

function CompareCard({ a, role }: { a: ArtistDetailT; role: string }) {
  // Plenty of stored photos are links that no longer serve anything; a broken
  // image icon in a merge dialog reads as "this row is broken", so it hides.
  const [broken, setBroken] = useState(false);
  return (
    <div className="rounded-md border p-2.5">
      <p className="text-xs uppercase text-muted-foreground">{role}</p>
      {a.image_url && !broken && (
        <img
          src={art(a.image_url)}
          alt=""
          onError={() => setBroken(true)}
          className="my-1 h-[72px] w-[72px] rounded-md object-cover"
        />
      )}
      <p className="font-bold">{a.name}</p>
      <p className="text-muted-foreground">{a.track_count || 0} tracks · {a.releases ? a.releases.length : 0} releases</p>
      <p className="text-muted-foreground">MusicBrainz: {a.mbid ? "matched" : "none"}</p>
      <p className="text-muted-foreground">Status: {a.subscription || "none"}</p>
    </div>
  );
}
