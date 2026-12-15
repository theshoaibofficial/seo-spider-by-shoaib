"""HTTP fetching: one hop at a time (redirects recorded, never silently followed)."""
import gzip
import re
import threading
import time
from urllib.parse import urljoin

import zlib
from urllib.parse import urlparse

import requests
import urllib3

from . import netguard

urllib3.disable_warnings()

_local = threading.local()
CHARSET_META = re.compile(rb'<meta[^>]+charset=["\']?([A-Za-z0-9_\-]+)', re.I)


def session(cfg, ua):
    s = getattr(_local, "s", None)
    if s is None:
        s = requests.Session()
        a = requests.adapters.HTTPAdapter(pool_connections=20, pool_maxsize=20, max_retries=0)
        s.mount("http://", a)
        s.mount("https://", a)
        s.headers.update({"User-Agent": ua, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                          "Accept-Language": "en-US,en;q=0.9", "Accept-Encoding": "gzip, deflate"})
        _local.s = s
    return s


FORBIDDEN_HEADERS = {"host", "metadata-flavor", "x-google-metadata-request", "content-length", "transfer-encoding"}


def _site_hosts(cfg):
    h = (urlparse(cfg.get("start") or (cfg.get("list_urls") or [""])[0]).hostname or "").lower()
    return {h, h[4:] if h.startswith("www.") else "www." + h}


def private_extras(url, cfg):
    """Custom headers and basic auth go ONLY to the site being audited, never to external links."""
    host = (urlparse(url).hostname or "").lower()
    hosts = _site_hosts(cfg)
    same = host in hosts or (cfg.get("crawl_subdomains") and any(host.endswith("." + x) for x in hosts if x))
    if not same:
        return {}, None
    hdrs = {k: v for k, v in (cfg.get("headers") or {}).items() if k.lower() not in FORBIDDEN_HEADERS}
    auth = tuple(cfg["basic_auth"].split(":", 1)) if cfg.get("basic_auth") and ":" in cfg["basic_auth"] else None
    return hdrs, auth


class RateLimit:
    def __init__(self, per_sec):
        self.gap = 1.0 / per_sec if per_sec else 0
        self.lock = threading.Lock()
        self.last = 0.0

    def wait(self):
        if not self.gap:
            return
        with self.lock:
            d = self.last + self.gap - time.time()
            if d > 0:
                time.sleep(d)
            self.last = time.time()


