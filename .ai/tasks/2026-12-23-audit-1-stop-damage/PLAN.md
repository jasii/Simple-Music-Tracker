# Audit phase 1: stop data loss, broken pages and security holes

Task id: 2026-12-23-audit-1-stop-damage · Started: 2026-12-23 · Host: Joseph's Mac mini · Status: shipped

## Goal

A full audit of the app (usability, security, bugs, performance) was done on 2026-12-23 against `main` at `cd634e2`. Its fixes are split into three tasks that ship separately. This one comes first and holds everything that can lose data, breaks a feature outright, or lets someone in. The other two are `2026-12-23-audit-2-backend` (reliability) and `2026-12-23-audit-3-frontend` (usability and appearance). They depend on this task; neither depends on the other.

## Acceptance criteria

- [x] `GET` and `POST /api/metadata/order` answer 200, and a saved order is returned by the next `GET`.
- [x] A JSON body that is not an object (for example `[]` sent to the login endpoint) answers 400 JSON, and an unknown `/api/...` path answers 404 JSON.
- [x] Started on a database whose `json_cache` table is damaged, the app repairs that table, keeps every other table's rows, and says so in Settings > System.
- [x] A dated snapshot of the database is written once a day, passes `PRAGMA integrity_check`, and old ones are pruned to the configured count.
- [x] Importing a backup with missing, empty or malformed `artists` changes nothing and answers 400.
- [x] Export then import of a full backup gives back the same artists, releases, genres, locked images, album links and owned albums.
- [x] A full library scan that returns zero albums for a source that had some leaves the stored data alone and reports an error.
- [x] A DNS failure while fetching a cover does not create a `.miss` marker, and the cover loads once DNS works again.
- [x] `/art` never answers with `image/svg+xml` or `text/html`, whatever the upstream sends.
- [x] A Discover source that returns nothing keeps its previous rows and is not scraped again within the retry interval.
- [x] `exclusives._track_key("Left Behind")` keeps the whole title, and "Song (feat. X)" still reduces to "Song".
- [x] A release title containing `"` or a newline produces valid JSON in the default webhook body.
- [x] An ntfy notification titled "夜に駆ける" is sent without an exception.
- [x] No API response or log line contains a webhook URL's secret part, a Last.fm API key, a Gotify token or Subsonic credentials.
- [x] `/api/track-source?url=http://127.0.0.1:1/` makes no outgoing request.
- [x] Every HTML response carries a Content-Security-Policy with no `unsafe-inline` for scripts, and the app (colour mode, YouTube playback, covers) works under it with no console violations.
- [x] Repeated wrong passwords from one address do not lock the owner out from a different address, and a valid API token keeps working while its address is limited.
- [x] `npm audit` reports no critical or high advisories.
- [x] The GitHub image is only published after tests pass on Python 3.11.
- [x] The full test suites, `ruff check app tests`, `npx tsc -b` and `npm run lint` pass.

## Steps

