"""SQLite helpers and schema for Simple Music Tracker.

No ORM, just the stdlib sqlite3 module. A single connection per request is
created on demand and stored on Flask's application context.
"""

import json
import os
import sqlite3
import threading
import time
import unicodedata
from datetime import date

from . import dates

DB_PATH = os.environ.get("SMT_DB_PATH", os.path.join("data", "tracker.db"))

# A module level lock keeps writes from different background threads from
# stepping on each other. SQLite handles concurrency at the file level, but
# serialising writes avoids "database is locked" errors during scans.
_write_lock = threading.Lock()


LIBRARY_GAPS_DDL = """
-- Materialised answer to "what's missing / incomplete", rebuilt from the
-- cached discographies. It lives in SQLite rather than in the process because
-- a 2500-artist library produces ~300k rows: filtering and paging them in SQL
-- costs nothing, while holding them as Python objects cost ~200MB per worker.
CREATE TABLE IF NOT EXISTS library_gaps (
    kind         TEXT NOT NULL,     -- 'missing' | 'incomplete'
    artist_key   TEXT NOT NULL,     -- db.match_key(artist), collapses spellings
    title_key    TEXT NOT NULL,
    artist_id    INTEGER,
    artist       TEXT,
    title        TEXT,
    type         TEXT,              -- album | ep | single
    release_date TEXT,
    mbid         TEXT,
    -- No cover URL: it's derived from the mbid on read (see gaps.filtered),
    -- which at ~300k rows is 28MB of file this table doesn't have to carry.
    owned_format TEXT,              -- incomplete only: the quality on disk
    secondary    TEXT,              -- MusicBrainz secondary types, comma list
    -- 1 when those secondary types mean "not a new record" (compilation, live,
    -- remix...). Decided once at build time so the list can filter on an index
    -- instead of parsing the string per row.
    is_secondary INTEGER NOT NULL DEFAULT 0,
    -- Incomplete only: tracks the library holds, and how many the release has.
    have_tracks  INTEGER,
    total_tracks INTEGER,
    PRIMARY KEY (kind, artist_key, title_key)
);
CREATE INDEX IF NOT EXISTS idx_library_gaps_date
    ON library_gaps (kind, is_secondary, release_date);
-- Covers the default listing: one kind, real releases only, artist order with
-- date as the tiebreak. Without the date in the index SQLite sorts 300k rows
-- through a temp B-tree for every page (200ms -> 0.1ms).
CREATE INDEX IF NOT EXISTS idx_library_gaps_artist
    ON library_gaps (kind, is_secondary, artist COLLATE NOCASE, release_date);
-- "Who has this release group?" and one artist's rows.
CREATE INDEX IF NOT EXISTS idx_library_gaps_mbid ON library_gaps (mbid);
CREATE INDEX IF NOT EXISTS idx_library_gaps_artist_id ON library_gaps (artist_id);
"""

# On its own because a damaged cache table is rebuilt from it (app/dbhealth.py).
JSON_CACHE_DDL = """
CREATE TABLE IF NOT EXISTS json_cache (
    cache_key   TEXT PRIMARY KEY,
    fetched_at  REAL NOT NULL,      -- epoch seconds of the last write
    payload     TEXT NOT NULL       -- arbitrary JSON value
);
"""

SCHEMA = LIBRARY_GAPS_DDL + """
CREATE TABLE IF NOT EXISTS artists (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    sort_name     TEXT NOT NULL,
    mbid          TEXT,
    lastfm_url    TEXT,
    image_url     TEXT,
    bio           TEXT,
    -- comma separated genre tags kept with the artist (seeded when the artist
    -- is created from a Discover suggestion, so they outlive that cache)
    genres        TEXT,
    -- 1 = image_url was chosen by hand; refreshes and the artwork backfill
    -- leave it alone (see app/artistart.py)
    image_locked  INTEGER NOT NULL DEFAULT 0,
    -- 'none' | 'subscribed' | 'notify'
    subscription  TEXT NOT NULL DEFAULT 'none',
    -- comma separated subset of 'album,ep,single' to watch for this artist
    monitor_types TEXT NOT NULL DEFAULT 'album,ep',
    -- 1 = hidden from the main library list (artist parked in the Ignored area)
    ignored       INTEGER NOT NULL DEFAULT 0,
    track_count   INTEGER NOT NULL DEFAULT 0,
    last_checked  TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_artists_sort_name ON artists (sort_name);
CREATE INDEX IF NOT EXISTS idx_artists_subscription ON artists (subscription);

-- Other spellings of an artist, left by a merge. Anything that creates artists
-- by name looks here first, so a scan doesn't bring the merged one back.
CREATE TABLE IF NOT EXISTS artist_aliases (
    sort_name TEXT PRIMARY KEY,
    artist_id INTEGER NOT NULL REFERENCES artists (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS releases (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    artist_id     INTEGER NOT NULL REFERENCES artists (id) ON DELETE CASCADE,
    mbid          TEXT,
    title         TEXT NOT NULL,
    release_date  TEXT,            -- ISO date 'YYYY-MM-DD' (may be partial)
    primary_type  TEXT,            -- Album | EP | Single | ...
    secondary_types TEXT,          -- MusicBrainz secondary types, lowercase, comma-joined
    image_url     TEXT,
    notified      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_releases_artist_mbid
    ON releases (artist_id, mbid);
CREATE INDEX IF NOT EXISTS idx_releases_date ON releases (release_date);
CREATE INDEX IF NOT EXISTS idx_releases_mbid ON releases (mbid);

-- One row per channel ('webhook' or a notifier's key) a release is announced
-- on, so a failed one is retried without repeating the others.
CREATE TABLE IF NOT EXISTS deliveries (
    release_id      INTEGER NOT NULL REFERENCES releases (id) ON DELETE CASCADE,
    target          TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending',  -- pending | sent | failed
    attempts        INTEGER NOT NULL DEFAULT 0,
    next_attempt_at REAL,
    last_error      TEXT,
    PRIMARY KEY (release_id, target)
);

-- Announced releases that were dropped from ``releases`` (monitored types or
-- MusicBrainz match changed), so they aren't announced again on return.
CREATE TABLE IF NOT EXISTS notified_releases (
    artist_id INTEGER NOT NULL REFERENCES artists (id) ON DELETE CASCADE,
    mbid      TEXT NOT NULL,
    PRIMARY KEY (artist_id, mbid)
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- Persisted Discover scrape results, one row per source ('lastfm', 'metacritic'),
-- so releases survive a restart and only re-scrape when stale or forced.
CREATE TABLE IF NOT EXISTS discover_cache (
    source      TEXT PRIMARY KEY,
    fetched_at  REAL NOT NULL,      -- epoch seconds of the last successful scrape
    payload     TEXT NOT NULL       -- JSON array of release items
);

-- Accumulated history of every Discover release ever scraped, so past releases
-- stay visible for a configurable window after they drop out of a source's live
-- scrape. One row per (source, item identity); served by get_discover_history.
CREATE TABLE IF NOT EXISTS discover_history (
    source       TEXT NOT NULL,
    item_key     TEXT NOT NULL,     -- mbid, else 'artist|album' lowercased
    release_date TEXT,              -- normalized ISO date (YYYY-MM-DD) when known
    first_seen   REAL NOT NULL,
    last_seen    REAL NOT NULL,
    payload      TEXT NOT NULL,     -- JSON of the normalized item
    PRIMARY KEY (source, item_key)
);

-- Bumped by triggers (see _feed_triggers) when something the merged Discover
-- feed is built from changes, so its cached copy knows to be rebuilt.
CREATE TABLE IF NOT EXISTS feed_generation (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    n  INTEGER NOT NULL
);
INSERT OR IGNORE INTO feed_generation (id, n) VALUES (1, 0);

-- Artists/albums the user never wants on the Discover page. album = '' hides
-- the whole artist; otherwise just that one release. Matched case-insensitively
-- against incoming discover items.
CREATE TABLE IF NOT EXISTS discover_ignores (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    artist     TEXT NOT NULL,
    album      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_discover_ignores
    ON discover_ignores (artist COLLATE NOCASE, album COLLATE NOCASE);

-- Release groups the user isn't interested in owning (a remix album, an
-- instrumental version, a live record): still listed on the artist page, but
-- left out of its owned/total counts, the Artists list counts and Missing.
CREATE TABLE IF NOT EXISTS release_skips (
    rg_mbid    TEXT PRIMARY KEY,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Discover releases the user has played in the player (lowercased keys;
-- album '' for an artist-level row). Drives the "heard" dimming and lets the
-- continue-to-next walk skip what's already been listened to.
CREATE TABLE IF NOT EXISTS heard_releases (
    artist    TEXT NOT NULL,
    album     TEXT NOT NULL DEFAULT '',
    heard_at  REAL NOT NULL,
    PRIMARY KEY (artist, album)
);

-- Releases saved for later ("wishlist"), without following the artist. The
-- scheduler announces each on its release day (and can grab it).
CREATE TABLE IF NOT EXISTS wishlist (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    artist        TEXT NOT NULL,
    album         TEXT NOT NULL,
    mbid          TEXT,
    release_date  TEXT,             -- ISO date when known
    image         TEXT,
    added_at      REAL NOT NULL,
    notified_at   REAL,             -- release-day reminder sent
    grabbed_at    REAL,             -- sent to the download client
    attempts      INTEGER NOT NULL DEFAULT 0,  -- failed release-day tries
    next_attempt_at REAL,           -- when to try again
    last_error    TEXT,             -- why the last try failed
    sent_targets  TEXT              -- notifiers already reminded (JSON)
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_wishlist
    ON wishlist (artist COLLATE NOCASE, album COLLATE NOCASE);

-- Similar-artist suggestions seen while browsing artist pages (from Last.fm).
-- Aggregated to rank artists that are "similar to many of yours but
-- not owned" -- the ones most worth checking out.
CREATE TABLE IF NOT EXISTS similar_artists (
    source_artist TEXT NOT NULL,   -- local artist whose page produced the suggestion
    name          TEXT NOT NULL,   -- the suggested artist
    url           TEXT,            -- their page on the site that suggested them
    site          TEXT,            -- label of that site
    score         REAL,            -- the site's similarity score (higher = closer)
    updated_at    TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (source_artist COLLATE NOCASE, name COLLATE NOCASE)
);

-- Generic JSON cache for expensive external lookups (MusicBrainz discographies,
-- album detail / tracklists) so they survive restarts and aren't re-fetched on
-- every page view. Keyed by an arbitrary string; callers own the TTL.
""" + JSON_CACHE_DDL + """

-- Preview audio saved to disk (app/savedaudio.py), one row per file under
-- data/previews. Keyed 'artist|title' lowercased, or 'hypem:<item id>' for a
-- song a blog posted.
CREATE TABLE IF NOT EXISTS saved_audio (
    audio_key  TEXT PRIMARY KEY,
    artist     TEXT NOT NULL,
    title      TEXT NOT NULL,
    album      TEXT,
    source     TEXT,               -- 'itunes', 'deezer', 'hypem'
    label      TEXT,               -- what the player credits it to
    icon       TEXT,
    page_url   TEXT,               -- the source's own page for the song
    path       TEXT NOT NULL,      -- relative to the previews folder
    size       INTEGER NOT NULL,
    saved_at   REAL NOT NULL,
    played_at  REAL
);

-- Manual matches between a library album and a MusicBrainz release group, for
-- the pairs no amount of title normalising will agree on: linked = 1 says
-- "these are the same record", linked = 0 says "they are not" and blocks the
-- loose title match that would otherwise pair them.
CREATE TABLE IF NOT EXISTS album_links (
    artist_id  INTEGER NOT NULL REFERENCES artists (id) ON DELETE CASCADE,
    album_key  TEXT NOT NULL,     -- owned_albums.album_key (the library's title)
    rg_mbid    TEXT NOT NULL,     -- the MusicBrainz release group
    linked     INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (artist_id, album_key, rg_mbid)
);

CREATE TABLE IF NOT EXISTS scan_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT NOT NULL DEFAULT (datetime('now')),
    finished_at TEXT,
    status      TEXT,             -- running | done | error
    files_seen  INTEGER DEFAULT 0,
    artists_found INTEGER DEFAULT 0,
    message     TEXT
);

-- Albums the user owns, marked by the library scan or manually on the artist
-- page. Matched against an artist's MusicBrainz discography by release-group
-- mbid first, then by normalized title. One row per (artist, album_key).
CREATE TABLE IF NOT EXISTS owned_albums (
    artist_id   INTEGER NOT NULL,
    album_key   TEXT NOT NULL,    -- lower(title), the fallback match key
    rg_mbid     TEXT,             -- MusicBrainz release-group id, when tagged
    title       TEXT,
    source      TEXT NOT NULL DEFAULT 'filesystem',  -- library key | 'manual'
    -- Best quality seen for this album ('FLAC', 'MP3 320', ...); drives the
    -- incomplete list and playback labels. NULL for sources that can't tell us.
    format      TEXT,
    -- Tracks of it this source holds, to spot a short album. NULL = unknown.
    track_count INTEGER,
    PRIMARY KEY (artist_id, album_key, source)
);
CREATE INDEX IF NOT EXISTS idx_owned_rg_mbid ON owned_albums (rg_mbid);

-- Merge suggestions the user has waved away. Keyed by the group, with a
-- signature of its members: if a fourth spelling of the same artist turns up,
-- the signature changes and the suggestion comes back.
CREATE TABLE IF NOT EXISTS merge_dismissals (
    group_key    TEXT PRIMARY KEY,
    signature    TEXT NOT NULL,
    dismissed_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Artists whose missing artwork the user has waved away, so the review tool
-- stops offering them. Cleared per artist or all at once.
CREATE TABLE IF NOT EXISTS artwork_dismissals (
    artist_id    INTEGER PRIMARY KEY,
    dismissed_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- One row per release the grabber has tried, so the automatic pass doesn't
-- re-send what it already sent and doesn't retry a failure immediately.
CREATE TABLE IF NOT EXISTS grab_log (
    artist_id    INTEGER NOT NULL,
    album_key    TEXT NOT NULL,     -- db.owned_album_key(title)
    title        TEXT,
    status       TEXT NOT NULL,     -- sent | partial | failed
    detail       TEXT,
    attempted_at REAL NOT NULL,
    PRIMARY KEY (artist_id, album_key)
);
CREATE INDEX IF NOT EXISTS idx_grab_log_attempted ON grab_log (attempted_at);

-- Per-library track counts so a multi-source 'track_count' is a sum that never
-- double-counts on re-scan. artists.track_count is the SUM across sources.
CREATE TABLE IF NOT EXISTS artist_library_stats (
    artist_id    INTEGER NOT NULL,
    source       TEXT NOT NULL,            -- library key, e.g. 'filesystem' | 'subsonic'
    track_count  INTEGER NOT NULL DEFAULT 0,
    last_scanned REAL,                     -- epoch seconds of last write
    PRIMARY KEY (artist_id, source)
);

-- What each audio file contributed when the filesystem scan last read it, so a
-- quick scan can tell what changed and replace it. A NULL artist is a file
-- that counts for nobody.
CREATE TABLE IF NOT EXISTS scanned_files (
    path      TEXT PRIMARY KEY,
    mtime     REAL NOT NULL,
    size      INTEGER NOT NULL,
    artist_id INTEGER REFERENCES artists (id) ON DELETE CASCADE,
    album_key TEXT
);
CREATE INDEX IF NOT EXISTS idx_scanned_files_artist
    ON scanned_files (artist_id, album_key);

-- Folders where an artist's tracks were found during a scan, so a per-artist
-- rescan can walk just those directories instead of the whole library.
CREATE TABLE IF NOT EXISTS artist_folders (
    artist_id   INTEGER NOT NULL,
    folder      TEXT NOT NULL,
    PRIMARY KEY (artist_id, folder)
);

-- Downloads a searching client (slskd) was handed, followed until every file
-- has either landed or been given up on. Soulseek hands over files one by one from someone's home
-- connection, so an album can end 7/9 and nobody would know without this.
CREATE TABLE IF NOT EXISTS download_jobs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    artist_id    INTEGER,
    artist       TEXT NOT NULL,
    title        TEXT NOT NULL,
    client       TEXT NOT NULL,     -- downloader plugin key
    kind         TEXT NOT NULL DEFAULT 'album',  -- album | tracks
    format       TEXT,              -- extension the job is fetching, e.g. 'flac'
    -- JSON list: {username, filename, size, track, state, attempts, error,
    -- percent, queued_at}. Files can come from different peers after a retry.
    files        TEXT NOT NULL DEFAULT '[]',
    -- JSON list of the other folders the search turned up, best first, kept
    -- so a failed track can be fetched from someone else without searching.
    alternates   TEXT NOT NULL DEFAULT '[]',
    -- searching | downloading | complete | partial | failed | cancelled
    status       TEXT NOT NULL,
    message      TEXT,
    -- Fresh searches spent on this job after its first one ran out of peers.
    researches   INTEGER NOT NULL DEFAULT 0,
    created_at   REAL NOT NULL,
    updated_at   REAL NOT NULL,
    finished_at  REAL
);
CREATE INDEX IF NOT EXISTS idx_download_jobs_status ON download_jobs (status);

-- Sign-in (app/auth.py). One owner account today; the table allows more.
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT,               -- NULL for an account that only uses SSO
    oidc_issuer   TEXT,
    oidc_subject  TEXT,
    created_at    REAL NOT NULL,
    last_login_at REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_oidc ON users (oidc_issuer, oidc_subject)
    WHERE oidc_subject IS NOT NULL;

-- Signed-in browsers. token_hash is the SHA-256 of the cookie value: the
-- value itself is never stored.
CREATE TABLE IF NOT EXISTS sessions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id      INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    token_hash   TEXT NOT NULL UNIQUE,
    created_at   REAL NOT NULL,
    last_seen_at REAL NOT NULL,
    expires_at   REAL NOT NULL,
    remember     INTEGER NOT NULL DEFAULT 1,
    user_agent   TEXT,
    ip           TEXT,
    method       TEXT NOT NULL       -- 'password' | 'oidc' | 'token'
);

-- Tokens for scripts (Authorization: Bearer ...), stored hashed like sessions.
CREATE TABLE IF NOT EXISTS api_tokens (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    token_hash   TEXT NOT NULL UNIQUE,
    created_at   REAL NOT NULL,
    last_used_at REAL
);
"""


