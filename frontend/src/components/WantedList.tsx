import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link as RouterLink } from "react-router";
import { LuDownload, LuLoaderCircle, LuPause, LuPlay, LuTrash2 } from "react-icons/lu";
import { toast } from "sonner";
import { api } from "../api";
import { AlbumArt } from "./AlbumArt";
import { ArtistLink } from "./ArtistLink";
import type { WishlistItem } from "../types";
import { useRowPlayer, type PlayRow } from "../lib/listPlay";
import { Button } from "./ui/button";
import { formatDate, relativeDays } from "../lib/format";
import { albumHref, playKey } from "../lib/discover";
import { PageState } from "./PageState";
import { useWanted } from "./Wanted";
import { toastError } from "../lib/toastError";

// The saved-for-later list: soonest first, each announced on its release day
// (and grabbed then, when that's switched on).
/** The Wanted list (the wishlist): also shown under Missing > Wanted. */
export function SavedReleases() {
  const wishlist = useQuery({
    queryKey: ["wishlist"],
    meta: { quietErrors: true }, // PageState shows it
    queryFn: () => api.wishlist(),
    staleTime: 60_000,
  });
  return (
    <PageState
      query={wishlist}
      errorTitle="Couldn't load the Wanted list."
      isEmpty={(d) => !d.items.length}
      empty={
        <p className="text-muted-foreground">
          Nothing wanted yet. Choose "Want" on a release (in its … menu, on its album page, or
          thumbs up in the player) to keep it here without following the artist; you'll be told
          on its release day.
        </p>
      }
    >
      {(d) => <List items={d.items} autograb={d.autograb} />}
    </PageState>
  );
}

// The last day a release dated '2027', '2027-03' or '2027-03-14' could come out.
function lastDay(date: string): Date {
  const [y, m, d] = date.split("-").map(Number);
  return d ? new Date(y!, m! - 1, d) : new Date(y!, m ?? 12, 0);
}

function retryNote(it: WishlistItem): string {
  if (!it.next_attempt_at) return "no more tries";
  const when = new Date(it.next_attempt_at * 1000).toLocaleString(undefined, {
    month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
  });
  return `next try ${when}`;
}

function List({ items, autograb }: { items: WishlistItem[]; autograb: boolean }) {
  const rowPlayer = useRowPlayer();
  const { setWanted } = useWanted();
  const { data: downloaderData } = useQuery({
    queryKey: ["plugins", "downloader"],
    queryFn: () => api.plugins("downloader"),
    staleTime: 5 * 60_000,
  });
  const downloader = (downloaderData?.plugins ?? []).find((p) => p.configured);
  const [busy, setBusy] = useState<number | null>(null);
  const rows: PlayRow[] = items.map((it) => ({
    key: playKey(it),
    artist: it.artist,
    album: it.album,
    mbid: it.mbid,
    image: it.image,
    date: it.release_date,
  }));
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  function grab(it: WishlistItem) {
    setBusy(it.id);
    api
      .grab(it.artist, it.album)
      .then((r) => {
        toast.success(`${r.client}: ${r.message}`);
      })
      .catch((err) => toastError(err, `Couldn't grab ${it.album}`))
      .finally(() => setBusy(null));
  }
  return (
    <div>
      <p className="mb-3 text-sm text-muted-foreground">
        {items.length.toLocaleString()} wanted. Each is announced on its release day to the notifiers with
        "Wanted release out today" ticked
        {autograb ? ", and sent to the download client" : ""} (Settings).
      </p>
      <div className="flex flex-col">
        {items.map((it, i) => {
          const key = rows[i]!.key;
          const active = rowPlayer.activeKey === key;
          // Days to go; a month or year has none, only "not yet" or "out".
          const left = it.release_date
            ? Math.round((lastDay(it.release_date).getTime() - today.getTime()) / 86400000)
            : null;
          const partial = !!it.release_date && it.release_date.length < 10;
          const out = left == null || left <= 0;
          const countdown = left == null || (partial && !out)
            ? ""
            : left === 0 && !partial ? "out today" : out ? "out now" : relativeDays(left);
          const href = albumHref({ artist: it.artist, album: it.album, mbid: it.mbid, image: it.image, normalized_date: it.release_date });
          const starting = rowPlayer.starting?.key === key;
          return (
            <div
              key={it.id}
              className={
                "relative -mx-2 flex items-center gap-3 rounded-lg px-2 py-2" + (active ? " bg-brand-muted" : "")
              }
            >
              {active && <span aria-hidden className="absolute inset-y-2 left-0 w-0.5 rounded-full bg-brand" />}
              <div className="relative flex-none">
                <AlbumArt src={it.image} boxSize="72px" rounded="md" resolve={{ artist: it.artist, title: it.album, mbid: it.mbid }} />
                <Button
                  size="icon-xs"
                  variant={active ? "default" : "secondary"}
                  aria-label={`${active && rowPlayer.playing ? "Pause" : "Play"} ${it.album}`}
                  disabled={starting}
                  onClick={() => rowPlayer.play(rows[i]!, rows)}
                  className="absolute right-1 bottom-1 rounded-full border"
                >
                  {starting ? <LuLoaderCircle className="animate-spin" /> : active && rowPlayer.playing ? <LuPause /> : <LuPlay />}
                </Button>
              </div>
              <div className="min-w-0 flex-1">
                <p className="truncate font-semibold">
                  {href ? <RouterLink to={href} className="tap truncate align-bottom hover:underline">{it.album}</RouterLink> : it.album}
                </p>
                <ArtistLink name={it.artist} className="tap" />
                <p className="text-sm text-muted-foreground">
                  {formatDate(it.release_date)}
                  {countdown ? ` · ${countdown}` : ""}
                  {it.grabbed_at ? " · sent to the download client" : ""}
                </p>
                {it.last_error && (
                  <p className="text-sm break-words text-destructive">
                    Last try failed: {it.last_error} · {retryNote(it)}
                  </p>
                )}
              </div>
              <div className="flex flex-none items-center gap-1">
                {downloader && out && (
                  <Button size="xs" variant="outline" disabled={busy === it.id} onClick={() => grab(it)}
                          title={`Search ${downloader.label} for this release and download it`}>
                    <LuDownload /> Grab
                  </Button>
                )}
                <Button size="icon-xs" variant="ghost" aria-label={`Remove ${it.album}`}
                        onClick={() => void setWanted({ artist: it.artist, album: it.album }, false)}>
                  <LuTrash2 />
                </Button>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
