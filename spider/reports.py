"""Reports, bulk exports, URL detail panes, XML sitemaps, crawl comparison and tree data,
all read from the crawl database."""
import csv
import io
import json
from collections import Counter, defaultdict
from datetime import datetime
from urllib.parse import urlparse
from xml.sax.saxutils import escape

from . import db as DB, tabs as T
from .issues import ISSUES, JS_SENSITIVE, NOT_LISTED


def js_site(con):
    """JavaScript-built site crawled HTML-only (stored by the analysis; worked out live while still crawling)."""
    v = DB.get_meta(con, "js_site")
    if v is not None and DB.get_meta(con, "analysed_at") is not None:
        return bool(v)
    if (DB.get_meta(con, "cfg") or {}).get("rendering") in ("js", "smart"):
        return False
    ok, fw = con.execute("SELECT COUNT(*), SUM(COALESCE(json_extract(slim,'$.framework'),'') != '') FROM urls WHERE done=1 "
                         "AND internal=1 AND kind='html' AND status BETWEEN 200 AND 299").fetchone()
    return bool(ok and fw and fw >= max(1, ok // 3))


def _slim(con, url):
    row = con.execute("SELECT id, slim, heavy FROM urls WHERE url=?", (url,)).fetchone()
    if not row:
        return None, None, None
    return row[0], json.loads(row[1] or "{}"), DB.unpack(row[2]) if row[2] else {}


def _status_map(con, urls):
    out = {}
    urls = list(set(urls))
    for i in range(0, len(urls), 500):
        chunk = urls[i:i + 500]
        q = "SELECT url, status, json_extract(slim,'$.indexability_status') FROM urls WHERE url IN (%s)" % ",".join("?" * len(chunk))
        for u, st, ix in con.execute(q, chunk):
            out[u] = (st, ix)
    return out


# ---------------- URL details (lower window) ----------------
def details(con, url):
    uid, s, hv = _slim(con, url)
    if uid is None:
        return None
    page = hv.get("page") or {}
    rpage = hv.get("rpage") or {}
    summary = [(k, v) for k, v in [
        ("Address", url), ("Status Code", s.get("status")), ("Status", s.get("status_text")), ("Content Type", s.get("content_type")),
        ("Indexability", s.get("indexability")), ("Indexability Status", s.get("indexability_status")),
        ("Crawl Depth", s.get("crawl_depth")), ("Response Time (s)", s.get("response_time")), ("Size (bytes)", s.get("size")),
        ("Transferred (bytes)", s.get("transferred")), ("HTTP Version", s.get("http_version")), ("Last Modified", s.get("last_modified")),
        ("Redirect URL", s.get("redirect_url") or s.get("meta_refresh_url") or s.get("js_redirect")), ("Found From", s.get("found_from")),
        ("Found Via", s.get("found_type")), ("Robots.txt Rule", s.get("robots_rule")), ("Link Score", s.get("link_score")),
        ("Unique Inlinks", s.get("unique_inlinks")), ("Unique Outlinks", s.get("unique_outlinks")), ("Title", s.get("title1")),
        ("Meta Description", s.get("desc1")), ("H1", s.get("h1_1")), ("Canonical", s.get("canon1")),
        ("Meta Robots", s.get("meta_robots1")), ("Word Count", s.get("word_count")), ("Readability", s.get("readability")),
        ("Language", s.get("lang")), ("Sitemaps", s.get("in_sitemaps")), ("Error", s.get("error"))] if v not in (None, "")]
    inl = []
    for src, typ, anchor, alt, rel, nf, pos, js in con.execute(
            "SELECT u.url, l.type, l.anchor, l.alt, l.rel, l.nofollow, l.pos, l.js FROM links l JOIN urls u ON u.id=l.src "
            "WHERE l.dst=? LIMIT 5000", (url,)):
        inl.append({"from": src, "type": typ, "anchor": anchor or alt or "", "follow": "No" if nf else "Yes", "rel": rel or "",
                    "position": pos or "", "js": "Yes" if js else ""})
    outl, imgs, res = [], [], []
    rows = con.execute("SELECT dst, type, anchor, alt, rel, nofollow, pos, js, target, has_alt, w, h FROM links WHERE src=?",
                       (uid,)).fetchall()
    st = _status_map(con, [r[0] for r in rows])
    for dst, typ, anchor, alt, rel, nf, pos, js, target, has_alt, w, h in rows:
        code = st.get(dst, ("", ""))[0]
        if typ == "Hyperlink":
            outl.append({"to": dst, "status": code, "anchor": anchor or alt or "", "follow": "No" if nf else "Yes", "rel": rel or "",
                         "target": target or "", "position": pos or "", "js": "Yes" if js else ""})
        elif typ == "Image":
            imgs.append({"url": dst, "alt": alt if has_alt else "(no alt attribute)", "width": w or "", "height": h or "",
                         "status": code})
        else:
            res.append({"url": dst, "type": typ, "status": code})
    flags = [f for (f,) in con.execute("SELECT DISTINCT fid FROM flags WHERE uid=?", (uid,))]
    hide = NOT_LISTED | (JS_SENSITIVE if js_site(con) else set()) | {i["id"] for i in DB.get_meta(con, "sample_unchecked") or []}
    issues = [{"id": f, "type": ISSUES[f][0], "priority": ISSUES[f][1], "desc": ISSUES[f][2], "fix": ISSUES[f][3]}
              for f in flags if f in ISSUES and f not in hide]
    out = {
        "url": url, "summary": summary, "inlinks": inl, "outlinks": outl[:3000], "images": imgs, "resources": res[:1000],
        "headers": sorted((hv.get("headers") or {}).items()), "cookies": hv.get("cookies") or [],
        "serp": {"title": s.get("title1", ""), "desc": s.get("desc1", ""), "url": url, "title_px": s.get("title_px"),
                 "desc_px": s.get("desc_px")},
        "structured_data": hv.get("sd") or {},
        "jsonld": (rpage.get("jsonld") if rpage.get("jsonld") else page.get("jsonld")) or [],
        "duplicates": {"exact": [x.strip() for x in (s.get("exact_dup_of") or "").split(",") if x.strip()],
                       "near": s.get("near_dups") or []},
        "chain": chain_for(con, url) if (s.get("redirect_url") or s.get("meta_refresh_url") or s.get("js_redirect")) else None,
        "render": hv.get("render") or {}, "mobile": hv.get("mobile"), "screenshot": s.get("screenshot", ""),
        "headings": (rpage.get("headings") or page.get("headings") or [])[:100],
        "hreflang": s.get("hreflang_all") or s.get("hreflang") or [], "broken_bookmarks": s.get("broken_bookmarks") or [],
        "mixed": hv.get("mixed") or [], "psi": {k: v for k, v in s.items() if k.startswith("psi_")} or None,
        "custom": {"search": s.get("custom_search"), "extract": s.get("custom_extract")},
        "issues": issues,
    }
    if s.get("used_on") is not None:
        out["image_usage"] = [{"page": p, "alt": a if ha else "(no alt attribute)", "width": w or "", "height": h or ""}
                              for p, a, ha, w, h in con.execute(
                                  "SELECT u.url, l.alt, l.has_alt, l.w, l.h FROM links l JOIN urls u ON u.id=l.src "
                                  "WHERE l.dst=? AND l.type IN ('Image','BgImage') LIMIT 2000", (url,))]
    return out


def chain_for(con, url):
    chain, seen, cur, loop = [], set(), url, False
    while cur and len(chain) < 25:
        row = con.execute("SELECT status, slim FROM urls WHERE url=?", (cur,)).fetchone()
        if not row:
            chain.append({"url": cur, "status": "not crawled", "type": ""})
            break
        s = json.loads(row[1] or "{}")
        tgt = s.get("redirect_url") or s.get("meta_refresh_url") or s.get("http_refresh") or s.get("js_redirect")
        typ = "HTTP Redirect" if s.get("redirect_url") else "Meta Refresh" if s.get("meta_refresh_url") else \
            "HTTP Refresh" if s.get("http_refresh") else "JavaScript" if s.get("js_redirect") else ""
        chain.append({"url": cur, "status": row[0], "type": typ, "indexability": s.get("indexability_status") or s.get("indexability")})
        if not tgt:
            break
        seen.add(cur)
        from urllib.parse import urldefrag
        cur = urldefrag(tgt)[0]
        if cur in seen:
            loop = True
            chain.append({"url": cur, "status": "", "type": "LOOP"})
            break
    return {"chain": chain, "hops": len(chain) - 1, "loop": loop}


# ---------------- reports ----------------
REPORTS = {
    "crawl_overview": "Crawl Overview", "issues": "Issues Overview", "redirects": "All Redirects",
    "redirect_chains": "Redirect Chains", "redirects_to_errors": "Redirects To Errors", "canonical_chains": "Canonical Chains",
    "non_indexable_canonicals": "Non-Indexable Canonicals", "insecure_content": "Insecure Content", "serp_summary": "SERP Summary",
    "orphan_pages": "Orphan Pages", "hreflang": "Hreflang Entries", "pagination": "Pagination",
    "structured_data": "Structured Data Validation", "http_headers": "HTTP Header Summary", "cookies": "Cookie Summary",
    "crawl_path": "Crawl Path", "js_console": "JavaScript Console Log", "accessibility": "Accessibility Violations",
    "pagespeed": "PageSpeed Opportunities", "sitemaps": "XML Sitemaps Found", "parameters": "URL Parameters Found",
    "all_inlinks": "Bulk: All Inlinks", "all_outlinks": "Bulk: All Outlinks", "all_anchor_text": "Bulk: All Anchor Text",
    "external_links": "Bulk: External Links", "broken_links": "Bulk: Links To 4xx/5xx/No Response",
    "redirect_links": "Bulk: Links To Redirects", "images_missing_alt": "Bulk: Images Missing Alt (with source page)",
    "all_images": "Bulk: All Image Usage", "near_duplicates": "Bulk: Near & Exact Duplicates",
}


def _flag_slims(con, fid):
    for url, slim in con.execute("SELECT url, slim FROM urls WHERE id IN (SELECT uid FROM flags WHERE fid=?) ORDER BY id", (fid,)):
        yield url, json.loads(slim or "{}")


def report(con, name):
    if name == "crawl_overview":
        rows = [[k.replace("_", " ").title(), v] for k, v in (DB.get_meta(con, "counts") or {}).items()]
        counts = T.filter_counts(con)
        for tab in T.TAB_MAP:
            for f in T.tab_filters(tab, counts):
                if f["count"]:
                    rows.append(["%s: %s" % (tab, f["name"]), f["count"]])
        return ["Metric", "Value"], rows
    if name == "issues":
        return ["Issue", "Type", "Priority", "URLs", "Description", "How To Fix"], \
               [["%s: %s" % (i["tab"], i["name"]), i["type"], i["priority"], i["count"], i["desc"], i["fix"]]
                for i in DB.get_meta(con, "issues") or []]
    if name in ("redirects", "redirect_chains", "redirects_to_errors"):
        red = {}
        for url, slim in con.execute("SELECT url, slim FROM urls WHERE json_extract(slim,'$.redirect_url') IS NOT NULL "
                                     "OR json_extract(slim,'$.meta_refresh_url') IS NOT NULL OR json_extract(slim,'$.js_redirect') IS NOT NULL "
                                     "OR json_extract(slim,'$.http_refresh') IS NOT NULL"):
            red[url] = json.loads(slim)
        if name == "redirects":
            st = _status_map(con, [s.get("redirect_url") or s.get("meta_refresh_url") or s.get("http_refresh") or s.get("js_redirect") for s in red.values()])
            rows = []
            for u, s in red.items():
                t = s.get("redirect_url") or s.get("meta_refresh_url") or s.get("http_refresh") or s.get("js_redirect")
                typ = s.get("redirect_type") or ("Meta Refresh" if s.get("meta_refresh_url") else "JavaScript" if s.get("js_redirect") else "HTTP Refresh")
                rows.append([u, s.get("status"), typ, t, st.get(t, ("not crawled",))[0], s.get("inlinks", 0)])
            return ["Address", "Status Code", "Redirect Type", "Redirect URL", "Redirect URL Status", "Inlinks"], rows
        targets = set()
        for s in red.values():
            t = s.get("redirect_url") or s.get("meta_refresh_url") or s.get("http_refresh") or s.get("js_redirect")
            targets.add(t)
        rows = []
        for u, s in red.items():
            if u in targets or not s.get("internal"):
                continue
            ch = chain_for(con, u)
            fs = ch["chain"][-1].get("status")
            bad = ch["loop"] or fs in (0, "not crawled") or (isinstance(fs, int) and fs >= 400)
            if name == "redirect_chains" and ch["hops"] < 2 and not ch["loop"]:
                continue
            if name == "redirects_to_errors" and not bad:
                continue
            rows.append([u, s.get("inlinks", 0), ch["hops"], "Yes" if ch["loop"] else "", ch["chain"][-1]["url"], fs,
                         " -> ".join("%s [%s]" % (h["url"], h.get("status")) for h in ch["chain"])])
        return ["Address", "Inlinks", "Hops", "Loop", "Final Address", "Final Status", "Chain"], rows
    if name == "canonical_chains":
        canon = {}
        redirect = {}
        for url, slim in con.execute("SELECT url, slim FROM urls WHERE json_extract(slim,'$.canon_all') IS NOT NULL "
                                     "OR json_extract(slim,'$.redirect_url') IS NOT NULL"):
            s = json.loads(slim)
            if s.get("canon_all"):
                canon[url] = s["canon_all"][0]
            if s.get("redirect_url"):
                redirect[url] = s["redirect_url"]
        rows = []
        for u, c in canon.items():
            if c == u:
                continue
            chain, cur, seen = [u], c, {u}
            while cur and cur not in seen and len(chain) < 10:
                chain.append(cur)
                seen.add(cur)
                nxt = canon.get(cur)
                cur = nxt if nxt and nxt != cur else redirect.get(cur)
            if len(chain) > 2:
                rows.append([u, len(chain) - 1, " -> ".join(chain)])
        return ["Address", "Hops", "Chain"], rows
    if name == "non_indexable_canonicals":
        lst = list(_flag_slims(con, "Canonicals|Non-Indexable Canonical"))
        st = _status_map(con, [s["canon_all"][0] for _, s in lst if s.get("canon_all")])
        return ["Address", "Canonical", "Canonical Status", "Canonical Indexability"], \
               [[u, s["canon_all"][0], st.get(s["canon_all"][0], ("", ""))[0], st.get(s["canon_all"][0], ("", ""))[1]] for u, s in lst]
    if name == "insecure_content":
        rows = []
        for url, heavy in con.execute("SELECT url, heavy FROM urls WHERE id IN (SELECT uid FROM flags WHERE fid='Security|Mixed Content')"):
            for m in DB.unpack(heavy).get("mixed") or []:
                rows.append([url, m])
        return ["Page", "Insecure Resource"], rows
    if name == "serp_summary":
        return ["Address", "Title", "Title Length", "Title Pixel Width", "Description", "Description Length", "Description Pixel Width"], \
               [[u, s.get("title1", ""), s.get("title_len"), s.get("title_px"), s.get("desc1", ""), s.get("desc_len"), s.get("desc_px")]
                for u, s in _flag_slims(con, "Page Titles|All")]
    if name == "orphan_pages":
        return ["Address", "Status Code", "Indexability", "Sitemaps"], \
               [[u, s.get("status"), s.get("indexability_status") or s.get("indexability"), s.get("in_sitemaps", "")]
                for u, s in _flag_slims(con, "Sitemaps|Orphan URLs")]
    if name == "hreflang":
        lst = list(_flag_slims(con, "Hreflang|Contains Hreflang"))
        st = _status_map(con, [e[1] for _, s in lst for e in s.get("hreflang_all") or []])
        return ["Page", "Language", "Hreflang URL", "Source", "Target Status", "Target Indexability"], \
               [[u, e[0], e[1], e[2], st.get(e[1], ("not crawled", ""))[0], st.get(e[1], ("", ""))[1]]
                for u, s in lst for e in s.get("hreflang_all") or []]
    if name == "pagination":
        lst = list(_flag_slims(con, "Pagination|Contains Pagination"))
        st = _status_map(con, [x for _, s in lst for x in (s.get("next") or []) + (s.get("prev") or [])])
        return ["Page", "Rel", "URL", "Status"], [[u, rel, x, st.get(x, ("not crawled",))[0]] for u, s in lst
                                                  for rel in ("next", "prev") for x in s.get(rel) or []]
    if name == "structured_data":
        rows = []
        for url, heavy in con.execute("SELECT url, heavy FROM urls WHERE id IN (SELECT uid FROM flags WHERE fid='Structured Data|All')"):
            sd = DB.unpack(heavy).get("sd") or {}
            for kind, k in (("Parse error", "parse_errors"), ("Schema.org error", "errors"), ("Schema.org warning", "warnings"),
                            ("Rich result error", "rich_errors"), ("Rich result warning", "rich_warnings")):
                for m in sd.get(k) or []:
                    rows.append([url, kind, m])
        return ["Address", "Severity", "Message"], rows
    if name in ("http_headers", "cookies", "js_console", "accessibility"):
        cnt, seen, rows = Counter(), {}, []
        for url, heavy, slim in con.execute("SELECT url, heavy, slim FROM urls WHERE heavy IS NOT NULL"):
            hv = DB.unpack(heavy)
            if name == "http_headers":
                for k in hv.get("headers") or {}:
                    cnt[k] += 1
            elif name == "cookies":
                for ck in hv.get("cookies") or []:
                    parts = [x.strip() for x in ck.split(";")]
                    nm = parts[0].split("=", 1)[0]
                    a = {x.split("=", 1)[0].lower(): (x.split("=", 1)[1] if "=" in x else True) for x in parts[1:]}
                    if nm not in seen:
                        seen[nm] = [nm, a.get("domain", ""), a.get("path", ""), a.get("expires", a.get("max-age", "Session")),
                                    "Yes" if a.get("secure") else "No", "Yes" if a.get("httponly") else "No", a.get("samesite", ""), url]
            elif name == "js_console":
                for e in (hv.get("render") or {}).get("console_errors") or []:
                    rows.append([url, e])
            else:
                for v in hv.get("axe") or []:
                    rows.append([url, v["id"], v.get("impact"), v["help"], v["nodes"], " | ".join(v.get("sample") or []), v.get("url")])
        if name == "http_headers":
            return ["Header", "URLs"], [[k, v] for k, v in cnt.most_common()]
        if name == "cookies":
            return ["Name", "Domain", "Path", "Expires", "Secure", "HttpOnly", "SameSite", "First Seen On"], list(seen.values())
        if name == "js_console":
            return ["Page", "Console Error"], rows
        return ["Page", "Rule", "Impact", "Description", "Elements", "Sample Elements", "Help"], rows
    if name == "crawl_path":
        return ["Address", "Crawl Depth", "Found From", "Found Via"], \
               [[u, s.get("crawl_depth"), s.get("found_from", ""), s.get("found_type", "")]
                for u, s in ((u, json.loads(sl or "{}")) for u, sl in con.execute("SELECT url, slim FROM urls ORDER BY id"))]
    if name == "pagespeed":
        return ["Page", "Score", "Opportunity", "Savings (ms)", "Savings (KB)"], \
               [[u, s.get("psi_score"), o["title"], o["ms"], o["kb"]] for u, s in _flag_slims(con, "PageSpeed|All")
                for o in s.get("psi_opps") or []]
    if name == "sitemaps":
        return ["Sitemap", "Status", "Type", "URLs", "Size (bytes)", "Found Via", "Error"], \
               [[s["url"], s["status"], s["kind"], s["count"], s["bytes"], s["parent"], s["error"]] for s in DB.get_meta(con, "sitemaps", []) or []]
    if name == "parameters":
        return ["Parameter", "URLs"], [["?" + k, v] for k, v in DB.get_meta(con, "params", []) or []]
    if name in ("all_inlinks", "all_outlinks", "external_links", "broken_links", "redirect_links", "all_anchor_text"):
        cond = {"all_inlinks": "", "all_outlinks": "",
                "all_anchor_text": " AND l.type='Hyperlink'",
                "external_links": " AND l.type='Hyperlink' AND d.internal=0",
                "broken_links": " AND d.done=1 AND ((d.status=0 AND json_extract(d.slim,'$.blocked') IS NULL) OR d.status>=400)",
                "redirect_links": " AND d.status BETWEEN 300 AND 399"}[name]
        q = ("SELECT l.type, s.url, l.dst, l.anchor, l.alt, l.nofollow, d.status, json_extract(d.slim,'$.status_text'), l.pos, l.js "
             "FROM links l JOIN urls s ON s.id=l.src LEFT JOIN urls d ON d.url=l.dst WHERE 1=1" + cond + " ORDER BY s.id")
        rows = [[t, s_, d, a or "", al or "", "No" if nf else "Yes", st if st is not None else "not crawled", stt or "", pos or "",
                 "Yes" if js else ""] for t, s_, d, a, al, nf, st, stt, pos, js in con.execute(q)]
        return ["Type", "Source", "Destination", "Anchor", "Alt Text", "Follow", "Status Code", "Status", "Link Position", "JS Link"], rows
    if name in ("images_missing_alt", "all_images"):
        cond = " AND l.type='Image'" + (" AND (l.has_alt=0 OR l.alt='') AND l.deco=0" if name == "images_missing_alt" else "")
        q = ("SELECT s.url, l.dst, l.has_alt, l.alt, l.w, l.h, d.status, json_extract(d.slim,'$.size') FROM links l "
             "JOIN urls s ON s.id=l.src LEFT JOIN urls d ON d.url=l.dst WHERE 1=1" + cond + " ORDER BY s.id")
        return ["Page", "Image", "Alt Text", "Width", "Height", "Size (KB)", "Status"], \
               [[p, i, "(no alt attribute)" if not ha else a, w or "", h or "", round(sz / 1024.0, 1) if sz else "", st if st is not None else ""]
                for p, i, ha, a, w, h, st, sz in con.execute(q)]
    if name == "near_duplicates":
        rows = []
        for u, s in _flag_slims(con, "Content|Near Duplicates"):
            for o, p in s.get("near_dups") or []:
                rows.append([u, o, p, "Near"])
        for u, s in _flag_slims(con, "Content|Exact Duplicates"):
            for o in (s.get("exact_dup_of") or "").split(","):
                if o.strip():
                    rows.append([u, o.strip(), 100, "Exact"])
        return ["Address", "Duplicate Of", "Similarity %", "Type"], rows
    return ["Error"], [["Unknown report"]]


# ---------------- export helpers ----------------
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(v):
    """Crawled text (titles, alt text...) is attacker-controlled. A cell starting with = + - @ would run as a
    formula when a client opens the export in Excel, so it is prefixed with an apostrophe (shown as text)."""
    if isinstance(v, str) and v.startswith(FORMULA_START):
        return "'" + v
    return v


def to_csv(cols, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([safe_cell(c) for c in cols])
    w.writerows([safe_cell(v) for v in r] for r in rows)
    return buf.getvalue().encode("utf-8-sig")


def _sheet_name(n, seen):
    base = "".join(ch for ch in n if ch not in '[]:*?/\\<>')[:31] or "Sheet"
    nm, k = base, 2
    while nm in seen:
        nm = base[:28] + " %d" % k
        k += 1
    seen.add(nm)
    return nm


def to_xlsx(sheets):
    """sheets: [(name, cols, rows)]. Write-only mode keeps memory low on 100k+ rows (Excel max 1,048,575 rows/sheet)."""
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font, PatternFill
    wb = Workbook(write_only=True)
    seen = set()
    bold, fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="2F5D3A")
    for name, cols, rows in sheets:
        ws = wb.create_sheet(title=_sheet_name(name, seen))
        ws.freeze_panes = "A2"
        for i, c in enumerate(cols):
            from openpyxl.utils import get_column_letter
            ws.column_dimensions[get_column_letter(i + 1)].width = 60 if i == 0 else min(45, max(12, len(str(c)) + 2))
        hdr = []
        for c in cols:
            cell = WriteOnlyCell(ws, value=c)
            cell.font, cell.fill = bold, fill
            hdr.append(cell)
        ws.append(hdr)
        for k, r in enumerate(rows):
            if k >= 1048570:
                break
            ws.append([v if isinstance(v, (int, float)) or v is None else safe_cell(str(v)[:32000]) for v in r])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def full_workbook(con):
    sheets = [("Issues Overview",) + report(con, "issues")]
    for i in DB.get_meta(con, "issues") or []:
        if not i["id"]:
            continue
        tab, flt = i["id"].split("|", 1)
        if tab in T.TAB_MAP:
            cols, rows = T.all_rows(con, tab, flt)
            sheets.append(("%s - %s" % (tab[:10], flt), cols, rows))
    return to_xlsx(sheets)


# ---------------- XML sitemap generation ----------------
def sitemap_xml(con, include_images=False, include_lastmod=True, include_noindex=False, include_canonicalised=False):
    urls = []
    for url, slim in con.execute("SELECT url, slim FROM urls WHERE internal=1 AND kind='html' AND status BETWEEN 200 AND 299 ORDER BY id"):
        s = json.loads(slim)
        if not s.get("indexable"):
            st = s.get("indexability_status")
            if not ((st == "Noindex" and include_noindex) or (st == "Canonicalised" and include_canonicalised)):
                continue
        urls.append((url, s.get("last_modified")))
    files = []
    for i in range(0, max(1, len(urls)), 49999):
        part = urls[i:i + 49999]
        ns = ' xmlns:image="http://www.google.com/schemas/sitemap-image/1.1"' if include_images else ""
        lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"%s>' % ns]
        for u, lm in part:
            lines.append("  <url>\n    <loc>%s</loc>" % escape(u))
            if include_lastmod and lm:
                try:
                    lines.append("    <lastmod>%s</lastmod>" % datetime.strptime(lm, "%a, %d %b %Y %H:%M:%S GMT").strftime("%Y-%m-%d"))
                except Exception:
                    pass
            if include_images:
                for (img,) in con.execute("SELECT l.dst FROM links l JOIN urls s ON s.id=l.src JOIN urls d ON d.url=l.dst "
                                          "WHERE s.url=? AND l.type='Image' AND d.status=200 LIMIT 50", (u,)):
                    lines.append("    <image:image><image:loc>%s</image:loc></image:image>" % escape(img))
            lines.append("  </url>")
        lines.append("</urlset>")
        files.append("\n".join(lines))
    return files, len(urls)


# ---------------- crawl comparison ----------------
COMPARE_FIELDS = [("Title", "title1"), ("Meta Description", "desc1"), ("H1", "h1_1"), ("Status Code", "status"),
                  ("Indexability", "indexability_status"), ("Canonical", "canon1"), ("Word Count", "word_count"),
                  ("Crawl Depth", "crawl_depth"), ("Unique Inlinks", "unique_inlinks")]


def compare(ca, cb):
    """Added: now in filter, crawled before but not in it. New: not crawled before.
    Removed: left the filter, still crawled. Missing: no longer crawled."""
    def flagsets(con):
        d = defaultdict(set)
        for fid, url in con.execute("SELECT f.fid, u.url FROM flags f JOIN urls u ON u.id=f.uid"):
            d[fid].add(url)
        return d
    urls_a = {u for (u,) in ca.execute("SELECT url FROM urls")}
    urls_b = {u for (u,) in cb.execute("SELECT url FROM urls")}
    fa, fb = flagsets(ca), flagsets(cb)
    out = []
    for fid in sorted(set(fa) | set(fb)):
        if fid.endswith("|All"):
            continue
        before, now = fa.get(fid, set()), fb.get(fid, set())
        meta = ISSUES.get(fid)
        out.append({"id": fid, "type": meta[0] if meta else "", "priority": meta[1] if meta else "",
                    "previous": len(before), "current": len(now), "change": len(now) - len(before),
                    "added": sorted(u for u in now - before if u in urls_a)[:500],
                    "new": sorted(u for u in now - before if u not in urls_a)[:500],
                    "removed": sorted(u for u in before - now if u in urls_b)[:500],
                    "missing": sorted(u for u in before - now if u not in urls_b)[:500]})
    prev = {u: json.loads(s or "{}") for u, s in ca.execute("SELECT url, slim FROM urls WHERE kind='html'")}
    changes = []
    for u, s in cb.execute("SELECT url, slim FROM urls WHERE kind='html'"):
        if u not in prev:
            continue
        b, a = json.loads(s or "{}"), prev[u]
        for label, k in COMPARE_FIELDS:
            va, vb = a.get(k), b.get(k)
            if va != vb and not (va in (None, "") and vb in (None, "")):
                changes.append([u, label, va, vb])
                if len(changes) >= 20000:
                    break
    return {"filters": out, "changes": changes,
            "summary": {"previous_urls": len(urls_a), "current_urls": len(urls_b), "new_urls": len(urls_b - urls_a),
                        "missing_urls": len(urls_a - urls_b)}}


# ---------------- visualisation ----------------
def tree(con, start, host, kind="crawl", limit=3000):
    pages = [(u, json.loads(s or "{}")) for u, s in con.execute(
        "SELECT url, slim FROM urls WHERE internal=1 AND (kind='html' OR kind IS NULL OR kind='unknown') ORDER BY "
        "COALESCE(json_extract(slim,'$.crawl_depth'), 999), id LIMIT ?", (limit,))]
    if kind == "directory":
        root = {"name": host, "children": {}, "url": start}
        for u, s in pages:
            node = root
            for seg in [x for x in urlparse(u).path.split("/") if x]:
                node = node["children"].setdefault(seg, {"name": seg, "children": {}})
            node.update(url=u, status=s.get("status"), indexable=s.get("indexable"))

        def fix(n):
            ch = [fix(x) for x in n["children"].values()]
            d = {"name": n["name"], "url": n.get("url", ""), "status": n.get("status"), "indexable": n.get("indexable")}
            if ch:
                d["children"] = ch
            return d
        return fix(root)
    depth = {u: s.get("crawl_depth") for u, s in pages}
    nodes = {u: {"name": u, "url": u, "status": s.get("status"), "indexable": s.get("indexable"), "children": []} for u, s in pages}
    parent = {}
    ids = {}
    for u in nodes:
        r = con.execute("SELECT id FROM urls WHERE url=?", (u,)).fetchone()
        ids[r[0]] = u
    for u in nodes:
        d = depth.get(u)
        if not d:
            continue
        for (src,) in con.execute("SELECT src FROM links WHERE dst=? AND type='Hyperlink' LIMIT 200", (u,)):
            pu = ids.get(src)
            if pu and depth.get(pu) == d - 1:
                parent[u] = pu
                break
    roots, orphans = [], []
    for u in nodes:
        p = parent.get(u)
        if p:
            nodes[p]["children"].append(nodes[u])
        elif u == start:
            roots.append(nodes[u])
        else:
            orphans.append(nodes[u])
    root = roots[0] if roots else {"name": start, "url": start, "children": []}
    if orphans:
        root = {"name": "(crawl)", "url": "", "children": [root, {"name": "Unlinked / sitemap only / beyond view (%d)" % len(orphans),
                                                                 "url": "", "children": orphans[:300]}]}

    def strip(n):
        if not n["children"]:
            n.pop("children")
        else:
            for c in n["children"]:
                strip(c)
        return n
    return strip(root)
