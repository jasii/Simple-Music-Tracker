import { Navigate, Route, Routes } from "react-router";
import Layout from "./components/Layout";
import { NavProvider, useNav, useNavLoaded } from "./nav";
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

export default function App() {
  return (
    <NavProvider>
      <Routes>
        <Route element={<Layout />}>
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
          <Route path="*" element={<HomeRedirect />} />
        </Route>
      </Routes>
    </NavProvider>
  );
}