DEFAULT_SETTINGS = {
    "music_directory": "/music",
    # Dated database copies to keep (app/dbhealth.py); "0" turns them off.
    "db_snapshots_keep": "3",
    # Library sources (app/plugins/library). Filesystem on by default to preserve
    # existing behaviour; Subsonic/Navidrome off until configured.
    "library_filesystem_enabled": "true",
    "library_subsonic_enabled": "false",
    "subsonic_url": "",
    "subsonic_username": "",
    "subsonic_salt": "",       # random salt; token = md5(password + salt)
    "subsonic_token": "",      # stored instead of the password (never persisted)
    "library_plex_enabled": "false",
    "plex_url": "",
    "plex_token": "",          # X-Plex-Token, stored verbatim
    "plex_section": "",        # optional music section id; blank = all music libraries
    "lastfm_api_key": "",
    "lastfm_username": "",          # whose scrobbles feed the Discover tab
    "listenbrainz_username": "",    # whose listens feed the Discover tab
    "discover_source": "",          # listenbrainz | lastfm; blank follows whichever username is set
    "lastfm_cookie": "",            # session cookie for scraping login-only Last.fm pages
    "discover_refresh_hours": "24", # how often the Discover scrape is refreshed
    "discover_enrich_workers": "8", # parallel threads enriching Discover releases (art/genres)
    # The newer Discover sources are opt-in: switched on under Settings >
    # Discovery. ListenBrainz alone lists thousands of records a fortnight.
    "discover_listenbrainz_enabled": "false",
    "discover_listenbrainz_user": "",
    "discover_listenbrainz_tags": "",
    "discover_listenbrainz_days": "14",
    "discover_librarynew_enabled": "false",
    "discover_librarynew_days": "30",
    "discover_kexp_enabled": "false",
    "discover_kexp_days": "7",
    "discover_kexp_months": "3",
    "discover_kexp_min_plays": "3",
    "discover_hypem_enabled": "false",
    "discover_hypem_months": "6",
    "discover_allmusic_enabled": "false",
    "discover_anydecentmusic_enabled": "false",
    "discover_pitchfork_enabled": "false",
    "discover_stereogum_enabled": "false",
    "discover_consequence_enabled": "false",
    "discover_paste_enabled": "false",
    "discover_nme_enabled": "false",
    "discover_diy_enabled": "false",
    "discover_thequietus_enabled": "false",
    "discover_brooklynvegan_enabled": "false",
    # Look up ahead of time what the month's Discover and Upcoming releases
    # play from (see app/prewarm.py), so pressing play doesn't wait on it.
    "prewarm_audio_enabled": "true",
    # Keep the audio of every preview it finds on disk (data/previews), so it
    # plays after the catalogue's link lapses. Least recently played go first
    # past the cap (MB; 0 = no cap).
    "save_preview_audio": "true",
    "saved_audio_cap_mb": "5000",
    # How many songs of each release the pre-load saves (the ones the source
    # named first, then Last.fm's most played); 0 = every one with a preview.
    "saved_audio_per_release": "0",
    "prewarm_audio_hours": "24",
    # Your own search sites, shown beside every release's links: a JSON list
    # of {"name", "url", "icon"} (see app/plugins/search).
    "search_custom_sites": "[]",
    # The weekly Discover digest (app/digest.py): off until switched on.
    "discover_digest_enabled": "false",
    "discover_digest_day": "4",       # 0 = Monday ... 4 = Friday
    "discover_digest_time": "09:00",
    "discover_digest_count": "10",
    # Send a saved release to the download client on its release day.
    "wishlist_autograb": "false",
    "discover_lastfm_enabled": "true",      # show the Last.fm source on Discover
    "discover_metacritic_enabled": "true",  # show the Metacritic source on Discover
    "discover_aoty_enabled": "true",        # albumoftheyear.org upcoming grid
    "aoty_cookie": "",                      # browser Cookie header (cf_clearance) for AOTY
    "aoty_user_agent": "",                  # UA of the browser that earned that cookie
    # Challenge solvers (app/plugins/solver): fetch pages bot protection blocks.
    "solver_flaresolverr_enabled": "false",
    "solver_flaresolverr_url": "",          # e.g. http://flaresolverr:8191
    "solver_flaresolverr_timeout": "60",    # seconds the browser may spend per page
    "discover_iing_enabled": "true",        # indieisnotagenre.com release list
    "discover_history_months": "3",         # keep past Discover releases for this many months
    "webhook_url": "",
    "webhook_method": "POST",
    # Webhooks may go to private addresses (Home Assistant, n8n on the LAN);
    # "false" limits them to public hosts (app/netguard.py).
    "allow_private_webhooks": "true",
    # Sign-in mode (app/auth.py): "" = decided from the accounts that exist.
    # SMT_AUTH_MODE in the environment wins. The old "auth_token" setting is
    # turned into an API token at start-up (auth.migrate_legacy_token).
    "auth_mode": "",
    # "true" once the first-run wizard is finished or skipped (app/setup.py).
    "setup_complete": "",
    # Wizard step to resume at.
    "setup_step": "",
    # Address the app is reached at, e.g. https://music.example.com. Used for
    # the SSO redirect, links in notifications and calendars. Blank = the
    # address each request came in on, and no links in notifications.
    "base_url": "",
    "webhook_headers": "",          # JSON object, one per line "Key: Value" also accepted
    "webhook_template": "",         # JSON body template, blank = built-in default
    # When a 'notify' webhook fires: 'discovery' = as soon as a release is found;
    # 'before_release' = webhook_lead_value/unit before the release date.
    "webhook_trigger": "discovery",
    "webhook_lead_value": "0",
    "webhook_lead_unit": "days",     # hours | days | weeks
    "check_interval_hours": "12",
    "artist_refresh_timeout": "180",  # max seconds to spend on one artist refresh
    "default_theme": "dark",        # 'dark' (amoled) | 'light'
    "musicbrainz_contact": "",      # email/url used in the MusicBrainz User-Agent
    "default_monitor_types": "album,ep",   # applied to newly followed artists
    "musicbrainz_rate_limit_ms": "1000",   # min gap between MusicBrainz requests (matches aurral)
    "discography_autohide": "",             # categories collapsed by default on artist pages
    # Tag EPs/singles with how many of their songs no album carries. Off means
    # the tracklists behind that count are never read.
    "show_unique_tags": "true",
    # Treat an EP or single as owned when every song on it is already in the
    # library on a record you own (usually the album it was pulled from).
    "own_covered_releases": "false",
    # The "Get Hyped" playlist: how far ahead it looks, and whether it rebuilds
    # itself weekly (day 0 = Monday, 4 = Friday, which is release day).
    "hype_playlist_days": "7",
    "hype_playlist_per_artist": "3",
    "hype_playlist_weekly": "false",
    "hype_playlist_day": "4",
    "hype_playlist_time": "08:00",
    "hype_playlist_last_run": "0",
    # Metadata sources (artist photos, bios, genre tags, album covers), in the
    # order they're asked -- one list per field, because the best source differs:
    # the Cover Art Archive has the release's own sleeve at 1200px while Last.fm
    # is the only one with a written biography. Empty = the order the plugins
    # registered in. The Metadata settings section writes these lists (see
    # app/plugins/metadata).
    "metadata_priority": "",
    "metadata_priority_artist_image": "",
    "metadata_priority_artist_bio": "",
    "metadata_priority_artist_genres": "",
    "metadata_priority_artist_similar": "lastfm",
    "metadata_priority_top_tracks": "listenbrainz,deezer,lastfm",
    "metadata_priority_top_tags": "listenbrainz,lastfm",
    "metadata_priority_album_art": "coverartarchive,lastfm,listenbrainz,deezer",
    "metadata_priority_album_description": "lastfm",
    "metadata_priority_album_tags": "lastfm,listenbrainz",
    # iTunes has the widest catalogue of samples, Deezer fills its gaps, and
    # the Last.fm video is the last resort for a track nobody sells.
    "metadata_priority_track_preview": "itunes,deezer,lastfm",
    # Which of your own libraries streams a track when several hold it. Empty =
    # the order the library plugins registered in (see app/librarytrack.py).
    "library_playback_priority": "",
    "metadata_itunes_enabled": "true",
    "metadata_lastfm_enabled": "true",
    "metadata_deezer_enabled": "true",
    "metadata_coverartarchive_enabled": "true",
    "metadata_own_covers_enabled": "true",
    # How long scraped answers stay usable. 0 days = forever, which is the
    # point: browsing fills the database and pages stop going online at all.
    # Misses expire sooner (something MusicBrainz or Last.fm hasn't got yet may
    # appear later), library track matches sooner still (music gets deleted),
    # and your own scrobbles soonest (they change by the hour).
    "store_keep_days": "0",
    "store_miss_days": "7",
    "store_marker_days": "30",
    "store_scrobble_hours": "6",
    "nav_order": "artists,following,upcoming,discover,ignored,settings",
    "nav_hidden": "",                       # comma separated list of hidden nav pages
    "prefer_album_artist": "true",          # use the album-artist tag before the track artist
    "hide_page_descriptions": "false",      # hide the muted intro text on list pages
    "cache_images": "true",                 # save album art / artist images to disk
    "art_cache_max_mb": "2048",             # least recently used images go past this; 0 = no limit
    "purge_cache_on_unfollow": "true",      # auto-delete an artist's cache when unfollowed
    # Notifiers (app/plugins/notifier). Each also stores one flag per event,
    # "<prefix>_<event>", written by the settings UI as it's toggled.
    "notifier_ntfy_enabled": "false",
    "notifier_ntfy_server": "https://ntfy.sh",
    "notifier_ntfy_topic": "",
    "notifier_ntfy_token": "",
    "notifier_gotify_enabled": "false",
    "notifier_gotify_server": "",
    "notifier_gotify_token": "",
    "notifier_gotify_priority": "5",
    "notifier_discord_enabled": "false",
    "notifier_discord_webhook": "",
    "notifier_discord_username": "",
    "downloader_slskd_enabled": "false",
    "downloader_slskd_url": "",             # e.g. http://localhost:5030
    "downloader_slskd_api_key": "",
    "downloader_slskd_username": "",        # only when no API key is set
    "downloader_slskd_password": "",
    "downloader_slskd_formats": "flac,mp3",
    "downloader_slskd_min_files": "2",
    "downloader_slskd_search_seconds": "20",
    # What happens when some of an album's files fail: take the missing tracks
    # from another peer's copy (same format only), and how long a file may sit
    # in someone's upload queue before another peer is tried instead.
    "downloader_slskd_mix_peers": "true",
    "downloader_slskd_stall_hours": "12",
    # Quality profile (app/quality): accepted qualities, best first.
    "quality_order": "FLAC 24bit,FLAC,MP3 320,MP3 V0",
    # Download clients in the order the grabber should try them.
    "downloader_priority": "",
    # Automatic grabbing of new releases (app/grabber).
    "autograb_enabled": "false",
    "autograb_scope": "notify",     # 'notify' artists only, or all 'following'
    "autograb_max_age_days": "45",  # ignore anything older, so enabling is safe
    "autograb_batch": "5",          # most releases one pass will grab
    "autograb_interval_minutes": "60",
    # Duplicate protection: don't send a release a download client already holds.
    "skip_in_client": "true",
}