| id | step | files/areas | depends on | status | branch |
|----|------|-------------|------------|--------|--------|
| s1 | Metadata order 500 and JSON error handling | `app/routes/library.py`, `app/main.py` | - | merged | audit1-s1 |
| s2 | Database health check, self-repair, daily snapshots | `app/dbhealth.py` (new), `app/db.py`, `app/scheduler.py`, `app/routes/settings.py`, `SystemSection.tsx` | - | merged | audit1-s2 |
| s3 | Safe backup restore | `app/db.py` (export/import), `app/routes/backup.py` | s2 | merged | audit1-s3 |
| s4 | Library replace and scan scheduling | `app/db.py` (`replace_library_owned`), `app/scans.py`, `app/plugins/library/` | s2 | merged | audit1-s4 |
| s5 | Artwork: no false misses, no active content | `app/netguard.py`, `app/artwork.py`, `app/artcache.py`, `/art` in `app/routes/media.py` | - | merged | audit1-s5 |
| s6 | Discover re-scrape loop and "feat." regex | `app/plugins/discovery/common.py`, `app/exclusives.py`, one line in `ArtistDetail.tsx` | - | merged | audit1-s6 |
| s7 | Notification bodies and secret redaction | `app/webhooks.py`, `app/plugins/notifier/`, `app/redact.py` (new), `app/secrets_policy.py`, `app/log.py`, `app/lastfm.py` | - | merged | audit1-s7 |
| s8 | Outgoing requests from user-supplied URLs | `app/trackvideo.py`, `app/savedaudio.py`, `app/plugins/search/__init__.py`, `/api/track-source` in `app/routes/media.py` | s5 | merged | audit1-s8 |
| s9 | CSP, HSTS, Host check, private caching | `app/access.py`, `app/main.py`, `frontend/index.html` | s1, s5 | merged | audit1-s9 |
| s10 | Sign-in guess limiter | `app/auth.py`, `app/access.py` | s9 | merged | audit1-s10 |
| s11 | Vite upgrade, Docker context, CI gate, health check | `frontend/package*.json`, `frontend/vite.config.ts`, `.dockerignore`, `Dockerfile`, `.github/workflows/docker-publish.yml` | - | merged | audit1-s11 |

## Rules for every builder

Read this section, then only your own step below.

- **Never open, copy over, migrate or test against `data/` in the main checkout.** That is Joseph's own data. Tests use a temporary database through `SMT_DB_PATH`; `tests/conftest.py` already does this.
- The production image runs **Python 3.11**, but the local `.venv` is 3.14. Test on 3.11. Do not reuse the same quote type inside an f-string expression: it is a syntax error on 3.11 and has already broken a release once.
- Backend checks, from the worktree root:
  - `uv run --python 3.11 --with-requirements requirements-dev.txt pytest -q` (188 tests passed before this task)
  - `uv run --python 3.11 --with-requirements requirements-dev.txt ruff check app tests`
- Frontend checks, from `frontend/` (run `npm ci` once in a fresh worktree): `npx tsc -b`, `npm run lint`, `npm test`, `npx vite build`.
- To run the app: `SMT_DB_PATH=<temp dir>/t.db SMT_NO_BACKGROUND=1 SMT_AUTH_MODE=none uv run --python 3.11 --with-requirements requirements-dev.txt --with gunicorn gunicorn --workers 1 --threads 16 -b 127.0.0.1:<free port> app.main:app`. Stop it when done.
- Line numbers refer to commit `cd634e2`. Earlier steps move them: find the function by name.
- Write a failing test first, then fix. If the problem does not reproduce, write that in your report and leave the code alone.
- Tests never touch the network: patch the request function.
- Add no dependencies unless the step names them. Match the surrounding comment style (short, says why).
- `db._write_lock` guards every write. Never make a network call while holding it.
- `ratelimit.Throttled` means "no answer yet". Never store it as a miss.
- One conventional commit per step. Do not push or merge.

## Step details

### s1. Metadata order 500 and JSON error handling

**Problems**
1. Confirmed: `GET` and `POST /api/metadata/order` answer 500 with `ImportError: cannot import name 'metadata' from 'app.routes.plugins'`. `app/routes/library.py` lines 272 and 313 import relative to `app/routes/plugins.py` instead of the `app/plugins` package. Settings > Metadata ordering is dead.
2. Confirmed: a JSON body that is a list or a string reaches `payload.get(...)` and answers 500. The login endpoint does this without being signed in.
3. Confirmed: an unknown `/api/...` path answers a `text/html` 404.

**Do**
1. Change both imports to `from ..plugins import metadata`. Search `app/routes/` for any other `from .plugins import` that means the package.
2. Add one `before_request` hook in `main.py`: for `/api/` requests whose content type is JSON, when `request.get_json(silent=True)` is neither `None` nor a `dict`, answer 400 `{"error": "expected a JSON object"}`. First search the routes for one that legitimately takes a list and exempt it by path if there is one.
3. In the error handlers (`_unhandled` is at `main.py:47`), answer JSON for every HTTP error under `/api/`: `{"error": <short text>}` with the right status. Keep the present behaviour for page routes, which serve the SPA.

