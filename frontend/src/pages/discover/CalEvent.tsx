import { Link as RouterLink } from "react-router-dom";
import { ArtistLink } from "../../components/ArtistLink";
import type { DiscoverItem } from "../../types";
import { albumHref, itemSources, srcDot } from "../../lib/discover";

// Row in the selected-day list under the calendar: source dot(s) + "Artist -- Album".
export function CalEvent({ r, hidden }: { r: DiscoverItem; hidden: Set<string> }) {
  // Artist and record are separate links: the artist's page (created if we
  // don't have them yet), or the album page.
  const inApp = albumHref(r);
  const srcs = itemSources(r).filter((s) => !hidden.has(s.key as string));
  return (
    <span className="flex min-w-0 items-center gap-2 text-sm">
      {srcs.map((s) => (
        <span key={s.key} aria-hidden className={"size-2 shrink-0 rounded-full " + srcDot(s.key as string)} />
      ))}
      <span className="min-w-0 truncate">
        {r.artist && <ArtistLink name={r.artist} artistId={r.artist_id} className="hover:underline" />}
        {r.artist && r.album && " - "}
        {r.album &&
          (inApp ? (
            <RouterLink to={inApp} className="hover:underline">{r.album}</RouterLink>
          ) : (
            r.album
          ))}
      </span>
    </span>
  );
}
