"""Artist biographies from Wikipedia, found through MusicBrainz and Wikidata.

MusicBrainz names the artist's Wikidata item, Wikidata names the English
Wikipedia page, and Wikipedia's REST summary gives its plain-text lead
paragraph. Keyless and open. Biographies rarely change, so an answer is kept
for a long time (BIO_TTL), and a lookup that couldn't be answered (network, an
error status) returns None and is never stored.
"""

from urllib.parse import quote

import requests

from . import db, musicbrainz, ratelimit

WIKIDATA_ENTITY = "https://www.wikidata.org/wiki/Special:EntityData/{}.json"
WIKIPEDIA_SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/{}"

# A year; a bio that is already stored is not worth another two requests.
BIO_TTL = 365 * 86400
_TIMEOUT = (10, 30)
_MAX_WAIT = 30


def _get(url):
    """Parsed JSON, or None for anything but a clean answer."""
    try:
        resp = ratelimit.get(
            url, max_wait=_MAX_WAIT, timeout=_TIMEOUT,
            headers={"User-Agent": musicbrainz.user_agent(),
                     "Accept": "application/json"})
    except (ratelimit.Throttled, requests.RequestException):
        return None
    if resp.status_code >= 400:
        return None
    try:
        return resp.json()
    except ValueError:
        return None


def _fetch(qid):
    """Bio text for a Wikidata item; "" when it has no English article, None on failure."""
    entity = _get(WIKIDATA_ENTITY.format(qid))
    if not isinstance(entity, dict):
        return None
    item = (entity.get("entities") or {}).get(qid)
    if not isinstance(item, dict):
        return None
    title = ((item.get("sitelinks") or {}).get("enwiki") or {}).get("title")
    if not title:
        return ""
    summary = _get(WIKIPEDIA_SUMMARY.format(quote(title.replace(" ", "_"), safe="")))
    if not isinstance(summary, dict):
        return None
    return (summary.get("extract") or "").strip()


def artist_bio(mbid, cached_only=False):
    """The Wikipedia lead paragraph for an artist, or None.

    With *cached_only* nothing is requested: only a stored answer is returned.
    """
    if not mbid:
        return None
    key = f"wpbio:{mbid}"
    if cached_only:
        entry = db.get_json_cache(key, max_age=BIO_TTL)
        return (entry.get("value") if entry else None) or None
    entry = db.get_json_cache(key, max_age=BIO_TTL)
    if entry is not None and entry.get("value"):
        return entry["value"]
    # "No article" was remembered, but only for the shorter miss window.
    if db.get_json_cache(key, max_age=db.resolve_max_age(db.FROM_SETTINGS, "miss")) is not None:
        return None
    qid = musicbrainz.artist_wikidata_id(mbid)
    if not qid:
        return None
    bio = _fetch(qid)
    if bio is None:
        return None
    db.set_json_cache(key, {"value": bio})
    return bio or None
