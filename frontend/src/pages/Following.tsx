import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createColumnHelper } from "@tanstack/react-table";
import { Link as RouterLink } from "react-router";
import { toast } from "sonner";
import { api } from "../api";
import { FollowControl } from "../components/FollowControl";
import { useNav } from "../nav";
import { AlbumArt } from "../components/AlbumArt";
import { DataTable, type PageSizeOption } from "../components/DataTable";
import { formatDate, relativeDays } from "../lib/format";
import { datePrecision, releaseDate } from "../lib/dates";
import { PageState } from "../components/PageState";
import type { Artist, Subscription, UpcomingRelease } from "../types";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { optimistic } from "../lib/optimistic";

const PAGE_SIZES: PageSizeOption[] = [
  { label: "25", value: "25" },
  { label: "50", value: "50" },
  { label: "100", value: "100" },
  { label: "All", value: "all" },
];

// A followed artist plus their soonest upcoming release (if any).
type FollowRow = Artist & { next?: UpcomingRelease };

const col = createColumnHelper<FollowRow>();

// Puts a removed artist back after whichever of its earlier neighbours is still
// listed, so it lands where it was even if others have gone since.
function putBack(list: Artist[], artist: Artist, before: Artist[]): Artist[] {
  const rest = list.filter((a) => a.id !== artist.id);
  const earlier = before.slice(0, before.findIndex((a) => a.id === artist.id)).reverse();
  const after = earlier.find((e) => rest.some((a) => a.id === e.id));
  const at = after ? rest.findIndex((a) => a.id === after.id) + 1 : 0;
  return [...rest.slice(0, at), artist, ...rest.slice(at)];
}

// Link to the album detail page, mirroring the Upcoming page.
function albumHref(r: UpcomingRelease): string {
  const qs = new URLSearchParams({ artist: r.artist_name, title: r.title, from: "following" });
  if (r.mbid) qs.set("mbid", r.mbid);
  const date = releaseDate(r);
  if (date) qs.set("date", date);
  if (r.image_url) qs.set("img", r.image_url);
  return "/album?" + qs.toString();
}

