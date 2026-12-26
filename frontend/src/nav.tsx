import { createContext, useContext, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { api } from "./api";
import type { NavConfig } from "./types";

// The last answer, kept so the navigation starts in this person's own order
// instead of a built-in one that then reshuffles under their finger.
export const NAV_STORAGE_KEY = "smtNav";

function readStored(): NavConfig | null {
  try {
    const stored = JSON.parse(localStorage.getItem(NAV_STORAGE_KEY) ?? "null");
    return Array.isArray(stored?.items) && typeof stored.home_path === "string" ? stored : null;
  } catch {
    return null;
  }
}

function store(config: NavConfig) {
  try {
    localStorage.setItem(NAV_STORAGE_KEY, JSON.stringify(config));
  } catch {
    /* full or blocked: the next visit starts from skeletons */
  }
}

interface NavState {
  /** Null until there is something to show. */
  config: NavConfig | null;
  /** Whether the request has finished, one way or the other. */
  loaded: boolean;
}

const NavContext = createContext<NavState>({ config: null, loaded: false });

const FALLBACK: NavConfig = {
  items: [
    { key: "upcoming", endpoint: "upcoming_page", label: "Upcoming", path: "/upcoming", hidden: false },
    { key: "artists", endpoint: "artists_page", label: "Artists", path: "/artists", hidden: false },
    { key: "missing", endpoint: "missing_page", label: "Missing", path: "/missing", hidden: false },
    { key: "following", endpoint: "subscriptions_page", label: "Following", path: "/following", hidden: false },
    { key: "discover", endpoint: "discover_page", label: "Discover", path: "/discover", hidden: false },
    { key: "ignored", endpoint: "ignored_page", label: "Ignored", path: "/ignored", hidden: false },
    { key: "settings", endpoint: "settings_page", label: "Settings", path: "/settings", hidden: false },
  ],
  home: "upcoming",
  home_path: "/upcoming",
  default_theme: "dark",
  hide_page_descriptions: false,
};

export function NavProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<NavState>(() => ({ config: readStored(), loaded: false }));
  useEffect(() => {
    api.nav().then(
      (config) => {
        store(config);
        setState({ config, loaded: true });
      },
      () => setState((s) => ({ config: s.config ?? FALLBACK, loaded: true })),
    );
  }, []);
  return <NavContext.Provider value={state}>{children}</NavContext.Provider>;
}

export function useNav(): NavConfig {
  return useContext(NavContext).config ?? FALLBACK;
}

/** The pages to put in a navigation bar, or null while their order is unknown. */
export function useNavItems(): NavConfig["items"] | null {
  return useContext(NavContext).config?.items ?? null;
}

/** Whether the server's answer (or its failure) is in: until then `useNav` may be stale. */
export function useNavLoaded(): boolean {
  return useContext(NavContext).loaded;
}
