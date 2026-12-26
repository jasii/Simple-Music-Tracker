// "Wanted": an album you want but can't get yet (not released, or nowhere to
// download it), kept on a list so it isn't forgotten. The list is the wishlist
// (/api/wishlist): shown under Missing > Wanted and Discover > Wanted,
// announced on its release day, and grabbed automatically when that's on.
import { useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { LuBookmark, LuBookmarkCheck } from "react-icons/lu";
import { toast } from "sonner";
import { api } from "../api";
import { Button } from "./ui/button";
import { optimistic } from "../lib/optimistic";
import type { WishlistItem } from "../types";

type List = { items: WishlistItem[]; autograb: boolean };

export type WantedRef = {
  artist: string;
  album: string;
  mbid?: string | null;
  release_date?: string | null;
  image?: string | null;
};

const key = (artist: string, album: string) => `${artist.toLowerCase()}|${album.toLowerCase()}`;

/** The wanted list as lookups, and add/remove that keep every page in step. */
export function useWanted() {
  const qc = useQueryClient();
  const { data } = useQuery({
    queryKey: ["wishlist"],
    queryFn: () => api.wishlist(),
    staleTime: 60_000,
  });
  const { byKey, byMbid } = useMemo(() => {
    const byKey = new Set<string>();
    const byMbid = new Set<string>();
    for (const it of data?.items ?? []) {
      byKey.add(key(it.artist, it.album));
      if (it.mbid) byMbid.add(it.mbid);
    }
    return { byKey, byMbid };
  }, [data]);

  function isWanted(ref: WantedRef) {
    return (!!ref.mbid && byMbid.has(ref.mbid)) || byKey.has(key(ref.artist, ref.album));
  }

  function refresh() {
    qc.invalidateQueries({ queryKey: ["wishlist"] });
    qc.invalidateQueries({ queryKey: ["discover"] });
  }

  // Changes the cached list, and returns what puts it back.
  function edit(change: (items: WishlistItem[]) => WishlistItem[]) {
    void qc.cancelQueries({ queryKey: ["wishlist"] });
    qc.setQueryData<List>(["wishlist"], (list) => list && { ...list, items: change(list.items) });
  }
  const without = (gone: WishlistItem[]) => (items: WishlistItem[]) =>
    items.filter((it) => !gone.some((g) => g.id === it.id));
  const withBack = (back: WishlistItem[]) => (items: WishlistItem[]) =>
    [...without(back)(items), ...back].sort((a, b) =>
      (a.release_date ?? "9999").localeCompare(b.release_date ?? "9999") || a.artist.localeCompare(b.artist));

  function add(ref: WantedRef, quiet: boolean, restoring: WishlistItem[] = []) {
    return optimistic({
      apply: () => {
        if (restoring.length) edit(withBack(restoring));
        return () => edit(without(restoring));
      },
      request: () => api.wishlistAdd({ ...ref, release_date: ref.release_date?.slice(0, 10) ?? null }),
      error: "Couldn't update the Wanted list",
    }).then((ok) => {
      if (!ok) return;
      refresh();
      if (!quiet) {
        toast(`Wanted: ${ref.album}`, {
          action: { label: "Undo", onClick: () => void remove(ref, true) },
        });
      }
    });
  }

  function remove(ref: WantedRef, quiet: boolean) {
    const gone = (qc.getQueryData<List>(["wishlist"])?.items ?? []).filter(
      (it) => key(it.artist, it.album) === key(ref.artist, ref.album));
    return optimistic({
      apply: () => {
        edit(without(gone));
        return () => edit(withBack(gone));
      },
      request: () => api.wishlistRemove(ref.artist, ref.album),
      error: `Couldn't remove ${ref.album} from Wanted`,
    }).then((ok) => {
      if (!ok) return;
      refresh();
      if (!quiet) {
        // What was saved, not what the caller knew: the date and artwork.
        const old = gone[0];
        const again: WantedRef = old
          ? { artist: old.artist, album: old.album, mbid: old.mbid, release_date: old.release_date, image: old.image }
          : ref;
        toast(`Removed ${ref.album} from Wanted`, {
          action: { label: "Undo", onClick: () => void add(again, true, gone) },
        });
      }
    });
  }

  function setWanted(ref: WantedRef, on: boolean, quiet = false) {
    return on ? add(ref, quiet) : remove(ref, quiet);
  }

  return { isWanted, setWanted, loaded: !!data };
}

/** A Want / Wanted toggle for one album (the album page). */
export function WantButton({ item, className }: { item: WantedRef; className?: string }) {
  const { isWanted, setWanted, loaded } = useWanted();
  const on = isWanted(item);
  return (
    <Button
      size="xs"
      variant={on ? "secondary" : "outline"}
      className={className}
      disabled={!loaded}
      aria-pressed={on}
      title={on ? "On your Wanted list. Click to remove." : "Keep this on your Wanted list until you get it"}
      onClick={() => setWanted(item, !on)}
    >
      {on ? <LuBookmarkCheck /> : <LuBookmark />}
      {on ? "Wanted" : "Want"}
    </Button>
  );
}
