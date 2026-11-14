# Audit follow-up: hardening, tests, performance, structure

Status: planned (not started)
Written: 2026-11-13, from a code audit of `main` + branch `feat/calendar-owned` (head `ed10b38`).
Intended implementer: Claude Opus 5.5, one step per session/commit.

## Context you need before starting

- Self-hosted, single-user music tracker. Backend: Flask 3 + SQLite (`app/`, ~21.5k lines; `app/main.py` 3,648 lines, `app/db.py` 2,237). Frontend: React 18 + Vite 6 + Tailwind 4 + shadcn (`frontend/src`, ~12k lines; `pages/Discover.tsx` 2,151).
- Production runs one gunicorn worker with 32 threads (`Dockerfile`). Background work is in-process threads.
- **There is no authentication and no test suite of any kind.** There is no logging (`grep -c logging app/*.py` is 0; 5 stray `print` calls).
- Dev/test instance: Docker container `smt-dev` on the Mac (image `smt-local:dev`, built from the repo, `-p 127.0.0.1:8080:8080`, volume `./data:/data`) plus `npx vite --port 5173` in `frontend/`. Rebuild the container after any backend change:
  `docker build -q -t smt-local:dev . && docker rm -f smt-dev && docker run -d --name smt-dev --restart unless-stopped -p 127.0.0.1:8080:8080 -v "$PWD/data:/data" -e SMT_DB_PATH=/data/tracker.db -e PUID=$(id -u) -e PGID=$(id -g) smt-local:dev`
- `data/tracker.db` holds the owner's real library data (2.5k artists). Never run destructive tests against it; tests use a temp DB via `SMT_DB_PATH`.
- The Unraid production stack (`musictracker`) is stopped on purpose. Do not deploy.
- Conventions: comments explain *why*; design rules are in `DESIGN.md`; commit per step; Forgejo is the primary remote (never push to GitHub directly).
- Typecheck with `npx tsc -b` in `frontend/`. Python has no linter configured yet (step 2 adds one).

## Rules for every step

1. Behaviour-preserving unless the step says otherwise. No UI redesign.
2. Each step ends with: `npx tsc -b` passing, the new/affected tests passing, and the container rebuilt and answering `GET /api/nav` with 200.
3. One commit per step, on a branch `audit/<step-slug>` cut from `main`; do not merge or push without the owner saying so.
4. If a step turns out larger than described, stop and report rather than expanding scope.

---

## Step 1 — Lock down the open endpoints (security, highest priority)

**Why.** The app is reachable by anything on the LAN (and by any web page the owner visits, via the browser) with no credentials:

- `GET /api/settings` (`api_settings`, `app/main.py`) returns `db.get_all_settings()` verbatim: Last.fm API key, `subsonic_token`/`subsonic_salt` (together a reusable Subsonic login), `plex_token`, download-client keys, notifier tokens, webhook headers. The UI only masks them client-side (`Secret` in `pages/settings/shared.tsx`).
- `GET /art?u=<any http(s) URL>` (`art_proxy`) makes the server fetch arbitrary URLs, including internal ones (`http://10.x`, `http://127.0.0.1`, cloud metadata addresses), and when it cannot fetch, **redirects the browser to the given URL** (open redirect). `artwork.fetch` only rejects non-image content types after connecting.
- Every state-changing route (`POST /api/import`, `/api/settings`, ignore, grab, scan…) accepts cross-site requests: no CSRF defence, no `Origin` check. `POST /api/import` replaces the artists table.
- `POST /api/import` reads the whole upload into memory with no size cap (`MAX_CONTENT_LENGTH` unset); `/api/backup` also builds the ZIP in memory.

**Do.**

