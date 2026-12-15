"""Everything that can be decided from one URL on its own, computed the moment it is crawled:
the slim record (table columns), the heavy record (detail panes), link rows, and the
filters that need no other page. Site-wide checks run later in site.py."""
import re
from urllib.parse import urljoin, urlparse, unquote, parse_qsl

from . import langcodes, schema_validate
from .issues import AXE_OFF
from .parse import px

LINK_HDR = re.compile(r'<([^>]+)>\s*;([^,]*)')
SECURE_REF = {"no-referrer", "same-origin", "strict-origin", "strict-origin-when-cross-origin", "origin",
              "origin-when-cross-origin"}
SEARCH_KEYS = {"s", "q", "query", "search", "keyword", "keywords", "searchterm", "search_query", "k"}
TRACK_KEYS = re.compile(r"^(utm_|gclid$|fbclid$|_ga$|mc_cid$|mc_eid$|msclkid$)", re.I)
LOCAL_HOSTS = ("localhost", "127.0.0.1", "0.0.0.0", "::1")
KINDS = {"html": "HTML", "js": "JavaScript", "css": "CSS", "image": "Images", "pdf": "PDF", "media": "Media",
         "font": "Fonts", "xml": "XML", "other": "Other", "unknown": "Unknown"}
RES_TYPE = {"js": "JS", "css": "CSS", "iframe": "IFRAME", "media": "MEDIA", "image": "Image"}


def link_header(h, rel):
    out = []
    for m in LINK_HDR.finditer(h or ""):
        params = m.group(2).lower()
        if re.search(r'rel\s*=\s*"?[^";]*\b%s\b' % rel, params):
            hl = re.search(r'hreflang\s*=\s*"?([^";\s]+)', m.group(2), re.I)
            out.append((m.group(1).strip(), hl.group(1) if hl else ""))
    return out


def directives(meta_robots, x_robots):
    vals = list(meta_robots or [])
    if x_robots:
        vals.append(x_robots)
    d = set()
    for v in vals:
        v = v.lower()
        head = v.split(",")[0]
        if ":" in head and head.split(":")[0].strip() not in ("max-snippet", "max-image-preview", "max-video-preview",
                                                                "unavailable_after"):
            bot, v = v.split(":", 1)
            if bot.strip() not in ("googlebot", "googlebot-news", "robots"):
                continue
        for t in v.split(","):
            t = t.strip()
            if t:
                d.add(t.split(":")[0].strip())
    return d


def _keep(v):
    # note: 0 == False in Python, so compare by identity / type, never with `in (False, ...)`
    return v is not None and v is not False and not (isinstance(v, (str, list)) and len(v) == 0)


def _first(lst, i=0):
    return lst[i] if lst and len(lst) > i and lst[i] is not None else ""


