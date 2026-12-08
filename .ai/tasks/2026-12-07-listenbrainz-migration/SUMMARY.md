# Move metadata off Last.fm to ListenBrainz and MusicBrainz

**Asked:** Last.fm now answers data calls only for keys whose owner has Last.fm Pro (error 33 otherwise). Make every SMT feature work with no Last.fm key, using ListenBrainz and MusicBrainz. Keep Last.fm as an optional source for Pro users.

**Built:**
- New ListenBrainz client (`app/listenbrainz.py`) with a 1 call/s rate limit and the User-Agent header. 204, 429, 5xx (with `Retry-After`) and HTML bot-challenge pages are handled. The rate-limit rule covers `api.listenbrainz.org` and `labs.api.listenbrainz.org` as one bucket.
- New ListenBrainz metadata plugin: artist genres, bio (MusicBrainz → Wikidata → Wikipedia), listener count, similar artists, album info and cover art, top tracks and tags. ListenBrainz comes first for top tracks, tags, genres, bio and similar artists. Last.fm stays first for album art, album tags and `track_album`, so Pro users see no change there; without a working key those fall through to MusicBrainz/ListenBrainz.
- MusicBrainz name searches (`find_release_group`, `track_album`) require a matching artist credit, and `track_album` skips compilations and live albums.
- Callers go through the metadata priority list instead of importing `lastfm` directly: artist pages, album pages, discovery feeds, prewarm, hype.
- Last.fm Pro detection: error 33 sets `lastfm_pro_required` for a day, which stops further Last.fm data calls. Settings shows a Pro notice. Saving a new key or a successful `check_api_key` clears the flag.
- Discover runs on ListenBrainz with a username. A 204 shows "ListenBrainz hasn't calculated your stats yet" instead of an empty list. `discover_source` picks ListenBrainz or Last.fm; blank means auto.
- Top tracks fallback (f1): Deezer top tracks are used when ListenBrainz returns nothing or its bot-challenge page. Deezer rank is kept apart from play counts, and "N plays" shows only for real counts.
- Artist bios render as text, not HTML. This fixes a stored XSS that also existed for Last.fm bios.
- Artist page shows "N listeners".
- README: Last.fm is optional and needs Pro; ListenBrainz is the default.

**Decisions:**
- Joseph: fix `check_api_key` first; run s5 and s6 one after the other; add f1 (Deezer fallback) after the first QA failure.
- Genres default to ListenBrainz first, per the plan (checker suggested Last.fm first for Pro users; not taken).
- Cache keys carry source prefixes so old Last.fm rows are never read as ListenBrainz answers.
- The Hype Machine "established song" filter still needs a Last.fm key (only Last.fm gives track listener counts).
- Out of scope: scrobbling, importing Last.fm history (users are linked to ListenBrainz's importer), removing Last.fm.

**Verify:**
- Test suite: 188 passing.
- With `lastfm_api_key` empty, open Radiohead's artist page: top tracks, genres, bio, listeners, similar artists. Open an album page for cover art and tracks.
- With a ListenBrainz username and no Last.fm key, Discover shows top artists per period.
- In a browser (not seen by QA): the "stats not ready" message on Discover and the Last.fm Pro notice in Settings.

**Shipped:** pushed to Forgejo `main` (mirrored to GitHub). Deploy is disabled in `.ai/project.toml`, so nothing was deployed.

**Open follow-ups:**
- Browser check of the two messages above.
- Deezer fallback list is in Deezer's order, not sorted by rank.
- The existing ListenBrainz discovery plugin now runs at 1 call/s, so it is slower than before.