1. Settings secrecy: add a server-side list of secret keys (anything ending `_token`, `_key`, `_password`, `_salt`, `_secret`, `_cookie`, plus `webhook_headers`; derive it from plugin `config_fields` where `secret`/`type == "password"` and keep an explicit set for the rest). `GET /api/settings` returns `""` for the value and adds `"<key>__set": true` when one is stored. `POST` treats a blank submit for a secret as "keep" (already the rule for `plex_token`; generalise it). Update `Secret` and `PluginFields` to show "saved — type to replace" from `__set`. Backups still export real values.
2. `/art`: resolve the hostname and refuse private, loopback, link-local and multicast addresses (check every resolved address; re-check on redirects by disabling automatic redirects in the fetch and following manually, max 3). Replace the `redirect(url)` fallback with a 404. Put the address check in one helper (`app/netguard.py`) and use it for `/api/webhook/test` too, with an opt-out setting `allow_private_webhooks` defaulting to true (webhooks to LAN services are a real use).
3. Optional access key: new setting `SMT_AUTH_TOKEN` (env) / `auth_token` (settings). When set, a `before_request` requires it as a cookie (set by a minimal `/login` form posting the token) for everything except `/login`, static assets and `/api/health*`. When unset, behaviour is as today. Document it in README under a new "Security" section that also says: do not expose the port to the internet without it or a reverse proxy with auth.
4. CSRF: in the same `before_request`, reject `POST`/`PUT`/`PATCH`/`DELETE` whose `Origin` (or `Referer` when `Origin` is absent) host does not match `Host`. Requests with neither header (curl, scripts) stay allowed.
5. Set `app.config["MAX_CONTENT_LENGTH"]` (default 512 MB, env-overridable — artwork backups are large) and stream `/api/backup` through a temp file with `send_file` instead of `BytesIO`.