**Tests** (`tests/test_api_errors.py`): order GET, POST, then GET returns the saved order; login with `[]` and `"x"` gives 400; `/api/nope` gives 404 with a JSON content type; a wrong method gives 405 JSON.

### s2. Database health check, self-repair, daily snapshots

**Problem**, confirmed on the Mac's own `data/tracker.db` (dated Nov 15): `integrity_check` reports `Tree 29 page 7633 cell 184: Rowid 17815 out of order` and `wrong # of entries in index sqlite_autoindex_json_cache_1`, with duplicate `cache_key` rows. Damage is limited to `json_cache`, which only holds re-fetchable data. The app has no check, no backup and no repair, so nobody was told. The cause is unknown; copying a live WAL database with `cp` is one common way to get this.

**Do**, in a new `app/dbhealth.py`:
1. `check()`: run `PRAGMA quick_check`. If it is not `ok`, run `PRAGMA integrity_check('<table>')` for each table and return the damaged table names. Store the result, the time and any repair in memory for the status endpoint.
2. `repair_json_cache()`: only when `json_cache` is the **only** damaged table.
   - First copy the damaged database to `<data dir>/backups/tracker-damaged-<timestamp>.db`. Keep one such file.
   - Under `db._write_lock`, create `json_cache_new` with the schema and indexes from `init_db`, copy with `INSERT OR REPLACE INTO json_cache_new SELECT ... FROM json_cache NOT INDEXED ORDER BY fetched_at`, drop the old table, rename, commit, then `REINDEX json_cache` and check again. This exact approach turned the damaged copy healthy (26,614 rows became 26,610).
   - If reading the old table fails, create it empty: it is a cache.
   - Damage anywhere else: change nothing, record it, and log an error.
3. `snapshot()`: use `sqlite3.Connection.backup()` to a `.part` file, run `quick_check` on it, then `os.replace` to `<data dir>/backups/tracker-YYYY-MM-DD.db`. Keep the newest `db_snapshots_keep` (new setting, default 3, 0 turns it off). Never prune when today's check failed, so good snapshots survive. Skip and log if free disk space is under twice the database size.
4. Call `check()` and any repair at startup **before** background threads start, and `check()` then `snapshot()` once a day from `scheduler.py`, each inside its own `try`.
5. Add the state to the existing `/api/system` endpoint (`app/routes/settings.py`; `api.system()` in the frontend): `{checked_at, ok, damaged: [], repaired: [], last_snapshot, snapshot_error}`.
6. `SystemSection.tsx`: a line "Database: healthy, last checked <time>, last snapshot <time>", or an alert with `role="alert"` naming the damaged tables and the snapshot folder. Use existing alert and row components and semantic tokens.
7. README: a short "Backups" section. Say the live file must not be copied with `cp`; use the snapshots.

**Tests** (`tests/test_dbhealth.py`): a healthy database; a database with a broken `json_cache` index. A safe way to make one: build a table, then with `PRAGMA writable_schema=ON` drop the unique index entry, insert duplicates, and restore it. Assert the repair works, other tables are untouched, and duplicates collapse to the newest. Damage in another table makes no change. Snapshots are pruned to the setting, and not pruned after a failed check.

### s3. Safe backup restore

**Problems**
1. `db.import_artists` (2365) deletes every artist and release first. A file whose `artists` is missing or empty wipes the library and reports success.
2. The delete cascades to `album_links`, which are not in the export. Tables without a foreign key (`owned_albums`, `artist_library_stats`, `artist_folders`, `grab_log`, `artwork_dismissals`) keep old artist ids that may now belong to someone else.
3. `_ARTIST_COLUMNS` leaves out `genres`, `image_locked`, `disc_*` and `owned_*`; `_RELEASE_COLUMNS` leaves out `secondary_types`. Those are lost on every restore.
4. `sqlite3.Error` is not caught, and settings are written before artists are checked, so a bad file half-applies.
5. `import_settings` (2343) accepts any key that is not a sign-in key, including internal flags such as `library_gaps_built_at`, `trackers_removed` and `non_artists_parked`.
6. `routes/backup.py` reads the whole upload into memory (up to 512 MB) twice, has no limit on decompressed size, does not check artwork names, and writes artwork non-atomically.

