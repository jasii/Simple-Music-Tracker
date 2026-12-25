"""On-disk cache for album art (and any remote image we display).

Images are fetched once from their source URL, written under the data folder,
and served locally thereafter. The original URL is only used as a fallback when
the bytes aren't on disk (and can't be fetched). Keeping the files under /data
means they're covered by the same backup as everything else.
"""

import contextlib
import hashlib
import os
import threading
import time

import requests

from . import db, netguard, ratelimit

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
_MAX_BYTES = 10 * 1024 * 1024  # 10 MB ceiling per image
# How long a confirmed miss (404 / 410 / not an image) is remembered before we retry.
# Cover Art Archive 404s take seconds each; without this every page view
# re-pays that cost for every release-group that has no front image.
_NEG_TTL = 3 * 86400
# A fixed set, shared by hash: one lock per image ever fetched never ends.
_locks = [threading.Lock() for _ in range(64)]


def art_dir():
    """Directory holding cached images, alongside the SQLite DB under /data."""
    base = os.path.dirname(os.path.abspath(db.DB_PATH))
    path = os.path.join(base, "artwork")
    os.makedirs(path, exist_ok=True)
    return path


def _key(url):
    return hashlib.sha1((url or "").encode("utf-8")).hexdigest()


def path_for(url):
    return os.path.join(art_dir(), _key(url))


def touch(path):
    """Note that an image was shown, for pruning the least recently used. The
    access time, set by hand (mounts often don't), at most daily; the modified
    time stays the day it was saved."""
    try:
        stat = os.stat(path)
        now = time.time()
        if now - stat.st_atime > 86400:
            os.utime(path, (now, stat.st_mtime))
    except OSError:
        pass


def cached_path(url):
    """Return the on-disk path for *url* if already saved, else None."""
    if not url:
        return None
    p = path_for(url)
    return p if os.path.isfile(p) and os.path.getsize(p) > 0 else None


def _miss_path(key):
    return os.path.join(art_dir(), key + ".miss")


def negative_cached(url):
    """True if *url* recently returned a confirmed miss (404/410/not an image)."""
    if not url:
        return False
    try:
        return (time.time() - os.path.getmtime(_miss_path(_key(url)))) < _NEG_TTL
    except OSError:
        return False


def usable(url, *, download=True):
    """Will this image actually load? Bytes on disk, or a fetch that works.

    A stored URL is not evidence of artwork: half the hotlinks an artist page
    is seeded with are dead by the time anyone looks (an image host that has
    gone down takes thousands of them at once), and nothing noticed because the
    row still had a URL in it. With *download* False this only believes what is
    already on disk.
    """
    if not url:
        return False
    if cached_path(url):
        return True
    if negative_cached(url) or not download:
        return False
    return bool(fetch(url))


def broken(url):
    """True when this URL is known not to serve an image (no request made)."""
    return bool(url) and not cached_path(url) and negative_cached(url)


def _mark_miss(key):
    try:
        with open(_miss_path(key), "wb"):
            pass
        os.utime(_miss_path(key), None)
    except OSError:
        pass


def _lock_for(key):
    return _locks[hash(key) % len(_locks)]


def sniff(first_bytes):
    """The image type those bytes start, or None when they aren't an image
    this app serves. Deliberately no SVG: it can run script."""
    head = first_bytes[:64]
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG"):
        return "image/png"
    if head.startswith(b"GIF8"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    # An AVIF names itself among the brands in its leading "ftyp" box.
    if head[4:8] == b"ftyp":
        box = head[8:int.from_bytes(head[:4], "big")]
        if any(box[i:i + 4] in (b"avif", b"avis") for i in range(0, len(box), 4)):
            return "image/avif"
    # Site favicons (the search-link icons).
    if head.startswith(b"\x00\x00\x01\x00"):
        return "image/x-icon"
    return None


def fetch(url):
    """Download *url* to the cache and return its path, or None on failure.

    Confirmed misses (404, 410, non-image, empty body) are remembered via a
    .miss marker so repeat requests fail instantly instead of re-hitting a slow
    upstream; transient failures (timeout, connection error, DNS, any other
    refusal) are not marked and will be retried.
    """
    if not url:
        return None
    key = _key(url)
    path = os.path.join(art_dir(), key)
    # Serialise concurrent fetches of the same image.
    with _lock_for(key):
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return path
        if negative_cached(url):
            return None
        try:
            # Within the image host's request budget (a page of covers is
            # dozens at once); a host that's rate limiting us raises
            # Throttled, which is transient, never a miss.
            with contextlib.closing(_get(url)) as resp:
                if resp.status_code in (404, 410):
                    _mark_miss(key)
                    return None
                # 403, 429, 5xx and the like say nothing about the image.
                if resp.status_code != 200:
                    return None
                total = 0
                head = b""
                tmp = path + ".part"
                with open(tmp, "wb") as fh:
                    for chunk in resp.iter_content(8192):
                        total += len(chunk)
                        if total > _MAX_BYTES:
                            fh.close()
                            os.remove(tmp)
                            return None
                        if len(head) < 64:
                            head += chunk[:64]
                        fh.write(chunk)
            # The bytes decide, not the Content-Type header.
            if not sniff(head):
                os.remove(tmp)
                _mark_miss(key)
                return None
            os.replace(tmp, path)
            # Drop any stale miss marker from before the image existed upstream.
            try:
                os.remove(_miss_path(key))
            except OSError:
                pass
            return path
        except netguard.Unresolvable:
            # A DNS outage, as transient as a timeout.
            return None
        except netguard.Blocked:
            # Points somewhere private: that won't change, so it's a miss.
            _mark_miss(key)
            return None
        except (requests.RequestException, OSError):
            return None


def _get(url):
    """Start downloading *url*: within the host's budget, every hop checked
    to be a public address (netguard), streamed."""
    return netguard.get(
        url, headers={"User-Agent": USER_AGENT}, timeout=(5, 15), stream=True,
        send=lambda u, **kw: ratelimit.get(u, max_wait=20, **kw),
    )


def fetch_bytes(url):
    """Download *url* without caching it: (bytes, content type), or None.

    For /art when image caching is off: the image still comes through the
    app, so the browser is never sent to a URL it was handed.
    """
    try:
        with contextlib.closing(_get(url)) as resp:
            if resp.status_code != 200:
                return None
            data = b""
            for chunk in resp.iter_content(8192):
                data += chunk
                if len(data) > _MAX_BYTES:
                    return None
        ctype = sniff(data)
        return (data, ctype) if ctype else None
    except netguard.Unresolvable:
        return None
    except (netguard.Blocked, requests.RequestException):
        return None


def content_type(path):
    """Sniff the image type from magic bytes (no extension is stored); None
    when the file isn't an image."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(64)
    except OSError:
        return None
    return sniff(head)
