import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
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
import { toastError } from "../lib/toastError";

// The saved-for-later list: soonest first, each announced on its release day
// (and grabbed then, when that's switched on).
/** The Wanted list (the wishlist): also shown under Missing > Wanted. */
export function SavedReleases({ items, autograb }: { items?: WishlistItem[]; autograb: boolean }) {
  const qc = useQueryClient();
  const rowPlayer = useRowPlayer();
  const { data: downloaderData } = useQuery({
    queryKey: ["plugins", "downloader"],
    queryFn: () => api.plugins("downloader"),
    staleTime: 5 * 60_000,
  });
  const downloader = (downloaderData?.plugins ?? []).find((p) => p.configured);
  const [busy, setBusy] = useState<number | null>(null);
  if (!items) return <p className="text-muted-foreground">Loading...</p>;
  if (!items.length) {
    return (
      <p className="text-muted-foreground">
        Nothing wanted yet. Choose "Want" on a release (in its … menu, on its album page, or
        thumbs up in the player) to keep it here without following the artist; you'll be told
        on its release day.
      </p>
    );
  }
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
  function remove(it: WishlistItem) {
    setBusy(it.id);
    api
      .wishlistRemove(it.artist, it.album)
      .then(() => {
        qc.invalidateQueries({ queryKey: ["wishlist"] });
        qc.invalidateQueries({ queryKey: ["discover"] });
      })
      .catch((err) => toastError(err, `Couldn't remove ${it.album}`))
      .finally(() => setBusy(null));
  }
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
        {items.length} wanted. Each is announced on its release day to the notifiers with
        "Wanted release out today" ticked
        {autograb ? ", and sent to the download client" : ""} (Settings).
      </p>
      <div className="flex flex-col">
        {items.map((it, i) => {
          const key = rows[i]!.key;
          const active = rowPlayer.activeKey === key;
          const days = it.release_date
            ? Math.round((new Date(it.release_date + "T00:00:00").getTime() - today.getTime()) / 86400000)
            : null;
          const href = albumHref({ artist: it.artist, album: it.album, mbid: it.mbid, image: it.image, normalized_date: it.release_date });
          const starting = rowPlayer.starting?.key === key;
          return (
            <div
              key={it.id}
              className={
                "-mx-2 flex items-center gap-3 rounded-lg px-2 py-2" +
                (active ? " bg-primary/10 ring-1 ring-primary/40" : "")
              }
            >
              <div className="relative flex-none">
                <AlbumArt src={it.image} boxSize="72px" rounded="md" resolve={{ artist: it.artist, title: it.album, mbid: it.mbid }} />
                <Button
                  size="icon-xs"
                  variant={active ? "default" : "secondary"}
                  aria-label={active && rowPlayer.playing ? "Pause" : "Play"}
                  disabled={starting}
                  onClick={() => rowPlayer.play(rows[i]!, rows)}
                  className="absolute right-1 bottom-1 rounded-full shadow-md"
                >
                  {starting ? <LuLoaderCircle className="animate-spin" /> : active && rowPlayer.playing ? <LuPause /> : <LuPlay />}
                </Button>
              </div>
              <div className="min-w-0 flex-1">
                <p className="truncate font-semibold">
                  {href ? <RouterLink to={href} className="hover:underline">{it.album}</RouterLink> : it.album}
                </p>
                <ArtistLink name={it.artist} />
                <p className="text-sm text-muted-foreground">
                  {formatDate(it.release_date)}
                  {days != null ? ` · ${days === 0 ? "out today" : days < 0 ? "out now" : relativeDays(days)}` : ""}
                  {it.grabbed_at ? " · sent to the download client" : ""}
                </p>
              </div>
              <div className="flex flex-none items-center gap-1">
                {downloader && (days == null || days <= 0) && (
                  <Button size="xs" variant="outline" disabled={busy === it.id} onClick={() => grab(it)}
                          title={`Search ${downloader.label} for this release and download it`}>
                    <LuDownload /> Grab
                  </Button>
                )}
                <Button size="icon-xs" variant="ghost" aria-label={`Remove ${it.album}`}
                        disabled={busy === it.id} onClick={() => remove(it)}>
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
