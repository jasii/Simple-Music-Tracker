import { Suspense, useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ErrorBoundary } from "./ErrorBoundary";
import { NavLink, Link as RouterLink, Outlet, useLocation, useNavigate, useNavigationType } from "react-router";
import type { IconType } from "react-icons";
import {
  LuCalendarDays,
  LuCircleDashed,
  LuCompass,
  LuEllipsis,
  LuEyeOff,
  LuHeart,
  LuLogOut,
  LuMoon,
  LuSettings,
  LuSun,
  LuUsers,
} from "react-icons/lu";
import { api } from "../api";
import { signOut } from "../lib/auth";
import { ColorModeButton, useColorMode } from "./ui/color-mode";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "./ui/dropdown-menu";
import { GradientDefs } from "./GradientDefs";
import { Logo } from "./Logo";
import { AccountMenu, NoLoginBanner, useCanSignOut } from "./Account";
import { PreviewPlayerProvider } from "./PreviewPlayer";
import { ScrollMemory } from "./ScrollMemory";
import { PrewarmButton } from "./PrewarmNotice";
import { useNav, useNavItems } from "../nav";
import { Skeleton } from "./ui/skeleton";
import { prefetchRoute, warmRoutes } from "../prefetch";
import { SCROLL_ROOT_ID, scrollToY } from "../lib/scrollRoot";

// Addresses that only send you on; arriving from one is still the first page.
const REDIRECTS = ["/", "/subscriptions"];

/**
 * After a move to another page, put keyboard and screen-reader focus at the top
 * of its content. Not on the first page (the skip link stays first in line) and
 * not on back and forward, where ScrollMemory restores your place.
 */
function useFocusOnRouteChange(main: React.RefObject<HTMLElement | null>) {
  const { pathname } = useLocation();
  const navType = useNavigationType();
  const previous = useRef(pathname);
  useEffect(() => {
    const from = previous.current;
    if (from === pathname) return;
    previous.current = pathname;
    if (navType === "POP" || (navType === "REPLACE" && REDIRECTS.includes(from))) return;
    main.current?.focus({ preventScroll: true });
  }, [pathname, navType, main]);
}

export default function Layout() {
  const nav = useNav();
  const items = useNavItems();
  const main = useRef<HTMLElement>(null);
  useFocusOnRouteChange(main);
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
    warmRoutes(qc, ["/artists", "/following", "/upcoming"]);
  }, [qc]);
  return (
    // The sample player lives above the outlet, so playback survives a page
    // change and every page can reach the same bar.
    <PreviewPlayerProvider>
    <ScrollMemory />
    <GradientDefs />
    {/* On a phone this is the scroller (see lib/scrollRoot): the document
        stays still, so the browser's toolbar does too, and the fixed bars
        stop jumping with it. */}
    <div
      id={SCROLL_ROOT_ID}
      className="flex min-h-[100svh] flex-col max-sm:h-dvh max-sm:min-h-0 max-sm:overflow-y-auto max-sm:overscroll-y-contain"
    >
      <a
        href="#content"
        onClick={(e) => {
          e.preventDefault();
          main.current?.focus();
        }}
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-md focus:border focus:bg-background focus:px-3 focus:py-2 focus:text-sm focus:outline-2 focus:outline-ring"
      >
        Skip to content
      </a>
      <header className="sticky top-0 z-10 border-b bg-background pt-[env(safe-area-inset-top)] pr-[max(1rem,env(safe-area-inset-right))] pl-[max(1rem,env(safe-area-inset-left))]">
        <div className="mx-auto flex max-w-[60rem] items-center gap-3">
          <RouterLink to={nav.home_path} className="flex shrink-0 items-center gap-2 py-2 font-[family-name:var(--font-display)] text-[1.05rem] font-semibold tracking-tight text-foreground">
            <Logo />
            <span>Simple Music Tracker</span>
          </RouterLink>
          <div className="flex-1" />
          <PrewarmButton />
          <nav aria-label="Main" className="-mr-2 hidden min-w-0 sm:flex items-center gap-1 overflow-x-auto whitespace-nowrap [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            {!items &&
              Array.from({ length: 5 }, (_, i) => <Skeleton key={i} aria-hidden className="mx-2 h-4 w-14" />)}
            {items
              ?.filter((item) => !item.hidden)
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
            <AccountMenu />
          </nav>
        </div>
      </header>

      <main ref={main} id="content" tabIndex={-1} className="mx-auto w-full max-w-[60rem] flex-1 px-4 py-4 focus:outline-none">
        <NoLoginBanner />
        <ErrorBoundary key={pathname}>
          {/* A page's code loads on first visit (see lazyPages.ts); usually it's
              already here from the hover prefetch, so nothing shows. */}
          <Suspense fallback={null}>
            <Outlet />
          </Suspense>
        </ErrorBoundary>
      </main>

      <footer className="mx-auto mt-8 w-full max-w-[60rem] border-t px-4 pt-4 pb-[calc(3rem+var(--tabbar-h)+var(--player-h,0px))] sm:pb-[calc(3rem+env(safe-area-inset-bottom))]">
        <p className="text-sm text-muted-foreground">
          <a href="#top" onClick={(e) => { e.preventDefault(); scrollToY(0); }} className="hover:underline">Back to top</a>
        </p>
      </footer>
      <MobileTabBar newOnDiscover={newOnDiscover} />
    </div>
    </PreviewPlayerProvider>
  );
}

