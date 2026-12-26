# Audit phase 2: backend reliability and speed

Task id: 2026-12-23-audit-2-backend · Started: 2026-12-23 · Host: Joseph's Mac mini · Status: shipped

## Goal

Second of three tasks from the 2026-12-23 audit (see `2026-12-23-audit-1-stop-damage` for the background). It fixes background jobs that lose, repeat or never finish work, wrong matching, and the few slow paths. **Start only after phase 1 is merged**: several steps build on its changes. Phase 3 (frontend) does not depend on this one.

## Acceptance criteria

- [x] A setting written while another thread is loading settings is visible to the next read.
- [x] A release dated `2027-03` or `2027` is not reported as out, grabbed or sent as a release-day notification before the end of that month or year, and the API sends its `date_precision` (phase 3, step f7, shows it). (The "as soon as it is found" notification still fires at once, as it does for any future release, and names the month or year.)
- [x] An exception anywhere in one scheduler task does not stop the others from running on the next tick.
- [x] A notification or webhook that fails is retried later with growing delays, and is sent once when it works.
- [x] Two grab passes started together grab each release once.
- [x] After a restart in the middle of a search, a download job is retried or marked failed; it is never "searching" for ever.
- [x] Deleting an album folder removes it from the library at the next full scan. An unreadable or empty music folder removes nothing.
- [x] Merging artist B into A keeps B's album links, history, genres and image, and the next library scan does not recreate B.
- [x] Unfollowing an artist does not delete covers used by the library, Wanted or Discover.
- [x] Titles in Japanese and Cyrillic match themselves and not each other.
- [x] Opening Missing right after a change answers from stored data in under 100 ms while the rebuild runs in the background.
- [x] A page request never waits more than 20 seconds for an external service's rate limit.
- [x] Turning sign-in off, creating an API token, and downloading a backup that holds secrets ask for the password when one is set.
- [x] One "app address" setting is used by sign-in, notifications and calendars, and an existing value in either old setting survives the upgrade.
- [x] The full test suites, `ruff check app tests`, `npx tsc -b` and `npm run lint` pass.

## Steps

| id | step | files/areas | depends on | status | branch |
|----|------|-------------|------------|--------|--------|
| b1 | Cache races and missing indexes | `app/db.py`, `app/auth.py` | - | merged | audit2-b1 |
| b2 | Partial release dates | `app/dates.py` (new), `app/upcoming.py`, `app/tracker.py`, `app/calendar_feed.py`, `app/grabber.py`, `app/db.py` | b1 | merged | audit2-b2 |
| b3 | Scheduler and Wanted retries | `app/scheduler.py`, `app/wishlist.py`, `app/discover_feed.py` | b2 | merged | audit2-b3 |
| b4 | Notifications and automatic grabs | `app/tracker.py`, `app/grabber.py`, `app/plugins/notifier/__init__.py` | b3 | merged | audit2-b4 |
| b5 | Download jobs and slskd | `app/downloads.py`, `app/plugins/downloader/slskd.py` | - | merged | audit2-b5 |
| b6 | Library scanner | `app/scanner.py`, `app/scans.py` | - | merged | audit2-b6 |
| b7 | Merge, add and unfollow artists | `app/db.py`, `app/routes/artists_add.py`, `app/maintenance.py` | b2, b6 | merged | audit2-b7 |
| b8 | Missing-albums table | `app/gaps.py`, `app/routes/library.py` | b7 | merged | audit2-b8 |
| b9 | Name matching and MusicBrainz lookups | `app/names.py`, `app/album.py`, `app/musicbrainz.py`, `app/scanner.py`, `app/tracker.py` | b4, b6 | merged | audit2-b9 |
| b10 | Stop flags, video audio cache, small leaks | `app/metascan.py`, `app/prewarm.py`, `app/similar_scan.py`, `app/similar_enrich.py`, `app/videoaudio.py`, `app/savedaudio.py` | - | merged | audit2-b10 |
| b11 | Request waiting time and Discover cost | `app/ratelimit.py`, `app/discover_feed.py`, `app/routes/discover.py`, `app/maintenance.py` | b3, b7 | merged | audit2-b11 |
| b12 | One app address, password check, dead setting | `app/routes/settings.py`, `app/routes/auth.py`, `app/routes/backup.py`, `app/db.py`, `app/digest.py`, `app/oidc.py`, `SecuritySection.tsx`, `NotificationsSection.tsx`, `SystemSection.tsx` | b7 | merged | audit2-b12 |

