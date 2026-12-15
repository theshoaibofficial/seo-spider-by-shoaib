"""Blocks requests to private, loopback, link-local and metadata addresses (SSRF protection).

Private targets are allowed by default, because the app runs on your own computer and you may
want to audit localhost or staging sites. Set SPIDER_ALLOW_PRIVATE=0 to block them."""
import ipaddress
import os
import socket
import threading
from urllib.parse import urlparse

BLOCKED_HOSTNAMES = {"metadata.google.internal", "metadata", "metadata.goog", "localhost", "localhost.localdomain"}
_cache = {}
_lock = threading.Lock()


def allow_private():
    return os.environ.get("SPIDER_ALLOW_PRIVATE", "1") == "1"


def _ip_ok(ip):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if getattr(a, "ipv4_mapped", None):
        a = a.ipv4_mapped
    return a.is_global and not (a.is_private or a.is_loopback or a.is_link_local or a.is_multicast or a.is_reserved
                                or a.is_unspecified)


def check(url):
    """Returns '' if the URL may be fetched, else the reason it is blocked."""
    if allow_private():
        return ""
    try:
        p = urlparse(url)
    except Exception:
        return "Invalid URL"
    host = (p.hostname or "").lower().rstrip(".")
    if not host:
        return "Invalid URL"
    if p.scheme not in ("http", "https"):
        return "Only http and https URLs are allowed"
    if host in BLOCKED_HOSTNAMES or host.endswith(".internal") or host.endswith(".local"):
        return "Blocked: internal host"
    with _lock:
        hit = _cache.get(host)
    if hit is None:
        try:
            infos = socket.getaddrinfo(host, p.port or (443 if p.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
            ips = {i[4][0] for i in infos}
            hit = "" if ips and all(_ip_ok(ip) for ip in ips) else "Blocked: resolves to a private or reserved address"
        except socket.gaierror:
            hit = ""          # let the real request report the DNS failure
        except Exception:
            hit = "Blocked: could not resolve"
        with _lock:
            if len(_cache) > 50000:
                _cache.clear()
            _cache[host] = hit
    return hit