# Release types that may be monitored. Order is the display order.
MONITOR_TYPE_OPTIONS = ["album", "ep", "single"]


def _migrate(conn):
    """Apply lightweight, idempotent schema migrations for existing databases."""
    cols = {row["name"] for row in conn.execute("PRAGMA table_info(artists)")}
    if "monitor_types" not in cols:
        conn.execute(
            "ALTER TABLE artists ADD COLUMN monitor_types TEXT NOT NULL "
            "DEFAULT 'album,ep'"
        )
    if "ignored" not in cols:
        conn.execute(
            "ALTER TABLE artists ADD COLUMN ignored INTEGER NOT NULL DEFAULT 0"
        )
    # Cached MusicBrainz discography counts per release type. NULL = not yet
    # fetched (filled in when an artist's discography is loaded; see
    # api_discography). Shown on the Artists table.
    for dcol in ("disc_albums", "disc_eps", "disc_singles"):
        if dcol not in cols:
            conn.execute(f"ALTER TABLE artists ADD COLUMN {dcol} INTEGER")
    # Owned subset of the discography per type (how many of disc_* the user has),
    # so the Artists list can show owned/total ("missing") without re-fetching.
    # NULL = not yet synced; filled alongside disc_* (see set_owned_counts).
    for ocol in ("owned_albums", "owned_eps", "owned_singles"):
        if ocol not in cols:
            conn.execute(f"ALTER TABLE artists ADD COLUMN {ocol} INTEGER")
    # The gaps table gained its precomputed "this is a reissue/live/comp" flag
    # after first shipping; rebuild fills it in.
    gap_cols = {row["name"] for row in conn.execute("PRAGMA table_info(library_gaps)")}
    if gap_cols and "image_url" in gap_cols:
        # Cheaper to drop and rebuild than to migrate: the table is a cache,
        # and gaps.rebuild() refills it from the discographies.
        conn.execute("DROP TABLE library_gaps")
        conn.executescript(LIBRARY_GAPS_DDL)
        conn.execute("DELETE FROM settings WHERE key = 'library_gaps_built_at'")
        gap_cols = {row["name"] for row in conn.execute("PRAGMA table_info(library_gaps)")}
    if gap_cols and "is_secondary" not in gap_cols:
        conn.execute(
            "ALTER TABLE library_gaps ADD COLUMN is_secondary INTEGER NOT NULL DEFAULT 0"
        )
    if gap_cols:
        # The artist index gained release_date; recreate it when it predates that.
        index_cols = [r["name"]
                      for r in conn.execute("PRAGMA index_info(idx_library_gaps_artist)")]
        if index_cols and "release_date" not in index_cols:
            conn.execute("DROP INDEX idx_library_gaps_artist")
    # Compilation credits that earlier scans turned into artists: unfollow and
    # park them once, so they stop filling Upcoming with records nobody made.
    # Guarded by a flag, so deliberately un-ignoring one afterwards sticks.
    parked = conn.execute(
        "SELECT value FROM settings WHERE key = 'non_artists_parked'"
    ).fetchone()
    if not parked:
        # Matched in Python: normalising a name in SQL would be a nest of
        # replace() calls, and this runs once.
        for row in conn.execute("SELECT id, name FROM artists").fetchall():
            if is_non_artist(row["name"]):
                conn.execute(
                    "UPDATE artists SET ignored = 1, subscription = 'none' "
                    "WHERE id = ?", (row["id"],),
                )
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES "
            "('non_artists_parked', '1')"
        )
    # Quality of the owned copy, filled in by the filesystem scanner.
    owned_cols_now = {row["name"] for row in conn.execute("PRAGMA table_info(owned_albums)")}
    if owned_cols_now and "format" not in owned_cols_now:
        conn.execute("ALTER TABLE owned_albums ADD COLUMN format TEXT")
    # How many tracks of it the source holds, so a short album can be spotted.
    if owned_cols_now and "track_count" not in owned_cols_now:
        conn.execute("ALTER TABLE owned_albums ADD COLUMN track_count INTEGER")
    # Genre tags stored on the artist, seeded from a Discover suggestion.
    if "genres" not in cols:
        conn.execute("ALTER TABLE artists ADD COLUMN genres TEXT")
    gap_cols = {r["name"] for r in conn.execute("PRAGMA table_info(library_gaps)")}
    if gap_cols and "have_tracks" not in gap_cols:
        conn.execute("ALTER TABLE library_gaps ADD COLUMN have_tracks INTEGER")
        conn.execute("ALTER TABLE library_gaps ADD COLUMN total_tracks INTEGER")
    if gap_cols and "score" in gap_cols:
        # The upgrade list and its tracker formats are gone. The table is a
        # cache, so it's rebuilt in its new shape rather than altered.
        conn.execute("DROP TABLE library_gaps")
        conn.executescript(LIBRARY_GAPS_DDL)
        conn.execute("DELETE FROM settings WHERE key = 'library_gaps_built_at'")
    _remove_trackers(conn)
    # Hand-picked artwork, which no automatic source may overwrite.
    if "image_locked" not in cols:
        conn.execute(
            "ALTER TABLE artists ADD COLUMN image_locked INTEGER NOT NULL DEFAULT 0"
        )
    # Live / compilation / ... marks, so Upcoming can hide them (filled on the
    # next refresh, or from cached discographies by
    # tracker.backfill_secondary_types).
    rel_cols = {row["name"] for row in conn.execute("PRAGMA table_info(releases)")}
    if "secondary_types" not in rel_cols:
        conn.execute("ALTER TABLE releases ADD COLUMN secondary_types TEXT")
    # Similarity score from the suggesting site (tables created before it existed).
    sim_cols = {row["name"] for row in conn.execute("PRAGMA table_info(similar_artists)")}
    if sim_cols and "score" not in sim_cols:
        conn.execute("ALTER TABLE similar_artists ADD COLUMN score REAL")
    # Index created here (not in SCHEMA) so it runs after the column exists on
    # databases created before the column was added.
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_artists_ignored ON artists (ignored)"
    )
    # The suggestion ranking groups by lower(name); without this it sorts 20k+
    # rows through a temp B-tree on every Discover load.
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_similar_name_lower "
        "ON similar_artists (lower(name))"
    )

    # owned_albums gained 'source' in its primary key (so multiple libraries can
    # each own an album). Rebuild the table when it still has the old 2-col PK,
    # mapping the legacy 'scan' source to the new 'filesystem' library key.
    owned_cols = conn.execute("PRAGMA table_info(owned_albums)").fetchall()
    src_col = next((c for c in owned_cols if c["name"] == "source"), None)
    if src_col is not None and src_col["pk"] == 0:
        conn.executescript(
            """
            CREATE TABLE owned_albums_new (
                artist_id   INTEGER NOT NULL,
                album_key   TEXT NOT NULL,
                rg_mbid     TEXT,
                title       TEXT,
                source      TEXT NOT NULL DEFAULT 'filesystem',
                PRIMARY KEY (artist_id, album_key, source)
            );
            INSERT OR IGNORE INTO owned_albums_new
                (artist_id, album_key, rg_mbid, title, source)
                SELECT artist_id, album_key, rg_mbid, title,
                       CASE WHEN source = 'scan' THEN 'filesystem' ELSE source END
                FROM owned_albums;
            DROP TABLE owned_albums;
            ALTER TABLE owned_albums_new RENAME TO owned_albums;
            CREATE INDEX IF NOT EXISTS idx_owned_rg_mbid ON owned_albums (rg_mbid);
            """
        )
        # Seed per-source stats from the existing aggregate so track counts
        # survive the migration until the next scan recomputes them.
        conn.execute(
            "INSERT OR IGNORE INTO artist_library_stats (artist_id, source, track_count) "
            "SELECT id, 'filesystem', track_count FROM artists WHERE track_count > 0"
        )

    # Retrying a release-day reminder or grab that failed.
    have = {r["name"] for r in conn.execute("PRAGMA table_info(wishlist)")}
    for col, kind in (("attempts", "INTEGER NOT NULL DEFAULT 0"), ("next_attempt_at", "REAL"),
                      ("last_error", "TEXT"), ("sent_targets", "TEXT")):
        if col not in have:
            conn.execute(f"ALTER TABLE wishlist ADD COLUMN {col} {kind}")

    # Which full filesystem scan last saw a row; a completed one removes the
    # rest. After the owned_albums rebuild above, which would drop it.
    for table in ("owned_albums", "artist_library_stats"):
        have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if "scan_id" not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN scan_id INTEGER")

    # Until when a session that re-entered its password counts as confirmed.
    have = {r["name"] for r in conn.execute("PRAGMA table_info(sessions)")}
    if "confirmed_until" not in have:
        conn.execute("ALTER TABLE sessions ADD COLUMN confirmed_until REAL")

    _merge_app_address(conn)
    # Stored and validated, never read: the menu order decides the first page.
    conn.execute("DELETE FROM settings WHERE key = 'home_page'")
    _key_discover_history(conn)
    _feed_triggers(conn)


def _key_discover_history(conn):
    """Store each history row's artist and album, so "first seen" is read from
    an index rather than by parsing every row's JSON."""
    have = {r["name"] for r in conn.execute("PRAGMA table_info(discover_history)")}
    for col in ("artist_key", "album_key"):
        if col not in have:
            conn.execute(f"ALTER TABLE discover_history ADD COLUMN {col} TEXT")
    rows = conn.execute(
        "SELECT rowid AS id, payload FROM discover_history WHERE artist_key IS NULL").fetchall()
    for row in rows:
        try:
            item = json.loads(row["payload"])
            keys = _seen_keys(item)
        except (TypeError, ValueError, AttributeError):
            keys = ("", "")
        conn.execute(
            "UPDATE discover_history SET artist_key = ?, album_key = ? WHERE rowid = ?",
            (*keys, row["id"]))
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_discover_history_seen "
        "ON discover_history (artist_key, album_key, first_seen)")


def _seen_keys(item):
    return ((item.get("artist") or "").strip().lower(),
            (item.get("album") or "").strip().lower())


# (table, columns whose update matters or None, condition on the row or None)
_FEED_SOURCES = (
    ("artists", "name, sort_name, subscription, ignored, genres, track_count", None),
    ("artist_aliases", None, None),
    ("owned_albums", "artist_id, album_key, rg_mbid", None),
    ("wishlist", "artist, album", None),
    ("discover_ignores", None, None),
    ("heard_releases", "artist, album", None),
    ("similar_artists", None, None),
    ("discover_cache", None, None),
    ("discover_history", None, None),
    # The cached answers the feed reads: genres, critic scores, play counts.
    ("json_cache", None,
     "{row}.cache_key >= 'simartinfo:' AND {row}.cache_key < 'simartinfo;' "
     "OR {row}.cache_key = 'critics:metacritic' "
     "OR {row}.cache_key >= 'lbuser:top:' AND {row}.cache_key < 'lbuser:top;' "
     "OR {row}.cache_key >= 'lfuser:top:' AND {row}.cache_key < 'lfuser:top;'"),
)


def _feed_triggers(conn):
    """Count the changes the cached Discover feed depends on. Triggers, so no
    writer has to remember to say so."""
    for table, columns, condition in _FEED_SOURCES:
        for event, row in (("INSERT", "NEW"), ("UPDATE", "NEW"), ("DELETE", "OLD")):
            of = f" OF {columns}" if columns and event == "UPDATE" else ""
            when = f" WHEN {condition.format(row=row)}" if condition else ""
            conn.execute(
                f"CREATE TRIGGER IF NOT EXISTS feed_{table}_{event.lower()} "
                f"AFTER {event}{of} ON {table}{when} "
                "BEGIN UPDATE feed_generation SET n = n + 1; END")


def feed_generation():
    conn = get_connection()
    try:
        return conn.execute("SELECT n FROM feed_generation").fetchone()[0]
    finally:
        conn.close()