def build(rec, page, rpage, render, cfg, crawl):
    """rec: fetch facts. page/rpage: parse() output (raw / rendered, may be None).
    Returns slim, heavy, link_rows(without src), flags."""
    norm = crawl.normalize
    url = rec["url"]
    h = rec.get("headers") or {}
    slim = {k: rec.get(k) for k in (
        "url", "internal", "kind", "status", "status_text", "error", "response_time", "size", "transferred",
        "http_version", "content_type", "last_modified", "redirect_url", "redirect_type", "meta_refresh_url",
        "http_refresh", "js_redirect", "depth", "found_from", "found_type", "sources", "blocked", "robots_rule",
        "html_size") if _keep(rec.get(k))}
    slim["url"] = url
    slim["internal"] = bool(rec.get("internal"))
    slim["x_robots"] = h.get("x-robots-tag", "")
    slim["folder_depth"] = len([s for s in urlparse(url).path.split("/") if s])
    heavy = {}
    links = []
    flags = []
    F = flags.append
    st = rec.get("status")
    internal = rec.get("internal")
    pre = "Internal" if internal else "External"
    kind = rec.get("kind") or "unknown"

    # ----- indexability (needs only this URL) -----
    pv = rpage or page
    canon_all, canon_http = [], []
    if page:
        canon_all = [norm(x) for x in page.get("canonicals") or [] if x]
        canon_http = [urljoin(url, x[0]) for x in link_header(h.get("link", ""), "canonical")]
        canon_all += [norm(x) for x in canon_http]
    d = directives((page or {}).get("meta_robots"), h.get("x-robots-tag", ""))
    if rec.get("blocked") and (st == 0 or cfg["robots"] != "ignore"):
        idx, why = False, "Blocked by Robots.txt"
    elif st is None:
        idx, why = None, ""
    elif st == 0:
        idx, why = False, "No Response"
    elif 300 <= st < 400:
        idx, why = False, "Redirected"
    elif rec.get("bot_block"):
        idx, why = False, "Blocked by Bot Protection"
    elif 400 <= st < 500:
        idx, why = False, "Client Error"
    elif st >= 500:
        idx, why = False, "Server Error"
    elif not (200 <= st < 300):
        idx, why = False, "Non-200"
    elif "noindex" in d or "none" in d:
        idx, why = False, "Noindex"
    elif rec.get("meta_refresh_url") or rec.get("http_refresh"):
        idx, why = False, "Redirected"
    elif canon_all and canon_all[0] != url:
        idx, why = False, "Canonicalised"
    else:
        idx, why = True, "Indexable"
    slim["indexable"] = idx
    slim["indexability"] = "" if idx is None else ("Indexable" if idx else "Non-Indexable")
    slim["indexability_status"] = "" if idx else why
    slim["directives"] = sorted(d)

    # ----- tab membership: Internal / External, Response Codes -----
    F(pre + "|All")
    F(pre + "|" + KINDS.get(kind, "Other"))
    F("Response Codes|All")
    F("Response Codes|%s All" % pre)
    if rec.get("blocked") and st == 0:
        F("Response Codes|%s Blocked by Robots.txt" % pre)
    elif st == 0:
        F("Response Codes|%s No Response" % pre)
    elif st is not None and 200 <= st < 300:
        F("Response Codes|%s Success (2xx)" % pre)
        if rec.get("meta_refresh_url"):
            F("Response Codes|%s Redirection (Meta Refresh)" % pre)
        if rec.get("http_refresh"):
            F("Response Codes|%s Redirection (HTTP Refresh)" % pre)
        if rec.get("js_redirect"):
            F("Response Codes|%s Redirection (JavaScript)" % pre)
    elif st is not None and 300 <= st < 400:
        F("Response Codes|%s Redirection (3xx)" % pre)
    elif rec.get("bot_block"):
        # a Cloudflare / Akamai / Imperva challenge page: the site refused the crawler, the page may well work
        F("Response Codes|%s Blocked by Bot Protection" % pre)
    elif st is not None and 400 <= st < 500:
        F("Response Codes|%s Client Error (4xx)" % pre)
    elif st is not None and st >= 500:
        F("Response Codes|%s Server Error (5xx)" % pre)
    if (render or {}).get("blocked_resources"):
        F("Response Codes|Internal Blocked Resource")

    # redirect edges
    for key, typ in (("redirect_url", "HTTP Redirect"), ("meta_refresh_url", "Meta Refresh"), ("http_refresh", "HTTP Refresh"),
                     ("js_redirect", "JavaScript Redirect")):
        if rec.get(key):
            links.append((norm(rec[key]), typ, "", "", "", 0, "", 0, "", None, None, None, None, None, None, None))

    # ----- bad content type (any internal 2xx resource) -----
    if internal and st and 200 <= st < 300:
        ct = (rec.get("content_type") or "").lower()
        path = urlparse(url).path.lower()
        bad = (not ct or (path.endswith(".css") and "text/css" not in ct) or
               (path.endswith(".js") and not ("javascript" in ct or "ecmascript" in ct)) or
               (re.search(r"\.(jpe?g|png|gif|webp|avif|svg)$", path) and not ct.startswith("image/")) or
               (page is not None and "html" not in ct))
        if bad:
            F("Security|Bad Content Type")
        if kind in ("js", "css") and (rec.get("size") or 0) > cfg["html_mb_max"] * 1024 * 1024:
            F("Validation|Resource Over 2MB")

    # ----- URL tab (internal pages) -----
    if internal and (kind in ("html", "unknown") or page is not None):
        p = urlparse(url)
        path = unquote(p.path)
        F("URL|All")
        if any(ord(ch) > 127 for ch in unquote(p.path + p.query)):
            F("URL|Non ASCII Characters")
        if "_" in p.path:
            F("URL|Underscores")
        if p.path != p.path.lower():
            F("URL|Uppercase")
        if "//" in p.path:
            F("URL|Multiple Slashes")
        segs = [s for s in path.split("/") if s]
        if len(segs) != len(set(segs)):
            F("URL|Repetitive Path")
        if " " in path or " " in unquote(p.query):
            F("URL|Contains A Space")
        qkeys = [k.lower() for k, _ in parse_qsl(p.query, keep_blank_values=True)]
        if re.search(r"/search(/|$)|/catalogsearch/", p.path, re.I) or SEARCH_KEYS & set(qkeys):
            F("URL|Internal Search")
        if p.query:
            F("URL|Parameters")
            slim["params"] = sorted(set(qkeys))
        if any(TRACK_KEYS.match(k) for k in qkeys):
            F("URL|GA Tracking Parameters")
        if len(url) > cfg["url_max"]:
            F("URL|Over 115 Characters")

    if not page or not (st and 200 <= st < 300) or not internal:
        if render:
            heavy["render"] = render
        heavy["headers"] = h
        heavy["cookies"] = rec.get("cookies") or []
        return slim, heavy, links, flags

    # ================= internal HTML 2xx page =================
    scan = page.get("scan") or {}
    out_head = scan.get("outside_head", {})

    # ----- page summary for tables -----
    heads_from = pv
    t, ds, kw, h1, h2 = pv.get("titles") or [], pv.get("descriptions") or [], pv.get("keywords") or [], pv.get("h1") or [], pv.get("h2") or []
    if rpage:
        # the server HTML has it but the browser copy does not: the app had not finished (or briefly failed) when
        # the page was read. Search engines read the server HTML too, so the page is not missing it.
        t, ds = t or page.get("titles") or [], ds or page.get("descriptions") or []
        if not [x for x in h1 if x] and [x for x in page.get("h1") or [] if x]:
            h1, h2, heads_from = page.get("h1"), page.get("h2") or [], page
    t0, d0 = _first(t), _first(ds)
    slim.update({
        "title1": t0, "title2": _first(t, 1), "title_count": len(t), "title_len": len(t0), "title_px": px(t0, "title"),
        "desc1": d0, "desc2": _first(ds, 1), "desc_count": len(ds), "desc_len": len(d0), "desc_px": px(d0, "desc"),
        "kw1": _first(kw), "kw_count": len(kw),
        "h1_1": _first(h1), "h1_2": _first(h1, 1), "h1_count": len([x for x in h1 if x]), "h1_len": len(_first(h1)),
        "h2_1": _first(h2), "h2_2": _first(h2, 1), "h2_count": len([x for x in h2 if x]), "h2_len": len(_first(h2)),
        "heading_order": " > ".join("H%d" % x["level"] for x in (heads_from.get("headings") or [])[:12]),
        "meta_robots1": _first(page.get("meta_robots")), "meta_robots2": _first(page.get("meta_robots"), 1),
        "meta_refresh": page.get("meta_refresh", ""),
        "canon1": _first(page.get("canonicals")), "canon_raw": page.get("canonicals_raw") or [],
        "canon_all": canon_all, "canon_http": canon_http,
        "next": [norm(x) for x in page.get("next", [])], "prev": [norm(x) for x in page.get("prev", [])],
        "word_count": pv.get("word_count", 0), "wps": pv.get("words_per_sentence"), "flesch": pv.get("flesch"),
        "readability": pv.get("readability", ""), "text_ratio": pv.get("text_ratio"), "content_hash": pv.get("content_hash", ""),
        "page_hash": page.get("page_hash", ""), "lang": pv.get("lang", ""), "viewport": page.get("viewport", ""),
        "framework": page.get("framework", ""), "uncrawlable_links": page.get("uncrawlable_links", 0),
        "hsts": h.get("strict-transport-security", ""), "csp": h.get("content-security-policy", "")[:300],
        "xcto": h.get("x-content-type-options", ""), "xfo": h.get("x-frame-options", ""), "refpol": h.get("referrer-policy", ""),
        "invalid_in_head": ", ".join(scan.get("invalid_in_head") or []), "head_tags": scan.get("head_tags"),
        "body_tags": scan.get("body_tags"), "plugins": page.get("plugins", 0), "mobile_alt": _first(page.get("mobile_alt")),
    })
    hl = [[x["lang"], norm(x["href"]), "HTML"] for x in page.get("hreflang", [])]
    hl += [[lang, norm(urljoin(url, href)), "HTTP"] for href, lang in link_header(h.get("link", ""), "alternate") if lang]
    slim["hreflang"] = hl

    # ----- links / resources / images -> rows -----
    host_internal = crawl.is_internal
    oi, oe = [], []
    ids_seen = set()
    for pg, js in ((page, 0), ({"links": (rpage or {}).get("js_links", [])} if rpage else {"links": []}, 1)):
        for l in pg.get("links", []):
            dst = norm(l["url"])
            if not dst:
                continue
            frag = l["url"] if "#" in l["url"] else None
            links.append((dst, "Hyperlink", l["anchor"][:300], (l.get("alt") or "")[:300], l["rel"], 1 if l["nofollow"] else 0,
                          l["pos"], js, l["target"], frag, None, None, None, None, l["path_type"], (l.get("aria") or "")[:200]))
            (oi if host_internal(dst) else oe).append((dst, l, js))
    imgs = pv.get("images", [])
    for im in imgs:
        links.append((norm(im["url"]), "Image", "", (im["alt"] or "")[:500] if im["has_alt"] else "", "", 0, "", 0, "", None,
                      1 if im["has_alt"] else 0, 1 if im["decorative"] else 0, im.get("width") or "", im.get("height") or "",
                      "", ""))
    for b in pv.get("background_images", []):
        links.append((norm(b), "BgImage", "", "", "", 0, "", 0, "", None, None, None, None, None, "", ""))
    for r_ in page.get("resources", []):
        if r_["type"] == "image" and r_["url"] in pv.get("background_images", []):
            continue
        links.append((norm(r_["url"]), RES_TYPE.get(r_["type"], r_["type"].upper()), "", "", "", 0, "", 0, "", None,
                      None, None, None, None, "", ""))
    for c_ in canon_all:
        links.append((c_, "Canonical", "", "", "canonical", 0, "head", 0, "", None, None, None, None, None, "", ""))
    for n in slim["next"]:
        links.append((n, "Rel Next", "", "", "next", 0, "head", 0, "", None, None, None, None, None, "", ""))
    for n in slim["prev"]:
        links.append((n, "Rel Prev", "", "", "prev", 0, "head", 0, "", None, None, None, None, None, "", ""))
    for lang, href, src in hl:
        links.append((href, "Hreflang", lang, "", "alternate", 0, "head", 0, "", None, None, None, None, None, "", ""))

    slim["outlinks"] = len(oi)
    slim["unique_outlinks"] = len({x[0] for x in oi})
    slim["unique_js_outlinks"] = len({x[0] for x in oi if x[2]})
    slim["external_outlinks"] = len(oe)
    slim["unique_external_outlinks"] = len({x[0] for x in oe})
    slim["image_count"] = len(imgs)

    # ----- security -----
    https = url.startswith("https://")
    F("Security|All")
    F("Security|HTTPS URLs" if https else "Security|HTTP URLs")
    mixed = [x["url"] for x in page.get("resources", []) + page.get("images", []) if x["url"].startswith("http://")]
    if https and mixed:
        F("Security|Mixed Content")
        heavy["mixed"] = mixed[:100]
    slim["mixed_count"] = len(mixed) if https else 0
    forms = page.get("forms", [])
    if https and any(f["action"].startswith("http://") for f in forms):
        F("Security|Form URL Insecure")
    if not https and forms:
        F("Security|Form On HTTP URL")
    if any(l["unsafe_blank"] for _, l, _ in oe):
        F("Security|Unsafe Cross-Origin Links")
    if any((x.get("raw") or "").startswith("//") for x in page.get("resources", []) + page.get("images", [])):
        F("Security|Protocol-Relative Resource Links")
    if https and not h.get("strict-transport-security"):
        F("Security|Missing HSTS Header")
    csp = h.get("content-security-policy", "")
    if not csp:
        F("Security|Missing Content-Security-Policy Header")
    if h.get("x-content-type-options", "").lower().strip() != "nosniff":
        F("Security|Missing X-Content-Type-Options Header")
    if not h.get("x-frame-options") and "frame-ancestors" not in csp:
        F("Security|Missing X-Frame-Options Header")
    rp = [x.strip().lower() for x in h.get("referrer-policy", "").split(",") if x.strip()]
    if not rp or rp[-1] not in SECURE_REF:
        F("Security|Missing Secure Referrer-Policy Header")

    # ----- titles / descriptions / keywords / headings (duplicates are site-wide) -----
    F("Page Titles|All")
    if not t0:
        F("Page Titles|Missing")
    else:
        if len(t0) > cfg["title_max"]: F("Page Titles|Over 60 Characters")
        if len(t0) < cfg["title_min"]: F("Page Titles|Below 30 Characters")
        if slim["title_px"] > cfg["title_px_max"]: F("Page Titles|Over 561 Pixels")
        if slim["title_px"] < cfg["title_px_min"]: F("Page Titles|Below 200 Pixels")
        if h1 and h1[0] and h1[0].strip().lower() == t0.strip().lower(): F("Page Titles|Same As H1")
    if len(t) > 1: F("Page Titles|Multiple")
    if out_head.get("title"): F("Page Titles|Outside <head>")
    F("Meta Description|All")
    if not d0:
        F("Meta Description|Missing")
    else:
        if len(d0) > cfg["desc_max"]: F("Meta Description|Over 155 Characters")
        if len(d0) < cfg["desc_min"]: F("Meta Description|Below 70 Characters")
        if slim["desc_px"] > cfg["desc_px_max"]: F("Meta Description|Over 985 Pixels")
        if slim["desc_px"] < cfg["desc_px_min"]: F("Meta Description|Below 400 Pixels")
    if len(ds) > 1: F("Meta Description|Multiple")
    if out_head.get("meta:description"): F("Meta Description|Outside <head>")
    F("Meta Keywords|All")
    if not _first(kw): F("Meta Keywords|Missing")
    if len(kw) > 1: F("Meta Keywords|Multiple")
    heads = heads_from.get("headings") or []
    F("H1|All")
    if not slim["h1_count"]:
        F("H1|Missing")
    else:
        if len(h1[0]) > cfg["h1_max"]: F("H1|Over 70 Characters")
        if heads and heads[0]["level"] != 1: F("H1|Non-Sequential")
    if slim["h1_count"] > 1: F("H1|Multiple")
    if pv.get("h1_alt"): F("H1|Alt Text In H1")
    F("H2|All")
    if not slim["h2_count"]:
        F("H2|Missing")
    elif len(h2[0]) > cfg["h2_max"]:
        F("H2|Over 70 Characters")
    if len(h2) > 1: F("H2|Multiple")
    lv = [x["level"] for x in heads]
    if any(lv[i + 1] - lv[i] > 1 for i in range(len(lv) - 1)): F("H2|Non-Sequential")

    # ----- content (duplicates site-wide) -----
    F("Content|All")
    if idx and pv.get("word_count", 0) < cfg["low_content_words"]: F("Content|Low Content Pages")
    if pv.get("soft404_text"): F("Content|Soft 404 Pages")
    fre = pv.get("flesch")
    if fre is not None and 30 <= fre < 50: F("Content|Readability Difficult")
    if fre is not None and fre < 30: F("Content|Readability Very Difficult")
    if pv.get("lorem"): F("Content|Lorem Ipsum Placeholder")

    # ----- canonicals (non-indexable target / unlinked are site-wide) -----
    F("Canonicals|All")
    if canon_all:
        F("Canonicals|Contains Canonical")
        F("Canonicals|Self Referencing" if canon_all[0] == url else "Canonicals|Canonicalised")
    elif idx:
        F("Canonicals|Missing")
    if len(canon_all) > 1:
        F("Canonicals|Multiple Conflicting" if len(set(canon_all)) > 1 else "Canonicals|Multiple")
    raw = page.get("canonicals_raw") or []
    if any(x and not re.match(r"^https?://", x, re.I) for x in raw): F("Canonicals|Canonical Is Relative")
    if page.get("canonical_bad_attr"): F("Canonicals|Invalid Attribute In Annotation")
    if any("#" in (x or "") for x in raw + canon_http): F("Canonicals|Contains Fragment URL")
    if out_head.get("canonical"): F("Canonicals|Outside <head>")

    # ----- pagination (non-200 / unlinked / sequence are site-wide) -----
    nx, pvv = slim["next"], slim["prev"]
    if nx or pvv:
        F("Pagination|All")
        F("Pagination|Contains Pagination")
        if nx and not pvv: F("Pagination|First Page")
        if pvv:
            F("Pagination|Paginated 2+ Pages")
            if idx is False: F("Pagination|Non-Indexable")
        linked = {norm(l["url"]) for l in page.get("links", [])}
        if any(x not in linked for x in nx + pvv): F("Pagination|Pagination URL Not In Anchor Tag")
        if len(nx) > 1 or len(pvv) > 1: F("Pagination|Multiple Pagination URLs")
        if url in nx or url in pvv: F("Pagination|Pagination Loop")

    # ----- directives -----
    F("Directives|All")
    if "noindex" not in d and "none" not in d: F("Directives|Index")
    if "nofollow" not in d and "none" not in d: F("Directives|Follow")
    for tok, name in (("noindex", "Noindex"), ("nofollow", "Nofollow"), ("none", "None"), ("noarchive", "NoArchive"),
                      ("nosnippet", "NoSnippet"), ("max-snippet", "Max-Snippet"), ("max-image-preview", "Max-Image-Preview"),
                      ("max-video-preview", "Max-Video-Preview"), ("noodp", "NoODP"), ("noydir", "NoYDIR"),
                      ("noimageindex", "NoImageIndex"), ("notranslate", "NoTranslate"), ("unavailable_after", "Unavailable_After")):
        if tok in d: F("Directives|" + name)
    if page.get("meta_refresh"): F("Directives|Refresh")
    if out_head.get("meta:robots"): F("Directives|Outside <head>")
    if out_head.get("hreflang"): F("Hreflang|Outside <head>")

    # ----- JavaScript -----
    if any("#!" in (l.get("raw") or "") for l in page.get("links", [])): F("JavaScript|Uses Old AJAX Crawling Scheme URLs")
    if page.get("ajax_fragment_meta"): F("JavaScript|Uses Old AJAX Crawling Scheme Meta Fragment Tag")
    if rpage:
        F("JavaScript|All")
        rv = render or {}
        raw_wc, ren_wc = page.get("word_count", 0), rpage.get("word_count", 0)
        slim.update({"raw_word_count": raw_wc, "rendered_word_count": ren_wc, "word_count_change": ren_wc - raw_wc,
                     "js_word_pct": round(100.0 * max(0, ren_wc - raw_wc) / ren_wc, 1) if ren_wc else 0,
                     "html_title": _first(page.get("titles")), "rendered_title": _first(rpage.get("titles")),
                     "html_h1": _first(page.get("h1")), "rendered_h1": _first(rpage.get("h1")),
                     "html_canonical": _first(page.get("canonicals")), "rendered_canonical": _first(rpage.get("canonicals")),
                     "js_outlinks_unique": len({l["url"] for l in rpage.get("js_links", [])}),
                     "console_errors": len(rv.get("console_errors") or []), "blocked_resources": len(rv.get("blocked_resources") or []),
                     "screenshot": rv.get("screenshot", "")})
        if rv.get("blocked_resources"): F("JavaScript|Pages With Blocked Resources")
        if any(host_internal(norm(l["url"])) for l in rpage.get("js_links", [])): F("JavaScript|Contains JavaScript Links")
        if ren_wc - raw_wc >= 50 and ren_wc >= raw_wc * 1.1: F("JavaScript|Contains JavaScript Content")
        d_ren = directives(rpage.get("meta_robots"), h.get("x-robots-tag", ""))
        if ("noindex" in d or "none" in d) and not ("noindex" in d_ren or "none" in d_ren): F("JavaScript|Noindex Only In Original HTML")
        if ("nofollow" in d or "none" in d) and not ("nofollow" in d_ren or "none" in d_ren): F("JavaScript|Nofollow Only In Original HTML")
        for key, name in (("titles", "Page Title"), ("descriptions", "Meta Description"), ("h1", "H1")):
            a, b = _first(page.get(key)).strip(), _first(rpage.get(key)).strip()
            if not a and b: F("JavaScript|%s Only In Rendered HTML" % name)
            elif a and b and a != b: F("JavaScript|%s Updated By JavaScript" % name)
        ca = [norm(x) for x in page.get("canonicals") or [] if x]
        cb = [norm(x) for x in rpage.get("canonicals") or [] if x]
        if not ca and cb: F("JavaScript|Canonical Only In Rendered HTML")
        elif ca and cb and ca[0] != cb[0]: F("JavaScript|Canonical Mismatch")
        if rv.get("console_errors"): F("JavaScript|Pages With JavaScript Errors")

    # ----- links (inlink-based ones are site-wide) -----
    F("Links|All")
    nd = set(x.lower() for x in cfg["non_descriptive_anchors"])
    if not [x for x in oi if x[0] != url]: F("Links|Pages Without Internal Outlinks")
    if any(l["nofollow"] for _, l, _ in oi): F("Links|Internal Nofollow Outlinks")
    if any(not l["anchor"] and not l["alt"] and not l.get("aria") for _, l, _ in oi): F("Links|Internal Outlinks With No Anchor Text")
    if any(l["anchor"] and re.sub(r"[^\w\s]", "", l["anchor"]).strip().lower() in nd for _, l, _ in oi):
        F("Links|Non-Descriptive Anchor Text In Internal Outlinks")
    if slim["unique_external_outlinks"] > cfg["high_external_outlinks"]: F("Links|Pages With High External Outlinks")
    if slim["unique_outlinks"] > cfg["high_internal_outlinks"]: F("Links|Pages With High Internal Outlinks")
    if (urlparse(crawl.start).hostname or "") not in LOCAL_HOSTS and \
            any(urlparse(l["url"]).hostname in LOCAL_HOSTS for l in page.get("links", [])):
        F("Links|Outlinks To Localhost")
    if page.get("uncrawlable_links"): F("Links|Pages With Uncrawlable Internal Outlinks")

    # ----- structured data -----
    if cfg["structured_data"]:
        src = rpage if rpage and (rpage.get("jsonld") or rpage.get("microdata")) else page
        v = schema_validate.validate_page(src)
        heavy["sd"] = v
        slim.update({"sd_errors": len(v["errors"]), "sd_warnings": len(v["warnings"]), "sd_rich_errors": len(v["rich_errors"]),
                     "sd_rich_warnings": len(v["rich_warnings"]), "sd_parse_errors": len(v["parse_errors"]),
                     "sd_formats": ", ".join(v["formats"]), "sd_types": ", ".join(v["types"][:12])})
        F("Structured Data|All")
        if v["formats"] or v["parse_errors"]:
            F("Structured Data|Contains Structured Data")
        elif idx:
            F("Structured Data|Missing")
        if v["errors"]: F("Structured Data|Validation Errors")
        if v["warnings"]: F("Structured Data|Validation Warnings")
        if v["parse_errors"]: F("Structured Data|Parse Errors")
        if v["rich_errors"]: F("Structured Data|Rich Result Validation Errors")
        if v["rich_warnings"]: F("Structured Data|Rich Result Validation Warnings")
        for f in v["formats"]:
            F("Structured Data|%s URLs" % f)

    # ----- mobile -----
    F("Mobile|All")
    if not page.get("viewport"): F("Mobile|Viewport Not Set")
    if page.get("plugins"): F("Mobile|Unsupported Plugins")
    if page.get("mobile_alt"): F("Mobile|Mobile Alternate Link")
    m = (render or {}).get("mobile") or {}
    if m and "error" not in m:
        slim.update({"vw": m.get("vw"), "sw": m.get("sw"), "small_targets": m.get("small_targets"),
                     "small_text_pct": round(100.0 * m["font_small"] / m["font_total"]) if m.get("font_total") else 0})
        if m.get("overflow"): F("Mobile|Content Not Sized Correctly")
        if m.get("font_total", 0) > 200 and m.get("font_small", 0) / float(m["font_total"]) > 0.4: F("Mobile|Illegible Font Size")
        if m.get("small_targets", 0) > 0: F("Mobile|Target Size")
        heavy["mobile"] = m

    # ----- accessibility -----
    ax = (render or {}).get("axe")
    if ax is not None:
        ax = [v for v in ax if v.get("id") not in AXE_OFF]
        F("Accessibility|All")
        slim["axe_count"] = len(ax)
        slim["axe_serious"] = sum(1 for v in ax if v.get("impact") in ("critical", "serious"))
        slim["axe_rules"] = ", ".join(v["id"] for v in ax[:15])
        slim["axe_meta"] = [[v["help"], v["id"], v.get("impact") or "", ", ".join(t for t in v.get("tags", []) if t.startswith("wcag")),
                             v.get("url", "")] for v in ax]
        if ax: F("Accessibility|All Violations")
        for v in ax:
            F("Accessibility|" + v["help"])
        heavy["axe"] = ax

    # ----- validation -----
    F("Validation|All")
    if scan.get("invalid_in_head"): F("Validation|Invalid HTML Elements In <head>")
    if scan.get("body_before_html"): F("Validation|<body> Element Preceding <html>")
    if scan.get("head_not_first"): F("Validation|<head> Not First In <html> Element")
    if scan.get("head_tags", 1) == 0: F("Validation|Missing <head> Tag")
    if scan.get("head_tags", 0) > 1: F("Validation|Multiple <head> Tags")
    if scan.get("body_tags", 1) == 0: F("Validation|Missing <body> Tag")
    if scan.get("body_tags", 0) > 1: F("Validation|Multiple <body> Tags")
    if (rec.get("html_size") or 0) > cfg["html_mb_max"] * 1024 * 1024: F("Validation|HTML Document Over 2MB")

    # ----- custom -----
    cs = rec.get("custom_search") or {}
    for rule in cfg.get("custom_search") or []:
        n = cs.get(rule["name"], 0)
        if (n > 0) if rule.get("mode", "contains") == "contains" else (n == 0):
            F("Custom Search|" + rule["name"])
    if cs:
        slim["custom_search"] = cs
    ce = rec.get("custom_extract") or {}
    for rule in cfg.get("custom_extraction") or []:
        if ce.get(rule["name"]):
            F("Custom Extraction|" + rule["name"])
    if ce:
        slim["custom_extract"] = ce
    if cfg.get("custom_search"):
        F("Custom Search|All")
    if cfg.get("custom_extraction"):
        F("Custom Extraction|All")

    # ----- heavy record for detail panes -----
    heavy.update({
        "headers": h, "cookies": rec.get("cookies") or [],
        "page": {k: page.get(k) for k in ("titles", "descriptions", "keywords", "meta_robots", "canonicals", "canonicals_raw",
                                         "headings", "lang", "viewport", "og", "jsonld", "jsonld_errors", "microdata", "rdfa",
                                         "ids", "text", "resources", "forms", "scan", "base_href")},
        "rpage": {k: rpage.get(k) for k in ("titles", "descriptions", "h1", "headings", "canonicals", "jsonld", "ids", "text")} if rpage else None,
        "render": {k: v for k, v in (render or {}).items() if k not in ("mobile", "axe")} if render else None,
    })
    if rec.get("render_skipped"):
        # this page type adds its H1, text and links with JavaScript (checked on a rendered sample of the same
        # type): do not judge this page on its server HTML
        from .issues import JS_SENSITIVE
        flags = [f for f in flags if f not in JS_SENSITIVE]
        slim["render_skipped"] = rec["render_skipped"]
        slim["h1_note"] = "Added by JavaScript (checked on sample pages of %s)" % rec["render_skipped"]
    elif (cfg.get("rendering") == "js" or rec.get("render_needed")) and page and not rpage and (page.get("framework") or rec.get("render_needed")):
        slim["render_failed"] = True
        # this page of a JavaScript site could not be rendered: do not judge it on the empty server HTML
        from .issues import JS_SENSITIVE
        flags = [f for f in flags if f not in JS_SENSITIVE]
    return slim, heavy, links, flags
