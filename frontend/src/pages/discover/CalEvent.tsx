import { Link as RouterLink } from "react-router";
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
    // One running text, dots included, so a long name wraps like a sentence;
    // the lines are far enough apart for the links to keep their full height.
    <span className="min-w-0 text-sm/6 wrap-break-word max-sm:leading-8">
      {srcs.map((s) => (
        <span key={s.key} aria-hidden className={"mr-2 inline-block size-2 rounded-full align-middle " + srcDot(s.key as string)} />
      ))}
      {r.artist && <ArtistLink name={r.artist} artistId={r.artist_id} />}
      {r.artist && r.album && " - "}
      {r.album &&
        (inApp ? (
          <RouterLink to={inApp} className="hover:underline">{r.album}</RouterLink>
        ) : (
          r.album
        ))}
    </span>
  );
}