def discover_cache_stamps():
    """{source: (fetched_at, number of items)} without reading the items."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT source, fetched_at, CASE WHEN json_valid(payload) "
            "THEN json_array_length(payload) END AS n FROM discover_cache").fetchall()
    finally:
        conn.close()
    return {r["source"]: (None, 0) if r["n"] is None else (r["fetched_at"], r["n"])
            for r in rows}


def _merge_app_address(conn):
    """Notifications had its own "app_base_url" for what "base_url" holds."""
    old = conn.execute("SELECT value FROM settings WHERE key = 'app_base_url'").fetchone()
    if old is None:
        return
    if (old["value"] or "").strip():
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('base_url', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value "
            "WHERE TRIM(COALESCE(settings.value, '')) = ''",
            (old["value"].strip(),))
    conn.execute("DELETE FROM settings WHERE key = 'app_base_url'")


# The discovery sources that exist, so cached rows from any other can go.
_DISCOVERY_SOURCES = ("lastfm", "metacritic", "aoty", "iing", "allmusic", "listenbrainz",
                      "librarynew", "kexp", "hypem", "anydecentmusic", "pitchfork",
                      "stereogum", "consequence", "paste", "nme", "diy", "thequietus",
                      "brooklynvegan")


def _remove_trackers(conn):
    """Clear out what the torrent trackers and torrent clients left behind.

    Once, guarded by a flag: their settings (API keys and passwords among
    them), the albums a tracker's snatch list marked as owned, their cached
    answers and the similar artists they suggested. Settings are matched by
    what still exists rather than by name: a plugin setting that isn't in
    DEFAULT_SETTINGS belonged to a plugin that's gone.
    """
    done = conn.execute(
        "SELECT value FROM settings WHERE key = 'trackers_removed'").fetchone()
    if done:
        return
    for (key,) in conn.execute("SELECT key FROM settings").fetchall():
        gone_plugin = key.startswith(("torrent_", "downloader_")) or (
            key.startswith(("metadata_", "discover_")) and key.endswith("_enabled"))
        if (gone_plugin or "snatched" in key) and key not in DEFAULT_SETTINGS:
            conn.execute("DELETE FROM settings WHERE key = ?", (key,))
    # The profile lost its cutoff and media ladder, grabbing its upgrade mode
    # and duplicate protection its snatch check.
    for key in ("quality_cutoff", "media_order", "media_strict", "autograb_upgrade",
                "skip_snatched", "collapse_snatched_torrents",
                "metadata_priority_album_details", "metadata_priority_album_credits"):
        conn.execute("DELETE FROM settings WHERE key = ?", (key,))
    # Deezer joined the top-tracks order: move installs still on the old default.
    conn.execute(
        "UPDATE settings SET value = 'listenbrainz,deezer,lastfm' "
        "WHERE key = 'metadata_priority_top_tracks' AND value = 'listenbrainz,lastfm'")
    # The client order named torrent clients; with one client left there's
    # nothing to order, and an empty list means "as registered".
    conn.execute("UPDATE settings SET value = '' WHERE key = 'downloader_priority'")
    # The torrent-sent notification is now "grab sent"; keep each service's choice.
    for row in conn.execute(
            "SELECT key, value FROM settings WHERE key LIKE '%\\_torrent\\_sent' "
            "ESCAPE '\\'").fetchall():
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                     (row["key"][:-len("torrent_sent")] + "grab_sent", row["value"]))
        conn.execute("DELETE FROM settings WHERE key = ?", (row["key"],))
    # Albums owned only because a tracker said they'd been snatched.
    conn.execute("DELETE FROM owned_albums WHERE source LIKE '%\\_snatched' ESCAPE '\\'")
    conn.execute(
        "DELETE FROM artist_library_stats WHERE source LIKE '%\\_snatched' ESCAPE '\\'")
    conn.execute(
        "UPDATE artists SET track_count = (SELECT COALESCE(SUM(track_count), 0) "
        "FROM artist_library_stats s WHERE s.artist_id = artists.id)")
    # Cached tracker answers (all under the "gz" prefix) and any Discover
    # source that no longer exists.
    conn.execute("DELETE FROM json_cache WHERE " + PREFIX_WHERE, prefix_range("gz"))
    marks = ",".join("?" for _ in _DISCOVERY_SOURCES)
    for table in ("discover_cache", "discover_history"):
        conn.execute(f"DELETE FROM {table} WHERE source NOT IN ({marks})",
                     _DISCOVERY_SOURCES)
    # Similar artists only Last.fm suggested stay; the trackers' go.
    conn.execute("DELETE FROM similar_artists WHERE COALESCE(site, '') <> 'Last.fm'")
    conn.execute("DELETE FROM settings WHERE key = 'library_gaps_built_at'")
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('trackers_removed', '1')")


def clean_types(value):
    """Return an ordered, validated subset of the type options (may be empty)."""
    if isinstance(value, str):
        items = [v.strip().lower() for v in value.split(",")]
    else:
        items = [str(v).strip().lower() for v in (value or [])]
    return [t for t in MONITOR_TYPE_OPTIONS if t in items]


def remember_notified(conn, artist_id):
    """Call before deleting an artist's releases; the caller commits."""
    conn.execute(
        "INSERT OR IGNORE INTO notified_releases (artist_id, mbid) "
        "SELECT artist_id, mbid FROM releases WHERE artist_id = ? AND mbid IS NOT NULL "
        "AND (notified = 1 OR id IN "
        "(SELECT release_id FROM deliveries WHERE status = 'sent'))",
        (artist_id,),
    )


def monitored_types(stored):
    """Release types to watch, from an artist row's ``monitor_types``.

    NULL means the column was never set (an old row, an import) and takes the
    default. An empty string is a deliberate "monitor nothing" -- the artist
    page lets you untick everything -- and has to stay empty, or the next
    refresh quietly puts the releases back.
    """
    if stored is None:
        return set(clean_types(DEFAULT_SETTINGS["default_monitor_types"]))
    return {t for t in str(stored).split(",") if t}


def normalize_monitor_types(value):
    """Return a clean, ordered comma string from a list or comma string."""
    chosen = clean_types(value)
    # Never allow an empty selection -- fall back to the global default.
    if not chosen:
        chosen = [t for t in MONITOR_TYPE_OPTIONS
                  if t in DEFAULT_SETTINGS["default_monitor_types"].split(",")]
    return ",".join(chosen) or "album,ep"


# Database paths whose folder exists and whose file is already in WAL mode.
# WAL is stored in the file itself, so it needs setting once, not on every
# connection; the other pragmas below are per connection.
_prepared = set()


def get_connection():
    """Return a new connection with sensible pragmas and row factory."""
    path = DB_PATH
    first = path not in _prepared
    if first:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if first:
        conn.execute("PRAGMA journal_mode = WAL")
        _prepared.add(path)
    # WAL already gives durability across crashes; NORMAL skips the fsync per
    # commit, which is what makes a scan's thousands of small writes slow.
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def db_size_bytes():
    """Size of the database file plus its WAL, in bytes."""
    total = 0
    for suffix in ("", "-wal", "-shm"):
        try:
            total += os.path.getsize(DB_PATH + suffix)
        except OSError:
            pass
    return total


def free_page_ratio():
    """Share of the database file that is unused pages (0.0 - 1.0)."""
    conn = get_connection()
    try:
        pages = conn.execute("PRAGMA page_count").fetchone()[0] or 0
        free = conn.execute("PRAGMA freelist_count").fetchone()[0] or 0
    finally:
        conn.close()
    return (free / pages) if pages else 0.0


def compact(min_free_ratio=0.0):
    """Checkpoint the WAL and VACUUM. Returns bytes freed (0 when skipped).

    Deleting cached discographies and artwork rows leaves the space inside the
    file: after a big purge most of a 100MB database can be free pages, which
    every backup and page-cache read then carries around. *min_free_ratio*
    skips the VACUUM unless at least that share of the file is free.
    """
    before = db_size_bytes()
    if min_free_ratio and free_page_ratio() < min_free_ratio:
        return {"freed_bytes": 0, "size_bytes": before, "vacuumed": False}
    with _write_lock:
        conn = get_connection()
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.execute("VACUUM")
            # VACUUM rewrites the whole file through the WAL, so without a
            # second checkpoint the space shows up as a ~50MB WAL instead.
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            conn.close()
    after = db_size_bytes()
    return {"freed_bytes": max(0, before - after), "size_bytes": after, "vacuumed": True}


def _mark_existing_install(conn):
    """A database from before the setup wizard counts as already set up.

    Decided once, the first time this version opens it: one with artists or
    an access token in it is someone's working install, which must not be
    sent through first-run setup (or locked) by an upgrade.
    """
    if conn.execute("SELECT 1 FROM settings WHERE key = 'setup_complete'").fetchone():
        return
    existing = conn.execute("SELECT 1 FROM artists LIMIT 1").fetchone() or conn.execute(
        "SELECT 1 FROM settings WHERE key = 'auth_token' AND value != ''").fetchone()
    conn.execute("INSERT INTO settings (key, value) VALUES ('setup_complete', ?)",
                 ("true" if existing else "",))


def init_db():
    conn = get_connection()
    try:
        conn.executescript(SCHEMA)
        _migrate(conn)
        _seed_history_from_cache(conn)
        _mark_existing_install(conn)
        from . import auth
        auth.migrate_legacy_token(conn)
        # Seed any missing default settings without clobbering existing values.
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )
        conn.commit()
    finally:
        conn.close()
    invalidate_settings_cache()


# --- settings helpers -------------------------------------------------------

# Settings are read constantly (a single request can ask for a dozen of them,
# each of which used to mean opening a connection), change rarely, and the app
# runs as one process -- so the table is mirrored in memory and dropped whenever
# something writes to it.
_settings_cache = None
# Bumped by every invalidate, so a load that started before one isn't kept.
_settings_generation = 0
_settings_lock = threading.Lock()


def _load_settings():
    global _settings_cache
    with _settings_lock:
        if _settings_cache is not None:
            return _settings_cache
        generation = _settings_generation
    conn = get_connection()
    try:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    finally:
        conn.close()
    values = dict(DEFAULT_SETTINGS)
    values.update({r["key"]: r["value"] for r in rows})
    with _settings_lock:
        if generation == _settings_generation:
            _settings_cache = values
    return values


def invalidate_settings_cache():
    """Forget the cached settings (call after any write to the table)."""
    global _settings_cache, _settings_generation
    with _settings_lock:
        _settings_cache = None
        _settings_generation += 1


def get_setting(key, default=None):
    values = _load_settings()
    if key in values:
        return values[key]
    return DEFAULT_SETTINGS.get(key, default)


def get_all_settings():
    return dict(_load_settings())


def set_setting(key, value):
    set_settings({key: value})


def set_settings(values):
    """Write several settings in one transaction."""
    if not values:
        return
    with _write_lock:
        conn = get_connection()
        try:
            conn.executemany(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                list(values.items()),
            )
            conn.commit()
        finally:
            conn.close()
    invalidate_settings_cache()


# --- discover cache ---------------------------------------------------------

def get_discover_cache(source):
    """Return (fetched_at, items) for a source, or (None, []) if absent/corrupt."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT fetched_at, payload FROM discover_cache WHERE source = ?",
            (source,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None, []
    try:
        items = json.loads(row["payload"])
    except (TypeError, ValueError):
        return None, []
    return row["fetched_at"], items


def _history_key(item):
    """Stable identity for a discover item: its release-group MBID, else artist|album."""
    mbid = (item.get("mbid") or "").strip()
    if mbid:
        return mbid
    artist = (item.get("artist") or "").strip().lower()
    album = (item.get("album") or "").strip().lower()
    return f"{artist}|{album}" if (artist or album) else None


def set_discover_cache(source, items):
    """Store a source's scrape result, stamped with the current time.

    Also folds every item into discover_history (keeping first_seen) so past
    releases survive after they fall out of the live scrape -- see
    get_discover_history.
    """
    payload = json.dumps(items)
    now = time.time()
    with _write_lock:
        conn = get_connection()
        try:
            conn.execute(
                "INSERT INTO discover_cache (source, fetched_at, payload) "
                "VALUES (?, ?, ?) ON CONFLICT(source) DO UPDATE SET "
                "fetched_at = excluded.fetched_at, payload = excluded.payload",
                (source, now, payload),
            )
            for it in items or []:
                key = _history_key(it)
                if not key:
                    continue
                conn.execute(
                    "INSERT INTO discover_history "
                    "(source, item_key, release_date, first_seen, last_seen, payload, "
                    "artist_key, album_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(source, item_key) DO UPDATE SET "
                    "release_date = excluded.release_date, "
                    "last_seen = excluded.last_seen, payload = excluded.payload, "
                    "artist_key = excluded.artist_key, album_key = excluded.album_key",
                    (source, key, it.get("normalized_date"), now, now, json.dumps(it),
                     *_seen_keys(it)),
                )
            conn.commit()
        finally:
            conn.close()


def _seed_history_from_cache(conn):
    """Fold the current discover_cache into discover_history (idempotent).

    Runs at startup so releases already cached before this feature existed are
    retained going forward, instead of only items seen by future scrapes.
    """
    rows = conn.execute("SELECT source, fetched_at, payload FROM discover_cache").fetchall()
    for row in rows:
        try:
            items = json.loads(row["payload"])
        except (TypeError, ValueError):
            continue
        ts = row["fetched_at"]
        for it in items or []:
            key = _history_key(it)
            if not key:
                continue
            conn.execute(
                "INSERT INTO discover_history "
                "(source, item_key, release_date, first_seen, last_seen, payload, "
                "artist_key, album_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(source, item_key) DO UPDATE SET "
                "release_date = excluded.release_date, payload = excluded.payload",
                (row["source"], key, it.get("normalized_date"), ts, ts, json.dumps(it),
                 *_seen_keys(it)),
            )


def record_similar_artists(source_artist, entries, site):
    """Remember that *source_artist*'s page suggested *entries* (upsert)."""
    source_artist = (source_artist or "").strip()
    if not source_artist or not entries:
        return
    with _write_lock:
        conn = get_connection()
        try:
            for e in entries:
                name = (e.get("name") or "").strip()
                if (not name or name.lower() == source_artist.lower()
                        or is_non_artist(name)):
                    continue
                conn.execute(
                    "INSERT INTO similar_artists (source_artist, name, url, site, score) "
                    "VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(source_artist, name) DO UPDATE SET "
                    "url = excluded.url, site = excluded.site, "
                    "score = excluded.score, updated_at = datetime('now')",
                    (source_artist, name, e.get("url"), site, e.get("score")),
                )
            conn.commit()
        finally:
            conn.close()


# The library artist a suggestion names, by their own name or a merged one.
_SIMILAR_ARTIST_JOIN = (
    "LEFT JOIN artists a ON a.id = COALESCE("
    "(SELECT id FROM artists WHERE sort_name = lower(s.name)), "
    "(SELECT artist_id FROM artist_aliases WHERE sort_name = lower(s.name)))"
)

