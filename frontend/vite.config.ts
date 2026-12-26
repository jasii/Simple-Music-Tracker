/// <reference types="vitest/config" />
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Built assets live under Flask's /static so its existing static handler serves
// them; Flask's catch-all returns this index.html for every SPA route.
export default defineConfig(({ command }) => ({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  // Dev server runs at root so BrowserRouter (no basename) matches; the
  // production build keeps the /static/spa/ base for Flask's static handler.
  base: command === "serve" ? "/" : "/static/spa/",
  test: {
    // Plain logic runs in node; component tests (*.test.tsx) need a DOM.
    projects: [
      { extends: true, test: { name: "unit", include: ["src/**/*.test.ts"], environment: "node" } },
      {
        extends: true,
        test: { name: "dom", include: ["src/**/*.test.tsx"], environment: "jsdom", setupFiles: ["src/test/setup.ts"] },
      },
    ],
  },
  build: {
    outDir: "../app/static/spa",
    emptyOutDir: true,
    rollupOptions: {
      output: {
        // Libraries change far less often than the app: in chunks of their
        // own, a release that only touches app code leaves them cached.
        manualChunks(id) {
          if (!id.includes("node_modules")) return undefined;
          if (/[\\/]node_modules[\\/](react|react-dom|scheduler|react-router|cookie|set-cookie-parser)[\\/]/.test(id)) return "react";
          if (id.includes("@tanstack")) return "tanstack";
          if (/react-day-picker|date-fns/.test(id)) return "dates";
          return undefined;
        },
      },
    },
  },
  server: {
    // Loopback only: a dev server reachable from the network exposes the
    // source tree. SMT_DEV_HOST=1 opens it to a phone on the same network
    // (and over Tailscale).
    host: process.env.SMT_DEV_HOST === "1" ? true : "127.0.0.1",
    strictPort: true,
    hmr: {
      // The websocket has to go back to whatever host the page was loaded
      // from, not to localhost, or hot reload silently dies on the phone.
      clientPort: 5173,
    },
    // Dev server proxies the API + asset routes to the Flask backend.
    proxy: {
      // xfwd: the backend refuses a change whose Origin isn't the host it
      // was sent to (app/access.py); the proxy rewrites Host, so it has to
      // pass on the address the browser used as X-Forwarded-Host.
      "/api": { target: "http://127.0.0.1:8080", changeOrigin: true, xfwd: true },
      // Anchored: a bare "/art" prefix also catches /artists, which then
      // gets the backend's built page (and its service worker) instead of
      // this dev server's. The image proxy is /art?url=..., so "/art" then
      // a query string or a slash, never more letters.
      "^/art(?:[/?]|$)": "http://127.0.0.1:8080",
      // Static assets (vinyl.svg placeholder, service icons) live in app/static.
      "/static": "http://127.0.0.1:8080",
      "/manifest.webmanifest": "http://127.0.0.1:8080",
      "/sw.js": "http://127.0.0.1:8080",
    },
  },
}));
