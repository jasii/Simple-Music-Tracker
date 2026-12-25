"""Keep the app's outbound fetches pointed at the public internet.

Some URLs the app fetches come from outside: ``/art?u=`` takes any URL a
page (or anyone who can reach the app) hands it, and a webhook URL is typed
into Settings. Fetched blindly, either turns the app into a way to reach
things only the server can see -- the router's admin page, other containers,
a cloud metadata endpoint.

``check`` resolves a URL's host and refuses it when any address it resolves
to is private, loopback, link-local, multicast or otherwise not a public
one. ``get`` follows redirects by hand, checking every hop, so a public URL
can't bounce the request somewhere private.

There's a gap this doesn't close: the host is resolved again when the
request is actually sent, so a DNS server that answers differently the
second time (DNS rebinding) can still get through. Closing it means pinning
the connection to the checked address; for an image proxy on a home server
that's more machinery than the risk is worth.
"""

import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

MAX_REDIRECTS = 3


class Blocked(Exception):
    """The URL points somewhere the app won't fetch from."""


class Unresolvable(Blocked):
    """The host didn't resolve. Unlike the rest of Blocked, that may pass."""


def _public(addr):
    ip = ipaddress.ip_address(addr)
    # An IPv4 address written as IPv6 (::ffff:10.0.0.1) is judged as IPv4.
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


def check(url, allow_private=False):
    """Raise Blocked unless *url* is http(s) on a public host."""
    parts = urlsplit(url or "")
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise Blocked("not an http(s) URL")
    if allow_private:
        return
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise Blocked("bad port") from exc
    try:
        infos = socket.getaddrinfo(parts.hostname, port, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError) as exc:
        raise Unresolvable(f"can't resolve {parts.hostname}") from exc
    for info in infos:
        if not _public(info[4][0]):
            raise Blocked(f"{parts.hostname} is not a public address")


def get(url, *, send, allow_private=False, max_redirects=MAX_REDIRECTS, **kwargs):
    """GET *url* through *send* (requests.get or a drop-in), checking every hop.

    Redirects are followed here, not by *send*, so each new location is
    checked before anything is sent to it. Raises Blocked for a URL (or a
    redirect) that fails the check, or when there are too many redirects.
    """
    kwargs["allow_redirects"] = False
    for _hop in range(max_redirects + 1):
        check(url, allow_private)
        resp = send(url, **kwargs)
        if not resp.is_redirect:
            return resp
        location = resp.headers.get("Location")
        resp.close()
        if not location:
            raise Blocked("redirect without a location")
        url = urljoin(url, location)
    raise Blocked("too many redirects")