# SQL fragment: genre tags for a suggested artist, preferring the ones stored on
# their library row (permanent) over the weekly 'simartinfo:' lookup cache.
_SIMILAR_GENRES_SQL = (
    "COALESCE(NULLIF(a.genres, ''), "
    "(SELECT json_extract(jc.payload, '$.genres') FROM json_cache jc "
    " WHERE jc.cache_key = 'simartinfo:' || lower(s.name)))"
)


def parse_genres(value):
    """Genre list from either storage shape: a JSON array or a comma string."""
    if not value:
        return []
    text = value.strip()
    if text.startswith("["):
        try:
            items = json.loads(text)
        except ValueError:
            items = []
    else:
        items = text.split(",")
    return [str(g).strip() for g in items if str(g).strip()]


def similar_artist_rankings():
    """Suggested artists ranked by how many of your artists they're similar to.

    Owned artists (any tracks in the library) are excluded -- the point of the
    list is "similar to a lot of what you have, but you have nothing by them".
    Each row carries whatever genre tags are known for that artist, so the
    Discover list can filter on them without a request per row.
    """
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT s.name, COUNT(*) AS n, MAX(s.url) AS url, MAX(s.site) AS site, "
            "GROUP_CONCAT(s.source_artist, '') AS sources, "
            "COALESCE(SUM(s.score), 0) AS total_score, "
            "a.id AS artist_id, COALESCE(a.track_count, 0) AS track_count, "
            "COALESCE(a.subscription, 'none') AS subscription, "
            f"{_SIMILAR_GENRES_SQL} AS genres "
            "FROM similar_artists s "
            f"{_SIMILAR_ARTIST_JOIN} "
            "GROUP BY lower(s.name) "
            "HAVING COALESCE(a.track_count, 0) = 0 "
            "ORDER BY n DESC, total_score DESC, s.name COLLATE NOCASE"
        ).fetchall()
    finally:
        conn.close()
    return [{
        "name": r["name"],
        "count": r["n"],
        "url": r["url"],
        "site": r["site"],
        "artist_id": r["artist_id"],
        "subscription": r["subscription"],
        "genres": parse_genres(r["genres"]),
        "sources": sorted((r["sources"] or "").split("")),
    } for r in rows]


def similar_artists_missing_genres(limit=None):
    """Suggested artists with no genre tags yet, best-ranked first.

    Drives the bulk genre lookup: same ranking and exclusions as
    similar_artist_rankings, minus everyone whose tags are already known.
    """
    conn = get_connection()
    try:
        sql = (
            "SELECT s.name AS name, COUNT(*) AS n "
            "FROM similar_artists s "
            f"{_SIMILAR_ARTIST_JOIN} "
            "GROUP BY lower(s.name) "
            "HAVING COALESCE(a.track_count, 0) = 0 "
            f"   AND COALESCE({_SIMILAR_GENRES_SQL}, '[]') IN ('', '[]') "
            "ORDER BY n DESC, COALESCE(SUM(s.score), 0) DESC, s.name COLLATE NOCASE"
        )
        params = []
        if limit:
            sql += " LIMIT ?"
            params.append(int(limit))
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()
    return [r["name"] for r in rows]


def similar_genre_coverage():
    """(with_genres, total) counts over the suggestion ranking."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS total, "
            "SUM(CASE WHEN g IS NULL OR g IN ('', '[]') THEN 0 ELSE 1 END) AS known "
            "FROM (SELECT " + _SIMILAR_GENRES_SQL + " AS g "
            "      FROM similar_artists s "
            f"      {_SIMILAR_ARTIST_JOIN} "
            "      GROUP BY lower(s.name) "
            "      HAVING COALESCE(a.track_count, 0) = 0)"
        ).fetchone()
    finally:
        conn.close()
    return int(row["known"] or 0), int(row["total"] or 0)


def fill_artist_genres(name, genres):
    """Store *genres* on an existing artist row that has none (no-op otherwise)."""
    if not name or not genres:
        return
    value = ",".join(g for g in genres if g)
    if not value:
        return
    with _write_lock:
        conn = get_connection()
        try:
            conn.execute(
                "UPDATE artists SET genres = ? WHERE sort_name = ? "
                "AND COALESCE(genres, '') = ''",
                (value, name.lower()),
            )
            conn.commit()
        finally:
            conn.close()


# --- heard releases ---------------------------------------------------------

def _heard_key(artist, album):
    return (artist or "").strip().lower(), (album or "").strip().lower()


def mark_heard(artist, album=None, heard=True):
    """Record (or with heard=False, forget) that a release has been listened to."""
    a, b = _heard_key(artist, album)
    if not a:
        return False
    with _write_lock:
        conn = get_connection()
        try:
            if heard:
                conn.execute(
                    "INSERT INTO heard_releases (artist, album, heard_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(artist, album) DO UPDATE SET heard_at = excluded.heard_at",
                    (a, b, time.time()),
                )
            else:
                conn.execute("DELETE FROM heard_releases WHERE artist = ? AND album = ?", (a, b))
            conn.commit()
        finally:
            conn.close()
    return True


def heard_set():
    """{(artist, album)} of every release listened to, lowercased."""
    conn = get_connection()
    try:
        rows = conn.execute("SELECT artist, album FROM heard_releases").fetchall()
    finally:
        conn.close()
    return {(r["artist"], r["album"]) for r in rows}


# --- wishlist (saved for later) ----------------------------------------------

def _wishlist_row(r):
    return {k: r[k] for k in r.keys()}


def list_wishlist():
    """Every saved release, soonest release first (undated last)."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM wishlist ORDER BY COALESCE(release_date, '9999'), "
            "artist COLLATE NOCASE"
        ).fetchall()
    finally:
        conn.close()
    return [_wishlist_row(r) for r in rows]


def add_wishlist(artist, album, mbid=None, release_date=None, image=None):
    """Save a release for later. Returns the row (the existing one if saved)."""
    artist = (artist or "").strip()
    album = (album or "").strip()
    if not artist or not album:
        return None
    now = time.time()
    release_date = (release_date or "").strip()[:10] or None
    # Already out when saved: there's no release day left to announce.
    notified = now if dates.is_out(release_date, date.today()) else None
    with _write_lock:
        conn = get_connection()
        try:
            conn.execute(
                "INSERT OR IGNORE INTO wishlist (artist, album, mbid, release_date, "
                "image, added_at, notified_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (artist, album, mbid or None, release_date, image or None, now, notified),
            )
            conn.commit()
            row = conn.execute(
                "SELECT * FROM wishlist WHERE artist = ? COLLATE NOCASE "
                "AND album = ? COLLATE NOCASE", (artist, album),
            ).fetchone()
        finally:
            conn.close()
    return _wishlist_row(row) if row else None


def remove_wishlist(item_id=None, artist=None, album=None):
    """Forget a saved release, by id or by artist + album."""
    with _write_lock:
        conn = get_connection()
        try:
            if item_id is not None:
                cur = conn.execute("DELETE FROM wishlist WHERE id = ?", (item_id,))
            else:
                cur = conn.execute(
                    "DELETE FROM wishlist WHERE artist = ? COLLATE NOCASE "
                    "AND album = ? COLLATE NOCASE", ((artist or "").strip(), (album or "").strip()),
                )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def wishlist_keys():
    """{(artist, album)} of every saved release, lowercased."""
    conn = get_connection()
    try:
        rows = conn.execute("SELECT artist, album FROM wishlist").fetchall()
    finally:
        conn.close()
    return {(r["artist"].lower(), r["album"].lower()) for r in rows}


def wishlist_due(today, now, max_attempts):
    """Saved releases out on or before *today* (ISO) with something left to do:
    not yet announced, or a failed try whose next turn has come by *now*."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM wishlist WHERE (notified_at IS NULL OR next_attempt_at IS NOT NULL) "
            "AND attempts < ? AND (next_attempt_at IS NULL OR next_attempt_at <= ?) "
            "AND release_date IS NOT NULL AND release_date <= ?",
            (max_attempts, now, today),
        ).fetchall()
    finally:
        conn.close()
    # The string comparison lets '2027-03' through from 1 March on.
    day = date.fromisoformat(today)
    return [_wishlist_row(r) for r in rows if dates.is_out(r["release_date"], day)]


def mark_wishlist(item_id, **stamps):
    """Set notified_at / grabbed_at on a saved release (now)."""
    cols = [c for c in ("notified_at", "grabbed_at") if stamps.get(c)]
    if not cols:
        return
    with _write_lock:
        conn = get_connection()
        try:
            conn.execute(
                f"UPDATE wishlist SET {', '.join(c + ' = ?' for c in cols)} WHERE id = ?",
                [time.time()] * len(cols) + [item_id],
            )
            conn.commit()
        finally:
            conn.close()


def set_wishlist_retry(item_id, attempts, next_attempt_at, last_error, sent_targets):
    """Store how far a saved release's reminder and grab have got."""
    with _write_lock:
        conn = get_connection()
        try:
            conn.execute(
                "UPDATE wishlist SET attempts = ?, next_attempt_at = ?, last_error = ?, "
                "sent_targets = ? WHERE id = ?",
                (attempts, next_attempt_at, last_error,
                 json.dumps(sent_targets) if sent_targets else None, item_id),
            )
            conn.commit()
        finally:
            conn.close()