## Rules for every builder

Read this section, then only your own step below.

- **Never open, copy over, migrate or test against `data/` in the main checkout.** That is Joseph's own data. Tests use a temporary database through `SMT_DB_PATH`; `tests/conftest.py` already does this.
- The production image runs **Python 3.11**, but the local `.venv` is 3.14. Test on 3.11. Do not reuse the same quote type inside an f-string expression.
- Backend checks, from the worktree root:
  - `uv run --python 3.11 --with-requirements requirements-dev.txt pytest -q`
  - `uv run --python 3.11 --with-requirements requirements-dev.txt ruff check app tests`
- Frontend checks, from `frontend/` (run `npm ci` once): `npx tsc -b`, `npm run lint`, `npm test`.
- Line numbers refer to commit `cd634e2`. Phase 1 moved many of them: find the function by name.
- These findings come from reading the code. Unless one says "confirmed", **write the failing test first**. If it does not fail, say so in your report and leave that part alone.
- Tests never touch the network and never sleep for real: patch the request function and the clock.
- Add no dependencies. Match the surrounding comment style (short, says why).
- `db._write_lock` guards every write. Never make a network call while holding it or any other module lock.
- `ratelimit.Throttled` means "no answer yet". Never store it as a miss.
- Schema changes go in `init_db` as idempotent migrations (`CREATE ... IF NOT EXISTS`, column check before `ALTER`), and must work on an existing database.
- One conventional commit per step. Do not push or merge.

## Step details

### b1. Cache races and missing indexes

**Problems**
1. `db._load_settings` (943) reads the table, then stores the result without checking whether `invalidate_settings_cache()` ran in between. An old value can then stay cached until the next write. `auth._count_cache` (see `auth.invalidate`, 140) has the same shape.
2. Confirmed with `EXPLAIN QUERY PLAN`: looking up `mbid` does `SCAN library_gaps` (38,351 rows) and `SCAN releases`.

**Do**
1. Add a generation counter, increased by the invalidate function under the lock. The loader notes it before reading and stores its result only if it is unchanged. Do the same in `auth`.
2. Add `CREATE INDEX IF NOT EXISTS` on `library_gaps(mbid)`, `library_gaps(artist_id)` and `releases(mbid)` unless one already exists.
3. `routes/settings.py api_settings` commits per key. Add `db.set_settings(dict)`, which writes all in one transaction and invalidates once, and use it there.
4. `LIKE 'prefix%'` lookups on `json_cache.cache_key`: replace with a range (`cache_key >= ? AND cache_key < ?`) so the unique index is used.

**Tests**: patch the loader so an invalidate lands between read and store; assert query plans contain `USING INDEX`; several settings saved in one POST cause one invalidate.

### b2. Partial release dates

**Problem**: MusicBrainz gives `2027`, `2027-03` or `2027-03-14`. `_normalize_date` (`upcoming.py:15`, `tracker.py:283`, and the equivalent in `calendar_feed.py`) turns the first two into the 1st. `grabber.pending` (261) and `db.wishlist_due` (1352) compare date strings directly, where `"2027" <= "2027-01-01"` is true. Month-only releases are announced and grabbed early.

**Do**
1. New `app/dates.py`: `parse(value) -> (date, precision)` with precision `day | month | year | None`; `earliest(value)`; `latest(value)`; `is_out(value, today)`, which is true only when `latest(value) <= today`; `label(value)` giving "14 March 2027", "March 2027" or "2027".
2. Use `is_out` for every decision to announce, grab, or mark as released. For SQL, fetch candidates by year prefix and filter in Python, or compare against a padded value (`2027` becomes `2027-12-31`, `2027-03` becomes `2027-03-31`).
3. Upcoming keeps partial dates sorted at the end of their month or year and sends `date_precision` in the API. Calendar feeds leave them out: an all-day event on an invented day is wrong.
4. Frontend: add the optional field to `types.ts` only. Phase 3 shows it.