export default function Following() {
  const nav = useNav();
  const qc = useQueryClient();
  const [search, setSearch] = useState("");
  const [onlyUpcoming, setOnlyUpcoming] = useState(false);

  const subscriptions = useQuery({
    queryKey: ["subscriptions"],
    meta: { quietErrors: true }, // PageState shows it
    queryFn: () => api.subscriptions().then((d) => d.artists),
  });
  const artists = subscriptions.data;
  // Same key as the Upcoming page: one fetch serves both.
  const releases = useQuery({
    queryKey: ["upcomingReleases"],
    meta: { quietErrors: true }, // shows its own error
    queryFn: () => api.upcomingReleases().then((d) => d.releases || []),
  });
  const upcoming = releases.data;
  // Until they are in, "no upcoming release" would be a guess.
  const known = upcoming !== undefined;

  // Changes the cached list, which this page draws from.
  function edit(change: (list: Artist[]) => Artist[]) {
    void qc.cancelQueries({ queryKey: ["subscriptions"] });
    qc.setQueryData<Artist[]>(["subscriptions"], (list) => list && change(list));
  }
  const withState = (id: number, state: Subscription) => (list: Artist[]) =>
    list.map((a) => (a.id === id ? { ...a, subscription: state } : a));

  // Everything else that shows who is followed.
  function reload() {
    for (const queryKey of [["subscriptions"], ["artists"], ["artist"], ["ignored"], ["upcoming"], ["upcomingReleases"]]) {
      void qc.invalidateQueries({ queryKey });
    }
  }

  async function unfollow(artist: Artist) {
    const before = qc.getQueryData<Artist[]>(["subscriptions"]) ?? [];
    const restore = () => edit((list) => putBack(list, artist, before));
    const drop = () => edit((list) => list.filter((a) => a.id !== artist.id));
    const ok = await optimistic({
      apply: () => {
        drop();
        return restore;
      },
      request: () => api.setSubscription(artist.id, "none"),
      error: `Couldn't unfollow ${artist.name}`,
    });
    if (!ok) return;
    reload();
    toast(`Unfollowed ${artist.name}`, {
      action: {
        label: "Undo",
        // The state they were in, so "notify" comes back with the follow.
        onClick: () =>
          void optimistic({
            apply: () => {
              restore();
              return drop;
            },
            request: () => api.setSubscription(artist.id, artist.subscription),
            error: `Couldn't follow ${artist.name} again`,
          }).then((back) => back && reload()),
      },
    });
  }

  async function setNotify(artist: Artist, on: boolean) {
    const state: Subscription = on ? "notify" : "subscribed";
    const ok = await optimistic({
      apply: () => {
        edit(withState(artist.id, state));
        return () => edit(withState(artist.id, artist.subscription));
      },
      request: () => api.setSubscription(artist.id, state),
      error: `Couldn't change notifications for ${artist.name}`,
    });
    if (ok) reload();
  }

  // Soonest upcoming release per artist.
  const nextByArtist = useMemo(() => {
    const m = new Map<number, UpcomingRelease>();
    for (const r of upcoming || []) {
      const cur = m.get(r.artist_id);
      if (!cur || (r.normalized_date && cur.normalized_date && r.normalized_date < cur.normalized_date)) {
        m.set(r.artist_id, r);
      }
    }
    return m;
  }, [upcoming]);

  const rows = useMemo<FollowRow[]>(() => {
    const q = search.trim().toLowerCase();
    return (artists || [])
      .map((a) => ({ ...a, next: nextByArtist.get(a.id) }))
      .filter((a) => (q ? a.name.toLowerCase().includes(q) : true))
      .filter((a) => (onlyUpcoming && known ? !!a.next : true));
  }, [artists, nextByArtist, search, onlyUpcoming, known]);

  const withUpcoming = useMemo(() => rows.filter((r) => r.next).length, [rows]);

  const columns = [
    col.accessor("name", {
      header: "Artist",
      enableSorting: false,
      cell: ({ row }) => {
        const a = row.original;
        return (
          <div className="flex items-center gap-3">
            {/* Last.fm stopped serving artist photos, so plenty of artists have
                none. Their next release's sleeve is a better answer than a
                blank square. */}
            <AlbumArt src={a.image_url || a.next?.image_url} boxSize="40px" rounded="md" />
            <div className="min-w-0 max-md:max-w-[calc(100vw-11rem)]">
              <RouterLink to={`/artist/${a.id}`} className="block truncate py-0.5 hover:underline">{a.name}</RouterLink>
              {/* On a phone the next-release columns fold in here, so the
                  table doesn't scroll sideways past a pinned name column. */}
              <p className="truncate text-sm text-muted-foreground md:hidden">
                {!known ? null : a.next ? (
                  <>
                    <RouterLink to={albumHref(a.next)} className="inline-block max-w-full truncate py-0.5 align-bottom text-foreground hover:underline">{a.next.title}</RouterLink>
                    {" · "}
                    {formatDate(releaseDate(a.next))}
                    {datePrecision(a.next) === "day" && a.next.days_until != null ? ` · ${relativeDays(a.next.days_until)}` : ""}
                  </>
                ) : (
                  "No upcoming release"
                )}
              </p>
            </div>
          </div>
        );
      },
    }),
    col.accessor((a) => a.next?.normalized_date, {
      id: "next",
      header: "Next release",
      sortUndefined: "last",
      meta: { phoneHidden: true },
      cell: ({ row }) => {
        const r = row.original.next;
        if (!r) return <span className="text-muted-foreground" aria-label={known ? "None" : "Not loaded"}>{"\u2014"}</span>;
        return (
          <div className="min-w-0">
            <RouterLink to={albumHref(r)} className="inline-block py-0.5 font-medium hover:underline">{r.title}</RouterLink>
            {r.primary_type && (
              <Badge variant="outline" className="ml-2">{r.primary_type}</Badge>
            )}
          </div>
        );
      },
    }),
    col.accessor((a) => a.next?.normalized_date, {
      id: "date",
      header: "Date",
      sortUndefined: "last",
      cell: ({ row }) => {
        const r = row.original.next;
        if (!r) return <span className="text-muted-foreground" aria-label={known ? "None" : "Not loaded"}>{"\u2014"}</span>;
        return (
          <div className="whitespace-nowrap">
            <div>{formatDate(releaseDate(r))}</div>
            {datePrecision(r) === "day" && <div className="text-sm text-muted-foreground">{relativeDays(r.days_until)}</div>}
          </div>
        );
      },
      meta: { width: "9rem", phoneHidden: true },
    }),
    col.display({
      id: "actions",
      header: "",
      cell: ({ row }) => {
        const a = row.original;
        const on = a.subscription === "notify";
        return (
          <FollowControl
            className="justify-end"
            name={a.name}
            following
            compact
            notifying={on}
            onToggleFollow={() => void unfollow(a)}
            onToggleNotify={() => void setNotify(a, !on)}
          />
        );
      },
      meta: { width: "14rem", align: "end" },
    }),
  ];

  return (
    <div>
      <h1 className="mb-2 text-2xl font-bold">Following</h1>
      {!nav.hide_page_descriptions && (
        <p className="mb-3 text-muted-foreground">
          Artists you follow and their next upcoming release. "Notify" artists also trigger your webhook on a
          new release.
        </p>
      )}

      <PageState
        query={subscriptions}
        errorTitle="Couldn't load who you follow."
        empty={<p className="text-muted-foreground">Not following anyone yet. Follow artists from the Artists page.</p>}
      >
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <Input
            className="min-w-[14rem] flex-1"
            type="search"
            aria-label="Filter followed artists"
            placeholder="Filter following..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <Button
            variant={onlyUpcoming && known ? "secondary" : "outline"}
            aria-pressed={onlyUpcoming && known}
            disabled={!known}
            onClick={() => setOnlyUpcoming((v) => !v)}
          >
            Only with upcoming
          </Button>
        </div>

        {releases.isError && (
          <p role="alert" className="mb-2 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
            Couldn't load upcoming releases.
            <Button variant="outline" size="sm" onClick={() => void releases.refetch()}>Try again</Button>
          </p>
        )}

        <DataTable
          data={rows}
          columns={columns}
          getRowId={(a) => String(a.id)}
          initialSorting={[{ id: "date", desc: false }]}
          initialPageSize={50}
          pageSizeOptions={PAGE_SIZES}
          emptyText="No artists match."
          summary={(shown, total) =>
            total ? `Showing ${shown} of ${total} following${known ? ` · ${withUpcoming} with upcoming` : ""}` : ""
          }
        />
      </PageState>
    </div>
  );
}
