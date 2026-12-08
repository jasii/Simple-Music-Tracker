# Move metadata off Last.fm to ListenBrainz and MusicBrainz

Task id: 2026-12-07-listenbrainz-migration · Started: 2026-12-07 · Host: Josephs-Mac-mini.local · Status: closed

Written against `main` at `b89c23e`. The `check_api_key` fix in
`app/lastfm.py` ships in its own commit before step 1.

## Goal

Make every SMT feature work with no Last.fm key, using ListenBrainz and
MusicBrainz, and keep Last.fm as an optional source for users with Pro.

## Acceptance criteria

- [x] With `lastfm_api_key` empty, artist pages show top tracks, genres, bio, listener count and similar artists.
- [x] With `lastfm_api_key` empty, album pages and discovery feeds resolve cover art and track lists.
- [x] With `lastfm_api_key` empty and a ListenBrainz username set, Discover shows that user's top artists for each period; a 204 from ListenBrainz shows a "stats not ready" message, not an empty list.
- [x] A Last.fm key whose owner lacks Pro (error 33) triggers no further Last.fm data calls for a day and Settings says Pro is required.
- [x] Every ListenBrainz and MusicBrainz call honours 1 call/s and sends the `User-Agent` header.
- [x] Unit tests with recorded fixtures cover each new client function (204, 429, 5xx included); the full test suite passes.

## Steps