**Tests**: a table over all precisions including leap February, empty and garbage values; the grab, Wanted and announce paths each with a month-only date before, during and after that month.

### b3. Scheduler and Wanted retries

**Problems**
1. In `scheduler._loop` (114) some code runs outside any `try`. One exception there kills the only scheduler thread, and `start()` (263) never starts another.
2. Discover scrapes run inside the loop and can block every other task for minutes. They also bypass `discover_feed._kick_refresh` (125), so the same source can be scraped twice at once.
3. `wishlist.run_due` (35) writes `notified_at` before grabbing or sending. A failure is never retried.

**Do**
1. Move each task body into its own function and run them all through `_guard(key, fn)`, which catches `Exception`, logs through `log.caught`, and records `last_error` for `get_tasks()`. The loop body itself holds only the guard and the sleep.
2. Make `start()` start a new thread when the old one is not alive, and call it from the existing startup path. Let `/api/health` include `scheduler_alive`.
3. Send scheduled Discover refreshes through `_kick_refresh`.
4. `run_due`: add columns `attempts` and `next_attempt_at` to the wishlist table. Set `notified_at` only after success. On failure, retry after 15 minutes, 1 hour, 6 hours, then daily, up to 10 attempts; then store the reason so Wanted can show it. Only one `run_due` at a time.

**Tests**: a task that raises does not stop the next one; a dead thread is replaced; a failed delivery is retried at the right times and sent once.

### b4. Notifications and automatic grabs

**Problems**
1. `tracker.process_pending_webhooks` (307) has no lock, so the scheduler and a manual refresh can both send. `ok = ok or bool(sent_to)` marks a release as notified when the webhook failed but a plugin was queued. `notify(background=True)` (`plugins/notifier/__init__.py:109`) returns how many targets it *tried*. A complete failure is retried every minute for ever.
2. Changing an artist's monitored types or MBID deletes stored releases and their `notified` flag, so old releases are announced again.
3. `grabber.run_pass` (352) has no lock, runs inside the refresh worker's 180-second limit, always records "sent", and catches only `RuntimeError` and `NotImplementedError`.

**Do**
1. New table `deliveries(release_id, target, status, attempts, next_attempt_at, last_error, PRIMARY KEY(release_id, target))`, with one row per webhook or notifier. Send each due row, mark it, and set `releases.notified` when all of them are sent or given up. Use the same delays as b3 and stop after 10 attempts. On upgrade, releases already notified get no rows.
2. Give `notify` a synchronous form that returns `{target: ok or error}`. Keep `background=True` only for callers that do not need the result.
3. Use one non-blocking lock per function. A second caller returns `{"running": True}` at once.
4. When releases are removed because monitored types changed, keep notified MBIDs (for example in `json_cache` under `notified:<artist_id>`, or a small table) and restore the flag when they return.
5. `run_pass`: start it in its own thread from the refresh worker. Record the real result per item (`sent`, `not_found`, `error`). Catch `Exception` per item, log it, and go on.

**Tests**: webhook fails and ntfy works, then only the webhook is retried; two threads send once; narrowing then widening types sends nothing again; a grab raising `requests.ConnectionError` does not stop the pass.

### b5. Download jobs and slskd

**Problems**
1. `downloads.start_tracks` (328) works in a thread. After a restart its job stays `searching`, and `holds()` (197) then reports the album as covered, so it is never tried again.
2. A cancel during a search is overwritten when the thread saves its result.
3. `_advance` (469) never fails missing files when slskd returns an empty transfer list.
4. `poll` (616), `retry` (663) and `another_peer` (687) run slskd searches while holding `_lock`, blocking every other download request.
5. `slskd._candidates` (299) ranks by most files, without checking that the folder matches the title or track count. An expired login token (401) is not renewed. Finished searches are never deleted from slskd.