def decode(body, headers):
    ct = headers.get("content-type", "")
    m = re.search(r"charset=([\w\-]+)", ct, re.I)
    enc = m.group(1) if m else None
    if not enc:
        m2 = CHARSET_META.search(body[:4096])
        enc = m2.group(1).decode() if m2 else "utf-8"
    try:
        return body.decode(enc, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


WAF_MARKERS = (
    ("Cloudflare", (b"Attention Required! | Cloudflare", b"Just a moment...", b"cf-error-details", b"challenge-platform",
                    b"cf_chl_opt", b"/cdn-cgi/challenge")),
    ("Akamai", (b"Reference&#32;&#35;", b"errors.edgesuite.net")),
    ("Imperva", (b"Incapsula incident", b"_Incapsula_Resource")),
    ("Sucuri", (b"Sucuri WebSite Firewall", b"sucuri.net/privacy-policy")),
    ("DataDome", (b"captcha-delivery.com", b"geo.captcha-delivery")),
    ("PerimeterX", (b"px-captcha", b"_pxCaptcha")),
)


def bot_block(status, headers, body):
    """Name of the bot-protection service that refused us (a challenge or block page, not the real page), or ''."""
    if status not in (401, 403, 405, 406, 429, 503):
        return ""
    h = headers
    if h.get("cf-mitigated") or (h.get("server", "").lower() == "cloudflare" and status in (403, 429, 503)
                                 and any(m in (body or b"") for m in WAF_MARKERS[0][1])):
        return "Cloudflare"
    if "x-iinfo" in h or "x-cdn" in h and "incapsula" in h.get("x-cdn", "").lower():
        return "Imperva"
    if "x-sucuri-id" in h or "x-sucuri-block" in h:
        return "Sucuri"
    if "x-datadome" in h or "x-dd-b" in h:
        return "DataDome"
    if h.get("server", "").lower().startswith("akamaighost") and status == 403:
        return "Akamai"
    for name, marks in WAF_MARKERS:
        if any(m in (body or b"") for m in marks):
            return name
    return ""


def get(url, cfg, ua, want_body=True, max_bytes=None, method="GET"):
    """Returns dict: status, headers, body(bytes|None), elapsed, error, http_version, size, transferred, cookies."""
    s = session(cfg, ua)
    max_bytes = max_bytes or int(cfg.get("max_page_mb", 50)) * 1024 * 1024
    t0 = time.time()
    out = {"status": 0, "headers": {}, "body": None, "elapsed": None, "error": "", "http_version": "",
           "size": 0, "transferred": 0, "cookies": []}
    blocked = netguard.check(url)
    if blocked:
        out["error"] = blocked
        return out
    hdrs, auth = private_extras(url, cfg)
    # TLS is not verified (so sites with broken certificates can still be audited), except when we send credentials
    verify = bool(hdrs or auth)
    tries = 1 + int(cfg.get("retries_5xx") or 0)
    for attempt in range(tries):
        try:
            r = s.request(method, url, allow_redirects=False, stream=True, timeout=(min(10, cfg["timeout"]), cfg["timeout"]),
                          verify=verify, headers=hdrs or None, auth=auth)
        except requests.exceptions.Timeout:
            out["error"] = "Timeout"
            return out
        except requests.exceptions.SSLError as e:
            out["error"] = "SSL error: " + str(e)[:150]
            return out
        except requests.exceptions.ConnectionError as e:
            msg = str(e)
            out["error"] = "DNS lookup failed" if ("Name or service" in msg or "nodename" in msg or "getaddrinfo" in msg) \
                else "Connection refused" if "refused" in msg.lower() else "Connection error"
            return out
        except Exception as e:
            out["error"] = type(e).__name__ + ": " + str(e)[:150]
            return out
        if r.status_code >= 500 and attempt < tries - 1:
            r.close()
            time.sleep(1)
            continue
        break
    out["elapsed"] = round(r.elapsed.total_seconds(), 3)
    out["status"] = r.status_code
    out["reason"] = r.reason or ""
    out["headers"] = {k.lower(): v for k, v in r.headers.items()}
    try:
        out["cookies"] = r.raw.headers.getlist("Set-Cookie")
    except Exception:
        out["cookies"] = []
    out["http_version"] = {10: "HTTP/1.0", 11: "HTTP/1.1", 20: "HTTP/2"}.get(getattr(r.raw, "version", 11), "HTTP/1.1")
    peek = b""
    if r.status_code in (401, 403, 405, 406, 429, 503) and not (want_body and method != "HEAD") and method != "HEAD":
        try:
            peek = next(r.iter_content(32 * 1024), b"")     # enough to recognise a bot-protection page
        except Exception:
            peek = b""
    if want_body and method != "HEAD":
        chunks, n, wire = [], 0, 0
        try:
            for c in r.iter_content(64 * 1024):
                chunks.append(c)
                n += len(c)
                if n > max_bytes:
                    out["error"] = "Page over size limit"
                    break
        except Exception as e:
            out["error"] = "Read error: " + type(e).__name__
        out["body"] = b"".join(chunks)
        out["size"] = n
        try:
            wire = r.raw.tell()
        except Exception:
            wire = 0
        out["transferred"] = wire or int(out["headers"].get("content-length") or 0) or n
    else:
        cl = out["headers"].get("content-length")
        out["size"] = int(cl) if cl and cl.isdigit() else 0
        out["transferred"] = out["size"]
    r.close()
    out["bot_block"] = bot_block(r.status_code, out["headers"], out["body"] if out["body"] is not None else peek)
    out["total_time"] = round(time.time() - t0, 3)
    return out


def location(url, headers):
    loc = headers.get("location")
    return urljoin(url, loc) if loc else ""


TEXT_MAX = 60 * 1024 * 1024          # robots.txt / sitemap cap (sitemaps may be 50 MB uncompressed)


def fetch_text(url, cfg, ua, max_hops=5):
    """For robots.txt / sitemaps: follows redirects (each hop checked by netguard), size-capped,
    gzip bombs capped. Returns (status, text, final_url, bytes)."""
    s = session(cfg, ua)
    cur = url
    for _ in range(max_hops + 1):
        if netguard.check(cur):
            return 0, "", cur, 0
        hdrs, auth = private_extras(cur, cfg)
        try:
            r = s.get(cur, timeout=cfg["timeout"], verify=bool(hdrs or auth), allow_redirects=False, stream=True,
                      headers=hdrs or None, auth=auth)
        except Exception:
            return 0, "", cur, 0
        if 300 <= r.status_code < 400 and r.headers.get("location"):
            nxt = urljoin(cur, r.headers["location"])
            r.close()
            cur = nxt
            continue
        chunks, n = [], 0
        try:
            for c in r.iter_content(256 * 1024):
                chunks.append(c)
                n += len(c)
                if n > TEXT_MAX:
                    break
        except Exception:
            pass
        r.close()
        body = b"".join(chunks)
        if cur.endswith(".gz") or body[:2] == b"\x1f\x8b":
            try:
                body = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(body, TEXT_MAX)
            except Exception:
                pass
        return r.status_code, decode(body, {k.lower(): v for k, v in r.headers.items()}), cur, n
    return 0, "", cur, 0
