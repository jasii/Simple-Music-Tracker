Recorded 2026-12-07 from the live services (Radiohead a74b1b7f-71a5-4011-9441-d0b5e4122711, OK Computer rg b1392450-e666-3926-a536-22c65f834433).
`lb_top_recordings_for_artist.json` is trimmed to 15 entries; `wikidata_entity.json` keeps only the `enwiki` sitelink.
`lb_user_top_artists.json` is user `example_user`, range `all_time`, count 5. The same call with `range=month` returned HTTP 204 with an empty body (stats not ready); tests build 204, 429 and 5xx responses inline.
`lb_similar_artists_unknown.json` is the response for an MBID with no data: HTTP 200, body `[]`.
