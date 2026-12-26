import type { DiscoverItem, DiscoverResponse, DiscoverSourceStatus, DiscoverSourceTag } from "../types";
import { ApiError } from "./apiError";
import type { PlayRow } from "./listPlay";
import { heardKey, heardReleases } from "./playPrefs";

// Relative "time since" for a unix-epoch-seconds timestamp (mirrors Settings).
export function fmtAgo(epoch?: number | null): string {
  if (!epoch) return "never";
  const s = Math.max(0, Math.floor(Date.now() / 1000 - epoch));
  if (s < 60) return "just now";
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  return `${Math.floor(h / 24)}d ago`;
}

// Per-source dot colours: the agenda rows' source line and the calendar.
const SRC_DOT: Record<string, string> = {
  lastfm: "bg-red-500",
  metacritic: "bg-yellow-500",
  aoty: "bg-blue-500",
  iing: "bg-emerald-500",
};

// Every other source gets one of these, the same one each time.
const PALETTE: [string, string][] = [
  ["bg-violet-500/15 text-violet-700 dark:text-violet-400", "bg-violet-500"],
  ["bg-orange-500/15 text-orange-700 dark:text-orange-400", "bg-orange-500"],
  ["bg-cyan-500/15 text-cyan-700 dark:text-cyan-400", "bg-cyan-500"],
  ["bg-pink-500/15 text-pink-700 dark:text-pink-400", "bg-pink-500"],
  ["bg-lime-500/15 text-lime-700 dark:text-lime-400", "bg-lime-500"],
  ["bg-indigo-500/15 text-indigo-700 dark:text-indigo-400", "bg-indigo-500"],
  ["bg-teal-500/15 text-teal-700 dark:text-teal-400", "bg-teal-500"],
  ["bg-fuchsia-500/15 text-fuchsia-700 dark:text-fuchsia-400", "bg-fuchsia-500"],
  ["bg-amber-500/15 text-amber-700 dark:text-amber-400", "bg-amber-500"],
  ["bg-sky-500/15 text-sky-700 dark:text-sky-400", "bg-sky-500"],
  ["bg-rose-500/15 text-rose-700 dark:text-rose-400", "bg-rose-500"],
  ["bg-green-500/15 text-green-700 dark:text-green-400", "bg-green-500"],
];

function paletteFor(key: string): [string, string] {
  let hash = 0;
  for (const ch of key) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
  return PALETTE[hash % PALETTE.length]!;
}

export const srcDot = (key?: string) =>
  SRC_DOT[key as string] ?? (key ? paletteFor(key)[1] : "bg-foreground");

export function itemSources(r: DiscoverItem): DiscoverSourceTag[] {
  return r.sources && r.sources.length ? r.sources : [{ key: r.source, label: r.source_label }];
}

export function albumHref(r: { artist?: string | null; album?: string | null; mbid?: string | null; image?: string | null; normalized_date?: string | null; release_date?: string | null }): string | null {
  if (!r.artist || !r.album) return null;
  const qs = new URLSearchParams({ artist: r.artist, title: r.album, from: "discover" });
  if (r.mbid) qs.set("mbid", r.mbid);
  const d = r.normalized_date || r.release_date;
  if (d) qs.set("date", d);
  if (r.image) qs.set("img", r.image);
  return "/album?" + qs.toString();
}

export type DiscoverCache = {
  sources: DiscoverSourceStatus[];
  items: DiscoverItem[];
  /** The server is still re-reading a source, so it's worth asking again. */
  refreshing?: boolean;
  history_months?: number;
  /** Of the feed as fetched; cleared once the rows are changed here. */
  etag?: string | null;
};

/**
 * The feed. With *prev* from a refresh still running, asks "changed?" and hands
 * *prev* back when it hasn't.
 */
