# ListenBrainz and MusicBrainz spike (2026-12-07)

Every request below was run live and its response recorded in `tests/fixtures/listenbrainz/`. All used `User-Agent: SimpleMusicTracker/1.0 ( https://github.com/jasii/simple-music-tracker )` and no token.

| Need | Request | Fixture | Notes |
|---|---|---|---|
| Top tracks | `GET https://api.listenbrainz.org/1/popularity/top-recordings-for-artist/{artist_mbid}` | `lb_top_recordings_for_artist.json` | Bare JSON list, sorted by `total_listen_count` desc. Fields: `recording_name`, `recording_mbid`, `release_name`, `release_mbid`, `caa_id`, `caa_release_mbid`, `total_listen_count`, `total_user_count`, `tags`. Full response is large (about 1.4 MB for Radiohead, 2170 rows); slice client-side. |
| Artist tags | `GET https://api.listenbrainz.org/1/metadata/artist/?artist_mbids={mbid}&inc=tag` | `lb_metadata_artist.json` | List of artist objects; `tag.artist` holds `{tag, count, genre_mbid?}`. Also carries `rels` (including `wikidata`), `area`, `begin_year`, `type`. |
| Artist tags (fallback) | `GET https://musicbrainz.org/ws/2/artist/{mbid}?inc=tags+genres+url-rels&fmt=json` | `mb_artist.json` | `tags` and `genres` with counts; `relations` has the `wikidata` URL. |
| Release group info and tags | `GET https://api.listenbrainz.org/1/metadata/release_group/?release_group_mbids={rg}&inc=tag+artist` | `lb_metadata_release_group.json` | Dict keyed by rg MBID: `release_group` (`name`, `date`, `type`, `caa_id`, `caa_release_mbid`), `artist`, `tag.release_group`. |
| Release group (MB) | `GET https://musicbrainz.org/ws/2/release-group/{rg}?inc=tags+genres+artist-credits&fmt=json` | `mb_release_group.json` | |
| Album name search | `GET https://musicbrainz.org/ws/2/release-group/?query=releasegroup:"OK Computer" AND artist:Radiohead&fmt=json&limit=3` | `mb_release_group_search.json` | Use when no stored rg MBID. Track list then comes from the existing `musicbrainz.release_tracks`; cover from CAA. |
| `track_album` | `GET https://musicbrainz.org/ws/2/recording/?query=recording:"Karma Police" AND artist:"Radiohead"&fmt=json&limit=5` | `mb_recording_search.json` | Each recording lists `releases` with `status` and `release-group.primary-type`. Top hits can be bootlegs (first two hits here were Bootleg releases), so filter to `status == Official` and `primary-type == Album`, then take the earliest date. Request `limit` of 25 or more rather than 5 to leave room after filtering. |
| Listener count | `GET https://api.listenbrainz.org/1/stats/artist/{mbid}/listeners` | `lb_artist_listeners.json` | `payload.total_user_count` is the listener count and `payload.total_listen_count` the plays; `payload.listeners` is only a top-listeners list (`{user_name, listen_count}`). |
| Bio | Wikidata `GET https://www.wikidata.org/wiki/Special:EntityData/{Qid}.json` then `GET https://en.wikipedia.org/api/rest_v1/page/summary/{title}` | `wikidata_entity.json`, `wikipedia_summary.json` | Q id comes from the MB `wikidata` url-rel (or LB metadata `rels.wikidata`). `sitelinks.enwiki.title` gives the page title. Summary field `extract` is the plain-text bio. |
| Similar artists | `GET https://labs.api.listenbrainz.org/similar-artists/json?artist_mbids={mbid}&algorithm={alg}` | `lb_similar_artists_v1.json` | See below. |
| Discover top artists | `GET https://api.listenbrainz.org/1/stats/user/{user}/artists?range={r}&count={n}` | `lb_user_top_artists.json` | `payload.artists[].{artist_name, artist_mbid, listen_count}`. HTTP 204 and empty body when stats are not ready (seen for `range=month` on user `example_user`). |

## Similar artists: usable

Required params: `artist_mbids` (one MBID) and `algorithm`. Omitting `algorithm` returns HTTP 400 (`algorithm field required`). The working value is:

```
session_based_days_9000_session_300_contribution_5_threshold_15_limit_50_skip_30
```

The response is a bare JSON list sorted by `score` desc, each row `{artist_mbid, name, comment, type, gender, score, reference_mbid}`. There is no image, so artwork comes from the Deezer plugin. An MBID the service has no data for returns HTTP 200 with `[]` (`lb_similar_artists_unknown.json`), so treat an empty list as "no result", not an error. Because the endpoint is undocumented and the algorithm string embeds tuning values, keep it in one constant and handle a 400 or empty list gracefully. No fallback to MB artist-rels is needed.

## Other findings

- Name to MBID has to go through MusicBrainz (`/1/metadata/lookup` needs a token). Prefer stored MBIDs.
- MusicBrainz returned a single HTTP 503 during the spike at 1.2 s spacing; a retry after 1.5 s succeeded, so the existing 503 and rate-limit handling in `ratelimit.py` must cover the new domains.
- Labs lives on a different host (`labs.api.listenbrainz.org`); the rate-limit rule must cover both hosts.