**Do**
1. Split into *validate* and *apply*. Validation parses every requested section and raises `ValueError` before any write. When artists are requested, `artists` must be a non-empty list of objects with a name. Ids must be unique integers and each release must point at an artist in the file.
2. Export `album_links`, `owned_albums`, `artist_library_stats` and `artist_folders` in `artists.json`, plus the missing columns. Derive columns from `PRAGMA table_info` minus a short explicit exclude list, so new columns are never forgotten again. Old backups without the new keys must still import.
3. Apply artists, releases, lists and settings in one transaction, rolled back on any error. Clear the tables without a foreign key in that transaction. When an old backup lacks `owned_albums`, clear it and tell the user to scan again.
4. Call `dbhealth.snapshot()` (from s2) before applying. If it fails, stop and say why. As built, `snapshot()` overwrites that day's file, returns `None` when snapshots are off and raises `dbhealth.SnapshotError`. The pre-import copy needs its own timestamped name (`tracker-before-import-<timestamp>.db`), is taken even when daily snapshots are off, and the newest 2 are kept, so a second import on the same day cannot destroy the copy from before the first.
5. Only accept settings keys that `_writable_settings()` in `routes/settings.py` allows, plus the secret keys a backup legitimately carries. Move that function to a shared module if the import would be circular. Report skipped keys by name.
6. Zip handling: open from `f.stream` (Werkzeug already spools to disk) instead of `f.read()`. Refuse when the sum of `ZipInfo.file_size` is over 4 GB or one JSON member is over 256 MB, and count bytes while copying since the header can lie. Artwork names must match `^[0-9a-f]{40}(\.miss)?$` (check `artwork._key` and `_miss_path` for the real pattern). Write through a `.part` file and `os.replace`.
7. Afterwards clear settings, joint-credit, discover and gap caches. `gaps.invalidate()` must run for every section, not only lists.
8. Catch `sqlite3.Error` and `zipfile.BadZipFile` and answer 400 with a short message.

**Tests** (extend `tests/test_lists_backup.py`): a full round trip compares each table; a missing, empty or malformed `artists` leaves the row count unchanged; a failure halfway rolls back; internal flags are ignored; an oversized member is refused; `artwork/../../x` and `artwork/evil.html` are refused; a legacy JSON file still imports.

### s4. Library replace and scan scheduling

**Problems**
1. `replace_library_owned(full=True)` (1641) deletes all of a source's stats but recomputes `track_count` only for artists in the new records. Artists removed from the server keep their old count for ever.
2. The Plex and Subsonic scans call it with an empty list when the server answers with nothing (for example a library being rebuilt), wiping the whole source.
3. `scans.due_libraries` (53) reads `MAX(last_scanned)`, which is the last *write*. A library whose scan fails or finds nothing is due again on every one-minute tick.

**Do**
1. Before the deletes, collect the artist ids that have rows for the source in either table, and recompute the union of those and `touched`.
2. When `full` and *records* holds no albums while the source has owned rows, raise a new `db.EmptyScan`. Make the runner report "The library answered with no albums, so nothing was changed." as a scan error. Add an explicit `allow_empty=False` parameter for the case where the user removes a library.
3. Store the last *attempt* per library (setting `library_last_attempt_<key>`, not writable through the API) when a scan starts, and use it in `due_libraries`. After a failure retry after `min(interval, 1 hour)`.

**Tests**: an artist gone from the second scan has count 0 but keeps counts from other sources; an empty result changes nothing; a failing runner is due once, not on each call. `tests/test_ownership.py` has fixtures to reuse.