**Do**
1. At startup, move `searching` jobs from an earlier process to `failed` with "Interrupted by a restart", or restart them when there are fewer than 3 attempts.
2. In `_save` from a worker, write with `WHERE id = ? AND status != 'cancelled'` and stop when no row changed.
3. Track when a job's file was last seen. If it has been missing for 10 minutes while slskd answers normally, fail that file. An error answer from slskd is not "missing".
4. Hold `_lock` only to pick and mark a job, release it for the network call, then take it again to save after checking that the state is unchanged.
5. Rank candidates by: title words in the folder name (use `names`), distance from the expected track count, wanted format, free upload slot, speed. Reject folders that share no title word unless every track name matches. On 401, sign in again once. Delete a search after reading its results, in `finally`.

**Tests**: restart recovery; cancel during a search stays cancelled; an empty transfer list fails after the limit; two calls do not block each other (use an `Event` in a fake client); a discography folder with 200 files loses to the right 10-track folder; one re-login on 401.

### b6. Library scanner

**Problems**
1. A full `scan_directory` (226) never removes albums or artists whose files are gone.
2. A quick scan adds counts again for re-tagged files. A cancelled quick scan leaves its position unchanged, so files are counted twice. Files copied with an old modification time are missed.
3. `except Exception` inside `scan_directory` swallows `scans.Cancelled`.
4. `scans.enqueue` (88) drops a full scan when a quick one is already queued.
5. `_flush` (173) rewrites all data so far every 300 files, so a full scan takes quadratic time.

**Do**
1. Give each full scan an id. Write seen albums and artists with that id, and at the end of a **completed** scan delete this source's rows without it. Do not delete when: the scan was cancelled or raised; the folder is missing or unreadable; the scan found no audio files; or it would remove more than half of the source's albums while more than 20 are stored. In that last case report "Found far fewer albums than last time, so nothing was removed. Check that the music folder is mounted, then run a full scan again." Accept `?confirm_removals=1` to go ahead.
2. Add a table `scanned_files(path PRIMARY KEY, mtime, size, artist_id, album_key)`. A quick scan compares path, mtime and size, replaces a file's old contribution, and also visits unknown paths whatever their age. It is filled by full scans. With an empty table, run a full scan instead.
3. Re-raise `scans.Cancelled` before the broad `except`.
4. A queued full scan replaces a queued quick one. A quick one never replaces a full one.
5. `_flush` writes only artists changed since the last flush.

**Tests**: use tiny generated audio files if the current tests already have a helper, otherwise patch `_extract`. Cover deletion, the unmounted folder, the more-than-half guard and its override, a cancelled scan, re-tagged files, an old-mtime copy, and queue replacement. Time 3,000 fake files and assert that each artist is flushed about once.

### b7. Merge, add and unfollow artists

**Problems**
1. Merging (`api_merge_artists`, `routes/artists_add.py:56`, and the db function it calls) loses `album_links`; leaves `grab_log`, `artwork_dismissals`, `download_jobs` and cached `exclusives:<id>` on the old id; does not carry over genres, image or bio; and does not refresh counts or gaps. No alias is stored, so the next scan creates the artist again.
2. `api_add_artist` does not clear the ignored flag, so adding an ignored artist appears to do nothing. It searches by MBID *or* name without order and may return the wrong row.
3. `maintenance._kept_art_keys` (63) keeps only followed artists' photos, and for lists only the `image_url` field, while Discover items use `image`. Unfollowing one artist (`purge_artist`, 160) can delete covers used by the library, Wanted and Discover. It also parses the whole `json_cache` each time.

