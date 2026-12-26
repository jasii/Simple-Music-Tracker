import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { toast } from "sonner";
import { Provider } from "./components/ui/provider";
import { Toaster } from "./components/ui/sonner";
import { TooltipProvider } from "./components/ui/tooltip";
import App from "./App";
import { ApiError } from "./lib/apiError";
import { AUTH_KEY, watchForSignOut } from "./lib/auth";
import "@fontsource-variable/schibsted-grotesk";
import "./global.css";
import "./shadcn.css";

// Cache server reads so navigating back to a page paints instantly from cache
// (stale-while-revalidate) instead of blanking to a "Loading..." flash.
//
// gcTime is the one that decides whether switching tabs feels instant: at five
// minutes, coming back to a page you'd looked at earlier meant a cold fetch and
// a "Loading...". An hour keeps a session's worth of pages resident, which for
// this app is a few hundred KB.
// A failed load says so once, not once per retry or poll: the toast is keyed
// by the query, and a query that errors again while its toast is up just
// replaces it. Pages that show their own error pass meta: { quietErrors: true }.
const queryCache = new QueryCache({
  onError: (error, query) => {
    if (query.meta?.quietErrors) return;
    toast.error("Couldn't load data from the server.", {
      id: `query:${query.queryHash}`,
      description: error instanceof Error ? error.message : undefined,
    });
  },
});

const queryClient = new QueryClient({
  queryCache,
  defaultOptions: {
    queries: {
      staleTime: 60_000,
      gcTime: 60 * 60_000,
      // Once more for a hiccup; a 4xx answer will not change.
      retry: (failures, error) =>
        failures < 1 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
      refetchOnWindowFocus: false,
    },
  },
});

// A 401 from the API means this browser was signed out (elsewhere, or by
// expiry): re-reading the sign-in state takes the app to its sign-in page.
watchForSignOut(() => {
  void queryClient.invalidateQueries({ queryKey: AUTH_KEY });
});

// Register the service worker for the PWA/offline shell (mirrors old app.js).
// Skip in dev: the SW is cache-first and serves stale Vite modules → blank page.
if (import.meta.env.PROD && "serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
} else if (!import.meta.env.PROD && "serviceWorker" in navigator) {
  // Tear down any SW + caches a previous dev session registered.
  navigator.serviceWorker.getRegistrations().then((rs) => rs.forEach((r) => r.unregister()));
  if (window.caches) caches.keys().then((ks) => ks.forEach((k) => caches.delete(k)));
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <Provider>
        <TooltipProvider delayDuration={300}>
          <BrowserRouter>
            <App />
          </BrowserRouter>
          <Toaster />
        </TooltipProvider>
      </Provider>
    </QueryClientProvider>
  </StrictMode>,
);