### s5. Artwork: no false misses, no active content

**Problems**
1. `netguard.check` (40) raises `Blocked` when DNS fails, and `artwork.fetch` (109) stores every `Blocked` as a miss. A short network outage hides covers for three days, and `artcache._repair` (100) can then replace good artist photos.
2. `artwork.fetch` stores every 4xx as a miss, including 401, 403, 408, 425 and 429.
3. Streamed responses are never closed, which leaks connections.
4. With `cache_images` off, `/art` (`routes/media.py:39`) passes on the upstream content type. An SVG served from the app's own origin can run script with the user's session.

**Do**
1. Add `class Unresolvable(Blocked)` to `netguard`, raised for `gaierror` and `UnicodeError`. In `artwork.fetch` and `fetch_bytes` catch it before `Blocked` and return `None` without a marker. Check every other `except netguard.Blocked` (grep) for the same mistake.
2. Only 404 and 410 are misses. All other 4xx return `None` unmarked.
3. Use `with contextlib.closing(resp)` around each streamed response in `artwork.py`.
4. Add `artwork.sniff(first_bytes)` that returns `image/jpeg`, `image/png`, `image/gif`, `image/webp`, `image/avif` or `None` from magic bytes. Use it in `fetch`, `fetch_bytes` and the uncached path. Unknown bytes are a miss for `fetch` and a 404 for `/art`. Always serve the sniffed type, never the upstream header.
5. On every `/art` response set `Content-Security-Policy: sandbox; default-src 'none'`, `X-Content-Type-Options: nosniff` and `Content-Disposition: inline`, and change `Cache-Control: public` to `private`.
6. Read `artcache._repair` and make sure it replaces an image only after a confirmed miss (404 or 410), never after `None` alone.

**Tests**: a DNS error leaves no `.miss`; 403 leaves none; 404 does; SVG, HTML and a PNG header over HTML content behave as described; the response is closed; repair keeps the image on a transient failure.

### s6. Discover re-scrape loop and "feat." regex

**Problems**
1. `common.cached_scrape` (85) uses the cache only when `items` is non-empty. A source that returned nothing is scraped again on every page poll, and the empty result is written **over** the good stored list. After waiting for the lock it does not look at the cache again, so waiting callers scrape one after another.
2. `exclusives.status` (260): when `_run` (218) fails it never stores the fingerprint, so each poll starts a new thread.
3. Confirmed: `_FEATURING` (54) matches "ft" inside words. "Left Behind" and "Left Alone" both become "le", and "Gift Shop" becomes "gi", so different songs count as the same one. The same regex is in `frontend/src/pages/ArtistDetail.tsx` (`titleKey`, line 215).

**Do**
1. In `cached_scrape`:
   - Record every attempt: `last_attempt` and `ok`, in `json_cache` under `discover_attempt:<source>`.
   - Not forced: serve the stored items when fresh, or when the last attempt is under 15 minutes old, even if they are empty.
   - After taking the lock, repeat that check unless `force`. For `force`, skip when another caller finished a scrape after this one started waiting.
   - When `scrape()` returns nothing or raises and stored items exist, keep them and do not move their `fetched_at`. Let exceptions reach the caller as today, after recording the attempt.
   - Check the callers in `discover_feed.py`: "stale" must respect the 15 minutes too, or the poll loop continues.
2. In `exclusives`, keep `_failed[artist_id] = (fingerprint, time)` in memory and do not restart the same fingerprint for 10 minutes. Return a `message` for that state.
3. New regex, in both languages: match only as its own word, for example `(?:^|[\s(\[])(?:feat|ft|featuring)\.?\s+...`. It must handle `Song feat. X`, `Song (feat. X)`, `Song [ft. X] (Live)`, `Song (Live) ft X`. It must leave `Left Behind`, `Gift Shop`, `Soft Cell`, `Aftermath`, `Defeat the Enemy`. Export the TypeScript function from a new `frontend/src/lib/titleKey.ts` so it can be tested. Bump the exclusives cache version, if the file has one, so wrong results are recomputed.