export async function fetchFeed(
  { prev, refresh, signal }: { prev?: DiscoverCache; refresh?: string; signal?: AbortSignal },
): Promise<DiscoverCache> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (prev?.refreshing && prev.etag) headers["If-None-Match"] = prev.etag;
  let res: Response;
  try {
    res = await fetch("/api/discover/releases" + (refresh ? "?refresh=" + encodeURIComponent(refresh) : ""), {
      headers,
      cache: "no-store",
      signal,
    });
  } catch {
    throw new ApiError("Can't reach the server.", 0);
  }
  if (res.status === 304 && prev) return prev;
  const data = (await res.json().catch(() => undefined)) as (DiscoverResponse & { error?: string }) | undefined;
  if (!res.ok || !data) {
    throw new ApiError(data?.error || `The server could not do that (${res.status}).`, res.status, data);
  }
  const items = data.items || [];
  for (const it of items) {
    if (it.heard && it.artist) heardReleases.add(heardKey(it.artist, it.album));
  }
  return {
    sources: data.sources || [],
    items,
    refreshing: !!data.refreshing,
    history_months: data.history_months,
    etag: res.headers.get("ETag"),
  };
}

const norm = (s?: string | null) => (s || "").normalize("NFKC").toLowerCase().replace(/\s+/g, " ").trim();

/** Which release a row is, however the list is filtered or sorted. */
export function releaseKey(r: DiscoverItem): string {
  return r.mbid || `${r.source}|${norm(r.artist)}|${norm(r.album)}`;
}

/** A React key per row: releaseKey, numbered where two rows share one. */
export function releaseKeys(items: DiscoverItem[]): Map<DiscoverItem, string> {
  const seen = new Map<string, number>();
  const keys = new Map<DiscoverItem, string>();
  for (const it of items) {
    const key = releaseKey(it);
    const n = seen.get(key) ?? 0;
    seen.set(key, n + 1);
    keys.set(it, n ? `${key}#${n}` : key);
  }
  return keys;
}

// Which row a playing track came from, so that row can be marked.
export function playKey(r: { artist?: string | null; album?: string | null }): string {
  return `discover:${(r.artist || "").toLowerCase()}|${(r.album || "").toLowerCase()}`;
}

export function toPlayRow(r: DiscoverItem): PlayRow {
  return {
    key: playKey(r),
    artist: r.artist || "",
    album: r.album,
    mbid: r.mbid,
    artistId: r.artist_id,
    image: r.image,
    date: r.normalized_date,
    songs: r.songs,
  };
}

// Continue mode walks past what's already been listened to.
export const skipHeard = (row: PlayRow) => heardReleases.has(heardKey(row.artist, row.album));

// Last.fm tags come as "hip.hop" and "rock_and_roll"; shown as words.
export function genreLabel(g: string): string {
  return g.replace(/[._]/g, " ").trim();
}

export function genreKey(g: string): string {
  return g.toLowerCase().replace(/[^a-z0-9]+/g, "");
}

// The artist's genres and the release's own, as match keys.
export function itemGenreKeys(r: DiscoverItem): Set<string> {
  return new Set([...(r.artist_genres ?? []), ...(r.genres ?? [])].map(genreKey).filter(Boolean));
}

export function scoreClass(score: number): string {
  if (score >= 75) return "bg-primary/15 text-primary";
  if (score >= 50) return "bg-muted text-muted-foreground";
  return "bg-destructive/15 text-destructive";
}

export type SortMode = "date" | "foryou" | "score";

export function stored(key: string, fallback: string): string {
  try { return localStorage.getItem(key) || fallback; } catch { return fallback; }
}

export function storedList(key: string): string[] {
  try {
    const v = JSON.parse(localStorage.getItem(key) || "[]");
    return Array.isArray(v) ? v : [];
  } catch {
    return [];
  }
}

export function remember(key: string, value: string) {
  try { localStorage.setItem(key, value); } catch { /* not remembered */ }
}


// Release types the Filters menu can switch off, as the feed labels them.
export const RELEASE_TYPES = [["album", "Albums"], ["ep", "EPs"], ["single", "Singles"]] as const;

export const releaseType = (r: { primary_type?: string | null }) => (r.primary_type || "album").toLowerCase();

// Genre tags a row shows before "+N".
export const GENRES_SHOWN = 3;
