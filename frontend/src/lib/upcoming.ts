import type { UpcomingRelease } from "../types";

// A release by two artists you follow ("Aesop Rock × Blockhead") arrives once
// per artist. Rows sharing a MusicBrainz release group (else title and date)
// show once, with the other artists alongside. The same artist's record listed
// twice (two release groups) shows once too.
export type UpcomingRow = UpcomingRelease & { coArtists?: { id: number; name: string }[] };

export function mergeShared(items: UpcomingRelease[]): UpcomingRow[] {
  const out: UpcomingRow[] = [];
  const seen = new Map<string, UpcomingRow>();
  for (const it of items) {
    // Either key finds it: MusicBrainz sometimes holds one record as two
    // release groups, which still share a title and a date.
    const keys = [it.mbid ? `mb:${it.mbid}` : "", `t:${it.title.toLowerCase()}|${it.normalized_date}`].filter(Boolean);
    const lead = keys.map((k) => seen.get(k)).find(Boolean);
    if (!lead) {
      const row: UpcomingRow = { ...it };
      keys.forEach((k) => seen.set(k, row));
      out.push(row);
    } else if (lead.artist_id !== it.artist_id && !lead.coArtists?.some((a) => a.id === it.artist_id)) {
      lead.coArtists = [...(lead.coArtists ?? []), { id: it.artist_id, name: it.artist_name }];
    }
  }
  return out;
}