**Tests**: an empty scrape keeps old rows; a second call within 15 minutes does not scrape; two threads scrape once; a failing `_run` starts one thread; the title table above runs in both pytest and vitest.

### s7. Notification bodies and secret redaction

**Problems**
1. `webhooks._render` (46) inserts raw values into a JSON template. A title with a quote or backslash gives broken JSON, which is then sent as plain text. Values containing `{title}` are also replaced a second time.
2. Confirmed: `plugins/notifier/ntfy.py` puts the title in an HTTP header. Non-Latin-1 text raises `UnicodeEncodeError`, which is not a `RequestException`, so the notification is lost.
3. `webhook_url` (often a Discord or Slack URL that is itself the password) is returned in full by `/api/settings`.
4. `requests` exceptions contain the full URL. They reach API answers and logs with the Last.fm `api_key`, the Gotify `?token=`, Subsonic `u`, `t`, `s`, and Discord webhook URLs.

**Do**
1. Render in one pass with `re.sub` over the known placeholders. When the template itself parses as JSON, parse it first and replace inside string values, then `json.dumps`. If it does not parse (someone wrote `{"n": {title}}`), fall back to text replacement with each value escaped by `json.dumps(v)[1:-1]` when the template starts with `{` or `[`, and raw otherwise.
2. Send ntfy as a JSON publish (POST to the server root with `topic`, `title`, `message`, `click`, `tags`, `priority`), which is UTF-8. Keep the auth header. Strip newlines from any value still sent as a header in every notifier.
3. New `app/redact.py`: `redact(text)` masks the values of query parameters named `api_key, token, apikey, key, t, s, u, p, password, secret, sig`, URL user info, and the path after `/api/webhooks/` (Discord) or `/services/` (Slack). It also replaces any current secret setting value of 6 or more characters. It must never raise.
4. Use it in `log.caught`, `lastfm.py` ("Could not reach Last.fm"), `plugins/library/subsonic.py`, every notifier's error message, and `webhooks.send_test`. Add a logging filter on the root handler as a safety net.
5. Add `webhook_url` to the secret keys in `secrets_policy.py` (29). Follow how existing secrets are shown and cleared in `NotificationsSection.tsx`: the field shows that a value is stored, a blank submit keeps it, and there must be a way to clear it. If none exists for other secrets, add a small "Remove" button for this one.

**Tests** (`tests/test_redact.py`, `tests/test_webhooks.py`): quotes, newlines, backslashes, `{title}` inside a title, a custom non-JSON template, a numeric placeholder; an ntfy request with Japanese text; a `ConnectionError` carrying each kind of URL shows no secret in either the response or `caplog`.

### s8. Outgoing requests from user-supplied URLs

**Problems**
1. `/api/track-source?url=` passes the client's URL through `playable.resolve_one` to `trackvideo.for_track(page_url)`, and `_fetch` (60) requests it with no host check. Any signed-in client can make the server request internal addresses.
2. `savedaudio._download` follows redirects without `netguard`.
3. `plugins/search/__init__.py` `_find_icon` fetches links found in third-party pages without `netguard`.
4. `trackvideo.for_track` (111): `if cached: return cached.get("id")`. A stored `{"id": None}` is truthy, so a miss lasts for the long hit window instead of the miss window.
5. The YouTube id pattern accepts non-ASCII letters and digits.

**Do**
1. In `for_track`, use `page_url` only when it is `https`, its host is exactly `www.last.fm` or `last.fm`, it has no user info or port, and its path starts with `/music/`. Otherwise ignore it silently. Send `_fetch` through `netguard.get`, which checks each redirect.
2. Use `netguard.get` in `savedaudio._download` and `_find_icon`. Cap the icon body at 512 KB and accept only sniffed images (`artwork.sniff` from s5, which already covers `.ico`). User-configured search sites on the LAN are allowed on purpose: keep `allow_private=True` for the *configured* host only, never for links found inside a page.
3. `if cached and cached.get("id")`.
4. Add `re.ASCII` and anchor the pattern with `fullmatch`.

