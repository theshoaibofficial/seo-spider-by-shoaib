"""Client-ready PDF audit (no AI): crawl facts, every issue with counts and fixes, example URLs.
Built as HTML and printed to PDF with the bundled headless Chromium."""
import html
import json
import time
from datetime import datetime

from . import db as DB
from .render import chrome_path

CSS = """
@page { size: A4; margin: 16mm 14mm; }
* { box-sizing: border-box; }
body { font: 10.5pt/1.45 -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; color: #1d2320; margin: 0; }
h1 { font-size: 24pt; margin: 0 0 4px; } h2 { font-size: 14pt; margin: 22px 0 8px; border-bottom: 2px solid #2f6b3f; padding-bottom: 4px; }
h3 { font-size: 11pt; margin: 14px 0 4px; }
.cover { padding: 30mm 0 10mm; border-bottom: 1px solid #ddd; margin-bottom: 8mm; }
.cover .site { font-size: 15pt; color: #2f6b3f; margin: 6px 0; } .muted { color: #6b746f; }
.kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin: 10px 0; }
.kpi { border: 1px solid #e2e6e2; border-radius: 8px; padding: 10px; } .kpi b { display: block; font-size: 17pt; }
.kpi span { font-size: 8.5pt; color: #6b746f; }
table { width: 100%; border-collapse: collapse; margin: 6px 0 10px; font-size: 9pt; }
th, td { text-align: left; padding: 5px 6px; border-bottom: 1px solid #e8ebe8; vertical-align: top; }
th { background: #f1f4f1; font-weight: 600; }
td.n { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.tag { display: inline-block; font-size: 7.5pt; font-weight: 700; border-radius: 3px; padding: 1px 5px; }
.Issue { background: #fee2e2; color: #b91c1c; } .Warning { background: #fef3c7; color: #a16207; } .Opportunity { background: #e0f2fe; color: #0369a1; }
.High { color: #b91c1c; font-weight: 600; } .Medium { color: #a16207; } .Low { color: #6b746f; }
.note { background: #fff7e0; border: 1px solid #f0d58a; border-radius: 6px; padding: 8px; margin: 6px 0; font-size: 9pt; }
.bar { display: flex; align-items: center; gap: 8px; margin: 3px 0; font-size: 9pt; } .bar .l { width: 140px; color: #555; }
.bar .b { flex: 1; height: 9px; background: #edf0ed; border-radius: 3px; overflow: hidden; } .bar .b i { display: block; height: 100%; background: #2f6b3f; }
.bar .v { width: 60px; text-align: right; }
.issue { page-break-inside: avoid; margin-bottom: 10px; } .urls { font-size: 8.3pt; color: #444; word-break: break-all; margin: 2px 0 0 12px; }
.pb { page-break-before: always; }
"""


