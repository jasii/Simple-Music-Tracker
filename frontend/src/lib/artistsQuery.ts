// The Artists page's list is paged, filtered and sorted on the server
// (/api/artists?page=...). The query key and its parameters live here so the
// nav prefetch can warm the first page without loading the page's code.
import { api } from "../api";
import type { ArtistsPage } from "../types";

export interface ArtistsQuery {
  filter: string; // subscription filter ("" = all)
  q: string;
  onlyMissing: boolean;
  sort: string; // "name" | "recent"
  col: string; // column header sort: "albums" | "eps" | "singles" | ""
  desc: boolean;
  page: number;
  size: string; // a number, or "all"
}

export const DEFAULT_ARTISTS_QUERY: ArtistsQuery = {
  filter: "",
  q: "",
  onlyMissing: false,
  sort: "name",
  col: "",
  desc: false,
  page: 0,
  size: "50",
};

export const artistsPageKey = (q: ArtistsQuery) => ["artists", "page", q] as const;

export function fetchArtistsPage(q: ArtistsQuery): Promise<ArtistsPage> {
  const params: Record<string, string> = { page: String(q.page), size: q.size, sort: q.sort };
  if (q.filter) params.subscription = q.filter;
  if (q.q) params.q = q.q;
  if (q.onlyMissing) params.has_missing = "1";
  if (q.col) {
    params.col = q.col;
    params.dir = q.desc ? "desc" : "asc";
  }
  return api.artistsPage(params);
}