**Tests**: `page_url` values for localhost, `last.fm.evil.com`, `http://`, and `user@` make no request; a redirect to 127.0.0.1 is refused in all three places; an old miss is retried after the miss window.

### s9. CSP, HSTS, Host check, private caching

**Problems**: there is no Content-Security-Policy or HSTS. In sign-in mode `none` nothing checks `Host`, so a web page can reach the app through DNS rebinding. Calendar feeds are sent as `Cache-Control: public`. `_session()` accepts the plain cookie over HTTPS. A non-ASCII calendar token makes `compare_digest` raise, a 500 without signing in.

**Do**
1. `access._headers` (160): add to HTML responses
   `default-src 'self'; script-src 'self' 'sha256-…'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; media-src 'self' blob: https:; connect-src 'self'; frame-src https://www.youtube.com https://www.youtube-nocookie.com; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'`.
   Match `frame-ancestors` to the present `X-Frame-Options`. Grep the frontend for `iframe_api`, `http:` media and every external origin before settling the list. Add `form-action` origins only if OIDC sign-in posts a form.
2. `index.html` has one inline colour-mode script that must run before first paint. Move it to `frontend/public/theme.js`, loaded with a plain blocking `<script src>`, so no hash is needed. Check that there is no flash in dark mode.
   The `/art` blueprint sets its own stricter policy: do not overwrite it.
3. Send `Strict-Transport-Security: max-age=31536000` when `request.is_secure`. No `includeSubDomains`.
4. Host check, only in mode `none`: allow IP literals, `localhost`, names without a dot, `*.local`, `*.lan`, `*.home.arpa`, `*.internal`, the host of the configured base URL, and names in a new `SMT_ALLOWED_HOSTS` (comma list, `*` turns the check off). Otherwise answer 421 with a plain page that names the rejected host and the variable to set. Exempt `/api/health`. Document it in the README and `docker-compose.example.yml`.
5. `_session()`: over HTTPS read only `SECURE_COOKIE`. Existing HTTPS sessions already use it.
6. Calendar feeds: `Cache-Control: private`. Compare tokens as UTF-8 bytes.

**Tests** (`tests/test_security.py`): header presence; the Host table in mode `none` and no check in mode `local`; a non-ASCII token gives 404 or 403, not 500; the plain cookie is ignored over HTTPS. Then build the frontend, run the app and load Upcoming, Discover and one artist page in a browser to confirm that the console shows no CSP errors.

### s10. Sign-in guess limiter

**Problems** (`auth.Limiter`, 459): failure counts never decay, so after five typos in a year each further one waits longer. The `user:` key lets anyone who knows the user name lock the owner out for 15 minutes at a time. `wait()` and `fail()` are separate calls, so parallel requests all pass the check. `access._bearer_ok` refuses a **valid** token while the address is limited.

**Do**
1. Store the time of the last failure and halve the count for each `MAX_WAIT` that has passed without one.
2. Replace the pair with `attempt(*keys)`: under one lock, return the wait, or reserve the attempt by counting it as failed. `clear()` on success. Update all callers (grep `limiter.`).
3. Key failures by `(ip, user)` and by `ip`. For the user name alone, use a much higher free allowance (50) and cap the wait at 30 seconds. That slows a distributed attack without locking the owner out.
4. `_bearer_ok`: check the token first (it is a hash lookup), and count or limit only failures. Return 429 with `Retry-After` for a limited address with a bad token.
5. When a private address sends `X-Forwarded-For` and `SMT_TRUSTED_PROXIES` is unset, log one warning that all visitors share one address for the limiter.

6. Test suite: `tests/test_performance.py::test_discover_feed_304_when_unchanged` leaves discovery threads that make real calls to Metacritic and MusicBrainz, and pytest then hangs at exit. In `tests/conftest.py`, add an autouse fixture that makes any real outgoing connection raise (patch `requests` and `curl_cffi` session sending, and `socket.create_connection` for non-loopback hosts), and stub the scrape in that test so no thread outlives it. The full suite must exit by itself three times in a row.

