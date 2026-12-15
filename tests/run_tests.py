"""Regression tests: crawl tests/site (known problems planted) and check every filter finds
exactly what it should, and nothing it should not. Also exercises every report, export, the PDF,
crawl comparison and resume. Run after any logic change:
    python3 -W ignore tests/run_tests.py"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from spider import crawler, db as DB, reports as RP, tabs as T  # noqa: E402

PORT = os.environ.get("TEST_PORT", "8799")      # another program on 8799: TEST_PORT=8789 python3 tests/run_tests.py
B = "http://127.0.0.1:" + PORT
srv = None
try:
    assert requests.get(B + "/", timeout=2).status_code == 200     # our test server, not some other program
except Exception:
    srv = subprocess.Popen([sys.executable, str(ROOT / "tests" / "serve.py"), PORT])
    time.sleep(1)

cid = crawler.create({"start": B + "/", "threads": 3})
crawler.Crawl(cid).run()
con = DB.connect(crawler.CRAWLS / cid / "crawl.db")
fails = []
F = {}
for fid, url in con.execute("SELECT f.fid, u.url FROM flags f JOIN urls u ON u.id=f.uid"):
    F.setdefault(fid, set()).add(url)
S = {u: json.loads(s) for u, s in con.execute("SELECT url, slim FROM urls")}


def has(fid, path, want=True):
    got = (B + path) in F.get(fid, set())
    if got != want:
        fails.append("%s %s %s" % ("MISSING" if want else "FALSE POSITIVE", fid, path))


def check(cond, msg):
    if not cond:
        fails.append(msg)


# response codes & redirects
has("Response Codes|Internal Client Error (4xx)", "/missing-page.html")
has("Response Codes|Internal Redirect Chain", "/old/redirect1")
has("Response Codes|Internal Redirect Chain", "/old/redirect2", False)
has("Response Codes|Internal Redirect Loop", "/loop-a")
has("Response Codes|Internal Blocked by Robots.txt", "/blog/fr.html")
# indexability
check(S[B + "/paint.html"]["indexability_status"] == "Noindex", "paint.html should be Noindex")
check(S[B + "/tools.html"]["indexability_status"] == "Canonicalised", "tools.html should be Canonicalised")
# head / validation
has("Validation|Invalid HTML Elements In <head>", "/tools.html")
has("Canonicals|Outside <head>", "/tools.html")
has("Page Titles|Outside <head>", "/blog/post.html", False)      # <svg><title> is not the page title
has("Page Titles|Outside <head>", "/tools.html", False)          # title came before the <img>
# content
has("Content|Soft 404 Pages", "/privacy.html")
has("Content|Lorem Ipsum Placeholder", "/paint.html")
has("Content|Exact Duplicates", "/dup-a.html")
has("Content|Exact Duplicates", "/dup-b.html")
has("Content|Near Duplicates", "/dup-a.html", False)             # exact pairs are not repeated as near
# product variants: same text, different title (size) -> separate pages, not exact duplicates
has("Content|Exact Duplicates", "/var-a.html", False)
has("Content|Exact Duplicates", "/var-b.html", False)
has("Content|Near Duplicates", "/var-a.html")
# a page that misbehaves only on the first request is checked again before it is reported
check(S.get(B + "/p/glitch-redirect", {}).get("status") == 200, "glitchy product page re-checked to 200 (got %s)"
      % S.get(B + "/p/glitch-redirect", {}).get("status"))
has("Response Codes|Internal Redirection (3xx)", "/p/glitch-redirect", False)
has("H1|Missing", "/glitch-noh1.html", False)
has("Page Titles|Missing", "/glitch-noh1.html", False)
has("Response Codes|Internal Redirection (3xx)", "/old/redirect1")   # a real redirect stays reported
# urls & links
has("URL|Uppercase", "/Tools_Old.html")
has("URL|Underscores", "/Tools_Old.html")
has("URL|Broken Bookmark", "/")
has("Links|Outlinks To Localhost", "/", False)                   # the site itself is local
has("Links|Non-Descriptive Anchor Text In Internal Outlinks", "/")
has("Links|Follow & Nofollow Internal Inlinks To Page", "/tools.html")
has("Security|Unsafe Cross-Origin Links", "/")
# canonicals
has("Canonicals|Canonical Is Relative", "/")
has("Canonicals|Self Referencing", "/")
has("Canonicals|Canonicalised", "/tools.html")
# hreflang & structured data
has("Hreflang|Incorrect Language & Region Codes", "/blog/post.html")
has("Hreflang|Missing X-Default", "/blog/post.html")
has("Structured Data|Parse Errors", "/blog/post.html")
has("Structured Data|Rich Result Validation Errors", "/", False)  # HardwareStore has name + address
# images
check(any(u.endswith("/img/big.jpg") for u in F.get("Images|Over 100 KB", [])), "big.jpg not flagged over 100KB")
check(any(u.endswith("/img/big.jpg") for u in F.get("Images|Missing Alt Attribute", [])), "big.jpg alt")
check(not any(u.endswith("/img/ok.png") for u in F.get("Images|Missing Alt Attribute", [])), "ok.png has alt")
# sitemaps
has("Sitemaps|Orphan URLs", "/orphan.html")
has("Sitemaps|Non-Indexable URLs In Sitemap", "/paint.html")
# canonical to a URL the site never links to or lists; noindex pages are not reported for a missing H1
has("Canonicals|Canonicalised To Unlinked URL", "/canon-alias.html")
has("Canonicals|Canonicalised To Unlinked URL", "/tools.html", False)     # canonical on another site
has("H1|Missing", "/no-results.html", False)
has("Sitemaps|URLs Not In Sitemap", "/blog/post.html")
has("Sitemaps|Orphan URLs", "/", False)
# depth
check(S[B + "/"].get("crawl_depth") == 0, "home depth 0")
check(S[B + "/orphan.html"].get("crawl_depth") is None, "orphan depth None")


# a page that fails twice with 503 must be retried and end up 200, not reported as a server error
check(S.get(B + "/flaky.html", {}).get("status") == 200, "flaky.html retried to 200 (got %s)" % S.get(B + "/flaky.html", {}).get("status"))
has("Response Codes|Internal Server Error (5xx)", "/flaky.html", False)

# link graph numbers
check(S[B + "/tools.html"].get("unique_inlinks") == 1, "tools.html unique inlinks (only the home page links to it)")
check(S[B + "/tools.html"].get("inlinks") == 3, "tools.html inlinks (3 link instances on the home page)")
check(S[B + "/old/redirect1"].get("redirect_hops") == 2, "redirect1 hops == 2")
check(S[B + "/"].get("link_score") is not None, "home has link score")

# every report, export, sitemap, compare, PDF and the tables must run
for name in RP.REPORTS:
    try:
        cols, rows = RP.report(con, name)
        check(cols and cols[0] != "Error", "report %s unknown" % name)
    except Exception as e:
        fails.append("REPORT %s crashed: %s" % (name, e))
for tab in T.TAB_MAP:
    try:
        T.rows(con, tab, "All", q="a", sort=1, desc=True)
    except Exception as e:
        fails.append("TABLE %s crashed: %s" % (tab, e))
chain = RP.report(con, "redirect_chains")[1]
check(any(r[0].endswith("/old/redirect1") and r[2] == 2 for r in chain), "redirect chain report")
check(any(r[0].endswith("/orphan.html") for r in RP.report(con, "orphan_pages")[1]), "orphan report")
try:
    RP.full_workbook(con)
    files, n = RP.sitemap_xml(con)
    check(n >= 3 and "<loc>" in files[0], "sitemap xml")
    check(RP.details(con, B + "/tools.html")["inlinks"], "details inlinks")
    res = RP.compare(con, con)
    check(all(f["change"] == 0 for f in res["filters"]), "compare same crawl = no change")
    from spider import pdf
    out = crawler.CRAWLS / cid / "t.pdf"
    pdf.build_pdf(con, out, "Test")
    check(out.stat().st_size > 5000, "pdf built")
except Exception as e:
    import traceback
    fails.append("EXPORTS crashed: " + traceback.format_exc()[-600:])
con.close()

# web app: every endpoint answers for this crawl
try:
    import server
    cl = server.app.test_client()
    q = "id=" + cid
    for path in ["/", "/api/defaults", "/api/status?" + q, "/api/tabs?" + q, "/api/issues?" + q, "/api/reports",
                 "/api/rows?tab=Internal&filter=All&sort=1&dir=desc&" + q, "/api/url?u=" + B + "/tools.html&" + q,
                 "/api/report/redirect_chains?fmt=json&" + q, "/api/export?tab=Page%20Titles&filter=All&fmt=xlsx&" + q,
                 "/api/export_all?" + q, "/api/sitemap?info=1&" + q, "/api/tree?" + q, "/api/compare?a=%s&b=%s" % (cid, cid)]:
        r = cl.get(path)
        check(r.status_code == 200, "GET %s -> %s" % (path.split("?")[0], r.status_code))
except Exception:
    import traceback
    fails.append("WEB APP crashed: " + traceback.format_exc()[-800:])

# security: SSRF guard, spreadsheet formulas, CSRF
import os as _os
_prev = _os.environ.get("SPIDER_ALLOW_PRIVATE")
_os.environ["SPIDER_ALLOW_PRIVATE"] = "0"
from spider import netguard, fetch as _fetch, config as _C
netguard._cache.clear()
for bad in ["http://169.254.169.254/computeMetadata/v1/", "http://metadata.google.internal/", B + "/",
            "http://[::1]/", "http://10.0.0.1/", "http://192.168.1.1/", "http://localhost/"]:
    check(netguard.check(bad), "SSRF guard should block " + bad)
check(_fetch.get(B + "/", _C.make({"start": B}), "t")["error"].startswith("Blocked"), "fetch.get blocks private IPs")
check(_fetch.fetch_text(B + "/robots.txt", _C.make({"start": B}), "t")[0] == 0, "fetch_text blocks private IPs")
if _prev is None:
    del _os.environ["SPIDER_ALLOW_PRIVATE"]
else:
    _os.environ["SPIDER_ALLOW_PRIVATE"] = _prev
netguard._cache.clear()
check(RP.safe_cell("=HYPERLINK(\"x\")") == "'=HYPERLINK(\"x\")" and RP.safe_cell("Normal title") == "Normal title", "formula escaping")
hdrs, auth = _fetch.private_extras("https://other-site.com/", _C.make({"start": "https://mysite.com/", "basic_auth": "u:p",
                                                                        "headers": {"Cookie": "a=b"}}))
check(not hdrs and auth is None, "credentials must not go to external sites")
check(_C.make({"max_urls": 10 ** 9, "threads": 999, "timeout": 99999})["timeout"] <= 60, "config caps")
# bot-protection challenge pages are recognised (not reported as broken links); a plain 403 is still a 403
check(_fetch.bot_block(403, {"server": "cloudflare"}, b"<title>Attention Required! | Cloudflare</title>") == "Cloudflare",
      "Cloudflare block page recognised")
check(_fetch.bot_block(403, {"cf-mitigated": "challenge"}, b"") == "Cloudflare", "Cloudflare challenge header recognised")
check(_fetch.bot_block(403, {"server": "nginx"}, b"<h1>403 Forbidden</h1>") == "", "plain 403 stays a 403")
check(_fetch.bot_block(200, {"server": "cloudflare"}, b"Just a moment...") == "", "200 page never treated as blocked")
try:
    import server as _srv
    _cl = _srv.app.test_client()
    check(_cl.post("/api/stop", data="x=1").status_code == 415, "non-JSON POST refused")
    check(_cl.post("/api/stop", json={}, headers={"Origin": "https://evil.example"}).status_code == 403, "cross-site POST refused")
    check("script-src 'self'" in _cl.get("/").headers.get("Content-Security-Policy", ""), "CSP header present")
except Exception:
    import traceback
    fails.append("SECURITY web checks crashed: " + traceback.format_exc()[-500:])

# near-duplicate maths: estimate must track the real overlap (the old hashing read 21% as 94%)
import random as _r
from spider import minhash as _mh
from spider.issues import NOT_LISTED as _NL
_r.seed(7); _V = ["w%d" % i for i in range(3000)]
for _keep, _lo, _hi in ((1.0, 0.99, 1.0), (0.97, 0.78, 0.95), (0.8, 0.2, 0.45), (0.0, 0.0, 0.02)):
    _a = [_r.choice(_V) for _ in range(1500)]
    _b = [w if _r.random() < _keep else _r.choice(_V) for w in _a]
    _sim = _mh.similarity(_mh.signature(" ".join(_a)), _mh.signature(" ".join(_b)))
    check(_lo <= _sim <= _hi, "minhash keep=%.2f gave %.2f (want %.2f-%.2f)" % (_keep, _sim, _lo, _hi))
# same template, different body: shares boilerplate but must not reach 90%
_tpl = " ".join(_r.choice(_V) for _ in range(300))
_p1 = _tpl + " " + " ".join(_r.choice(_V) for _ in range(700))
_p2 = _tpl + " " + " ".join(_r.choice(_V) for _ in range(700))
check(_mh.similarity(_mh.signature(_p1), _mh.signature(_p2)) < 0.5, "templated pages with different body text not near duplicates")
_c3 = DB.connect(crawler.CRAWLS / cid / "crawl.db"); _listed = {i["id"] for i in (DB.get_meta(_c3, "issues") or [])}; _c3.close()
check(not (_listed & _NL), "hidden best-practice notes kept out of the issue list: %s" % sorted(_listed & _NL))

# resume: crawl with a 5-page cap, then resume with a higher cap; must finish the site
cid2 = crawler.create({"start": B + "/", "threads": 2, "max_urls": 5})
crawler.Crawl(cid2).run()
c2 = DB.connect(crawler.CRAWLS / cid2 / "crawl.db")
first = c2.execute("SELECT COUNT(*) FROM urls WHERE internal=1 AND kind='html'").fetchone()[0]
cfg = DB.get_meta(c2, "cfg"); cfg["max_urls"] = 1000; DB.set_meta(c2, "cfg", cfg); c2.commit(); c2.close()
crawler.Crawl(cid2).run(resume=True)
c2 = DB.connect(crawler.CRAWLS / cid2 / "crawl.db")
second = c2.execute("SELECT COUNT(*) FROM urls WHERE internal=1 AND kind='html'").fetchone()[0]
c2.close()
check(first <= 5 and second > first, "resume continued the crawl (%d -> %d pages)" % (first, second))
shutil.rmtree(crawler.CRAWLS / cid2, ignore_errors=True)

# bot protection: after 10 good pages the site answers 403 to every request for 4 seconds, then works again.
# The crawler must slow down / re-check and end with every page 200, not report them as client errors.
# Pages /real403-*.html always answer 403 and must stay reported. The site is Svelte-built with no H1 in the
# server HTML, so H1 Missing must NOT be listed (not checkable without JS) and there is no score.
import threading as _th
from http.server import BaseHTTPRequestHandler as _BH, ThreadingHTTPServer as _TS
_W = {"n": 0, "until": 0}
class _WH(_BH):
    def do_GET(self):
        p = self.path.split("?")[0]
        if p in ("/robots.txt", "/sitemap.xml", "/favicon.ico"):
            self.send_response(404); self.end_headers(); return
        if p.startswith("/real403-"):
            self.send_response(403); self.send_header("Content-Type", "text/html"); self.end_headers()
            self.wfile.write(b"<html><body>Forbidden</body></html>"); return
        _W["n"] += 1
        if _W["n"] == 11:
            _W["until"] = time.time() + 4
        if time.time() < _W["until"]:
            self.send_response(403); self.send_header("Content-Type", "text/html"); self.end_headers()
            self.wfile.write(b"<html><body>Access denied</body></html>"); return
        links = "".join("<a href='/p%d.html'>p%d</a>" % (i, i) for i in range(1, 41)) if p == "/" else "<a href='/'>home</a>"
        links += "".join("<a href='/real403-%d.html'>x</a>" % i for i in range(15)) if p == "/" else ""
        body = ("<!doctype html><html><head><title>Wall test page %s here</title></head><body data-svelte-h='x'>%s</body></html>"
                % (p, links)).encode()
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)
    def log_message(self, *a):
        pass
_ws = _TS(("127.0.0.1", 8798), _WH); _th.Thread(target=_ws.serve_forever, daemon=True).start()
cid3 = crawler.create({"start": "http://127.0.0.1:8798/", "threads": 4, "rendering": "text"})
_c = crawler.Crawl(cid3); _c.wall_cool = 3
_c._pick_rendering = lambda: None      # stay HTML-only, as audits made before JS sites were switched to Smart
_c.run()
c3 = DB.connect(crawler.CRAWLS / cid3 / "crawl.db")
_st = dict(c3.execute("SELECT url, status FROM urls WHERE internal=1 AND kind='html' OR url LIKE '%real403%'").fetchall())
_bad = sorted(u for u, st in _st.items() if st != 200 and "real403" not in u)
check(not _bad and len(_st) >= 56, "403 wall: all pages 200 after re-check (%d pages, wrongly 403: %s)" % (len(_st), _bad[:5]))
check(all(_st.get("http://127.0.0.1:8798/real403-%d.html" % i) == 403 for i in range(15)), "real 403 pages still reported as 403")
check(any("blocking the crawler" in l or "bot protection" in l for l in _c.logs), "403 wall explained in the crawl log")
_iss = {i["id"] for i in DB.get_meta(c3, "issues") or []}
check("H1|Missing" not in _iss, "JS site crawled HTML-only: H1 Missing not reported as a problem")
check(any(x["id"] == "H1|Missing" for x in DB.get_meta(c3, "js_unchecked") or []), "JS site: H1 Missing listed as not checked")
from spider import score as _score
check(_score.compute(c3)["score"] is None, "JS site crawled HTML-only gets no score")
# an older analysis without js_site, and the live view while crawling, must hide them too
from spider import reports as _RP
check(_RP.js_site(c3), "JS site detected from crawled pages")
c3.execute("DELETE FROM meta WHERE k IN ('js_site','analysed_at')"); c3.commit()
check(_RP.js_site(c3), "JS site detected live, before analysis")
c3.close()
shutil.rmtree(crawler.CRAWLS / cid3, ignore_errors=True)
# "HTML only" picked for a JavaScript site is switched to Smart, so JS-added H1s are not reported missing
_hc = crawler.Crawl(crawler.create({"start": "http://127.0.0.1:8798/", "threads": 2, "rendering": "text", "max_urls": 1,
                                    "crawl_sitemaps": False, "screenshots": False, "accessibility": False}))
_hc.run()
check(_hc.cfg["rendering"] == "smart", "HTML only on a JS site switched to Smart (got %s)" % _hc.cfg["rendering"])
shutil.rmtree(crawler.CRAWLS / _hc.id, ignore_errors=True)
from spider.reports import js_site as RP_js_site
# Auto rendering: a JavaScript-built site is rendered in Chrome on every page, a normal site stays HTML-only
_ca = DB.connect(crawler.CRAWLS / cid / "crawl.db")
check((DB.get_meta(_ca, "cfg") or {}).get("rendering") == "text", "auto rendering: normal HTML site crawled HTML-only")
_ca.close()
cid4 = crawler.create({"start": "http://127.0.0.1:8798/", "threads": 2, "max_urls": 4, "render_full": 1,
                       "screenshots": False, "accessibility": False, "crawl_sitemaps": False})
_c4 = crawler.Crawl(cid4); _c4.run()
c4 = DB.connect(crawler.CRAWLS / cid4 / "crawl.db")
check((DB.get_meta(c4, "cfg") or {}).get("rendering") == "smart", "auto rendering: JS-built site switched to Smart rendering")
_rn = c4.execute("SELECT count(*) FROM urls WHERE json_extract(slim,'$.rendered_word_count') IS NOT NULL").fetchone()[0]
_pg = c4.execute("SELECT count(*) FROM urls WHERE internal=1 AND kind='html'").fetchone()[0]
check(_pg >= 2 and _rn == _pg, "smart rendering: every page without an H1 rendered in Chrome (%d of %d)" % (_rn, _pg))
_iss4 = {i["id"] for i in DB.get_meta(c4, "issues") or []}
check(not RP_js_site(c4), "smart crawl is not treated as an HTML-only JS crawl")
c4.close(); _ws.shutdown()
shutil.rmtree(crawler.CRAWLS / cid4, ignore_errors=True)

# Smart rendering by page type: /dept/* gets its H1 from JavaScript (sample confirms it, the rest are not rendered
# and not reported), /bad/* has no H1 even in Chrome (every page rendered and reported), /prod/* has its H1 in the HTML.
class _SH(_BH):
    def do_GET(self):
        p = self.path.split("?")[0]
        if p in ("/robots.txt", "/sitemap.xml", "/favicon.ico"):
            self.send_response(404); self.end_headers(); return
        words = " ".join("word%d" % i for i in range(220))
        if p == "/":
            body = "<h1>Home</h1><p>%s</p>" % words + "".join("<a href='/dept/d%d'>d</a>" % i for i in range(12)) + \
                   "".join("<a href='/bad/b%d'>b</a>" % i for i in range(8)) + "".join("<a href='/prod/p%d'>p</a>" % i for i in range(5))
        elif p.startswith("/dept/"):
            body = ("<div id='app'></div><script>var h=document.createElement('h1');h.textContent='Dept %s';"
                    "document.getElementById('app').appendChild(h);</script>" % p[6:])
        elif p.startswith("/bad/"):
            body = "<div id='app'><p>short</p></div>"
        else:
            body = "<h1>Product %s</h1><p>%s</p>" % (p, words)
        html = ("<!doctype html><html><head><title>Smart test %s page</title></head><body data-svelte-h='x'>%s</body></html>"
                % (p, body)).encode()
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(html)))
        self.end_headers(); self.wfile.write(html)
    def log_message(self, *a):
        pass
_ss = _TS(("127.0.0.1", 8796), _SH); _th.Thread(target=_ss.serve_forever, daemon=True).start()
_old_sample = crawler.TPL_SAMPLE
crawler.TPL_SAMPLE = 3
cid5 = crawler.create({"start": "http://127.0.0.1:8796/", "threads": 4, "screenshots": False, "accessibility": False,
                       "crawl_sitemaps": False, "render_threads": 2})
crawler.Crawl(cid5).run()
crawler.TPL_SAMPLE = _old_sample
c5 = DB.connect(crawler.CRAWLS / cid5 / "crawl.db")
_S5 = {u: json.loads(sl) for u, sl in c5.execute("SELECT url, slim FROM urls WHERE internal=1 AND kind='html'")}
_F5 = {}
for fid, url in c5.execute("SELECT f.fid, u.url FROM flags f JOIN urls u ON u.id=f.uid"):
    _F5.setdefault(fid, set()).add(url)
_dept = [u for u in _S5 if "/dept/" in u]
_bad = [u for u in _S5 if "/bad/" in u]
_prod = [u for u in _S5 if "/prod/" in u]
_ren = lambda us: [u for u in us if _S5[u].get("rendered_word_count") is not None]
check(len(_dept) == 12 and len(_ren(_dept)) == 3, "smart: 3 of 12 dept pages rendered as the sample (%d)" % len(_ren(_dept)))
check(sum(1 for u in _dept if _S5[u].get("render_skipped") == "dept/*") == 9, "smart: other 9 dept pages checked by sample")
check(not (_F5.get("H1|Missing", set()) & set(_dept)), "smart: dept pages (H1 added by JS) not reported as H1 Missing")
check(len(_bad) == 8 and len(_ren(_bad)) == 8, "smart: every /bad/ page rendered once the sample found real gaps (%d)" % len(_ren(_bad)))
check(set(_bad) <= _F5.get("H1|Missing", set()), "smart: real missing H1s reported on every /bad/ page")
check(_prod and not _ren(_prod), "smart: pages with an H1 in the HTML are not rendered")
check(DB.get_meta(c5, "sample_unchecked") is not None and _score.compute(c5)["score"] is not None,
      "smart: crawl still gets a health score")
c5.close(); _ss.shutdown()
shutil.rmtree(crawler.CRAWLS / cid5, ignore_errors=True)

if srv:
    srv.terminate()
import shutil
shutil.rmtree(crawler.CRAWLS / cid, ignore_errors=True)
if fails:
    print("FAILED (%d):" % len(fails))
    for f in fails:
        print("  " + f)
    sys.exit(1)
print("All checks passed (%d URLs crawled)." % len(S))