const NAV_ICONS: Record<string, IconType> = {
  discover: LuCompass,
  upcoming: LuCalendarDays,
  artists: LuUsers,
  following: LuHeart,
  missing: LuCircleDashed,
  ignored: LuEyeOff,
  settings: LuSettings,
};
// Tabs that fit across a phone with room left for "More".
const TAB_SLOTS = 4;

/**
 * Phone navigation: the first few pages in the person's own nav order as a
 * bottom bar within thumb reach, the rest (and the colour mode) under More.
 * The header nav is hidden at this width, so nothing is lost to a sideways
 * scroll nobody can see.
 */
function MobileTabBar({ newOnDiscover }: { newOnDiscover: number }) {
  // The bar keeps the order it first showed: a newer one from the server is
  // for the next visit, not for under a thumb already on its way.
  const latest = useNavItems();
  const [shownItems, setShownItems] = useState(latest);
  if (!shownItems && latest) setShownItems(latest);
  // Set when More was used to go somewhere, so closing the menu doesn't pull
  // focus back off the new page.
  const navigated = useRef(false);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const { colorMode, toggleColorMode } = useColorMode();
  const canSignOut = useCanSignOut();
  const items = (shownItems ?? []).filter((item) => !item.hidden);
  const tabs = items.length <= TAB_SLOTS + 1 ? items : items.slice(0, TAB_SLOTS);
  const more = items.slice(tabs.length);
  const moreActive = more.some((item) => pathname.startsWith(item.path));
  const tabClass = (active: boolean) =>
    "relative flex min-h-14 flex-1 flex-col items-center justify-center gap-0.5 text-[11px] font-medium focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring " +
    (active ? "text-foreground" : "text-muted-foreground");
  const marker = <span aria-hidden className="absolute inset-x-5 top-0 h-0.5 rounded-full bg-brand" />;

  return (
    <nav
      aria-label="Main"
      // The skirt below (after:) runs past the bottom edge in the bar's own
      // colour: when a phone browser's toolbar slides away and the bar lags a
      // frame behind, the gap shows more bar instead of page content.
      className="fixed inset-x-0 bottom-0 z-30 flex border-t bg-background pr-[env(safe-area-inset-right)] pb-[max(0px,calc(env(safe-area-inset-bottom)-1rem))] pl-[env(safe-area-inset-left)] after:pointer-events-none after:absolute after:inset-x-0 after:top-full after:h-32 after:bg-background sm:hidden"
    >
      {!shownItems &&
        Array.from({ length: TAB_SLOTS }, (_, i) => (
          <div key={i} aria-hidden className="flex min-h-14 flex-1 flex-col items-center justify-center gap-1">
            <Skeleton className="size-5" />
            <Skeleton className="h-2.5 w-10" />
          </div>
        ))}
      {tabs.map((item) => {
        const Icon = NAV_ICONS[item.key] ?? LuCircleDashed;
        return (
          <NavLink
            key={item.key}
            to={item.path}
            onTouchStart={() => prefetchRoute(qc, item.path)}
            className={({ isActive }) => tabClass(isActive)}
          >
            {({ isActive }) => (
              <>
                {isActive && marker}
                <span className="relative">
                  <Icon className="size-5" aria-hidden />
                  {item.key === "discover" && newOnDiscover > 0 && (
                    <span
                      className="absolute -top-1.5 left-3.5 min-w-4 rounded-full bg-brand px-1 text-center text-[10px] leading-4 font-semibold tabular-nums text-brand-foreground"
                      aria-label={`${newOnDiscover} new`}
                    >
                      {newOnDiscover > 99 ? "99+" : newOnDiscover}
                    </span>
                  )}
                </span>
                {item.label}
              </>
            )}
          </NavLink>
        );
      })}
      <DropdownMenu>
        <DropdownMenuTrigger className={tabClass(moreActive)}>
          {moreActive && marker}
          <LuEllipsis className="size-5" aria-hidden />
          More
        </DropdownMenuTrigger>
        <DropdownMenuContent
          side="top"
          align="end"
          sideOffset={8}
          className="min-w-48"
          onCloseAutoFocus={(e) => {
            if (navigated.current) e.preventDefault();
            navigated.current = false;
          }}
        >
          {more.map((item) => {
            const Icon = NAV_ICONS[item.key] ?? LuCircleDashed;
            return (
              <DropdownMenuItem
                key={item.key}
                className="min-h-11"
                onSelect={() => {
                  navigated.current = true;
                  navigate(item.path);
                }}
              >
                <Icon aria-hidden />
                {item.label}
              </DropdownMenuItem>
            );
          })}
          {more.length > 0 && <DropdownMenuSeparator />}
          <DropdownMenuItem className="min-h-11" onSelect={toggleColorMode}>
            {colorMode === "dark" ? <LuSun aria-hidden /> : <LuMoon aria-hidden />}
            {colorMode === "dark" ? "Light mode" : "Dark mode"}
          </DropdownMenuItem>
          {canSignOut && (
            <DropdownMenuItem className="min-h-11" onSelect={() => void signOut()}>
              <LuLogOut aria-hidden />
              Sign out
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
    </nav>
  );
}