def discover_first_seen():
    """{(artist, album)} lowercased -> when any source first listed it."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT artist_key AS a, album_key AS b, MIN(first_seen) AS t "
            "FROM discover_history GROUP BY artist_key, album_key"
        ).fetchall()
    finally:
        conn.close()
    return {(r["a"] or "", r["b"] or ""): r["t"] for r in rows}


def add_discover_ignore(artist, album=None):
    """Hide *artist* (or just *artist*'s *album*) from the Discover page."""
    artist = (artist or "").strip()
    album = (album or "").strip()
    if not artist:
        return None
    with _write_lock:
        conn = get_connection()
        try:
            conn.execute(
                "INSERT OR IGNORE INTO discover_ignores (artist, album) VALUES (?, ?)",
                (artist, album),
            )
            conn.commit()
        finally:
            conn.close()
    return {"artist": artist, "album": album or None}


def remove_discover_ignore(ignore_id):
    with _write_lock:
        conn = get_connection()
        try:
            cur = conn.execute("DELETE FROM discover_ignores WHERE id = ?", (ignore_id,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def list_discover_ignores():
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, artist, album, created_at FROM discover_ignores "
            "ORDER BY artist COLLATE NOCASE, album COLLATE NOCASE"
        ).fetchall()
    finally:
        conn.close()
    return [{"id": r["id"], "artist": r["artist"], "album": r["album"] or None,
             "created_at": r["created_at"]} for r in rows]


def discover_ignore_sets():
    """Lowercased match sets: (ignored artist names, ignored (artist, album) pairs)."""
    artists = set()
    albums = set()
    for row in list_discover_ignores():
        a = row["artist"].lower()
        if row["album"]:
            albums.add((a, row["album"].lower()))
        else:
            artists.add(a)
    return artists, albums


def get_discover_history(sources, since_iso):
    """Stored history items for *sources* with a known release_date >= since_iso.

    Each returned item carries its `source` key. Undated rows are skipped (they
    can't be placed on the timeline; the live scrape still surfaces current ones).
    """
    if not sources:
        return []
    conn = get_connection()
    try:
        placeholders = ",".join("?" for _ in sources)
        rows = conn.execute(
            f"SELECT source, payload FROM discover_history "
            f"WHERE source IN ({placeholders}) "
            f"AND release_date IS NOT NULL AND release_date >= ?",
            [*sources, since_iso],
        ).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        try:
            item = json.loads(r["payload"])
        except (TypeError, ValueError):
            continue
        item["source"] = r["source"]
        out.append(item)
    return out


# --- how long stored answers stay usable ------------------------------------

class _FromSettings:
    """Sentinel for "whatever the settings say", resolved when the call runs."""

    def __repr__(self):  # pragma: no cover - debugging aid
        return "FROM_SETTINGS"


FROM_SETTINGS = _FromSettings()

# kind -> (setting, unit in seconds, default in those units). A value of 0
# means no expiry at all: the stored answer is served however old it is.
_CACHE_AGE_SETTINGS = {
    "hit": ("store_keep_days", 86400, 0),
    "miss": ("store_miss_days", 86400, 7),
    "marker": ("store_marker_days", 86400, 30),
    "scrobble": ("store_scrobble_hours", 3600, 6),
}


def cache_max_age(kind):
    """Seconds a stored answer of this kind stays usable; None = forever."""
    key, unit, default = _CACHE_AGE_SETTINGS[kind]
    raw = get_setting(key)
    try:
        value = float(raw) if raw not in (None, "") else default
    except (TypeError, ValueError):
        value = default
    return None if value <= 0 else value * unit


def resolve_max_age(max_age, kind):
    """Turn the FROM_SETTINGS sentinel into seconds (None means forever)."""
    return cache_max_age(kind) if max_age is FROM_SETTINGS else max_age


# --- owned albums -----------------------------------------------------------

def owned_album_key(title):
    """Normalized match key for an album title."""
    return (title or "").strip().lower()


# Words one side of a match carries and the other doesn't: MusicBrainz names a
# release group "Young Heartache EP" while a library tags the same record
# "Young Heartache", and neither is wrong.
_RELEASE_SUFFIXES = (
    "ep", "lp", "single", "deluxe", "deluxeedition", "deluxeversion",
    "remaster", "remastered", "remasteredversion", "reissue", "edition",
    "expandededition", "anniversaryedition", "specialedition", "bonustracks",
    "explicit", "originalmotionpicturesoundtrack",
)

# Never strip a title down past this: "EP" is a suffix on "Young Heartache EP"
# and the whole name of the record called "EP".
_MIN_ALT_KEY = 4


def owned_album_alt_key(title):
    """Looser album key: punctuation, spacing and trailing release words gone.

    Used only to widen an ownership match, never to write a row, so the worst a
    collision does is call a release owned when a near-identically named one is.
    """
    key = match_key(title)
    trimmed = True
    while trimmed and key:
        trimmed = False
        for word in _RELEASE_SUFFIXES:
            if key.endswith(word) and len(key) - len(word) >= _MIN_ALT_KEY:
                key = key[: -len(word)]
                trimmed = True
    return key


# Curly quotes, dashes and the like differ between MusicBrainz, Last.fm and
# file tags for the same release, and the same artist shows up three ways
# ("Bonnie 'Prince' Billy" / "Bonnie “Prince” Billy" / "Bonnie Prince
# Billy"). This key ignores everything that isn't a letter or a digit, which is
# strict enough to match those and loose enough not to merge real differences.
# Names that aren't an artist: a compilation credit, or a placeholder a tagger
# wrote. They arrive from library scans and from MusicBrainz, and tracking them
# means a release feed full of records nobody made. Matched on the normalised
# key, so a real band called Various Production is untouched.
NON_ARTIST_KEYS = {
    "variousartists", "variousartist", "various", "va", "variousarists",
    "unknownartist", "unknown", "noartist", "soundtrack", "originalsoundtrack",
    "ost", "compilation", "variouscomposers",
}


def is_non_artist(name):
    """True when *name* is a compilation credit rather than an artist."""
    return match_key(name) in NON_ARTIST_KEYS


def _telling_mark(ch, letter):
    """Is this combining mark part of the spelling, not an optional accent?

    Accents and the Cyrillic two dots (\u0451) are left out as often as written.
    Japanese voicing marks, the breve of \u0439 and South-East Asian vowel signs
    make another letter, so a title without them is another title.
    """
    if ch == "\u0306":
        return "\u0400" <= letter <= "\u04ff"
    if ch == "\u0308":
        return letter == "\u0456"  # Ukrainian \u0457
    return (ch in "\u3099\u309a" or "\u0900" <= ch <= "\u109f"
            or "\u1780" <= ch <= "\u17d3")


def match_key(text):
    """Aggressively normalized key for comparing artist or album names."""
    out, letter = [], ""
    for ch in unicodedata.normalize("NFKD", (text or "").casefold()):
        if ch.isalnum():
            letter = ch
            out.append(ch)
        elif unicodedata.category(ch).startswith("M") and _telling_mark(ch, letter):
            out.append(ch)
    return "".join(out)


def mark_owned(conn, artist_id, title, rg_mbid=None, source="filesystem",
               fmt=None, tracks=None, tracks_at_least=False):
    """Upsert an owned album on an open connection (caller holds the write lock).

    Each (library) *source* keeps its own row, so an album owned by more than one
    source -- a filesystem copy and a Subsonic server, say, or a manual mark --
    coexists. "Owned" means any row exists (see get_owned).

    *tracks* is how many of the album's tracks the source holds. A scan that
    only saw part of the album (a quick scan of the new files) passes
    *tracks_at_least*, so it can raise the count but never lower it.
    """
    key = owned_album_key(title)
    if not key:
        return
    tracks = int(tracks) if tracks else None
    if tracks_at_least:
        track_expr = ("MAX(COALESCE(owned_albums.track_count, 0), "
                      "COALESCE(excluded.track_count, 0))")
    else:
        track_expr = "COALESCE(excluded.track_count, owned_albums.track_count)"
    conn.execute(
        "INSERT INTO owned_albums (artist_id, album_key, rg_mbid, title, source, "
        "format, track_count) VALUES (?, ?, ?, ?, ?, ?, ?) "
        "ON CONFLICT(artist_id, album_key, source) DO UPDATE SET "
        "rg_mbid = COALESCE(excluded.rg_mbid, owned_albums.rg_mbid), "
        "title = excluded.title, "
        "format = COALESCE(excluded.format, owned_albums.format), "
        f"track_count = {track_expr}",
        (artist_id, key, rg_mbid, title, source, fmt, tracks),
    )


def set_library_stat(conn, artist_id, source, track_count, *, increment=False):
    """Upsert a per-source track count (open connection, caller holds the lock)."""
    expr = "artist_library_stats.track_count + excluded.track_count" if increment else "excluded.track_count"
    conn.execute(
        "INSERT INTO artist_library_stats (artist_id, source, track_count, last_scanned) "
        "VALUES (?, ?, ?, ?) ON CONFLICT(artist_id, source) DO UPDATE SET "
        f"track_count = {expr}, last_scanned = excluded.last_scanned",
        (artist_id, source, int(track_count or 0), time.time()),
    )


def recompute_track_count(conn, artist_id):
    """Set artists.track_count to the sum of its per-source library counts."""
    row = conn.execute(
        "SELECT COALESCE(SUM(track_count), 0) AS t FROM artist_library_stats "
        "WHERE artist_id = ?",
        (artist_id,),
    ).fetchone()
    conn.execute(
        "UPDATE artists SET track_count = ? WHERE id = ?", (row["t"], artist_id)
    )


def find_artist_id(conn, name):
    """The id of the artist going by *name*, merged spellings included, or None."""
    sort_name = (name or "").strip().lower()
    row = conn.execute(
        "SELECT id FROM artists WHERE sort_name = ?", (sort_name,)
    ).fetchone() or conn.execute(
        "SELECT artist_id AS id FROM artist_aliases WHERE sort_name = ?", (sort_name,)
    ).fetchone()
    return row["id"] if row else None


def artists_by_name(conn, names, columns):
    """{lowercased name: row of *columns*} for the *names* that mean an artist,
    merged spellings included (an artist with the name itself wins)."""
    names = list(names)
    if not names:
        return {}
    marks = ",".join("?" for _ in names)
    wanted = ", ".join(f"a.{c}" for c in columns.split(", "))
    found = {r["by_name"]: r for r in conn.execute(
        f"SELECT al.sort_name AS by_name, {wanted} FROM artist_aliases al "
        f"JOIN artists a ON a.id = al.artist_id WHERE al.sort_name IN ({marks})", names)}
    found.update({r["by_name"]: r for r in conn.execute(
        f"SELECT a.sort_name AS by_name, {wanted} FROM artists a "
        f"WHERE a.sort_name IN ({marks})", names)})
    return found


def artist_sort_names(conn, artist_id):
    """Every lowercased name that means this artist, their own first."""
    return [r["sort_name"] for r in conn.execute(
        "SELECT sort_name FROM artists WHERE id = ? "
        "UNION ALL SELECT sort_name FROM artist_aliases WHERE artist_id = ? "
        # An artist with the name itself wins over an alias.
        "AND sort_name NOT IN (SELECT sort_name FROM artists)",
        (artist_id, artist_id))]


def add_albums(into, albums):
    """Fold *albums* into {album_key: album}, adding up the tracks of one record
    held under two spellings of an artist."""
    for alb in albums:
        key = owned_album_key(alb.get("title"))
        if not key:
            continue
        have = into.get(key)
        if have is None:
            into[key] = dict(alb)
            continue
        have["tracks"] = (have.get("tracks") or 0) + (alb.get("tracks") or 0) or None
        for field in ("rg_mbid", "format"):
            have[field] = have.get(field) or alb.get(field)


# Columns a merge fills on the kept artist when it has nothing there.
_MERGE_FILL = ("mbid", "lastfm_url", "bio", "genres", "last_checked")
# Tables with an artist_id that a merge doesn't move row by row: gaps are a
# rebuilt cache, and the per-library track counts are added together.
_MERGE_SKIP = ("library_gaps", "artist_library_stats")


def merge_artists(target_id, source_ids, new_name=""):
    """Fold the *source_ids* artists into *target_id*, in one transaction.

    The target keeps its subscription, monitor types and ignore state; only its
    blank fields are filled from the sources. Each merged name is kept as an
    alias. Returns (artists merged, the target's name), or None with no target.
    """
    with _write_lock:
        conn = get_connection()
        try:
            def artist(aid):
                return conn.execute("SELECT * FROM artists WHERE id = ?", (aid,)).fetchone()

            if artist(target_id) is None:
                return None
            tables = [
                r["name"] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'")
                if r["name"] not in _MERGE_SKIP and any(
                    c["name"] == "artist_id"
                    for c in conn.execute(f"PRAGMA table_info({r['name']})"))
            ]
            merged = 0
            for sid in source_ids:
                source = artist(sid)
                if source is None or sid == target_id:
                    continue
                target = artist(target_id)
                for field in _MERGE_FILL:
                    if not target[field] and source[field]:
                        conn.execute(f"UPDATE artists SET {field} = ? WHERE id = ?",
                                     (source[field], target_id))
                if (not target["image_url"] and not target["image_locked"]
                        and source["image_url"]):
                    conn.execute(
                        "UPDATE artists SET image_url = ?, image_locked = ? WHERE id = ?",
                        (source["image_url"], source["image_locked"], target_id))
                for table in tables:
                    # OR IGNORE leaves what the target already has; it goes next.
                    conn.execute(f"UPDATE OR IGNORE {table} SET artist_id = ? "
                                 "WHERE artist_id = ?", (target_id, sid))
                    conn.execute(f"DELETE FROM {table} WHERE artist_id = ?", (sid,))
                for row in conn.execute(
                        "SELECT source, track_count FROM artist_library_stats "
                        "WHERE artist_id = ?", (sid,)).fetchall():
                    set_library_stat(conn, target_id, row["source"], row["track_count"],
                                     increment=True)
                for table in _MERGE_SKIP:
                    conn.execute(f"DELETE FROM {table} WHERE artist_id = ?", (sid,))
                for key in (f"exclusives:{sid}", f"exclusives:progress:{sid}",
                            f"artistart:{sid}"):
                    conn.execute("DELETE FROM json_cache WHERE cache_key = ?", (key,))
                conn.execute("DELETE FROM artists WHERE id = ?", (sid,))
                conn.execute(
                    "INSERT OR REPLACE INTO artist_aliases (sort_name, artist_id) "
                    "VALUES (?, ?)", (source["sort_name"], target_id))
                merged += 1

            if merged:
                recompute_track_count(conn, target_id)
                for key in (f"exclusives:{target_id}", f"exclusives:progress:{target_id}"):
                    conn.execute("DELETE FROM json_cache WHERE cache_key = ?", (key,))
            target = artist(target_id)
            if new_name and new_name != target["name"]:
                try:
                    conn.execute(
                        "UPDATE artists SET name = ?, sort_name = ? WHERE id = ?",
                        (new_name, new_name.lower(), target_id))
                except sqlite3.IntegrityError:
                    pass  # another artist has that name
                else:
                    # The old name is still what the files may say.
                    if target["sort_name"] != new_name.lower():
                        conn.execute(
                            "INSERT OR REPLACE INTO artist_aliases (sort_name, artist_id) "
                            "VALUES (?, ?)", (target["sort_name"], target_id))
                    conn.execute("DELETE FROM artist_aliases WHERE sort_name = ?",
                                 (new_name.lower(),))
            name = artist(target_id)["name"]
            conn.commit()
        finally:
            conn.close()
    invalidate_joint_credits()
    return merged, name


class EmptyScan(RuntimeError):
    """A full scan found no albums where there were some."""

    def __init__(self):
        super().__init__("The library answered with no albums, so nothing was changed.")


def replace_library_owned(source, records, *, full=True, allow_empty=False):
    """Apply a library scan for *source*. Returns the number of artists touched.

    *records* is a list of
    {name, mbid?, track_count?, albums: [{title, rg_mbid?, format?, tracks?}]}.
    With *full* (the default) this source's owned rows and stats are cleared first
    so removals on the remote side propagate; otherwise counts are incremented
    (used by a quick filesystem sync of just the newly added files).

    A full replace with no albums raises :class:`EmptyScan` if the source has
    some: a server rebuilding its library answers that way. Pass *allow_empty*
    when the user really is removing the library.
    """
    records = list(records)
    touched = set()
    cleared = set()
    with _write_lock:
        conn = get_connection()
        try:
            if full:
                found = any(
                    owned_album_key(alb.get("title"))
                    for rec in records
                    if not is_non_artist((rec.get("name") or "").strip())
                    for alb in rec.get("albums", [])
                )
                if not found and not allow_empty and conn.execute(
                        "SELECT 1 FROM owned_albums WHERE source = ? LIMIT 1",
                        (source,)).fetchone():
                    raise EmptyScan()
                # Artists about to lose this source need their totals redone too.
                cleared = {row["artist_id"] for row in conn.execute(
                    "SELECT artist_id FROM owned_albums WHERE source = ? "
                    "UNION SELECT artist_id FROM artist_library_stats WHERE source = ?",
                    (source, source))}
                conn.execute("DELETE FROM owned_albums WHERE source = ?", (source,))
                conn.execute("DELETE FROM artist_library_stats WHERE source = ?", (source,))
            found = {}  # artist_id -> track count and albums, across spellings
            for rec in records:
                name = (rec.get("name") or "").strip()
                # A compilation credit is not an artist, wherever it came from.
                if not name or is_non_artist(name):
                    continue
                sort_name = name.lower()
                artist_id = find_artist_id(conn, name)
                if artist_id is None:
                    cur = conn.execute(
                        "INSERT INTO artists (name, sort_name, mbid, track_count) "
                        "VALUES (?, ?, ?, 0)",
                        (name, sort_name, rec.get("mbid")),
                    )
                    artist_id = cur.lastrowid
                else:
                    # A merged spelling must not rename the artist it went into.
                    conn.execute(
                        "UPDATE artists SET name = CASE WHEN sort_name = ? THEN ? "
                        "ELSE name END, mbid = COALESCE(mbid, ?) WHERE id = ?",
                        (sort_name, name, rec.get("mbid"), artist_id),
                    )
                entry = found.setdefault(artist_id, {"count": 0, "albums": {}})
                entry["count"] += int(rec.get("track_count") or 0)
                add_albums(entry["albums"], rec.get("albums", []))
            for artist_id, entry in found.items():
                for alb in entry["albums"].values():
                    mark_owned(conn, artist_id, alb.get("title"), alb.get("rg_mbid"),
                               source=source, fmt=alb.get("format"),
                               tracks=alb.get("tracks"))
                set_library_stat(conn, artist_id, source, entry["count"], increment=not full)
                touched.add(artist_id)
            for artist_id in touched | cleared:
                recompute_track_count(conn, artist_id)
            conn.commit()
        finally:
            conn.close()
    invalidate_joint_credits()
    return len(touched)


def library_stats(source):
    """Aggregate stats for a library source: (last_scanned, artists, tracks)."""
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT MAX(last_scanned) AS last, COUNT(*) AS artists, "
            "COALESCE(SUM(track_count), 0) AS tracks "
            "FROM artist_library_stats WHERE source = ?",
            (source,),
        ).fetchone()
        albums = conn.execute(
            "SELECT COUNT(*) AS c FROM owned_albums WHERE source = ?", (source,)
        ).fetchone()["c"]
    finally:
        conn.close()
    return {
        "last_scanned": row["last"],
        "artists": row["artists"],
        "tracks": row["tracks"],
        "albums": albums,
    }


def set_owned(artist_id, title, owned, rg_mbid=None):
    """Manually mark/unmark an album as owned. Returns the new owned state."""
    set_owned_many(artist_id, [(title, rg_mbid)], owned)
    return bool(owned)


def set_owned_many(artist_id, albums, owned):
    """Mark/unmark several albums, each a (title, rg_mbid), in one transaction."""
    with _write_lock:
        conn = get_connection()
        try:
            for title, rg_mbid in albums:
                if owned:
                    mark_owned(conn, artist_id, title, rg_mbid, source="manual")
                else:
                    conn.execute(
                        "DELETE FROM owned_albums WHERE artist_id = ? AND album_key = ?",
                        (artist_id, owned_album_key(title)),
                    )
            conn.commit()
        finally:
            conn.close()


def artists_with_release(mbid):
    """Ids of the artists a release group is known to belong to: from the
    tracked releases and the Missing/incomplete table."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT artist_id FROM releases WHERE mbid = ? "
            "UNION SELECT artist_id FROM library_gaps WHERE mbid = ? "
            "AND artist_id IS NOT NULL",
            (mbid, mbid),
        ).fetchall()
    finally:
        conn.close()
    return [r["artist_id"] for r in rows]


def set_discography_counts(artist_id, albums, eps, singles):
    """Cache an artist's MusicBrainz discography counts by release type."""
    with _write_lock:
        conn = get_connection()
        try:
            conn.execute(
                "UPDATE artists SET disc_albums = ?, disc_eps = ?, disc_singles = ? "
                "WHERE id = ?",
                (albums, eps, singles, artist_id),
            )
            conn.commit()
        finally:
            conn.close()


def set_owned_counts(artist_id, albums, eps, singles):
    """Cache how many of each type the user owns (the owned subset of disc_*)."""
    with _write_lock:
        conn = get_connection()
        try:
            conn.execute(
                "UPDATE artists SET owned_albums = ?, owned_eps = ?, owned_singles = ? "
                "WHERE id = ?",
                (albums, eps, singles, artist_id),
            )
            conn.commit()
        finally:
            conn.close()


def get_owned(artist_id):
    """Return ({album_key, ...}, {rg_mbid, ...}) of owned albums for an artist."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT album_key, rg_mbid FROM owned_albums WHERE artist_id = ?",
            (artist_id,),
        ).fetchall()
    finally:
        conn.close()
    keys = {r["album_key"] for r in rows}
    mbids = {r["rg_mbid"] for r in rows if r["rg_mbid"]}
    return keys, mbids


def skipped_release_ids():
    """Release-group ids marked "not interested"."""
    conn = get_connection()
    try:
        return {r["rg_mbid"] for r in conn.execute("SELECT rg_mbid FROM release_skips")}
    finally:
        conn.close()


def set_release_skipped(rg_mbid, skipped):
    """Mark (or unmark) one release group as "not interested"."""
    with _write_lock:
        conn = get_connection()
        try:
            if skipped:
                conn.execute("INSERT OR IGNORE INTO release_skips (rg_mbid) VALUES (?)", (rg_mbid,))
            else:
                conn.execute("DELETE FROM release_skips WHERE rg_mbid = ?", (rg_mbid,))
            conn.commit()
        finally:
            conn.close()


def get_album_links(artist_id):
    """{(album_key, rg_mbid): linked} for one artist's manual matches."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT album_key, rg_mbid, linked FROM album_links WHERE artist_id = ?",
            (artist_id,),
        ).fetchall()
    finally:
        conn.close()
    return {(r["album_key"], r["rg_mbid"]): int(r["linked"]) for r in rows}


