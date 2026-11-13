import { useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { NavLink, Link as RouterLink, Outlet, useLocation } from "react-router-dom";
import { api } from "../api";
import { ColorModeButton } from "./ui/color-mode";
import { GradientDefs } from "./GradientDefs";
import { PreviewPlayerProvider } from "./PreviewPlayer";
import { ScrollMemory } from "./ScrollMemory";
import { useNav } from "../nav";
import { prefetchRoute, warmRoutes } from "../prefetch";

export default function Layout() {
  const nav = useNav();
  const qc = useQueryClient();
  const { pathname } = useLocation();
  // Releases Discover has found since you last looked, for a count on its tab.
  const { data: unseen } = useQuery({
    queryKey: ["discoverUnseen"],
    queryFn: () => api.discoverUnseen(),
    refetchInterval: 15 * 60_000,
    staleTime: 5 * 60_000,
  });
  const newOnDiscover = pathname.startsWith("/discover") ? 0 : unseen?.count ?? 0;

  // Warm the pages behind the nav once this one has painted, so the first
  // switch doesn't wait on a request either.
  useEffect(() => {
    warmRoutes(qc, ["/artists", "/subscriptions", "/upcoming"]);
  }, [qc]);
  return (
    // The sample player lives above the outlet, so playback survives a page
    // change and every page can reach the same bar.
    <PreviewPlayerProvider>
    <ScrollMemory />
    <GradientDefs />
    <div className="flex min-h-[100dvh] flex-col">
      <header className="sticky top-0 z-10 border-b bg-background pt-[env(safe-area-inset-top)] pr-[max(1rem,env(safe-area-inset-right))] pl-[max(1rem,env(safe-area-inset-left))]">
        <div className="mx-auto flex max-w-[60rem] items-center gap-3">
          <RouterLink to={nav.home_path} className="flex shrink-0 items-center gap-2 py-2 font-[family-name:var(--font-display)] text-[1.05rem] font-semibold tracking-tight text-foreground">
            <svg aria-hidden="true" viewBox="0 0 24 24" className="size-6 text-brand">
              <circle cx="12" cy="12" r="10" fill="currentColor" />
              <circle cx="12" cy="12" r="6" fill="none" stroke="var(--background)" strokeWidth="0.75" opacity="0.6" />
              <circle cx="12" cy="12" r="3" fill="var(--background)" />
              <circle cx="12" cy="12" r="0.9" fill="currentColor" />
            </svg>
            <span className="hidden sm:inline">Simple Music Tracker</span>
            <span className="sr-only sm:hidden">Simple Music Tracker</span>
          </RouterLink>
          <div className="flex-1" />
          <nav className="-mr-2 flex min-w-0 items-center gap-1 overflow-x-auto whitespace-nowrap [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            {nav.items
              .filter((item) => !item.hidden)
              .map((item) => (
                <NavLink
                  key={item.key}
                  to={item.path}
                  // Hovering is plenty of warning: by the time the click lands
                  // the data is usually already here.
                  onMouseEnter={() => prefetchRoute(qc, item.path)}
                  onFocus={() => prefetchRoute(qc, item.path)}
                  onTouchStart={() => prefetchRoute(qc, item.path)}
                  className={({ isActive }) =>
                    "inline-flex min-h-11 items-center rounded-sm px-2 underline-offset-[6px] hover:underline focus-visible:outline-2 focus-visible:outline-ring" +
                    (isActive ? " text-foreground underline decoration-brand decoration-2" : " text-muted-foreground hover:text-foreground")
                  }
                >
                  {item.label}
                  {item.key === "discover" && newOnDiscover > 0 && (
                    <span
                      className="ml-1 inline-flex min-w-5 items-center justify-center rounded-full bg-brand-muted px-1.5 text-xs font-semibold tabular-nums text-brand [text-decoration:none]"
                      title={`${newOnDiscover} new since your last visit`}
                    >
                      {newOnDiscover > 99 ? "99+" : newOnDiscover}
                    </span>
                  )}
                </NavLink>
              ))}
            <ColorModeButton />
          </nav>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[60rem] flex-1 px-4 py-4">
        <Outlet />
      </main>

      <footer className="mx-auto mt-8 w-full max-w-[60rem] border-t px-4 pt-4 pb-[calc(3rem+env(safe-area-inset-bottom))]">
        <p className="text-sm text-muted-foreground">
          <a href="/api/upcoming?window=week" className="hover:underline">JSON API</a>
          <span className="mx-2">/</span>
          <a href="#top" onClick={(e) => { e.preventDefault(); window.scrollTo({ top: 0 }); }} className="hover:underline">Back to top</a>
        </p>
      </footer>
    </div>
    </PreviewPlayerProvider>
  );
}