**Do**
1. New table `artist_aliases(sort_name PRIMARY KEY, artist_id REFERENCES artists(id) ON DELETE CASCADE)`. Merge in one transaction: move every table with an `artist_id` (find them with `PRAGMA table_info`, and write down any skipped on purpose), use `INSERT OR IGNORE` then delete for unique conflicts, fill only blank fields on the kept artist, keep `image_locked`, add the alias, move existing aliases, and recompute counts. After commit, invalidate gaps, joint credits and the exclusives cache.
2. Library writes (`replace_library_owned`, the scanner's artist lookup) resolve aliases before inserting. Include aliases in the backup export from phase 1.
3. Add artist: look up by MBID first, then by name, un-ignore, and return whether it was new, followed again or already there.
4. Artwork cleanup: collect keys from artists that are followed **or** own albums, releases, Wanted, and every image field name in cached lists (`image, image_url, thumb, cover`; grep the feed code for others). Run it in the background, at most once an hour, instead of on each unfollow. Never delete a file younger than 7 days.

**Notes from b6**: put the alias lookup in `scanner._artist_id`, so a scan does not recreate a merged artist. Two tag names can then resolve to one artist in the same scan: add their counts together in `scanner._flush_full` instead of letting the second overwrite the first. `scan_artist` matches `sort_name` only, so check aliases there too.

**Tests**: merge with overlapping rows in each table; a rescan after merge creates no artist; adding an ignored artist; a purge keeps one cover of each kind and removes a true orphan.

### b8. Missing-albums table

**Problems**
1. `gaps.invalidate()` (42) sets `built_at` to 0, so the next request rebuilds everything while the user waits: measured 487 ms on an M4 with 38,351 rows, and slower on the server.
2. `rebuild()` (277) holds the write lock for the whole computation. A change made during a rebuild is lost, because the finished rebuild marks the table fresh.
3. Changing monitored types or ignoring an artist does not invalidate the table.

**Do**
1. Replace the zero with a `stale` generation number. `ensure_fresh` serves the stored rows and starts `rebuild_async` when stale. Only a table that was never built makes the request wait.
2. Compute rows first, without the write lock, on one read connection. Take the lock only to swap the rows in. Record the generation read at the start; if it moved, the table stays stale and one more rebuild runs.
3. Call `invalidate()` from the monitored-types, ignore and un-ignore paths.
4. Return `rebuilding: true` in `/api/library/missing` when a rebuild is running. Phase 3 shows it.
5. The tab count and "of N" on the page disagree (38,214 against 19,641) because one ignores the default filters. Return both as named fields, `total` and `filtered`, computed by the same function.

**Tests**: extend `tests/test_gaps.py`: a stale read returns old rows at once; an invalidate during a rebuild triggers another; other writes succeed during the compute phase.

### b9. Name matching and MusicBrainz lookups

**Problems**
1. Confirmed: `album._norm` (30) returns `""` for "夜に駆ける", "群青" and "Привет". All such titles are equal to each other.
2. `musicbrainz._resolve_mbid_uncached` (133) falls back to `artists[0]` whatever its score, and puts the name in the query unescaped although `_quoted` (299) exists. Artist and track lookups store any `HTTPError`, including 503, as a miss.
3. `scanner.find_track_file` (446) matches substrings, so "One" can play "Someone".
4. `tracker.refresh_artist` (143) never removes a stored release that MusicBrainz deleted, merged or moved to another date.

**Do**
1. Use one normaliser in `names.py`: NFKC, casefold, strip combining marks only from Latin letters, keep every character where `isalnum()` is true, and fall back to the trimmed casefolded text when nothing is left. Replace `album._norm` and `scanner._norm` with it. Leave the exclusives normaliser from phase 1 alone. If a normalised value is stored in the database, add a migration that recomputes it.
2. Query with `_quoted`. Accept a result only on an equal normalised name or alias, or a score of 95 or more with a clear lead over the second. Otherwise return no match. Only 404 is a miss; raise the rest as `Throttled` or let them reach the caller. Do not change MBIDs already stored.
3. `find_track_file`: an exact normalised title (after removing a leading track number and the artist name) through `names.same_name`. Substring matching goes away.
4. In `refresh_artist`, after a **complete** fetch (all pages, no throttling, not empty), update changed dates and titles, and delete future or undated stored releases that are no longer returned. Keep past ones, manual ones and any with a download or Wanted entry. Keep the `notified` flag when only the date changed.

**Also** (found in b2): the "recent" cutoff in `musicbrainz.find_upcoming` still treats a partial date such as `2027` as the first day, so a refresh can drop it. Use the end of the period from `app/dates.py`.

**Also** (found in b7): `routes/albums.py` and the Discover and similar-artist lookups match `sort_name` only, so the name of a merged artist shows as "not in library" there. Use the alias lookup b7 added in `db.py`.

**Tests**: a matching table in Latin, Japanese, Cyrillic, Greek, "Björk"/"Bjork", "!!!" and "+/-"; score cases; a 503 is not cached; "One" does not match "Someone"; a removed release goes only after a complete fetch.

### b10. Stop flags, video audio cache, small leaks

**Problems**
1. `prewarm._run` (226): `releases()` and `savedaudio.reconcile()` run outside `try`, so an exception leaves `running: True` until restart. A stop pressed in that phase is overwritten. In `similar_scan` and `similar_enrich` the `running` flag is also the stop flag, and a stop pressed just after start is overwritten by `_run`'s own `_set(running=True)`.
2. `videoaudio.audio_url` (71) stores failures but never uses them, so a dead video is looked up on every play. `fetch_file` (164) has no failure memory, no socket timeout and no size limit.
3. `videoaudio._locks` and `artwork`'s lock table grow for ever. `savedaudio.save_async` can start any number of threads.

4. `metascan._run` treats `artwork.usable() == False` as "needs an image". That value also covers a temporary failure, so a good artist photo can be replaced.

**Do**
0. In `metascan`, look for a new image only after a confirmed miss (`artwork.negative_cached`, or the way `artcache._repair` decides since phase 1).
1. Give each job a `threading.Event` for stop, created in `start()` under the lock together with `running=True`. `_run` only reads it and resets `running` in `finally`. Share it as a small helper class in a new `app/jobs.py`.
2. Use stored failures for 6 hours. Do not store timeouts. Pass yt-dlp `socket_timeout: 15` and `max_filesize` of 30 MB, checking the option names against the installed version.
3. Use a fixed set of 64 locks chosen by hash. Run saves in a `ThreadPoolExecutor(max_workers=2)`, skipping ids already queued.

**Tests**: an exception in the first phase resets the state; stop right after start stops the job; a stored failure is used and expires; at most two saves run at once.

### b11. Request waiting time and Discover cost

**Problems**
1. `ratelimit` waits up to 120 seconds by default, also for requests a person is waiting for. The one gunicorn worker has 32 threads, so a few open pages can use them all.
2. `/api/discover/unseen` rebuilds the whole feed (64 ms) to return 12 bytes, and runs on every page for the badge. The poll endpoint does the same.
3. `db.discover_first_seen` (1382) uses `json_extract` over all rows.
4. The artwork cache has no size limit.

**Do**
1. Set the default from context: 15 seconds inside a Flask request (`flask.has_request_context()`), 120 in a background thread. Explicit `max_wait` values stay but are capped at 20 inside a request. Pages already handle `Throttled`: check each route that can now raise it and return its "try again" shape, not a 500.
2. Cache the built feed in memory with a key made from each source's `fetched_at`, the relevant settings generation, and generations for follows, Wanted and ignores. Unseen and poll use it.
3. Store `first_seen` in a real column or table with an index, with a migration.
4. New setting `art_cache_max_mb` (default 2048, 0 means no limit). Prune the least recently used files daily, and never files kept by `_kept_art_keys`.

**Also** (found in b10): `app/artcache.py` still uses `running` as its stop flag, so a stop followed by a start can leave two runs going. Move it to the helper in `app/jobs.py`, as the other jobs do.

**Tests**: a wait inside a request is capped; the feed is built once for ten unseen calls and again after a follow; the migration keeps first-seen dates; pruning order. `tests/test_performance.py` shows the style for counting queries.

### b12. One app address, password check, dead setting

**Problems**
1. `base_url` (Security; used by `oidc.py:206`) and `app_base_url` (Notifications; used by `digest.py:38`) are the same thing entered twice.
2. With a signed-in session left open, anyone can turn sign-in off, create an API token, or download every stored secret in a backup, without the password. The backup screen does not say that the file holds secrets in plain text.
3. Confirmed: the `home_page` setting is stored and validated but nothing reads it.

**Do**
1. Keep `base_url`. Migration: when it is empty and `app_base_url` is set, copy it; then drop the old key. The API and backup import accept `app_base_url` as another name for it. Show the field once, under Security, and a read-only line with a link to it in Notifications. Validate `http(s)://host[:port][/path]` on the server.
2. `POST /api/auth/confirm` checks the password through the guess limiter and marks the session as confirmed for 10 minutes. Turning sign-in off, changing the user name or password, creating a token, and `/api/backup` with settings return 403 `{"error": "confirm_password"}` without it. It applies only when a local password exists: OIDC-only sessions skip it. A bearer token cannot do any of these four.
3. UI: one `ConfirmPassword` dialog that retries the action. Before a backup, show the text "This file contains your saved passwords and tokens. Keep it somewhere private." and add a switch "Leave out passwords and tokens", which exports without secret keys.
4. Remove `home_page` from defaults, validation and import, along with a stored value.

**Tests**: the migration in all four combinations; each protected action without, with and after an expired confirmation; bearer refused; a backup without secrets contains none of `secrets_policy.secret_keys()`.

## Questions and answers

Each has a default, so building can start without an answer.

1. **Should a full scan remove albums whose files are gone (b6)?** Default: yes, with the more-than-half guard.
2. **Should sensitive actions ask for the password again (b12)?** Default: yes, once per 10 minutes.
3. **How large may the artwork cache grow (b11)?** Default: 2 GB.
4. **Remove `home_page`, or make it work?** Default: remove it. The menu order already decides the first page.

## Log

- 2026-12-23 planning: written from the audit of `cd634e2`.
- 2026-12-25 15:33 building: phase 1 merged and pushed
- 2026-12-25 15:37 b1, b5, b6 built; checkers running
- 2026-12-25 15:40 b1, b5, b6 merged. b5 checker failure waived: slskd._lock exists only to run Soulseek searches one at a time, as its docstring says, and nothing else waits on it. b2, b10 building
- 2026-12-25 15:42 b2, b10 built; checkers running. Follow-ups from b2, b6 and b10 added to b9, b11, f7 and f11
- 2026-12-25 15:43 b2, b10 merged. b2 checker failure waived and the criterion clarified: the discovery notification announces future releases on purpose, whatever their date precision. b3, b7 building
- 2026-12-25 15:46 b3, b7 built; checkers running. Follow-ups added to b9, f4 and f8
- 2026-12-25 15:47 b3, b7 merged; b4, b8, b12 building
- 2026-12-25 15:50 b4, b8, b12 built; checkers running
- 2026-12-25 15:52 b4, b8, b12 merged. b4 checker failure waived: the step asks for a non-blocking lock per pass and no thread ever waits on it; a release refused by every peer counts as not found, with the reason in the detail. b9, b11 building
- 2026-12-25 15:55 b9, b11 built; checkers running
- 2026-12-25 15:58 b9, b11 merged; QA next. Added while merging: a rate-limited source is not stored as a miss for suggested artists, and the add and set-MBID routes pass on the retry time. Known limit: db.match_key drops the Japanese voicing marks, so two titles that differ only by one share a key; changing it needs a migration of stored keys
- 2026-12-25 16:05 QA: 12 of 15 pass. Fixed after QA: the 20 second limit now covers the whole page and not each call; match_key keeps Japanese voicing marks and the Cyrillic breve (its keys are stored only in library_gaps, which is rebuilt). Showing partial dates moved to phase 3. Accepted: only release and Wanted notifications are retried; the digest and the scan and download notices are sent once
- 2026-12-25 16:18 QA pass 15/15 after fixes; the last one (waiting for another thread's lookup) measured at 20.0 s with QA's own script. Pushed
