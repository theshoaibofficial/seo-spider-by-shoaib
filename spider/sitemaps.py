"""Find and read XML sitemaps (robots.txt entries + common locations, indexes followed)."""
import re
from urllib.parse import urljoin

from lxml import etree

from . import fetch

COMMON = ["/sitemap.xml", "/sitemap_index.xml", "/sitemap-index.xml", "/wp-sitemap.xml", "/sitemap/sitemap.xml"]


def _local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def parse_xml(text):
    """Returns (kind, entries, error). kind = urlset|index|unknown. entries = list of dicts."""
    try:
        root = etree.fromstring(text.encode("utf-8", "ignore"), parser=etree.XMLParser(recover=True, resolve_entities=False, no_network=True,
                                                                                        load_dtd=False))
    except Exception as e:
        return "unknown", [], "XML parse error: " + str(e)[:120]
    if root is None:
        return "unknown", [], "Empty or invalid XML"
    kind = _local(root.tag)
    entries = []
    if kind == "sitemapindex":
        for sm in root:
            if _local(sm.tag) != "sitemap":
                continue
            loc = next((c.text.strip() for c in sm if _local(c.tag) == "loc" and c.text), "")
            if loc:
                entries.append({"loc": loc})
        return "index", entries, ""
    if kind == "urlset":
        for u in root:
            if _local(u.tag) != "url":
                continue
            e = {"loc": "", "lastmod": "", "alternates": [], "images": 0}
            for c in u:
                n = _local(c.tag)
                if n == "loc" and c.text:
                    e["loc"] = c.text.strip()
                elif n == "lastmod" and c.text:
                    e["lastmod"] = c.text.strip()
                elif n == "link" and c.get("rel") == "alternate":
                    e["alternates"].append({"lang": c.get("hreflang", ""), "href": c.get("href", "")})
                elif n == "image":
                    e["images"] += 1
            if e["loc"]:
                entries.append(e)
        return "urlset", entries, ""
    return "unknown", [], "Root element is <%s>, not urlset or sitemapindex" % kind


def discover(base, robots_sitemaps, cfg, ua, log=print, limit=200):
    """Returns {"sitemaps": [{url,status,kind,count,bytes,error,parent}], "urls": {url: [sitemap,...]},
    "hreflang": {url: [alternates]}, "lastmod": {url: str}}"""
    seen, out = set(), {"sitemaps": [], "urls": {}, "hreflang": {}, "lastmod": {}}
    queue = [(u, "robots.txt") for u in robots_sitemaps] + [(urljoin(base, p), "guess") for p in COMMON]
    while queue and len(seen) < limit:
        sm, parent = queue.pop(0)
        if sm in seen:
            continue
        seen.add(sm)
        status, text, final, size = fetch.fetch_text(sm, cfg, ua)
        if parent == "guess" and (status != 200 or "<" not in text[:500]):
            continue
        kind, entries, err = parse_xml(text) if status == 200 else ("unknown", [], "HTTP %s" % status)
        if parent == "guess" and kind == "unknown":
            continue
        rec = {"url": sm, "status": status, "kind": kind, "count": len(entries), "bytes": size,
               "error": err, "parent": parent,
               "bot_block": fetch.bot_block(status, {}, text[:65536].encode("utf-8", "ignore")) if status != 200 else ""}
        out["sitemaps"].append(rec)
        if kind == "index":
            for e in entries:
                queue.append((e["loc"], sm))
        elif kind == "urlset":
            for e in entries:
                out["urls"].setdefault(e["loc"], []).append(sm)
                if e["alternates"]:
                    out["hreflang"][e["loc"]] = e["alternates"]
                if e["lastmod"]:
                    out["lastmod"][e["loc"]] = e["lastmod"]
        log("Sitemap %s: %s %s" % (sm, kind, len(entries)))
    # a sitemap found by guess is only kept once (index children also appear as entries)
    return out