**Tests**: decay with a patched `_now`; 20 parallel attempts allow at most `FREE_FAILURES`; a lockout from address A leaves address B able to sign in; a valid token passes while limited. Keep the present tests in `test_auth.py` passing, or explain each change.

### s11. Vite upgrade, Docker context, CI gate, health check

**Problems**: `npm audit` shows 20 advisories (4 critical, 4 high), all in dev dependencies. Vite `<=6.4.5` includes a dev-server remote code execution, and `vite.config.ts` sets `host: true` and `allowedHosts: true`, so the dev server is open to the whole network. `.dockerignore` patterns such as `__pycache__` only match the root folder. GitHub publishes `:latest` on each push without running any test. The image has no health check.

**Do**
1. Move `vite` to the newest 6.x that `npm audit` accepts, and refresh the other flagged packages within their major versions. Take a new major only if no fixed release exists in the present one, and say so in your report.
2. `vite.config.ts`: `host: "127.0.0.1"` by default and `true` only when `SMT_DEV_HOST=1`. Remove `allowedHosts: true`.
3. `.dockerignore`: use `**/__pycache__`, `**/*.pyc`, `**/node_modules`, and add `.ai`, `.impeccable`, `.claude`, `.pytest_cache`, `.ruff_cache`, `.github`, `.forgejo`, `docs`, `logs`, `screenshots`, `screenshots.md`, `tests`, `app/static/spa`, `**/.env*`, `docker-compose*.yml`. Check first that nothing in the Dockerfile copies one of them.
4. `docker-publish.yml`: add a `test` job (Python 3.11: ruff, pytest, `python -m compileall -q app`; Node 22: `npm ci`, `tsc -b`, lint, test) and `needs: test` on the build job.
5. `Dockerfile`: `HEALTHCHECK --interval=60s --timeout=5s --start-period=30s CMD python -c "import os,urllib.request as u; u.urlopen('http://127.0.0.1:%s/api/health' % os.environ.get('PORT','8080'), timeout=4)"`. The present `CMD` always binds 8080, so check whether `PORT` is really honoured and use whichever is true. Confirm that `/api/health` works without signing in and passes s9's Host check (`127.0.0.1` is an IP literal).

**Check**: `docker build .` succeeds and `docker run` turns healthy with a temporary volume. Remove the container, volume and image afterwards. `npm audit --audit-level=high` exits 0.

## Questions and answers

Each has a default, so building can start without an answer.

1. **Does the live database on Unraid have the same damage?** Not checked during the audit. Default: s2 finds and repairs it at the first start after deploy. Joseph can check sooner with a read-only `PRAGMA integrity_check` on the live file.
2. **How many daily snapshots should be kept?** The database is about 44 MB. Default: 3.
3. **May mode `none` refuse unknown host names (s9)?** Joseph signs in with a password, so his instance is not affected. Another user with no sign-in behind a public domain name would have to set `SMT_ALLOWED_HOSTS`. Default: yes, with a page that explains it.
4. **Should an empty answer from Plex or Subsonic ever clear the library?** Default: no.

## Log

- 2026-12-23 planning: audit finished on `cd634e2`; baseline 188 backend tests and 7 frontend tests pass, ruff, tsc and eslint clean, `pip-audit` clean.
- 2026-12-25 14:34 building: Joseph said run everything; question defaults apply
- 2026-12-25 14:37 built: s1, s2, s5
- 2026-12-25 14:40 merged: s1, s5; s2 returned once (snapshot must pass integrity_check)
- 2026-12-25 15:21 merged: s2, s6, s7, s8, s9, s11
- 2026-12-25 15:28 merged: s3, s4, s10; a short SMT_AUTH_TOKEN stays behind the limiter; discover_cache is kept on restore on purpose
- 2026-12-25 15:33 QA pass 20/20; pushed
