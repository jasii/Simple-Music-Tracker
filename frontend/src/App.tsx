import { Navigate, Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import { NavProvider, useNav } from "./nav";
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
          <Route path="/subscriptions" element={<Following />} />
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
