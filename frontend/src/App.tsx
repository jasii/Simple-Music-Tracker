import { Navigate, Route, Routes, useLocation } from "react-router";
import Layout from "./components/Layout";
import { useThemeColor } from "./components/ui/color-mode";
import { NavProvider, useNav, useNavLoaded } from "./nav";
import { loginPath, useAuth } from "./lib/auth";
import { usePageTitle, useRouteTitle } from "./lib/usePageTitle";
import { NotFound } from "./components/PageState";
import Login from "./pages/Login";
import Setup from "./pages/Setup";
import {
  AlbumDetail,
  ArtistDetail,
  Artists,
  Discover,
  Following,
  Ignored,
  Missing,
  Settings,
  Upcoming,
} from "./lazyPages";

function HomeRedirect() {
  const nav = useNav();
  // Wait for the configured home page: redirecting on the fallback sent
  // every first visit to Upcoming whatever Settings said.
  if (!useNavLoaded()) return null;
  return <Navigate to={nav.home_path} replace />;
}

function PageNotFound() {
  usePageTitle("Page not found");
  return <NotFound title="Page not found" />;
}

/**
 * The app behind sign-in. Nothing in it loads (not even the nav config)
 * until the server says this browser may see it; a new install goes to the
 * setup wizard first.
 */
function SignedIn() {
  const { data, isPending, isError, refetch } = useAuth();
  const { pathname, search } = useLocation();
  if (isPending) return null;
  if (isError || !data) {
    return (
      <div className="flex min-h-[100svh] flex-col items-center justify-center gap-3 px-4 text-center">
        <p>Can't reach the server.</p>
        <button type="button" className="text-sm underline" onClick={() => void refetch()}>Try again</button>
      </div>
    );
  }
  // A new install, or one whose setup wizard was left part-way.
  if (data.needs_setup || (data.signed_in && data.setup_pending)) return <Navigate to="/setup" replace />;
  if (!data.signed_in) return <Navigate to={loginPath(pathname + search)} replace />;
  return (
    <NavProvider>
      <Layout />
    </NavProvider>
  );
}

export default function App() {
  useRouteTitle(useLocation().pathname);
  useThemeColor();
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/setup" element={<Setup />} />
      <Route element={<SignedIn />}>
        <Route index element={<HomeRedirect />} />
        <Route path="/artists" element={<Artists />} />
        <Route path="/missing" element={<Missing />} />
        <Route path="/following" element={<Following />} />
        {/* The page's old address, kept for bookmarks. */}
        <Route path="/subscriptions" element={<Navigate to="/following" replace />} />
        <Route path="/upcoming" element={<Upcoming />} />
        <Route path="/discover" element={<Discover />} />
        <Route path="/ignored" element={<Ignored />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="/artist/:id" element={<ArtistDetail />} />
        <Route path="/album" element={<AlbumDetail />} />
        <Route path="*" element={<PageNotFound />} />
      </Route>
    </Routes>
  );
}
