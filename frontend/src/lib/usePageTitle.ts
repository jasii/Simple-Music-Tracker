import { useEffect } from "react";

const APP = "Simple Music Tracker";

// Pages with a fixed name. Artist and album pages are named by what they
// show, so they call usePageTitle themselves.
const ROUTE_TITLES: Record<string, string> = {
  "/artists": "Artists",
  "/missing": "Missing",
  "/following": "Following",
  "/upcoming": "Upcoming",
  "/discover": "Discover",
  "/ignored": "Ignored",
  "/settings": "Settings",
  "/login": "Sign in",
  "/setup": "Setup",
};

function setTitle(page?: string) {
  document.title = page ? `${page} · ${APP}` : APP;
}

/** Names the browser tab after the page: "Upcoming · Simple Music Tracker". */
export function usePageTitle(page: string | undefined) {
  useEffect(() => setTitle(page), [page]);
}

/** Titles the fixed pages from the address. */
export function useRouteTitle(pathname: string) {
  useEffect(() => {
    const page = ROUTE_TITLES[pathname];
    if (page) setTitle(page);
  }, [pathname]);
}
