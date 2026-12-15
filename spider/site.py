"""Site-wide crawl analysis over the database: everything that needs more than one URL.
Inlinks, crawl depth, link score, duplicates, redirect chains, canonical/pagination/hreflang
targets, orphans, images, broken bookmarks. Written to scale to hundreds of thousands of URLs:
links are streamed from SQLite and the graph work uses numpy arrays."""
import json
import math
import time
from array import array
from collections import defaultdict
from urllib.parse import unquote

import numpy as np

from . import db as DB, langcodes, minhash
from .issues import AXE_OFF, ISSUES, JS_SENSITIVE, LINK_SENSITIVE, NOT_LISTED, prio_rank, type_rank




def run(path, crawl, log=print, limit_hit=False, stopped=False, checked=False):
    t0 = time.time()
    cfg = crawl.cfg
    norm = crawl.normalize
    con = DB.connect(path)
    flags = defaultdict(set)              # fid -> set(uid)  (site-wide flags only)
    upd = defaultdict(dict)               # uid -> slim fields to merge

    # ---------- 1. compact records ----------
    R = {}
    uid_of = {}
    for uid, url, slim in con.execute("SELECT id, url, slim FROM urls WHERE done=1"):
        s = json.loads(slim or "{}")
        uid_of[url] = uid
        if s.get("uncrawled"):
            continue
        R[uid] = {k: s.get(k) for k in (
            "url", "internal", "kind", "status", "indexable", "indexability_status", "redirect_url", "meta_refresh_url",
            "http_refresh", "js_redirect", "canon_all", "next", "prev", "hreflang", "title1", "desc1", "h1_1", "h2_1", "kw1",
            "content_hash", "sources", "blocked", "framework", "size", "params", "axe_meta", "response_time", "vw",
            "title_count", "found_type", "render_skipped", "render_failed")}
    log("Analysis: %d URLs loaded (%.0fs)" % (len(R), time.time() - t0))

    def ok_html(u):
        r = R.get(u)
        return r is not None and r.get("internal") and r.get("title_count") is not None and r.get("status") and 200 <= r["status"] < 300
    html = [u for u, r in R.items() if r.get("internal") and r.get("kind") == "html"]
    ok_pages = [u for u in html if ok_html(u)]
    indexable = {u for u in R if R[u].get("indexable")}

    # ---------- 2. hyperlink inlinks ----------
    inl_count = defaultdict(int)
    srcs_of = defaultdict(set)           # dst uid -> unique src uids (not self)
    js_srcs = defaultdict(set)
    fol, nof = set(), set()
    for dst, cnt in con.execute("SELECT dst, COUNT(*) FROM links WHERE type='Hyperlink' GROUP BY dst"):
        d = uid_of.get(dst)
        if d:
            inl_count[d] = cnt
    for src, dst, mxjs, mnnf, mxnf in con.execute(
            "SELECT src, dst, MAX(js), MIN(nofollow), MAX(nofollow) FROM links WHERE type='Hyperlink' GROUP BY src, dst"):
        d = uid_of.get(dst)
        if not d or d == src:
            continue
        srcs_of[d].add(src)
        if mxjs:
            js_srcs[d].add(src)
        if mnnf == 0:
            fol.add(d)
        if mxnf == 1:
            nof.add(d)
    linked = set(srcs_of)
    total_pages = max(1, len(html))
    log("Analysis: inlinks done (%.0fs)" % (time.time() - t0))

    # ---------- 3. crawl depth (BFS over followed edges) ----------
    max_id = max(R) if R else 0
    max_id = max(max_id, max(uid_of.values()) if uid_of else 0)
    es, ed = array("i"), array("i")
    ps, pd = array("i"), array("i")
    for src, dst, typ, nf in con.execute("SELECT src, dst, type, nofollow FROM links"):
        d = uid_of.get(dst)
        if not d:
            continue
        if typ == "Hyperlink" and nf and not cfg["follow_nofollow"]:
            continue
        es.append(src)
        ed.append(d)
        if typ == "Hyperlink" and not nf:
            ps.append(src)
            pd.append(d)
    es, ed = np.frombuffer(es, dtype=np.int32), np.frombuffer(ed, dtype=np.int32)
    order = np.argsort(es, kind="stable")
    es_s, ed_s = es[order], ed[order]
    indptr = np.searchsorted(es_s, np.arange(max_id + 2))
    depth = {}
    if cfg["mode"] == "spider":
        starts = [uid_of.get(norm(crawl.start))]
    else:
        starts = [uid_of.get(norm(u)) for u in cfg["list_urls"]]
    frontier = [s for s in starts if s]
    for s in frontier:
        depth[s] = 0
    lvl = 0
    while frontier:
        lvl += 1
        nxt = []
        for u in frontier:
            for t in ed_s[indptr[u]:indptr[u + 1]].tolist():
                if t not in depth:
                    depth[t] = lvl
                    nxt.append(t)
        frontier = nxt
    log("Analysis: crawl depth done (%.0fs)" % (time.time() - t0))

    # ---------- 4. link score (PageRank, followed internal hyperlinks, redirects resolved) ----------
    def resolve(u):
        seen = set()
        while u in R and R[u].get("redirect_url") and u not in seen:
            seen.add(u)
            nu = uid_of.get(norm(R[u]["redirect_url"]))
            if not nu:
                break
            u = nu
        return u
    nodes = ok_pages
    idx = {u: i for i, u in enumerate(nodes)}
    n = len(nodes)
    link_score = {}
    if n:
        ps_a, pd_a = np.frombuffer(ps, dtype=np.int32), np.frombuffer(pd, dtype=np.int32)
        redir_cache = {}
        s_l, d_l = [], []
        for s, d in zip(ps_a.tolist(), pd_a.tolist()):
            if s not in idx:
                continue
            if d not in idx:
                if d not in redir_cache:
                    redir_cache[d] = resolve(d)
                d = redir_cache[d]
            if d in idx and d != s:
                s_l.append(idx[s])
                d_l.append(idx[d])
        if s_l:
            key = np.unique(np.array(s_l, dtype=np.int64) * n + np.array(d_l, dtype=np.int64))
            S, D = key // n, key % n
            outdeg = np.bincount(S, minlength=n).astype(float)
            pr = np.full(n, 1.0 / n)
            for _ in range(30):
                contrib = pr[S] / outdeg[S]
                dangling = pr[outdeg == 0].sum()
                pr = 0.15 / n + 0.85 * (np.bincount(D, weights=contrib, minlength=n) + dangling / n)
            lo, hi = pr.min(), pr.max()
            for u, i in idx.items():
                link_score[u] = int(round(100 * (math.log(pr[i]) - math.log(lo)) / (math.log(hi) - math.log(lo)))) if hi > lo else 100
        else:
            link_score = {u: 100 for u in nodes}
    log("Analysis: link score done (%.0fs)" % (time.time() - t0))

    # ---------- 5. redirect chains ----------
    chains = {}
    for u, r in R.items():
        if not r.get("internal") or not (r.get("redirect_url") or r.get("meta_refresh_url") or r.get("js_redirect") or r.get("http_refresh")):
            continue
        chain, seen, cur, loop = [], set(), u, False
        while True:
            cr = R.get(cur)
            if cr is None:
                break
            tgt = cr.get("redirect_url") or cr.get("meta_refresh_url") or cr.get("http_refresh") or cr.get("js_redirect")
            chain.append(cur)
            if not tgt:
                break
            seen.add(cur)
            nxt = uid_of.get(norm(tgt))
            if not nxt:
                chain.append(None)
                break
            if nxt in seen:
                loop = True
                break
            cur = nxt
            if len(chain) > 20:
                break
        hops = len(chain) if loop else len(chain) - 1
        chains[u] = (hops, loop)
        upd[u]["redirect_hops"] = hops
        if loop:
            flags["Response Codes|Internal Redirect Loop"].add(u)
        elif hops >= 2:
            flags["Response Codes|Internal Redirect Chain"].add(u)

    # ---------- 6. duplicates ----------
    for key, fid in (("title1", "Page Titles|Duplicate"), ("desc1", "Meta Description|Duplicate"), ("h1_1", "H1|Duplicate"),
                     ("h2_1", "H2|Duplicate"), ("kw1", "Meta Keywords|Duplicate")):
        groups = defaultdict(list)
        for u in ok_pages:
            if u in indexable and R[u].get(key) and not (key in ("h1_1", "h2_1") and (R[u].get("render_skipped") or R[u].get("render_failed"))):
                groups[R[u][key].strip().lower()].append(u)
        for g in groups.values():
            if len(g) > 1:
                flags[fid].update(g)
    by_hash = defaultdict(list)
    for u in ok_pages:
        # pages checked by sample only have the app shell's text: never compare them for duplicates
        # same text AND same title and H1: pages that only share their text (product variants, thin category
        # pages with the same boilerplate) are different pages; thin ones are reported as Low Content instead
        if u in indexable and R[u].get("content_hash") and not R[u].get("render_skipped") and not R[u].get("render_failed"):
            by_hash[(R[u]["content_hash"], (R[u].get("title1") or "").strip().lower(),
                     (R[u].get("h1_1") or "").strip().lower())].append(u)
    exact = {}
    for g in by_hash.values():
        if len(g) > 1:
            for u in g:
                exact[u] = g
                flags["Content|Exact Duplicates"].add(u)
                upd[u]["exact_dup_of"] = ", ".join(R[x]["url"] for x in g if x != u)[:400]
    stale_sigs = 0
    if cfg["near_duplicates"]:
        cand = set(u for u in ok_pages if u in indexable and not R[u].get("render_skipped") and not R[u].get("render_failed"))
        sigs, stale_sigs = {}, 0
        for uid, blob in con.execute("SELECT uid, sig FROM sigs"):
            if uid in cand and blob:
                sig = np.frombuffer(blob, dtype=np.uint64).tolist()
                if len(sig) == minhash.N:
                    sigs[uid] = sig
                else:
                    stale_sigs += 1    # made by an older, inaccurate version: needs a re-crawl
        near = minhash.near_duplicates(sigs, cfg["near_dup_threshold"])
        for u, lst in near.items():
            lst = [(o, p) for o, p in lst if not (u in exact and o in exact[u])]
            if lst:
                flags["Content|Near Duplicates"].add(u)
                upd[u]["closest_match"] = lst[0][1]
                upd[u]["near_dup_count"] = len(lst)
                upd[u]["near_dups"] = [[R[o]["url"], p] for o, p in lst[:30]]
    log("Analysis: duplicates done (%.0fs)" % (time.time() - t0))

    # ---------- 7. images ----------
    imgs = {}
    for src, dst, typ, alt, has_alt, deco, w, h in con.execute(
            "SELECT src, dst, type, alt, has_alt, deco, w, h FROM links WHERE type IN ('Image','BgImage')"):
        e = imgs.get(dst)
        if e is None:
            e = imgs[dst] = {"pages": set(), "missing_attr": 0, "empty_alt": 0, "long_alt": 0, "no_size": 0, "bg": False,
                             "alt": "", "w": "", "h": ""}
        e["pages"].add(src)
        if typ == "BgImage":
            e["bg"] = True
            continue
        if not has_alt and not deco:
            e["missing_attr"] += 1
        if has_alt and not alt and not deco:
            e["empty_alt"] += 1
        if alt and len(alt) > cfg["alt_max"]:
            e["long_alt"] += 1
        if not (w and h):
            e["no_size"] += 1
        if alt and not e["alt"]:
            e["alt"] = alt
        if w and not e["w"]:
            e["w"], e["h"] = w, h
    rendered_big = {}
    if cfg["rendering"] in ("js", "smart"):
        for uid, blob in con.execute("SELECT id, heavy FROM urls WHERE heavy IS NOT NULL AND json_extract(slim,'$.vw') IS NOT NULL"):
            m = DB.unpack(blob).get("mobile") or {}
            dpr = m.get("dpr", 1) or 1
            for im in m.get("imgs", []) or []:
                if im["dw"] >= 20 and im["nw"] > im["dw"] * dpr * 1.5:
                    rendered_big.setdefault(norm(im["src"]), "%sx%s shown, %sx%s file" % (im["dw"], im["dh"], im["nw"], im["nh"]))
    new_rows = []
    next_id = max_id + 1
    for url, e in imgs.items():
        uid = uid_of.get(url)
        if uid is None:
            uid = next_id
            next_id += 1
            uid_of[url] = uid
            new_rows.append((uid, url, 1 if crawl.is_internal(url) else 0,
                             json.dumps({"url": url, "uncrawled": True, "kind": "image", "internal": crawl.is_internal(url)})))
        f = flags
        f["Images|All"].add(uid)
        size = (R.get(uid) or {}).get("size") or 0
        if size and size > cfg["image_kb"] * 1024:
            f["Images|Over 100 KB"].add(uid)
        if e["missing_attr"]:
            f["Images|Missing Alt Attribute"].add(uid)
        if e["empty_alt"]:
            f["Images|Missing Alt Text"].add(uid)
        if e["long_alt"]:
            f["Images|Alt Text Over 100 Characters"].add(uid)
        if e["bg"]:
            f["Images|Background Images"].add(uid)
        if e["no_size"]:
            f["Images|Missing Size Attributes"].add(uid)
        if url in rendered_big:
            f["Images|Incorrectly Sized Images"].add(uid)
        upd[uid].update({"used_on": len(e["pages"]), "alt_text": e["alt"], "missing_alt": e["missing_attr"] or "",
                         "img_w": e["w"], "img_h": e["h"], "background": "Yes" if e["bg"] else "",
                         "rendered_size": rendered_big.get(url, "")})
    if new_rows:
        con.executemany("INSERT OR IGNORE INTO urls(id, url, done, internal, kind, slim) VALUES (?,?,1,?, 'image', ?)", new_rows)
    log("Analysis: images done (%.0fs)" % (time.time() - t0))

    # ---------- 8. canonicals / pagination ----------
    sm_uids = {uid_of.get(x) for (x,) in con.execute("SELECT DISTINCT url FROM sitemap_urls")}
    for u in ok_pages:
        r = R[u]
        cs = r.get("canon_all") or []
        if cs:
            t = uid_of.get(cs[0])
            if t and t != u and t in R and R[t].get("indexable") is False \
                    and R[t].get("indexability_status") != "Blocked by Bot Protection":   # unknown, not non-indexable
                flags["Canonicals|Non-Indexable Canonical"].add(u)
            if not t or t not in linked:
                flags["Canonicals|Unlinked"].add(u)
            # linked page canonicalised to a URL the site never links to or lists: the canonical fights the site's own signals
            if t and t != u and t in R and R[t].get("internal") and t not in linked and t not in sm_uids and u in linked:
                flags["Canonicals|Canonicalised To Unlinked URL"].add(u)
        nx, pv = r.get("next") or [], r.get("prev") or []
        if nx or pv:
            tg = [uid_of.get(x) for x in nx + pv]
            if any(t and t in R and R[t].get("status") is not None and not (200 <= R[t]["status"] < 300) for t in tg):
                flags["Pagination|Non-200 Pagination URLs"].add(u)
            if any(not t or t not in linked for t in tg):
                flags["Pagination|Unlinked Pagination URLs"].add(u)
            uu = r["url"]
            seq = any(uid_of.get(x) in R and R[uid_of[x]].get("title_count") is not None and uu not in (R[uid_of[x]].get("prev") or [])
                      for x in nx) or \
                any(uid_of.get(x) in R and R[uid_of[x]].get("title_count") is not None and uu not in (R[uid_of[x]].get("next") or [])
                    for x in pv)
            if seq:
                flags["Pagination|Sequence Error"].add(u)

    # ---------- 9. hreflang ----------
    sm_hl = defaultdict(list)
    for url, lang, href in con.execute("SELECT url, lang, href FROM sitemap_hreflang"):
        sm_hl[norm(url)].append([lang, norm(href), "Sitemap"])
    hl_of = {}
    for u in ok_pages:
        ent = list(R[u].get("hreflang") or []) + sm_hl.get(R[u]["url"], [])
        if ent:
            hl_of[u] = ent
    any_hl = bool(hl_of)
    canon_of = {u: (R[u].get("canon_all") or [None])[0] for u in ok_pages}
    for u in ok_pages:
        ent = hl_of.get(u)
        url = R[u]["url"]
        if not ent:
            if any_hl and u in indexable:
                flags["Hreflang|Missing"].add(u)
            continue
        flags["Hreflang|All"].add(u)
        flags["Hreflang|Contains Hreflang"].add(u)
        upd[u]["hreflang_all"] = ent[:50]
        codes = defaultdict(set)
        for lang, href, _ in ent:
            codes[lang.lower()].add(href)
        if any(len(v) > 1 for v in codes.values()):
            flags["Hreflang|Multiple Entries"].add(u)
        if any(not langcodes.valid(lang) for lang, _, _ in ent):
            flags["Hreflang|Incorrect Language & Region Codes"].add(u)
        if not any(href == url for _, href, _ in ent):
            flags["Hreflang|Missing Self Reference"].add(u)
        if "x-default" not in codes:
            flags["Hreflang|Missing X-Default"].add(u)
        if canon_of.get(u) and canon_of[u] != url:
            flags["Hreflang|Not Using Canonical"].add(u)
        f = dict(non200=False, unlinked=False, missing_ret=False, inconsistent=False, noncanon=False, noidx=False)
        for lang, href, _ in ent:
            if href == url:
                continue
            t = uid_of.get(href)
            if not t or t not in R:
                continue
            tr = R[t]
            if tr.get("status") is not None and not (200 <= tr["status"] < 300):
                f["non200"] = True
            if t not in linked:
                f["unlinked"] = True
            if tr.get("indexability_status") == "Noindex":
                f["noidx"] = True
            if canon_of.get(t) and canon_of[t] != href:
                f["noncanon"] = True
            their = hl_of.get(t)
            if their is not None:
                if not [1 for l2, h2, _ in their if h2 == url]:
                    f["missing_ret"] = True
                own = [l2.lower() for l2, h2, _ in their if h2 == href]
                if own and own[0] != lang.lower():
                    f["inconsistent"] = True
        for k, name in (("non200", "Non-200 Hreflang URLs"), ("unlinked", "Unlinked Hreflang URLs"), ("missing_ret", "Missing Return Links"),
                        ("inconsistent", "Inconsistent Language & Region Return Links"), ("noncanon", "Non-Canonical Return Links"),
                        ("noidx", "Noindex Return Links")):
            if f[k]:
                flags["Hreflang|" + name].add(u)

    # ---------- 10. inlink-based link checks ----------
    for u in ok_pages:
        d = depth.get(u)
        if u in indexable and d is not None and d >= cfg["high_crawl_depth"]:
            flags["Links|Pages With High Crawl Depth"].add(u)
        if u in srcs_of:
            if u in fol and u in nof:
                flags["Links|Follow & Nofollow Internal Inlinks To Page"].add(u)
            if u in nof and u not in fol:
                flags["Links|Internal Nofollow Inlinks Only"].add(u)
            if all(R.get(s, {}).get("indexable") is False for s in srcs_of[u]):
                flags["Links|Non-Indexable Page Inlinks Only"].add(u)

    # ---------- 11. sitemaps ----------
    sm_of = defaultdict(set)
    for url, smap in con.execute("SELECT url, sitemap FROM sitemap_urls"):
        sm_of[norm(url)].add(smap)
    sitemaps_meta = DB.get_meta(con, "sitemaps", []) or []
    have_sm = bool(sitemaps_meta)
    start_uid = uid_of.get(norm(crawl.start))
    for u, r in R.items():
        if not r.get("internal"):
            continue
        sms = sm_of.get(r["url"])
        if sms:
            upd[u]["in_sitemaps"] = " ".join(sorted(sms))[:500]
            flags["Sitemaps|All"].add(u)
            flags["Sitemaps|URLs In Sitemap"].add(u)
            if u not in linked and u != start_uid:
                flags["Sitemaps|Orphan URLs"].add(u)
            if r.get("indexable") is False:
                flags["Sitemaps|Non-Indexable URLs In Sitemap"].add(u)
            if len(sms) > 1:
                flags["Sitemaps|URLs In Multiple Sitemaps"].add(u)
        elif have_sm and r.get("indexable") and r.get("kind") == "html":
            flags["Sitemaps|All"].add(u)
            flags["Sitemaps|URLs Not In Sitemap"].add(u)
    site_issues = []
    for s in sitemaps_meta:
        if s["count"] > 50000:
            site_issues.append(["Sitemaps", "Issue", "High", "XML sitemap with over 50,000 URLs: %s" % s["url"]])
        if s["bytes"] > 50 * 1024 * 1024:
            site_issues.append(["Sitemaps", "Issue", "High", "XML sitemap over 50 MB: %s" % s["url"]])
        if s.get("bot_block"):
            site_issues.append(["Sitemaps", "Warning", "Low", "Sitemap could not be checked (blocked by %s bot protection): %s"
                                % (s["bot_block"], s["url"])])
        elif s["status"] != 200:
            site_issues.append(["Sitemaps", "Issue", "Medium", "Sitemap returns HTTP %s: %s" % (s["status"], s["url"])])
        elif s.get("error"):
            site_issues.append(["Sitemaps", "Issue", "Medium", "Sitemap could not be read (%s): %s" % (s["error"], s["url"])])
    if cfg["mode"] == "spider" and cfg["crawl_sitemaps"] and not have_sm:
        site_issues.append(["Sitemaps", "Warning", "Medium", "No XML sitemap found (checked robots.txt and common locations)."])

    # ---------- 12. broken bookmarks ----------
    frag_links = defaultdict(list)
    for src, frag in con.execute("SELECT src, frag FROM links WHERE frag IS NOT NULL AND type='Hyperlink'"):
        target, f = frag.split("#", 1)
        f = unquote(f)
        if not f or f.startswith(("!", "/", "?")) or f.lower() == "top" or "=" in f:
            continue
        t = uid_of.get(norm(target))
        if t and t in R and R[t].get("status") == 200 and R[t].get("title_count") is not None:
            frag_links[t].append((src, frag, f))
    bb = defaultdict(list)
    for t, lst in frag_links.items():
        row = con.execute("SELECT heavy FROM urls WHERE id=?", (t,)).fetchone()
        hv = DB.unpack(row[0]) if row and row[0] else {}
        ids = set((hv.get("page") or {}).get("ids") or []) | set(((hv.get("rpage") or {}) or {}).get("ids") or [])
        for src, frag, f in lst:
            if f not in ids:
                bb[src].append(frag)
    for src, lst in bb.items():
        flags["URL|Broken Bookmark"].add(src)
        upd[src]["broken_bookmarks"] = list(dict.fromkeys(lst))[:30]

    # ---------- 13. per-URL site fields ----------
    for u in R:
        f = upd[u]
        f["crawl_depth"] = depth.get(u)
        f["inlinks"] = inl_count.get(u, 0)
        f["unique_inlinks"] = len(srcs_of.get(u, ()))
        f["unique_js_inlinks"] = len(js_srcs.get(u, ()))
        f["pct_of_total"] = round(100.0 * f["unique_inlinks"] / total_pages, 1)
        if u in link_score:
            f["link_score"] = link_score[u]

    # ---------- 14. notices ----------
    notices = []
    if cfg["near_duplicates"] and stale_sigs:
        notices.append("Near duplicates were not checked: this crawl was made before the near-duplicate check was fixed. "
                       "Run the crawl again to check them.")
    if limit_hit:
        notices.append("The crawl stopped at the %s URL limit, so the site was not fully crawled. Link-based checks (inlinks, "
                       "orphan URLs, unlinked canonicals/pagination/hreflang, crawl depth) only cover what was crawled. Raise "
                       "Max URLs in Configuration > Limits, or Resume with a higher limit." % "{:,}".format(cfg["max_urls"]))
    if stopped and checked:
        notices.append("The crawl was stopped early. Pages flagged so far were double-checked, but link-based checks only "
                       "cover what was crawled. Press Resume to crawl the rest.")
    elif stopped:
        notices.append("The crawl was stopped early, before the end-of-crawl double-check, so pages flagged at a busy moment "
                       "(404, 403, 500 errors, no response, missing H1 or title, redirects) were not fetched again and some may be "
                       "false alarms. Link-based checks only cover what was crawled. Press Resume to finish and re-check them.")
    js_site = False
    if cfg.get("skip_query_urls"):
        notices.append("URLs with query strings (?...) were skipped by your settings. Pages that are only linked from those URLs "
                       "will show as orphans or with fewer inlinks than they really have.")
    if cfg["rendering"] not in ("js", "smart"):
        fws = defaultdict(int)
        for u in ok_pages:
            if R[u].get("framework"):
                fws[R[u]["framework"]] += 1
        if fws and max(fws.values()) >= max(1, len(ok_pages) // 3):
            name = max(fws, key=fws.get)
            js_site = True
            notices.append("This site is built with %s. Text-only mode reads the HTML the server sends; anything added by JavaScript "
                           "(often H1s, product text, links) is not seen. Re-crawl with Configuration > Rendering > JavaScript "
                           "(a few hundred pages is enough to check the templates)." % name)
    params = defaultdict(int)
    for r in R.values():
        for k in r.get("params") or []:
            params[k] += 1
    if params:
        top = sorted(params.items(), key=lambda x: -x[1])[:40]
        share = sum(1 for r in R.values() if r.get("params")) / float(max(1, len(html)))
        if share > 0.3:
            notices.append("%d%% of crawled pages are parameter URLs (most common: %s). If these are filters or sorting, tick "
                           "Configuration > Limits > 'Skip URLs with query strings' or exclude them, to crawl the real pages faster."
                           % (round(100 * share), ", ".join("?%s" % k for k, _ in top[:5])))
    else:
        top = []

    # ---------- smart rendering: page types checked by sample ----------
    skipped = {u for u, r in R.items() if r.get("render_skipped")}
    sampled_unchecked = []
    if skipped:
        for fid in JS_SENSITIVE:
            if fid in flags:
                flags[fid] -= skipped
        con.executemany("DELETE FROM flags WHERE uid=? AND fid=?", [(u, f) for u in skipped for f in JS_SENSITIVE])
        types = defaultdict(int)
        for u in skipped:
            types[R[u]["render_skipped"]] += 1
        # their JavaScript links were not read, so link-based checks cannot be trusted for the whole site
        sampled_unchecked = sorted(LINK_SENSITIVE)
        notices.append("Checked by sample: %s. On these page types the H1, text and links are added by JavaScript; Chrome "
                       "confirmed an H1 on every sample page, so the rest were read as HTML and are not judged on H1 or "
                       "content. Link-based checks (orphans, inlinks, crawl depth) are not reported because those pages' "
                       "JavaScript links were not read. Use Full JavaScript render for those." %
                       ", ".join("%s (%s pages)" % (k, "{:,}".format(v)) for k, v in sorted(types.items(), key=lambda x: -x[1])))

    # ---------- on-page gaps on pages not meant for Google (noindex, canonicalised, blocked): not reported ----------
    from .issues import INDEXABLE_ONLY
    gone = [(u, f) for f in INDEXABLE_ONLY for (u,) in con.execute("SELECT uid FROM flags WHERE fid=? AND site=0", (f,))
            if u in R and not R[u].get("indexable")]
    con.executemany("DELETE FROM flags WHERE uid=? AND fid=?", gone)

    # ---------- 15. write back ----------
    con.execute("DELETE FROM flags WHERE site=1")
    con.executemany("INSERT INTO flags(fid, uid, site) VALUES (?,?,1)", [(fid, u) for fid, us in flags.items() for u in us])
    batch = []
    for uid in list(upd):
        row = con.execute("SELECT slim FROM urls WHERE id=?", (uid,)).fetchone()
        if not row:
            continue
        s = json.loads(row[0] or "{}")
        s.update(upd[uid])
        batch.append((json.dumps(s, default=list), uid))
        if len(batch) >= 2000:
            con.executemany("UPDATE urls SET slim=? WHERE id=?", batch)
            batch = []
    if batch:
        con.executemany("UPDATE urls SET slim=? WHERE id=?", batch)

    # issues summary
    axe = {}
    for r in R.values():
        for help_, rid, impact, tags, url in r.get("axe_meta") or []:
            axe.setdefault(help_, {"id": rid, "impact": impact, "tags": tags, "url": url})
    off = ["Accessibility|" + h for h, v in axe.items() if v["id"] in AXE_OFF]
    if off:
        # audits from before the rule was switched off: drop its filter too
        con.executemany("DELETE FROM flags WHERE fid=?", [(f,) for f in off])
    issues = []
    for fid, cnt in con.execute("SELECT fid, COUNT(DISTINCT uid) FROM flags GROUP BY fid"):
        tab, name = fid.split("|", 1)
        meta = ISSUES.get(fid)
        if meta is None and tab == "Accessibility" and name in axe:
            v = axe[name]
            if "wcag" not in (v["tags"] or ""):
                continue      # axe "best practice" rules (landmarks, heading order...) stay in the tab, not the issue list
            pr = {"critical": "High", "serious": "High", "moderate": "Medium"}.get(v["impact"], "Low")
            meta = ("Warning", pr, "Fails WCAG (axe-core rule '%s', %s)." % (v["id"], v["tags"]), "See %s" % v["url"])
        if meta is None or not cnt or fid in NOT_LISTED:
            continue
        issues.append({"id": fid, "tab": tab, "name": name, "type": meta[0], "priority": meta[1], "count": cnt,
                       "desc": meta[2], "fix": meta[3]})
    js_unchecked = []
    sample_unchecked = [{"id": i["id"], "name": i["id"].replace("|", ": "), "count": i["count"]} for i in issues
                        if i["id"] in sampled_unchecked]
    issues = [i for i in issues if i["id"] not in sampled_unchecked]
    if js_site:
        # A JS-built site crawled HTML-only: these checks read the HTML the server sends, not the page people see
        # (the H1, product links and text are often added by JavaScript). They are NOT reported as problems; the
        # filters stay in their tabs, and the dashboard asks for a JavaScript-rendering crawl instead.
        js_unchecked = [{"id": i["id"], "name": i["id"].replace("|", ": "), "count": i["count"]} for i in issues
                        if i["id"] in JS_SENSITIVE]
        issues = [i for i in issues if i["id"] not in JS_SENSITIVE]
        # and their filters stay empty: listing pages under "H1: Missing" that do have an H1 in the browser
        # reads as an error however the banner explains it
        con.executemany("DELETE FROM flags WHERE fid=?", [(f,) for f in JS_SENSITIVE])
        if js_unchecked:
            notices.append("Not checked, because they need JavaScript rendering on this site: %s. Run a JavaScript crawl to check "
                           "them." % ", ".join(x["name"] for x in js_unchecked))
    for tab, typ, pr, text in site_issues:
        issues.append({"id": "", "tab": tab, "name": text, "type": typ, "priority": pr, "count": 1, "desc": text, "fix": ""})
    issues.sort(key=lambda x: (type_rank(x["type"]), prio_rank(x["priority"]), -x["count"]))

    rt = [r["response_time"] for u, r in R.items() if r.get("kind") == "html" and r.get("internal") and r.get("response_time") is not None]
    buckets = [("0-0.5s", 0, .5), ("0.5-1s", .5, 1), ("1-1.5s", 1, 1.5), ("1.5-2s", 1.5, 2), ("2-3s", 2, 3), ("3s+", 3, 1e9)]
    dist = defaultdict(int)
    for u in html:
        d = depth.get(u)
        dist["Orphan / sitemap only" if d is None else str(d) if d < 10 else "10+"] += 1
    depth_dist = sorted(dist.items(), key=lambda x: (x[0] == "Orphan / sitemap only", int(x[0].rstrip("+")) if x[0][0].isdigit() else 99))
    counts = {"total": len(R), "internal": sum(1 for r in R.values() if r.get("internal")),
              "external": sum(1 for r in R.values() if not r.get("internal")), "html": len(html),
              "indexable": len([u for u in html if R[u].get("indexable")]),
              "non_indexable": len([u for u in html if R[u].get("indexable") is False]),
              "blocked": sum(1 for r in R.values() if r.get("blocked"))}
    for k, v in (("issues", issues), ("notices", notices), ("counts", counts), ("js_site", js_site), ("js_unchecked", js_unchecked), ("sample_unchecked", sample_unchecked), ("axe_rules", axe), ("params", top),
                 ("response_times", [(b, sum(1 for x in rt if lo <= x < hi)) for b, lo, hi in buckets]),
                 ("depth_dist", depth_dist), ("analysed_at", time.time())):
        DB.set_meta(con, k, v)
    con.commit()
    con.close()
    log("Analysis complete in %.0fs: %d issue types." % (time.time() - t0, len(issues)))