def all_album_links():
    """{artist_id: {(album_key, rg_mbid): linked}} in one query, for the sweep."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT artist_id, album_key, rg_mbid, linked FROM album_links"
        ).fetchall()
    finally:
        conn.close()
    out = {}
    for r in rows:
        out.setdefault(r["artist_id"], {})[(r["album_key"], r["rg_mbid"])] = int(r["linked"])
    return out


def set_album_link(artist_id, album_key, rg_mbid, linked):
    """Record (or clear, with *linked* None) a manual match for one pair."""
    with _write_lock:
        conn = get_connection()
        try:
            if linked is None:
                conn.execute(
                    "DELETE FROM album_links WHERE artist_id = ? AND album_key = ? "
                    "AND rg_mbid = ?", (artist_id, album_key, rg_mbid),
                )
            else:
                conn.execute(
                    "INSERT INTO album_links (artist_id, album_key, rg_mbid, linked) "
                    "VALUES (?, ?, ?, ?) ON CONFLICT(artist_id, album_key, rg_mbid) "
                    "DO UPDATE SET linked = excluded.linked",
                    (artist_id, album_key, rg_mbid, 1 if linked else 0),
                )
            conn.commit()
        finally:
            conn.close()


def alt_key_index(available):
    """{looser key: {library album keys}} -- built once per artist, not per release."""
    index = {}
    for key in available:
        alt = owned_album_alt_key(key)
        if alt:
            index.setdefault(alt, set()).add(key)
    return index


def owned_album_keys(links, available, item_mbid, title, alt_index=None):
    """Which library album keys count as this release group.

    *links* is one artist's {(album_key, rg_mbid): linked}, *available* the
    album keys the library actually has. A manual link wins outright; failing
    that the exact title matches, then the looser title (compared loose to
    loose, so "Young Heartache EP" finds "Young Heartache") -- and a pair the
    user has explicitly unlinked never matches at all.
    """
    if item_mbid:
        linked = {
            album_key for (album_key, rg), state in links.items()
            if rg == item_mbid and state and album_key in available
        }
        if linked:
            return linked
    candidates = set()
    exact = owned_album_key(title)
    if exact in available:
        candidates.add(exact)
    alt = owned_album_alt_key(title)
    if alt:
        index = alt_index if alt_index is not None else alt_key_index(available)
        candidates |= index.get(alt, set())
    if item_mbid:
        # The user said these two are not the same record.
        candidates = {k for k in candidates if links.get((k, item_mbid)) != 0}
    return candidates


# {folded act name: [ids of library artists whose joint credit names that act]}
# ("Aesop Rock × Blockhead" under both "aesop rock" and "blockhead"), rebuilt
# every few minutes: owned_index runs for every artist in a refresh.
_joint_cache = {"at": 0.0, "map": {}}
_JOINT_TTL = 300


def invalidate_joint_credits():
    """Forget the joint-credit map: the library or an artist's name changed
    (a scan, a merge, an album marked owned), so rebuild it on next use."""
    _joint_cache["at"] = 0.0


def _fold_act(text):
    from . import names  # names has no app imports; kept local all the same
    return " ".join(names.tokens(text or "")) or (text or "").strip().lower()


def _joint_credit_ids(artist_name):
    from . import names
    now = time.time()
    if now - _joint_cache["at"] > _JOINT_TTL:
        conn = get_connection()
        try:
            held = conn.execute(
                "SELECT DISTINCT a.id, a.name FROM artists a "
                "JOIN owned_albums o ON o.artist_id = a.id"
            ).fetchall()
        finally:
            conn.close()
        joint = {}
        for r in held:
            for part in names.split_credit(r["name"]):
                joint.setdefault(_fold_act(part), []).append(r["id"])
        _joint_cache.update(at=now, map=joint)
    return _joint_cache["map"].get(_fold_act(artist_name), [])


def owned_index(artist_id):
    """What the library holds for one artist, ready for matching.

    Returns (rows, links): rows is {album_key: {sources, formats, mbids}} and
    links the artist's manual matches, so one query answers "do I own this
    release group, from where, in what quality" for a whole discography.

    Albums the library files under a joint credit naming this artist ("Aesop
    Rock × Blockhead" for Aesop Rock) count as the artist's too: a library
    tags a collaboration with the pairing, the discography lists it under each.
    """
    return owned_indexes([artist_id])[artist_id]


def owned_indexes(artist_ids):
    """owned_index for several artists at once: {artist_id: (rows, links)}.

    One connection and three queries however many artists there are, for
    pages (Upcoming) that need the library's view of hundreds of artists.
    """
    wanted = list(dict.fromkeys(artist_ids))
    if not wanted:
        return {}
    marks = ",".join("?" for _ in wanted)
    conn = get_connection()
    try:
        names_by_id = {r["id"]: r["name"] for r in conn.execute(
            f"SELECT id, name FROM artists WHERE id IN ({marks})", wanted)}
        # Each artist's own id plus the library artists whose joint credit
        # names them.
        ids_for = {}
        for aid in wanted:
            ids = [aid]
            if aid in names_by_id:
                ids += [i for i in _joint_credit_ids(names_by_id[aid]) if i != aid]
            ids_for[aid] = ids
        every = sorted({i for ids in ids_for.values() for i in ids})
        owned_by = {}
        for r in conn.execute(
            "SELECT artist_id, album_key, rg_mbid, format, source, track_count FROM owned_albums "
            f"WHERE artist_id IN ({','.join('?' for _ in every)})", every,
        ):
            owned_by.setdefault(r["artist_id"], []).append(r)
        links_by = {}
        for r in conn.execute(
            f"SELECT artist_id, album_key, rg_mbid, linked FROM album_links WHERE artist_id IN ({marks})",
            wanted,
        ):
            links_by.setdefault(r["artist_id"], {})[(r["album_key"], r["rg_mbid"])] = int(r["linked"])
    finally:
        conn.close()
    out = {}
    for aid in wanted:
        rows = {}
        for i in ids_for[aid]:
            for r in owned_by.get(i, ()):
                entry = rows.setdefault(
                    r["album_key"],
                    {"sources": set(), "formats": [], "mbids": set(), "tracks": 0},
                )
                entry["sources"].add(r["source"])
                # The fullest copy any source holds: a complete album on the server
                # isn't made incomplete by a partial one on the laptop.
                entry["tracks"] = max(entry["tracks"], r["track_count"] or 0)
                if r["format"]:
                    entry["formats"].append(r["format"])
                if r["rg_mbid"]:
                    entry["mbids"].add(r["rg_mbid"])
        out[aid] = (rows, links_by.get(aid, {}))
    return out


def match_owned(rows, links, item_mbid, title, alt_index=None):
    """(album_keys, sources, formats) of the library albums that are this release."""
    keys = owned_album_keys(links, set(rows), item_mbid, title, alt_index)
    if item_mbid:
        # The library tagged the release group itself, which is as good as a
        # manual link unless the user has unlinked that exact pair.
        for key, entry in rows.items():
            if item_mbid in entry["mbids"] and links.get((key, item_mbid)) != 0:
                keys.add(key)
    sources, formats = set(), []
    for key in keys:
        sources |= rows[key]["sources"]
        formats += rows[key]["formats"]
    return keys, sources, formats


def owned_track_count(rows, keys):
    """Most tracks any source holds of the library albums *keys* (0 = unknown)."""
    return max((rows[k].get("tracks") or 0 for k in keys if k in rows), default=0)


def get_owned_sources(artist_id):
    """Return (by_key, by_mbid): album_key / rg_mbid -> set of owning source keys.

    Lets the discography show *which* library (or 'manual') an owned album came
    from, including the several sources that may own the same album. Each album
    is indexed under its exact key *and* its looser one (see
    owned_album_alt_key), so a library's "Young Heartache" answers for
    MusicBrainz's "Young Heartache EP".
    """
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT album_key, rg_mbid, source FROM owned_albums WHERE artist_id = ?",
            (artist_id,),
        ).fetchall()
    finally:
        conn.close()
    by_key, by_mbid = {}, {}
    for r in rows:
        by_key.setdefault(r["album_key"], set()).add(r["source"])
        alt = owned_album_alt_key(r["album_key"])
        if alt:
            by_key.setdefault(alt, set()).add(r["source"])
        if r["rg_mbid"]:
            by_mbid.setdefault(r["rg_mbid"], set()).add(r["source"])
    return by_key, by_mbid


def get_owned_formats(artist_id):
    """Return (by_key, by_mbid): album_key / rg_mbid -> list of quality labels.

    One album can be owned by several sources in different qualities (a FLAC on
    disk, a 320 on the server); the caller picks the best of them.
    """
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT album_key, rg_mbid, format FROM owned_albums "
            "WHERE artist_id = ? AND format IS NOT NULL AND format <> ''",
            (artist_id,),
        ).fetchall()
    finally:
        conn.close()
    by_key, by_mbid = {}, {}
    for r in rows:
        by_key.setdefault(r["album_key"], []).append(r["format"])
        alt = owned_album_alt_key(r["album_key"])
        if alt:
            by_key.setdefault(alt, []).append(r["format"])
        if r["rg_mbid"]:
            by_mbid.setdefault(r["rg_mbid"], []).append(r["format"])
    return by_key, by_mbid


def record_artist_folders(conn, artist_id, folders):
    """Remember the directories an artist's tracks live in (open connection)."""
    for folder in folders:
        if folder:
            conn.execute(
                "INSERT OR IGNORE INTO artist_folders (artist_id, folder) VALUES (?, ?)",
                (artist_id, folder),
            )


def get_artist_folders(artist_id):
    """Return the list of stored folders for an artist."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT folder FROM artist_folders WHERE artist_id = ?", (artist_id,)
        ).fetchall()
    finally:
        conn.close()
    return [r["folder"] for r in rows]


# --- generic JSON cache -----------------------------------------------------

# For every key starting with a prefix. A range, because LIKE 'prefix%' can't
# use the key's index.
PREFIX_WHERE = "cache_key >= ? AND cache_key < ?"


def prefix_range(prefix):
    """The two parameters PREFIX_WHERE takes for *prefix*."""
    return prefix, prefix[:-1] + chr(ord(prefix[-1]) + 1)


def get_json_cache(key, max_age=None):
    """Return the cached value for *key*, or None if absent/stale/corrupt.

    *max_age* (seconds) lets the caller treat anything older as a miss.
    """
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT fetched_at, payload FROM json_cache WHERE cache_key = ?",
            (key,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    if max_age is not None and (time.time() - row["fetched_at"]) > max_age:
        return None
    try:
        return json.loads(row["payload"])
    except (TypeError, ValueError):
        return None


def get_json_cache_many(keys):
    """Batch variant of get_json_cache (no max_age): key -> decoded payload.

    Missing/corrupt entries are simply absent from the result.
    """
    keys = [k for k in keys if k]
    if not keys:
        return {}
    conn = get_connection()
    try:
        placeholders = ",".join("?" * len(keys))
        rows = conn.execute(
            "SELECT cache_key, payload FROM json_cache "
            f"WHERE cache_key IN ({placeholders})",
            keys,
        ).fetchall()
    finally:
        conn.close()
    out = {}
    for row in rows:
        try:
            out[row["cache_key"]] = json.loads(row["payload"])
        except (TypeError, ValueError):
            pass
    return out


def set_json_cache(key, value):
    """Store *value* (JSON-serialisable) under *key*, stamped now."""
    payload = json.dumps(value)
    with _write_lock:
        conn = get_connection()
        try:
            conn.execute(
                "INSERT INTO json_cache (cache_key, fetched_at, payload) "
                "VALUES (?, ?, ?) ON CONFLICT(cache_key) DO UPDATE SET "
                "fetched_at = excluded.fetched_at, payload = excluded.payload",
                (key, time.time(), payload),
            )
            conn.commit()
        finally:
            conn.close()


def delete_json_cache(key):
    """Drop a cached entry so the next read re-fetches."""
    with _write_lock:
        conn = get_connection()
        try:
            conn.execute("DELETE FROM json_cache WHERE cache_key = ?", (key,))
            conn.commit()
        finally:
            conn.close()


# --- backup / restore -------------------------------------------------------

BACKUP_VERSION = 1

def _rows(conn, sql):
    return [{k: r[k] for k in r.keys()} for r in conn.execute(sql)]


def export_data():
    """Return a JSON-serialisable snapshot of settings, artists and releases."""
    from datetime import datetime, timezone
    conn = get_connection()
    try:
        settings = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}
        return {
            "version": BACKUP_VERSION,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "settings": settings,
            "artists": _rows(conn, "SELECT * FROM artists"),
            "releases": _rows(conn, "SELECT * FROM releases"),
        }
    finally:
        conn.close()


def _insert_row(conn, table, columns, row):
    cols = [c for c in columns if c in row]
    placeholders = ",".join("?" for _ in cols)
    conn.execute(
        f"INSERT INTO {table} ({','.join(cols)}) VALUES ({placeholders})",
        [row[c] for c in cols],
    )


def export_settings(include_secrets=True):
    """Stored settings (the 'settings' backup section).

    Only what a restore accepts: sign-in settings and internal flags stay out.
    Without secrets their keys are left out entirely, so a restore keeps the
    ones already saved.
    """
    from . import secrets_policy, settings_keys

    keys = settings_keys.restorable()
    if not include_secrets:
        keys -= secrets_policy.secret_keys()
    conn = get_connection()
    try:
        return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")
                if r["key"] in keys}
    finally:
        conn.close()


# Tables that hang off an artist id and travel with the artists in a backup.
# Only the first two cascade when an artist is deleted.
_ARTIST_TABLES = ("album_links", "artist_aliases", "owned_albums", "artist_library_stats",
                  "artist_folders")
# Columns a backup leaves out, per table. Everything else is read from the
# schema, so a new column is never forgotten.
_BACKUP_EXCLUDE = {"owned_albums": ("scan_id",), "artist_library_stats": ("scan_id",)}


def _backup_columns(conn, table):
    skip = _BACKUP_EXCLUDE.get(table, ())
    return [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")
            if r["name"] not in skip]


def export_artists():
    """Artists, their tracked releases and what the libraries hold of them."""
    conn = get_connection()
    try:
        conn.execute("BEGIN")  # one consistent view across the tables
        out = {}
        for table in ("artists", "releases", *_ARTIST_TABLES):
            sql = f"SELECT {','.join(_backup_columns(conn, table))} FROM {table}"
            if table != "artists":
                # A row left behind by a deleted artist would fail the restore.
                sql += " WHERE artist_id IN (SELECT id FROM artists)"
            out[table] = _rows(conn, sql)
        return out
    finally:
        conn.close()

def export_lists():
    """The user's own lists (the backup's "lists" section).

    Wanted, the Discover ignore rules, releases marked not interested, manual
    album matches and heard releases: things only the user can recreate, so
    a restore onto a fresh instance shouldn't lose them. Album matches carry
    the artist's name, so they land on the right artist even where ids differ.
    """
    conn = get_connection()
    try:
        return {
            "wishlist": _rows(conn, "SELECT artist, album, mbid, release_date, image, added_at, "
                                    "notified_at, grabbed_at FROM wishlist"),
            "discover_ignores": _rows(conn, "SELECT artist, album FROM discover_ignores"),
            "release_skips": _rows(conn, "SELECT rg_mbid FROM release_skips"),
            "album_links": _rows(conn, "SELECT a.name AS artist, l.album_key, l.rg_mbid, l.linked "
                                       "FROM album_links l JOIN artists a ON a.id = l.artist_id"),
            "heard_releases": _rows(conn, "SELECT artist, album, heard_at FROM heard_releases"),
        }
    finally:
        conn.close()


def _scalar(value):
    if value is None or isinstance(value, (str, float)):
        return True
    return isinstance(value, int) and -2**63 <= value < 2**63


def _check_rows(rows, what):
    """*rows* as a list of flat objects, or ValueError."""
    if rows is None:
        return []
    if not isinstance(rows, list) or not all(
            isinstance(r, dict) and all(map(_scalar, r.values())) for r in rows):
        raise ValueError(f"the backup's {what} are not a list of records")
    return rows


def _check_artists(data):
    if not isinstance(data, dict) or not data.get("artists"):
        raise ValueError("the backup has no artists in it")
    out = {"artists": _check_rows(data["artists"], "artists"),
           "releases": _check_rows(data.get("releases"), "releases")}
    ids = set()
    for artist in out["artists"]:
        name, aid = artist.get("name"), artist.get("id")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("an artist in the backup has no name")
        if type(aid) is not int or aid in ids:
            raise ValueError(f"the artist ids in the backup are missing or repeated ({name})")
        ids.add(aid)
    if any(r.get("artist_id") not in ids for r in out["releases"]):
        raise ValueError("a release in the backup belongs to no artist in it")
    for table in _ARTIST_TABLES:
        # Older backups lack these; None tells that apart from an empty one.
        if table in data:
            out[table] = [r for r in _check_rows(data[table], table)
                          if r.get("artist_id") in ids]
    return out


_LIST_NAMES = ("wishlist", "discover_ignores", "release_skips", "album_links",
               "heard_releases")


def _check_lists(lists):
    if not isinstance(lists, dict):
        raise ValueError("the backup's lists are not readable")
    return {name: _check_rows(lists.get(name), name) for name in _LIST_NAMES}


def _check_settings(settings):
    """The settings worth writing, and the names of the ones to skip."""
    from . import settings_keys

    if not isinstance(settings, dict) or not all(map(_scalar, settings.values())):
        raise ValueError("the backup's settings are not readable")
    keys = settings_keys.restorable()
    settings = dict(settings)
    # Older backups: a setting that is gone, and the address's other name.
    settings.pop("home_page", None)
    old_address = settings.pop("app_base_url", None)
    if old_address and not settings.get("base_url"):
        settings["base_url"] = old_address
    keep = {k: None if v is None else str(v) for k, v in settings.items() if k in keys}
    return keep, sorted(str(k) for k in settings if k not in keys)


NOT_GIVEN = object()


def prepare_restore(*, settings=NOT_GIVEN, artists=NOT_GIVEN, lists=NOT_GIVEN):
    """Check every section given, before anything is written.

    Raises ValueError. The result goes to apply_restore.
    """
    plan = {}
    if settings is not NOT_GIVEN:
        plan["settings"], plan["skipped_settings"] = _check_settings(settings)
    if artists is not NOT_GIVEN:
        plan["artists"] = _check_artists(artists)
    if lists is not NOT_GIVEN:
        plan["lists"] = _check_lists(lists)
    return plan


def _replace_artists(conn, data):
    """Replace the artists and everything keyed on their ids."""
    links = None
    if "album_links" not in data:
        # An older backup: keep the manual album matches, by artist name.
        links = _rows(conn, "SELECT a.name, l.album_key, l.rg_mbid, l.linked, l.created_at "
                            "FROM album_links l JOIN artists a ON a.id = l.artist_id")
    # releases and album_links would cascade; the rest have no foreign key and
    # would pass to whoever gets the id next.
    for table in ("releases", *_ARTIST_TABLES, "grab_log", "artwork_dismissals",
                  "library_gaps", "artists"):
        conn.execute(f"DELETE FROM {table}")
    for prefix in ("artistart:", "exclusives:"):
        conn.execute("DELETE FROM json_cache WHERE " + PREFIX_WHERE, prefix_range(prefix))
    for table in ("artists", "releases", *_ARTIST_TABLES):
        columns = _backup_columns(conn, table)
        for row in data.get(table) or []:
            _insert_row(conn, table, columns, row)
    ids = {r["name"].lower(): r["id"] for r in conn.execute("SELECT id, name FROM artists")}
    for row in conn.execute("SELECT sort_name, artist_id FROM artist_aliases").fetchall():
        ids.setdefault(row["sort_name"], row["artist_id"])
    for link in links or []:
        aid = ids.get(link["name"].lower())
        if aid is not None:
            conn.execute(
                "INSERT OR IGNORE INTO album_links (artist_id, album_key, rg_mbid, linked, "
                "created_at) VALUES (?, ?, ?, ?, ?)",
                (aid, link["album_key"], link["rg_mbid"], link["linked"], link["created_at"]))
    for job in conn.execute("SELECT id, artist FROM download_jobs").fetchall():
        conn.execute("UPDATE download_jobs SET artist_id = ? WHERE id = ?",
                     (ids.get(job["artist"].lower()), job["id"]))


def _merge_lists(conn, lists):
    """Add the lists from a backup to what's here. Returns counts added."""
    added = {}

    def run(name, sql, values):
        # rowcount, not total_changes: that counts what triggers wrote too.
        added[name] = 0
        for row in lists.get(name) or []:
            vals = values(row)
            if vals is not None:
                added[name] += conn.execute(sql, vals).rowcount

    run("wishlist",
        "INSERT OR IGNORE INTO wishlist (artist, album, mbid, release_date, image, "
        "added_at, notified_at, grabbed_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        lambda r: (r.get("artist"), r.get("album"), r.get("mbid"), r.get("release_date"),
                   r.get("image"), r.get("added_at") or time.time(),
                   r.get("notified_at"), r.get("grabbed_at"))
        if r.get("artist") and r.get("album") else None)
    run("discover_ignores",
        "INSERT OR IGNORE INTO discover_ignores (artist, album) VALUES (?, ?)",
        lambda r: (r.get("artist"), r.get("album") or "") if r.get("artist") else None)
    run("release_skips",
        "INSERT OR IGNORE INTO release_skips (rg_mbid) VALUES (?)",
        lambda r: (r.get("rg_mbid"),) if r.get("rg_mbid") else None)
    ids = {row["name"].lower(): row["id"] for row in conn.execute("SELECT id, name FROM artists")}
    run("album_links",
        "INSERT OR IGNORE INTO album_links (artist_id, album_key, rg_mbid, linked) "
        "VALUES (?, ?, ?, ?)",
        lambda r: (ids[str(r.get("artist") or "").lower()], r.get("album_key"),
                   r.get("rg_mbid"), r.get("linked", 1))
        if str(r.get("artist") or "").lower() in ids and r.get("album_key") and r.get("rg_mbid")
        else None)
    run("heard_releases",
        "INSERT OR IGNORE INTO heard_releases (artist, album, heard_at) VALUES (?, ?, ?)",
        lambda r: (r.get("artist"), r.get("album") or "", r.get("heard_at") or time.time())
        if r.get("artist") else None)
    return added


def apply_restore(plan):
    """Write a prepare_restore plan in one transaction. Returns counts."""
    result = {}
    with _write_lock:
        conn = get_connection()
        try:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            try:
                if "artists" in plan:
                    data = plan["artists"]
                    _replace_artists(conn, data)
                    result["artists"] = len(data["artists"])
                    result["releases"] = len(data["releases"])
                # After artists: album matches are looked up by artist name.
                if "lists" in plan:
                    result["lists"] = _merge_lists(conn, plan["lists"])
                if "settings" in plan:
                    for key, value in plan["settings"].items():
                        conn.execute(
                            "INSERT INTO settings (key, value) VALUES (?, ?) "
                            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                            (key, value))
                    result["settings"] = len(plan["settings"])
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        finally:
            conn.close()
    invalidate_settings_cache()
    invalidate_joint_credits()
    return result


def import_lists(lists):
    """Merge the lists from a backup into this instance. Returns counts added.

    Merged, not replaced: anything already here stays, and an entry that
    exists already is left as it is.
    """
    return apply_restore(prepare_restore(lists=lists or {}))["lists"]


def import_settings(settings):
    """Upsert settings from a backup. Returns how many keys were written."""
    return apply_restore(prepare_restore(settings=settings or {}))["settings"]