def build_html(con, brand="", examples=8, color="#4f46e5", logo=None):
    e = html.escape
    cfg = DB.get_meta(con, "cfg") or {}
    counts = DB.get_meta(con, "counts") or {}
    issues = DB.get_meta(con, "issues") or []
    notices = DB.get_meta(con, "notices") or []
    prog = DB.get_meta(con, "progress") or {}
    rt = DB.get_meta(con, "response_times") or []
    depth = DB.get_meta(con, "depth_dist") or []
    started = DB.get_meta(con, "started_at") or time.time()
    site = cfg.get("start") or "(list mode)"
    by_type = {t: [i for i in issues if i["type"] == t] for t in ("Issue", "Warning", "Opportunity")}
    codes = {}
    for label, sql in (("2xx Success", "status BETWEEN 200 AND 299"), ("3xx Redirect", "status BETWEEN 300 AND 399"),
                       ("4xx Client Error", "status BETWEEN 400 AND 499"), ("5xx Server Error", "status >= 500"),
                       ("No response / blocked", "status = 0")):
        codes[label] = con.execute("SELECT COUNT(*) FROM urls WHERE internal=1 AND done=1 AND " + sql).fetchone()[0]
    avg_rt = con.execute("SELECT AVG(json_extract(slim,'$.response_time')) FROM urls WHERE internal=1 AND kind='html'").fetchone()[0]
    import base64
    import re as _re
    color = color if _re.match(r"^#[0-9a-fA-F]{6}$", color or "") else "#4f46e5"
    css = CSS.replace("#2f6b3f", color)
    h = ["<!doctype html><html><head><meta charset='utf-8'><style>%s</style></head><body>" % css]
    logo_html = ""
    if logo:
        logo_html = "<img src='data:image/png;base64,%s' style='max-height:60px;max-width:240px;margin-bottom:14px'>" % \
                    base64.b64encode(open(logo, "rb").read()).decode()
    from . import score as SC
    sc = SC.for_db(con)
    h.append("<div class='cover'>" + logo_html + "<div class='muted'>%s</div><h1>Technical SEO Audit</h1><div class='site'>%s</div>"
             "<div class='muted'>Crawled %s &middot; %s URLs &middot; %s rendering</div></div>" % (
                 e(brand or "Site audit"), e(site), datetime.fromtimestamp(started).strftime("%d %B %Y"),
                 "{:,}".format(prog.get("done", counts.get("total", 0))), {"js": "JavaScript", "smart": "Smart (HTML + Chrome where needed)"}.get(cfg.get("rendering"), "HTML")))
    v = sc["score"]
    score_col = "#6b746f" if v is None else "#15803d" if v >= 85 else "#a16207" if v >= 60 else "#b91c1c"
    h.append("<h2>Summary</h2><div class='kpis'><div class='kpi'><b style='color:%s'>%s<span style='font-size:10pt'>/100</span></b>"
             "<span>Site health (%s)%s</span></div>" % (score_col, sc["score"] if sc["score"] is not None else "-", sc["grade"],
                                                         "<br>needs a JavaScript-rendering crawl" if sc.get("js_caveat") else ""))
    for v, l in ((counts.get("html", 0), "HTML pages"), (counts.get("indexable", 0), "Indexable pages"),
                 (len(by_type["Issue"]), "Issue types to fix")):
        h.append("<div class='kpi'><b>%s</b><span>%s</span></div>" % ("{:,}".format(v), l))
    h.append("</div>")
    for n in notices:
        h.append("<div class='note'>%s</div>" % e(n))
    h.append("<h3>Response codes (internal URLs)</h3>")
    mx = max([1] + list(codes.values()))
    for k, v in codes.items():
        h.append("<div class='bar'><span class='l'>%s</span><span class='b'><i style='width:%.1f%%'></i></span><span class='v'>%s</span></div>"
                 % (e(k), 100.0 * v / mx, "{:,}".format(v)))
    if avg_rt:
        h.append("<p class='muted'>Average server response time for HTML pages: %.2fs.</p>" % avg_rt)
    if depth:
        h.append("<h3>Pages by clicks from the home page</h3>")
        mx = max([1] + [v for _, v in depth])
        for k, v in depth:
            h.append("<div class='bar'><span class='l'>%s</span><span class='b'><i style='width:%.1f%%'></i></span><span class='v'>%s</span></div>"
                     % (e(str(k)), 100.0 * v / mx, "{:,}".format(v)))
    h.append("<h2 class='pb'>All findings</h2><table><tr><th>Type</th><th>Priority</th><th>Finding</th><th class='n'>URLs</th></tr>")
    for i in issues:
        h.append("<tr><td><span class='tag %s'>%s</span></td><td class='%s'>%s</td><td>%s: %s%s</td><td class='n'>%s</td></tr>" % (
            i["type"], i["type"], i["priority"], i["priority"], e(i["tab"]), e(i["name"]),
            " <span class='muted'>(confirm with JS rendering)</span>" if i.get("js_caveat") else "", "{:,}".format(i["count"])))
    h.append("</table>")
    for t, title in (("Issue", "Issues to fix"), ("Warning", "Warnings to check"), ("Opportunity", "Opportunities")):
        if not by_type[t]:
            continue
        h.append("<h2 class='pb'>%s</h2>" % title)
        for i in by_type[t]:
            h.append("<div class='issue'><h3><span class='tag %s'>%s</span> %s: %s <span class='muted'>(%s URLs, %s priority)</span></h3>"
                     % (t, t, e(i["tab"]), e(i["name"]), "{:,}".format(i["count"]), i["priority"]))
            h.append("<div>%s</div>" % e(i["desc"]))
            if i.get("fix"):
                h.append("<div><b>How to fix:</b> %s</div>" % e(i["fix"]))
            if i.get("id"):
                ex = [u for (u,) in con.execute("SELECT u.url FROM urls u WHERE u.id IN (SELECT uid FROM flags WHERE fid=?) "
                                                "ORDER BY u.id LIMIT ?", (i["id"], examples))]
                if ex:
                    more = " &hellip; and %s more" % "{:,}".format(i["count"] - len(ex)) if i["count"] > len(ex) else ""
                    h.append("<div class='urls'>%s%s</div>" % ("<br>".join(e(u) for u in ex), more))
            h.append("</div>")
    psi = con.execute("SELECT url, json_extract(slim,'$.psi_score'), json_extract(slim,'$.psi_lcp'), json_extract(slim,'$.psi_cls'), "
                      "json_extract(slim,'$.psi_tbt') FROM urls WHERE json_extract(slim,'$.psi_score') IS NOT NULL "
                      "ORDER BY json_extract(slim,'$.psi_score') LIMIT 25").fetchall()
    if psi:
        h.append("<h2 class='pb'>Page speed (Lighthouse, %s)</h2><table><tr><th>Page</th><th class='n'>Score</th><th class='n'>LCP</th>"
                 "<th class='n'>CLS</th><th class='n'>TBT</th></tr>" % e(cfg.get("psi_strategy", "mobile")))
        for u, sc, lcp, cls, tbt in psi:
            h.append("<tr><td>%s</td><td class='n'>%s</td><td class='n'>%s</td><td class='n'>%s</td><td class='n'>%s</td></tr>" % (
                e(u), sc, "%.1fs" % (lcp / 1000.0) if lcp else "", cls if cls is not None else "", "%dms" % tbt if tbt else ""))
        h.append("</table>")
    h.append("<h2>How this audit was made</h2><p class='muted'>Site health = the percentage of crawled pages with no "
             "error-level Issue (%s of %s pages had at least one). Warnings and Opportunities do not lower it. "
             "Every page was fetched and checked with fixed, documented rules (the same checks as industry crawlers "
             "such as Screaming Frog). Counts are exact for the URLs crawled. The full URL lists for every finding are in "
             "the Excel export.</p></body></html>" % ("{:,}".format(sc["pages_with_issues"]), "{:,}".format(sc["pages"])))
    return "".join(h)


def build_pdf(con, out_path, brand="", color="#4f46e5", logo=None):
    from playwright.sync_api import sync_playwright
    doc = build_html(con, brand, color=color, logo=logo)
    with sync_playwright() as p:
        import os
        kw = {"headless": True, "chromium_sandbox": os.environ.get("SPIDER_CHROME_SANDBOX", "1") == "1"}
        cp = chrome_path()
        if cp:
            kw["executable_path"] = cp
        b = p.chromium.launch(**kw)
        pg = b.new_page()
        pg.set_content(doc, wait_until="load")
        pg.pdf(path=str(out_path), format="A4", print_background=True,
               display_header_footer=True, header_template="<span></span>",
               footer_template="<div style='font-size:8px;width:100%;text-align:center;color:#888'>"
                               "SEO Spider by Shoaib &middot; <span class='pageNumber'></span> / <span class='totalPages'></span></div>",
               margin={"top": "14mm", "bottom": "16mm", "left": "12mm", "right": "12mm"})
        b.close()
    return out_path
