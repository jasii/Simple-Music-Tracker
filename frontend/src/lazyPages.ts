// Each page is its own JS chunk, loaded the first time it's opened, so the
// app's first paint doesn't wait for every page's code. prefetch.ts calls the
// same loaders on hover, so a page's code arrives with its data before the
// click.
import { lazy } from "react";

export const PAGE_LOADERS = {
  "/artists": () => import("./pages/Artists"),
  "/missing": () => import("./pages/Missing"),
  "/subscriptions": () => import("./pages/Following"),
  "/upcoming": () => import("./pages/Upcoming"),
  "/discover": () => import("./pages/Discover"),
  "/ignored": () => import("./pages/Ignored"),
  "/settings": () => import("./pages/Settings"),
  "/artist": () => import("./pages/ArtistDetail"),
  "/album": () => import("./pages/AlbumDetail"),
} as const;

export type PagePath = keyof typeof PAGE_LOADERS;

/** Start downloading a page's code (no-op for unknown paths or once loaded). */
export function loadPage(path: string) {
  const load = PAGE_LOADERS[path as PagePath];
  if (load) void load().catch(() => {});
}

export const Artists = lazy(PAGE_LOADERS["/artists"]);
export const Missing = lazy(PAGE_LOADERS["/missing"]);
export const Following = lazy(PAGE_LOADERS["/subscriptions"]);
export const Upcoming = lazy(PAGE_LOADERS["/upcoming"]);
export const Discover = lazy(PAGE_LOADERS["/discover"]);
export const Ignored = lazy(PAGE_LOADERS["/ignored"]);
export const Settings = lazy(PAGE_LOADERS["/settings"]);
export const ArtistDetail = lazy(PAGE_LOADERS["/artist"]);
export const AlbumDetail = lazy(PAGE_LOADERS["/album"]);