| id | step | files/areas | depends on | status | branch |
|----|------|-------------|------------|--------|--------|
| s1 | Spike similar artists, record fixtures | docs/fixtures only | - | merged | lbmig-s1 |
| s2 | ListenBrainz client and rate limit | app/listenbrainz.py, app/ratelimit.py | s1 | merged | lbmig-s2 |
| s3 | Last.fm Pro detection | app/lastfm.py, app/plugins/metadata/lastfm.py, settings route | - | merged | lbmig-s3 |
| s4 | Top tracks and tags via plugin list | plugins/metadata/*, tracks.py, hype.py, prewarm.py | s2 | merged | lbmig-s4 |
| s5 | Album info and track_album | album.py, exclusives.py, plugins/discovery/* | s2 | merged | lbmig-s5 |
| s6 | Artist info and similar artists | plugins/metadata/*, routes/artists.py | s2, s4 | merged | lbmig-s6 |
| s7 | Discover on ListenBrainz | foryou.py, routes/discover.py, settings, wizard | s2 | merged | lbmig-s7 |
| s8 | Docs and defaults | README, docs, wizard default | s7 | merged | lbmig-s8 |
| f1 | Top tracks fallback: Deezer + LB challenge-page detection | app/listenbrainz.py, plugins/metadata/deezer.py, db.py priority | s4 | merged | lbmig-f1 |

Step details are in the "Step N" sections below.

## Questions and answers

- 2026-12-07 Joseph: run via /conductor; fix `check_api_key` first (done, uncommitted).

- 2026-12-08 Joseph: QA AC1 fail → add f1: Deezer top tracks fallback; treat LB HTML challenge page as temporary failure.

## Log

- 2026-12-07 plan: converted to conductor format.

## Why

Since 2026-12-01 Last.fm only serves `track.scrobble`, `track.updateNowPlaying`,
`track.removeNowPlaying` and `auth.*` to keys whose owner lacks Pro. Every
other method returns error 33. SMT uses only data methods, so on a non-Pro key
it has lost album info, artist info and bios, tags, similar artists, top
tracks, `track_album` and the Discover tab. Each install brings its own key,
so asking every user to buy Pro is not a fix.

Goal: every feature works with no Last.fm key. Last.fm stays as an optional
source for users who have Pro.

## What exists and is kept

- `app/musicbrainz.py`: rate-limited client (`_rate_limited_get`, 1 call/s via
  `musicbrainz_rate_limit_ms`), `_user_agent()`, `resolve_mbid(name)`,
  `lookup_artist`, `release_tracks`, `cover_art_url`, `_cached_lookup`.
- Stored MBIDs: artists (`mbid`), releases, `owned_albums.rg_mbid`. Prefer a
  stored MBID over a name search everywhere.
- `app/plugins/metadata/`: per-capability priority (`priority(capability)`),
  plugins `lastfm`, `deezer`, `itunes`, `coverart`, `covers`. New sources join
  as plugins; callers go through the priority list rather than importing
  `lastfm` directly.
- `app/ratelimit.py` domain rules; `db.get_json_cache` / `resolve_max_age`
  cache policy and the "None means try later, never cache it" rule from
  `_lastfm_get`.

## ListenBrainz / MusicBrainz mapping

| Today (Last.fm) | Replacement | Key |
|---|---|---|
| `top_tracks` (`artist.gettoptracks`) | LB `GET /1/popularity/top-recordings-for-artist/{mbid}` | artist MBID |
| `top_tags` (`artist.gettoptags`) | LB `GET /1/metadata/artist/?artist_mbids=…&inc=tag`, else MB artist tags | artist MBID |
| `get_album_info` (`album.getinfo`) | MB release group + `release_tracks` + CAA cover; LB `/1/metadata/release_group` for tags | rg MBID, else MB search |
| `track_album` (`track.getInfo`) | MB recording search (`recording:"…" AND artist:"…"`), earliest official album release group | names |
| `get_artist_info` (bio, listeners, image) | MB `lookup_artist` + Wikidata link → Wikipedia REST summary for bio; LB `/1/stats/artist/{mbid}/listeners`; image from Deezer plugin | artist MBID |
| `similar_artists` (`artist.getsimilar`) | LB labs `/similar-artists/json` (undocumented, see step 1) | artist MBID |
| `top_artists` (`user.gettopartists`, Discover) | LB `GET /1/stats/user/{user}/artists?range=…` | LB username |

LB rules: at most 1 call/s, `User-Agent: SimpleMusicTracker/<ver> ( <repo url> )`,
429 on excess, honour `X-RateLimit-Reset-In`. Read endpoints need no token.
`/1/metadata/lookup` needs a token, so name → MBID goes through MusicBrainz.

## Design

- New `app/listenbrainz.py`: client modelled on `musicbrainz.py` (retries,
  backoff, 429 handling, shared UA helper). `ratelimit.py` gains a
  `api.listenbrainz.org` / `labs.api.listenbrainz.org` rule (1/s).
- New metadata plugin `app/plugins/metadata/listenbrainz.py` implementing
  `artist_info`, `similar_artists`, `album_info`, `album_art` (via CAA), plus
  two new capabilities on `MetadataPlugin`: `top_tracks(name, mbid, limit,
  cached_only)` and `top_tags(name, mbid, limit)`. Default priority puts
  ListenBrainz/MusicBrainz first, Last.fm last.
- Callers that import `lastfm` directly (`tracks.py`, `hype.py`, `prewarm.py`,
  `album.py`, `exclusives.py`, `plugins/discovery/{common,metacritic,hypem}.py`,
  `routes/artists.py`) switch to the metadata priority list.
- Last.fm Pro detection: on error 33 `_lastfm_get` records
  `lastfm_pro_required=1` (cached a day) and the Last.fm plugin's `enabled()`
  returns False while it is set, so lookups fall through without wasting calls.
  `check_api_key` clears it on success.
- Discover: setting `discover_source` (`listenbrainz` | `lastfm`), plus
  `listenbrainz_username`. `foryou.py` and `routes/discover.py` read
  through one `top_artists()` facade. Period mapping: Last.fm
  `7day/1month/3month/6month/12month/overall` → LB
  `week/month/quarter/half_yearly/year/all_time`. LB 204 (stats not ready) is
  shown as "ListenBrainz hasn't calculated your stats yet", not as empty.
- Cache keys get a source prefix (`lbtop:`, `lbsim:`…) so old Last.fm cache rows
  are not read as LB answers. Existing `lf*` rows expire normally.

## Not in this plan

- Scrobbling or submitting listens.
- Importing Last.fm history into ListenBrainz (link to LB's own importer in the
  UI instead).
- Removing Last.fm support.

## Rules for every step

- Tests for each new client function with recorded JSON fixtures; no live
  network in tests.
- No caller may block a page request on a network call that was cached-only
  before (keep `cached_only` paths cached-only).
- Run `test-runner` before each commit.

## Step 1: spike similar artists and fixtures

Call LB labs `/similar-artists/json` by hand and find the required params
(`artist_mbids`, `algorithm`). Record fixtures for every endpoint in the table.
Write the findings into this file. If labs similar-artists is unusable, fall
back to MB artist-rels + shared LB tags, and say so here.
Done when: every row in the mapping table has a working request and a fixture.

Findings (s1, full notes in `docs/listenbrainz-spike.md`):
- Similar artists works: `GET https://labs.api.listenbrainz.org/similar-artists/json?artist_mbids=<mbid>&algorithm=session_based_days_9000_session_300_contribution_5_threshold_15_limit_50_skip_30`. No `algorithm` gives 400; unknown MBID gives 200 `[]`. No fallback needed.
- Top recordings response is ~1.4 MB; slice client-side and cache only the slice.
- Listeners: `payload.total_user_count` from `/1/stats/artist/{mbid}/listeners`.
- Bio: MB `wikidata` url-rel → `wikidata.org/wiki/Special:EntityData/{Q}.json` `sitelinks.enwiki.title` → `en.wikipedia.org/api/rest_v1/page/summary/{title}` `extract`.
- `track_album`: MB recording search, `limit>=25`, keep `status == Official` and `primary-type == Album`, take the earliest date (top hits can be bootlegs).
- The s2 rate-limit rule must cover both `api.listenbrainz.org` and `labs.api.listenbrainz.org`. MusicBrainz can return a stray 503 at 1.2 s spacing; keep the retry.

## Step 2: ListenBrainz client and rate limit

`app/listenbrainz.py`, rate-limit rule, shared UA helper. Unit tests.
Done when: client functions return parsed data from fixtures and handle 204,
429 and 5xx.

## Step 3: Last.fm Pro detection

Error 33 handling in `_lastfm_get`, `lastfm_pro_required` flag, plugin
`enabled()` respects it, Settings shows the Pro message.
Done when: a non-Pro key makes no further data calls after the first 33.

## Step 4: top tracks and tags via the plugin list

New capabilities on `MetadataPlugin`; LB plugin implements them; switch
`tracks.py`, `hype.py`, `prewarm.py`, the Last.fm plugin's genre fallback.
Done when: artist pages show top tracks and genres with no Last.fm key.

## Step 5: album info and track_album

MB/CAA-based `album_info` in the LB plugin; switch `album.py`,
`exclusives.py`, `plugins/discovery/{common,metacritic,hypem}.py`.
Done when: album pages and discovery feeds resolve covers and track lists
with no Last.fm key.

## Step 6: artist info and similar artists

Bio via Wikidata/Wikipedia, listeners via LB, similar artists per step 1.
`routes/artists.py` stops calling `lastfm.clean_bio` for non-Last.fm bios.
Done when: artist page bio, listeners and similar artists render with no
Last.fm key.

## Step 7: Discover on ListenBrainz

`listenbrainz_username`, `discover_source`, `top_artists()` facade,
`foryou.py`, `routes/discover.py`, Settings and setup wizard fields, 204 state.
Done when: Discover works for an LB user with no Last.fm key.

## Step 8: docs and defaults

README/docs: Last.fm is optional and needs Pro; ListenBrainz setup; LB import
link. New installs default to ListenBrainz in the wizard.
- 2026-12-07 build: s1, s3 dispatched.
- 2026-12-07 build: s1 done (ff4f717), s3 retry after checker FAIL.
- 2026-12-07 check: s1 PASS after fixture username fix (7a56475).
- 2026-12-07 check: s3 PASS after retry (9a915c8).
- 2026-12-07 merge: s1 (e48038a), s3 (197f04a) merged to main.
- 2026-12-07 build: s2 dispatched.
- 2026-12-07 s2: checker FAIL (503 claim wrong; added Retry-After + 5xx test matrix), re-verified 145 pass, merged (0dc4514).
- 2026-12-07 build: s4, s7 dispatched (s5 waits for s4: same plugin file).
- 2026-12-07 s7: checker PASS, username URL-quoted (666b30c), merged (7ff0f54). Follow-up for s8: prewarm.py:229 should warm topartists.top_artists. s4 retry in progress.
- 2026-12-07 s4: checker FAIL (cached_only gap, tests); genre order kept LB-first per plan; retry rebased on s7, 160 pass, merged (049cf9e).
- 2026-12-07 Q: Joseph: run s5 then s6 sequentially, not in parallel.
- 2026-12-07 build: s5 dispatched.
- 2026-12-07 s5: checker FAIL (MB name search ignored artist); retry adds artist-credit match + skips Compilation/Live; 172 pass, merged (99f0a12). Note for SUMMARY: hypem 'established song' filter needs Last.fm listeners.
- 2026-12-07 build: s6 dispatched.
- 2026-12-07 s6: checker FAIL (stored XSS via dangerouslySetInnerHTML bio, pre-existing for Last.fm too; listeners not surfaced); retry renders bio as text, surfaces listeners; 181 pass, merged (61e9b0d).
- 2026-12-07 build: s8 dispatched.
- 2026-12-07 s8: self-checked (181 pass, ruff clean), merged (ab9493b). All steps merged; QA next.
- 2026-12-07 qa: FAIL AC1 (top tracks empty for Radiohead: LB popularity endpoint returns HTML bot challenge with 200; works for Nirvana). AC2-AC6 PASS; 'stats not ready' and Pro notice not seen rendered in a browser. 181 pass.
- 2026-12-08 build: f1 dispatched.
- 2026-12-08 f1: checker FAIL (Deezer rank shown as plays); retry splits rank/playcount, adds popularity score; 188 pass, merged (dab2c29). QA re-run.
- 2026-12-08 qa: PASS (188 tests). Browser rendering of 'stats not ready' and the Pro notice left for Joseph.
- 2026-12-08 ship: all commits already pushed to Forgejo main (mirrors to GitHub); deploy disabled in project.toml.
- 2026-12-08 close: SUMMARY.md written; no leftover worktrees.
