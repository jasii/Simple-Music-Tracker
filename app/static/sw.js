// Service worker: app-shell caching for offline use and faster loads.
// API responses are always fetched fresh (network-first); static assets are
// cache-first.

const CACHE = 'smt-v4';
// The React SPA serves the same shell for every route, and its hashed assets
// (under /static/spa/assets/) are cache-first below, so we only need to seed a
// couple of stable files here. Everything else is cached on first request.
const SHELL = [
  '/static/icon.svg',
  '/manifest.webmanifest',
];

self.addEventListener('install', function (event) {
  event.waitUntil(
    caches.open(CACHE).then(function (cache) {
      return cache.addAll(SHELL).catch(function () {});
    })
  );
  self.skipWaiting();
});

self.addEventListener('activate', function (event) {
  event.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.filter(function (k) { return k !== CACHE; })
        .map(function (k) { return caches.delete(k); }));
    })
  );
  self.clients.claim();
});

self.addEventListener('fetch', function (event) {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);

  // Never cache API calls -- the data must be current.
  if (url.pathname.startsWith('/api/')) {
    event.respondWith(fetch(req).catch(function () {
      return new Response('{"error":"offline"}', {
        headers: { 'Content-Type': 'application/json' },
        status: 503,
      });
    }));
    return;
  }

  // Sign-in, the calendar feed and cover art are never served from the
  // cache: art needs a signed-in session, and a cached copy would show it to
  // whoever opens the browser after a sign-out.
  if (url.pathname.startsWith('/auth/') || url.pathname.startsWith('/calendar/') ||
      url.pathname === '/art') {
    return;
  }

  // Pages (the app shell) come from the network when it's there, so a new
  // build is picked up; the cached shell is only for when it isn't.
  if (req.mode === 'navigate') {
    event.respondWith(fetch(req).then(function (res) {
      if (res.ok) {
        const copy = res.clone();
        caches.open(CACHE).then(function (cache) { cache.put('/', copy); });
      }
      return res;
    }).catch(function () {
      return caches.match('/');
    }));
    return;
  }

  // Cache-first for everything else, falling back to network and caching it.
  event.respondWith(
    caches.match(req).then(function (cached) {
      if (cached) return cached;
      return fetch(req).then(function (res) {
        if (res.ok && url.origin === self.location.origin) {
          const copy = res.clone();
          caches.open(CACHE).then(function (cache) { cache.put(req, copy); });
        }
        return res;
      });
    })
  );
});
