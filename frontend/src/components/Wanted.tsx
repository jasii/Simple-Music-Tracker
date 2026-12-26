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
import { toastError } from "../lib/toastError";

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

  function setWanted(ref: WantedRef, on: boolean, quiet = false) {
    const call = on
      ? api.wishlistAdd({ ...ref, release_date: ref.release_date?.slice(0, 10) ?? null })
      : api.wishlistRemove(ref.artist, ref.album);
    return call
      .then(() => {
        qc.invalidateQueries({ queryKey: ["wishlist"] });
        qc.invalidateQueries({ queryKey: ["discover"] });
        if (!quiet) {
          toast(on ? `Wanted: ${ref.album}` : `Removed ${ref.album} from Wanted`, {
            action: { label: "Undo", onClick: () => setWanted(ref, !on, true) },
          });
        }
      })
      .catch((err) => toastError(err, "Couldn't update the Wanted list"));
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