**Accept when.** Tests (step 2 harness; write these tests in this step's commit if step 2 is done first, otherwise as a script under `scripts/`): settings GET never contains a stored secret; `/art?u=http://127.0.0.1:8080/api/settings` and a `10.0.0.0/8` URL return 404 without a fetch; `/art` never returns a 3xx; cross-origin POST returns 403 while same-origin and header-less POSTs pass; with the token set, unauthenticated API calls return 401. Settings page still saves and tests every plugin with real data.

---

## Step 2 — Test harness, linting, CI

**Why.** Zero tests. This session shipped several regressions that tests would have caught (ownership of joint-credit albums differing between pages; a dev proxy rule that broke all images; counts drifting).

**Do.**

1. Backend: `pytest` + `requirements-dev.txt`. `tests/conftest.py` sets `SMT_DB_PATH` to a temp file *before* importing `app`, and provides a Flask test client and small factories (artist, release, owned album, wishlist row). Make sure importing `app.main` does not start schedulers/threads under test (guard with an env flag such as `SMT_NO_BACKGROUND=1`; find where `scheduler` starts).
2. First tests — pure logic that has already bitten:
   - `names.tokens`, `names.split_credit`, `names.same_name` (table-driven; include "Aesop Rock × Blockhead", "Nick Cave and the Bad Seeds", "Gorillaz feat. A, B and C", "!!!").
   - `db.owned_album_keys` / `match_owned` / `owned_index` including the joint-credit path and an explicit unlink.
   - `_merge_discover_items` and `_group_blog_posts` (curly vs straight apostrophe; same-day Hype Machine songs; the stale "Live on KEXP" drop).
   - `album.group_discography` + `counted_totals` with a skipped release.
   - `wishlist.prune_owned`.
   - `gaps._rows_for` with `skipped`.
   - `export_lists` / `import_lists` round trip (merge semantics, album links by artist name).
   - `upcoming_between` (`owned` flag, `from=history`).
3. Frontend: `vitest` for pure helpers only: `mergeShared` (export it from `Upcoming.tsx` or move to `lib/`), `lib/scrollRoot`, the past-weeks cutoff maths (extract to `lib/weeks.ts`), `releaseType`.
4. Lint: `ruff` (default rules + `B`, `S` for bandit-style checks, with per-file ignores where justified) and ESLint with `eslint-plugin-react-hooks` (there are `// eslint-disable-next-line react-hooks/exhaustive-deps` comments but no ESLint installed). Fix only real findings; do not reformat the codebase.
5. CI: `.forgejo/workflows/ci.yml` (Forgejo is primary) running ruff, pytest, `tsc -b`, vitest, eslint on push and PR. Leave `.github/workflows/docker-publish.yml` alone except to make the image build depend on nothing new.

**Accept when.** `pytest -q`, `npx vitest run`, `ruff check app`, `npx eslint src` all pass locally; CI file present; README has a short "Development" section with the commands.

---

## Step 3 — Logging and error visibility

**Why.** No `logging` anywhere; ~70 `except Exception` blocks swallow errors silently (12 in `scheduler.py`, 8 in `main.py`, 6 in `prewarm.py`). When Navidrome was unreachable this session the only evidence was a string in a JSON field. Frontend has no error boundary: a render error blanks the app.

**Do.**

1. `app/log.py`: configure the root logger once (level from `SMT_LOG_LEVEL`, default INFO; plain single-line format to stderr so `docker logs` shows it). Replace the 5 `print` calls.
2. In every `except Exception` that currently passes or continues silently, add `log.warning(..., exc_info=True)` (or `log.debug` where it is genuinely expected, e.g. cache misses). Do not change control flow.
3. A Flask `errorhandler(Exception)` that logs the traceback and returns `{"error": "internal error"}` with 500 for `/api/*` (keep HTML for the SPA routes).
4. Frontend: one `ErrorBoundary` around `<Outlet />` in `components/Layout.tsx` showing the page-level message and a reload button; a `QueryCache` `onError` that toasts once per failing query key.

**Accept when.** Stopping Navidrome (or pointing `subsonic_url` at a dead port in a temp DB) produces a logged warning with traceback; a thrown error in a page component shows the boundary instead of a blank screen.

---

## Step 4 — Performance

**Evidence gathered.**

- `/api/artists` returns every artist: 1.37 MB JSON for 2.5k artists; the Artists page, the Last.fm tab and the Following page each load it.
- `upcoming_between` selects *all* releases of followed artists and filters dates in Python (`_normalize_date` per row) on every call, then `owned_index` per artist with a past release (one to two queries each).
- `_credit_owned` (Last.fm tab, `unowned=1`) runs `_attach_local_artist_ids` — a query — per artist name, up to ~1,000 per request.
- `db.get_connection()` opens a new SQLite connection and runs three PRAGMAs for every helper call; hot paths call several helpers per request.
- Frontend production bundle is a single ~1.0 MB JS chunk (Vite warns); no route-level code splitting (`lazy(` appears nowhere).
- `/api/discover/releases` is ~490 KB and is re-fetched on every poll while sources refresh (5 s interval).

**Do.**

1. Upcoming: add a stored, indexed `release_date_norm TEXT` column (ISO, filled on insert/update and backfilled once in the migration block of `db.init_db`) and query the range in SQL. Batch ownership: one query for all needed artists' `owned_albums` + links instead of per-artist calls (add `db.owned_indexes(artist_ids)`).
2. `_credit_owned`: build the name→owned map once per request from a single query; pass it in.
3. Connections: a per-thread cached connection (`threading.local`) for reads, with the PRAGMAs applied once; keep the explicit `_write_lock` discipline for writes. Verify with the new tests and a soak (open Discover, Artists, an artist page, run a quick scan) that there are no "database is locked" errors.
4. Artists list: server-side pagination/filter/sort for `GET /api/artists` (`page`, `size`, `q`, `filter`, `sort`, `has_missing`) returning `{artists, total}`; keep the unpaginated form for callers that need id→artist lookups but add `?fields=id,name,image_url,owned_albums,…` so they can ask for a slim payload. Update `pages/Artists.tsx` (it already paginates client-side via `DataTable`) and the Last.fm tab.
5. Bundle: `React.lazy` per route in `App.tsx` with a `Suspense` fallback, and `build.rollupOptions.output.manualChunks` splitting `react`/router, `@tanstack/*`, and `react-day-picker`/`date-fns`. Keep the nav prefetch (`prefetch.ts`) working: prefetch the route chunk as well as its data on hover.
6. Discover polling: return `304`/an unchanged marker when nothing changed (ETag from the merged item count + max `fetched_at`), and skip `setItems` on the client when unchanged.

**Accept when.** Measured before/after noted in the commit message: `/api/upcoming/releases?from=history` time, Last.fm `unowned=1` time, largest JS chunk size (target: no chunk over 400 KB), Artists page payload for the first page under 100 KB.

---

## Step 5 — Structure (no behaviour change)

**Why.** `app/main.py` holds ~150 routes plus helpers in 3,648 lines; `pages/Discover.tsx` holds four tabs, the row, the Last.fm and Similar lists and the Wanted list in 2,151 lines. Both are now the main source of merge friction and accidental breakage (this session moved code inside them with scripted string replacement many times).

**Do.**

1. Backend: split `main.py` into Flask blueprints under `app/routes/` — `artists.py`, `discover.py`, `upcoming.py`, `library.py` (scans, owned, links, gaps), `settings.py`, `backup.py`, `media.py` (`/art`, streams), `plugins.py`. `main.py` keeps app creation, the `after_request` hooks, blueprint registration and the SPA catch-all. Move shared helpers (`_normalize_date`, `_row_to_dict`, `_attach_local_artist_ids`, `_merge_discover_items`, `upcoming_between`) into the domain modules that own them (`app/discover_feed.py`, `app/upcoming.py`). URLs and JSON shapes must not change.
2. Frontend: split `Discover.tsx` into `pages/discover/` — `index.tsx` (tabs + state), `Filters.tsx`, `AgendaRow.tsx`, `CalEvent.tsx`, `Wanted.tsx` (the list, now imported by `Missing.tsx` from a page file — fix that direction), `SimilarArtists.tsx`, `LastfmTab.tsx`, `hooks.ts` (`useDrawnRows`, `useSeen`). Move `useDrawnRows` to `lib/` since the Last.fm tab and (soon) Missing use it.
3. Unify the two past-weeks controls (Discover Filters picker and Upcoming menu) into one `components/PastWeeks.tsx`.
4. Rename the route `/subscriptions` → `/following` with a redirect from the old path.

**Accept when.** Test suite from step 2 passes unchanged; a route inventory script (`flask routes` before/after, sorted) shows identical rules and methods; no file under `app/routes/` over ~600 lines; `Discover` index under ~500 lines.

---

## Step 6 — Data correctness loose ends

1. **Live/compilation releases on Upcoming.** `releases` has no secondary-type column, so Upcoming cannot hide live albums and compilations (one artist produced a batch of concert recordings on a single day). Add `secondary_types TEXT` to `releases`, fill it from `musicbrainz` (the discography payload already carries `secondary_types`), and give Upcoming the same "Compilations & live" switch Missing has (default off = hidden). Reuse `gaps.SECONDARY_NOISE`.
2. **Counts go stale.** Marking a release not interested (or owned) updates the artist's cached `disc_*`/`owned_*` only when the artist page next loads its discography. Recompute and store them inside `api_release_not_interested` and `api_set_album_owned` for the affected artist(s) (a release group can belong to several artists: find them through the cached discographies or `releases.mbid`).
3. **Joint-credit cache.** `db._joint_cache` has a 5-minute TTL; invalidate it at the end of a scan and on merge/rename instead of waiting.
4. **Hype Machine EP label** only takes effect on the next refresh; nothing to do beyond confirming a test covers `primary_type == "EP"`.
5. **Dependencies.** `requirements.txt` pins Flask 3.0.3, requests 2.32.3, gunicorn 22.0.0, curl_cffi 0.13.0 and leaves `yt-dlp` unpinned; base image is `python:3.11-slim`. Bump to current patch releases, pin `yt-dlp` to a dated version with a note that it needs regular bumps, add `pip-audit` and `npm audit --omit=dev` to CI as non-blocking jobs.
6. **Docs.** Retake the 17 screenshots in `screenshots/` (all predate the redesign) and update `README.md`/`screenshots.md` for: bottom tab bar, Wanted, Not interested, past weeks, backup "Lists" section, the Security section from step 1.

**Accept when.** Tests added for 1–3; Upcoming with the switch off shows no release whose secondary types include Live/Compilation; marking not interested changes the Artists list count without opening the artist page.

---

## Step 7 — Artists list paged on the server (deferred from step 4)

Step 4 left `GET /api/artists` returning every artist (1.31 MB, 270 KB gzipped for ~2.4k artists): the Artists page searches, sorts, filters ("has missing"), pages ("All" included) and selects across the whole list client-side, and the Last.fm tab and the nav prefetch share its cache.

**Do.** Server-side `page`, `size`, `q`, `subscription`, `sort`, `has_missing` returning `{artists, total}`; Artists page drives them (debounced search, select-all as "all matching" sent to the bulk endpoints by filter rather than ids); the Last.fm tab gets a slim `?fields=` lookup instead of the full list.

**Accept when.** First page of the Artists page under 100 KB; search, sort, filters, "All", bulk follow/ignore and Undo behave as before.

---

## Suggested order and size

| Order | Step | Rough size | Depends on |
|---|---|---|---|
| 1 | Step 2 (tests/CI) | medium | — |
| 2 | Step 1 (security) | medium | step 2 for its tests |
| 3 | Step 3 (logging) | small | — |
| 4 | Step 6 (correctness) | medium | step 2 |
| 5 | Step 4 (performance) | large | step 2 |
| 6 | Step 5 (structure) | large | steps 2 and 4 |

Do step 5 last: it touches every file the other steps edit.

## Out of scope

- New features (see the owner's feature list; plan those separately).
- Visual redesign.
- Multi-user support.
