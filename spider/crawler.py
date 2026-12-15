"""The crawl engine (database mode). Runs as its own process (spider/run.py) so it survives web
server restarts. Keeps only the URL index and the queue in memory; every page is written to
SQLite as soon as it is crawled, so 100k+ URL crawls fit in about 1-2 GB of RAM and can resume."""
import collections
import json
import os
import pickle
import random
import re
import threading
import time
import zlib
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse, urlunparse, urldefrag, parse_qsl, urlencode

from . import config as C, db as DB, fetch, local, minhash, parse as P, render as R, robots as RB, sitemaps as SM

ROOT = Path(__file__).resolve().parent.parent
CRAWLS = ROOT / "crawls"
HTML_CT = ("text/html", "application/xhtml")
RESOURCE_TYPES = ("image", "css", "js", "media", "iframe")


def content_kind(ct, url):
    ct = (ct or "").lower()
    if any(h in ct for h in HTML_CT):
        return "html"
    if "javascript" in ct or "ecmascript" in ct:
        return "js"
    if "text/css" in ct:
        return "css"
    if ct.startswith("image/"):
        return "image"
    if "pdf" in ct:
        return "pdf"
    if ct.startswith(("video/", "audio/")):
        return "media"
    if "xml" in ct:
        return "xml"
    if "font" in ct or "woff" in ct:
        return "font"
    if not ct:
        p = urlparse(url).path.lower()
        for ext, k in ((".js", "js"), (".css", "css"), (".pdf", "pdf"), (".jpg", "image"), (".jpeg", "image"),
                       (".png", "image"), (".gif", "image"), (".webp", "image"), (".svg", "image"), (".avif", "image")):
            if p.endswith(ext):
                return k
        return "unknown"
    return "other"


def registrable(host):
    parts = host.split(".")
    if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in ("co", "com", "org", "net", "gov", "ac", "edu"):
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def new_id(start):
    host = urlparse(start if re.match(r"^https?://", start, re.I) else "https://" + start).netloc.lower().replace(":", "_")
    return (host or "list") + "-" + datetime.now().strftime("%Y%m%d-%H%M%S")


def needs_render(page):
    """Smart mode: the server HTML is an app shell for this page (no H1, or almost no text), so Chrome must read it."""
    return not page.get("h1") or (page.get("word_count") or 0) < 150


TPL_SAMPLE = 20      # rendered pages per page type before the rest of that type may be skipped
VERIFY_SAMPLE = 20   # flagged pages per problem fetched again first; the rest only if some of those were fine


def template(url):
    """Page type from the URL shape: /department/a-12/b-34 -> department/*/*, /p/x -> p/*."""
    parts = [x for x in urlparse(url).path.split("/") if x]
    if not parts:
        return "/"
    return parts[0] + "/*" * (len(parts) - 1) if not parts[0].isdigit() else "*" + "/*" * (len(parts) - 1)


def render_threads(cfg):
    n = int(cfg.get("render_threads") or 0)
    if not n:
        n = max(2, min(8, (os.cpu_count() or 4) // 2))
    return max(1, min(n, 16))


class Scope:
    """URL normalisation and internal/external decisions (shared by crawler, analysis and web app)."""

    def __init__(self, cfg, start):
        self.cfg = cfg
        if start and not re.match(r"^https?://", start, re.I):
            start = "https://" + start
        self.start = start
        sp = urlparse(start)
        self.host = sp.netloc.lower()
        self.twin = self.host[4:] if self.host.startswith("www.") else "www." + self.host
        self.root_domain = registrable(self.host.split(":")[0])
        self.start_folder = sp.path if sp.path.endswith("/") else (sp.path.rsplit("/", 1)[0] + "/")

    def normalize(self, url):
        if not self.cfg["crawl_fragments"]:
            url = urldefrag(url)[0]
        try:
            p = urlparse(url)
        except Exception:
            return ""
        if p.scheme not in ("http", "https") or not p.netloc:
            return ""
        netloc = p.netloc.lower()
        if netloc.endswith(":80") and p.scheme == "http":
            netloc = netloc[:-3]
        if netloc.endswith(":443") and p.scheme == "https":
            netloc = netloc[:-4]
        path = p.path or "/"
        query = p.query
        if self.cfg["remove_params"] and query:
            keep = [(k, v) for k, v in parse_qsl(query, keep_blank_values=True) if k not in self.cfg["remove_params"]]
            query = urlencode(keep)
        if self.cfg["lowercase"]:
            path = path.lower()
        frag = p.fragment if self.cfg["crawl_fragments"] else ""
        return urlunparse((p.scheme.lower(), netloc, path, p.params, query, frag))

    def is_internal(self, url):
        h = urlparse(url).netloc.lower()
        if h in (self.host, self.twin):
            return True
        if self.cfg["crawl_subdomains"]:
            hh = h.split(":")[0]
            return hh == self.root_domain or hh.endswith("." + self.root_domain)
        return False


class Crawl(Scope):
    def __init__(self, crawl_id, log=None):
        self.id = crawl_id
        self.dir = CRAWLS / crawl_id
        self.path = self.dir / "crawl.db"
        con = DB.init(self.path)
        cfg = DB.get_meta(con, "cfg")
        con.close()
        self.cfg = C.make(cfg)
        start = self.cfg["start"].strip() or (self.cfg["list_urls"][0] if self.cfg["list_urls"] else "")
        Scope.__init__(self, self.cfg, start)
        (self.dir / "shots").mkdir(parents=True, exist_ok=True)
        self.ua = C.user_agent(self.cfg)
        self.token = C.robots_token(self.cfg)
        self.seen = {}                  # url -> id
        self.info = {}                  # id -> queued info (dropped once crawled)
        self.queue = collections.deque()
        self.low = collections.deque()
        self.lock = threading.RLock()
        self.sitemap_pending = collections.deque()   # sitemap URLs wait here until the linked crawl runs dry
        self.cv = threading.Condition(self.lock)
        self.active = 0
        self.done = 0
        self.pages = 0                  # URLs counted against max_urls (not resources)
        self.resources = 0
        self.rendered = 0
        self.rq = collections.deque()   # smart mode: pages waiting for Chrome (HTML already read)
        self.rpending = 0               # pages handed to Chrome and not stored yet
        self.closing = set()            # threads that finished their pages and are shutting Chrome down
        self.render_done = False        # tells the render threads to exit
        # smart mode, per page type: rendered sample results, and pages held back until the sample decides
        self.tpl = collections.defaultdict(lambda: {"queued": 0, "js_h1": 0, "no_h1": 0, "failed": 0, "verdict": None, "held": []})
        self.state = "starting"
        self.stop_flag = False
        self.check_on_stop = False      # "Stop and double-check": stop crawling new pages, still re-check flagged ones
        self.no_new = False             # set while that double-check runs: links found then are left for Resume
        self.paused = threading.Event()
        self.paused.set()
        self.robots = {}
        self.logs = []
        self._log_cb = log
        self.rate = fetch.RateLimit(float(self.cfg.get("max_urls_per_sec") or 0))
        self.recent = collections.deque(maxlen=30)
        self.recent_pages = collections.deque(maxlen=30)   # page statuses only, for the 403-wall check
        self.backoff = 0.0
        self.consecutive_fail = 0
        self.ok_pages = 0               # internal pages that answered 2xx (a wall of 403s after these = being blocked)
        self.wall = False               # the site is answering 403 to everything: bot protection, not real errors
        self.wall_events = 0
        self.last_ok = ""
        self.wall_cool = 60             # seconds to wait the first time the site blocks us (doubles each time)
        self.cool_until = 0.0
        self.breaking = False
        self.break_round = 0
        self.include = [re.compile(x) for x in self.cfg["include"] if x]
        self.exclude = [re.compile(x) for x in self.cfg["exclude"] if x]
        self.started_at = time.time()
        self.writer = DB.Writer(self.path)

    # ---------- logging / progress ----------
    def log(self, msg):
        line = time.strftime("%H:%M:%S ") + msg
        self.logs.append(line)
        self.logs = self.logs[-300:]
        if self._log_cb:
            self._log_cb(line)

    def progress(self):
        el = time.time() - self.started_at
        return {"state": self.state, "done": self.done, "total": len(self.seen), "queued": len(self.queue) + len(self.low),
                "active": self.active, "elapsed": round(el + self.prev_elapsed, 1),
                "rate": round(self.done_session / el, 1) if el > 0 else 0, "rendered": self.rendered,
                "pages": self.pages, "backoff": self.backoff, "checking": self.no_new, "id": self.id, "start": self.start, "updated": time.time()}

    def save_progress(self, final=False):
        p = self.progress()
        p["logs"] = self.logs[-40:]
        self.writer.put("meta", "progress", p)
        self.writer.put("meta", "state", self.state)

    # ---------- robots ----------
    def robots_for(self, url):
        p = urlparse(url)
        key = p.scheme + "://" + p.netloc
        rb = self.robots.get(key)
        if rb is None:
            status, text, _, _ = fetch.fetch_text(key + "/robots.txt", self.cfg, self.ua)
            rb = RB.Robots(text if status == 200 else "", status if status else 0)
            if 400 <= status < 500:
                rb.disallow_all = False
            self.robots[key] = rb
            self.writer.put("meta", "robots", {k: {"text": v.text, "status": v.status} for k, v in self.robots.items()})
        return rb

    # ---------- discovery ----------
    def consider(self, raw, depth, src, ltype, nofollow=False, source="crawl"):
        url = self.normalize(raw)
        if not url or len(url) > self.cfg["max_url_length"]:
            return
        if url in self.seen or self.no_new:
            return
        internal = self.is_internal(url)
        resource = ltype in RESOURCE_TYPES
        if not internal:
            if not self.cfg["crawl_external"] or source != "crawl":
                return
            if resource and not self.cfg.get("crawl_external_resources"):
                return
            if ltype not in ("hyperlink", "redirect", "image", "css", "js", "iframe", "media", "canonical"):
                return
        else:
            if self.include and not any(r.search(url) for r in self.include):
                return
            if any(r.search(url) for r in self.exclude):
                return
            if ltype == "hyperlink" and nofollow and not self.cfg["follow_nofollow"]:
                return
            for t, k in (("image", "crawl_images"), ("css", "crawl_css"), ("js", "crawl_js"), ("media", "crawl_media"),
                         ("iframe", "crawl_iframes"), ("canonical", "crawl_canonicals"), ("next", "crawl_pagination"),
                         ("prev", "crawl_pagination"), ("hreflang", "crawl_hreflang")):
                if ltype == t and not self.cfg[k]:
                    return
            if self.cfg["max_depth"] and depth > self.cfg["max_depth"] and source == "crawl" and ltype != "redirect":
                return
            p = urlparse(url)
            if not self.cfg["outside_start_folder"] and source == "crawl" and not p.path.startswith(self.start_folder):
                return
            if self.cfg["max_folder_depth"] and p.path.strip("/").count("/") + 1 > self.cfg["max_folder_depth"]:
                return
            if p.query and not resource:
                if self.cfg.get("skip_query_urls") and source not in ("start", "list"):
                    return
                if self.cfg["max_query_strings"] and len(parse_qsl(p.query)) > self.cfg["max_query_strings"]:
                    return
            if self.cfg["mode"] == "list" and source == "crawl" and ltype not in ("redirect", "image", "css", "js"):
                return
        with self.cv:
            if url in self.seen:
                return
            if resource or not internal:
                if self.resources >= self.cfg["max_urls"] * 5:
                    return
                self.resources += 1
            else:
                if self.pages >= self.cfg["max_urls"]:
                    self.limit_hit = True
                    return
                self.pages += 1
            uid = len(self.seen) + 1 + self.id_offset
            self.seen[url] = uid
            info = {"url": url, "internal": internal, "depth": depth, "found_from": src, "found_type": ltype,
                    "sources": [source]}
            blocked, rule = False, ""
            if internal and self.cfg["robots"] != "ignore":
                ok, rule = self.robots_for(url).allowed(url, self.token)
                blocked = not ok
            info["blocked"] = blocked
            info["robots_rule"] = rule
            self.writer.put("new", uid, url, 1 if internal else 0, None, info)
            if blocked and self.cfg["robots"] == "respect":
                rec = dict(info, status=0, status_text="Blocked by robots.txt", kind=content_kind("", url), content_type="")
                self.finish(uid, rec, None, None, None, None)
                self.done += 1
                return
            self.info[uid] = info
            (self.low if source == "sitemap" else self.queue).append(uid)
            self.cv.notify()

    # ---------- workers ----------
    def _next(self):
        with self.cv:
            while True:
                if self.stop_flag:
                    return None
                if not self.queue and not self.low and self.sitemap_pending:
                    # linked pages are done: feed sitemap-only URLs in (they count against the limit only now)
                    while self.sitemap_pending and not self.low and not self.limit_hit:
                        self.consider(self.sitemap_pending.popleft(), None, "", "sitemap", source="sitemap")
                    if self.limit_hit:
                        self.sitemap_pending.clear()
                if self.queue:
                    u = self.queue.popleft()
                elif self.low:
                    u = self.low.popleft()
                else:
                    u = None
                if u:
                    self.active += 1
                    return u
                if self.active == 0 and not self.discovering and not self.rpending:
                    self.cv.notify_all()
                    return None
                self.cv.wait(0.5)

    def worker(self):
        try:
            while True:
                self.paused.wait()
                uid = self._next()
                if uid is None:
                    return
                info = self.info.get(uid)
                retry = False
                try:
                    retry = self.process(uid, info) == "retry"
                except Exception as e:
                    rec = dict(info, status=0, status_text="Crawler error", error="%s: %s" % (type(e).__name__, str(e)[:200]))
                    self.finish(uid, rec, None, None, None, None)
                    self.log("Error on %s: %s" % (info["url"], e))
                finally:
                    with self.cv:
                        self.active -= 1
                        if retry:
                            self.queue.append(uid)      # try again later, after the slow-down
                        else:
                            self.info.pop(uid, None)
                            self.done += 1
                            self.done_session += 1
                        self.cv.notify_all()
                self._breaker()
        finally:
            self.closing.add(threading.current_thread())
            R.close()

    PUSHBACK_ERRORS = ("Connection error", "Timeout", "Connection refused")

    def _throttle(self, status, error="", page=False, url=""):
        push = status in (429, 503) or (status == 0 and error in self.PUSHBACK_ERRORS)
        if page and 200 <= status < 300:
            self.ok_pages += 1
            self.last_ok = url
        if page:
            self.recent_pages.append(status)
        # Bot protection: after normal pages, most page requests suddenly get 403 Forbidden. Treat that like a 429
        # (slow down, retry later) instead of reporting thousands of working pages as client errors.
        walls = sum(1 for s in self.recent_pages if s == 403)
        if self.wall and len(self.recent_pages) >= 20 and walls < 3:
            self.wall = False
        if walls >= 12 and self.ok_pages >= 5 and time.time() >= self.cool_until:
            self._hit_wall()
        self.recent.append("x" if push else status)
        with self.lock:
            self.consecutive_fail = self.consecutive_fail + 1 if push else 0
        bad = sum(1 for s in self.recent if s == "x")
        if bad >= 5:
            nb = min(30.0, max(1.0, self.backoff * 2))
            if nb != self.backoff:
                self.backoff = nb
                self.log("Server is pushing back (429/503 or refused connections). Slowing down: %.0fs pause per request." % nb)
                self.recent.clear()
        elif self.backoff and bad == 0 and len(self.recent) >= 20:
            self.backoff = self.backoff / 2 if self.backoff > 1 else 0
            if not self.backoff:
                self.log("Server is responding normally again. Full speed.")

    def _hit_wall(self):
        """Most pages suddenly answer 403 after normal pages: bot protection reacting to speed. Pause every thread for a
        cool-down, then carry on at half the speed. The 403 pages are retried, not reported."""
        with self.lock:
            if time.time() < self.cool_until:
                return
            self.recent_pages.clear()
            # a page that worked before: if it is refused now too, the site is blocking us; if it still works, those
            # pages really are forbidden (members area etc.) and are reported as they are
            probe = fetch.get(self.last_ok, self.cfg, self.ua, want_body=False) if self.last_ok else {"status": 403}
            if probe["status"] != 403:
                return
            self.wall = True
            self.wall_events += 1
            self.recent_pages.clear()
            el = max(1.0, time.time() - self.started_at)
            cur = 1.0 / self.rate.gap if self.rate.gap else max(1.0, self.done_session / el)
            new = max(1.0, round(cur / 2, 1))
            if self.wall_events > 5:
                self.paused.clear()
                self.state = "paused"
                self.log("The site keeps blocking this crawler (403 Forbidden) even at %.1f URL/s. Crawl PAUSED. Lower the speed "
                         "in Configuration > Speed, or ask the site owner to allow this server's IP, then Resume." % cur)
                return
            wait = min(600, self.wall_cool * 2 ** (self.wall_events - 1))
            self.cool_until = time.time() + wait
            self.rate = fetch.RateLimit(new)
            self.log("The site started answering 403 Forbidden to most pages after %d good ones. This is bot protection "
                     "reacting to crawl speed, not broken pages. Waiting %ds, then continuing at %.1f URL/s; the blocked "
                     "pages are retried." % (self.ok_pages, wait, new))

    def _breaker(self):
        """The site stopped answering (blocked or down): wait 1, 3, then 10 minutes; then pause the crawl."""
        if self.consecutive_fail < 40 or self.stop_flag:
            return
        with self.lock:
            if self.breaking or self.consecutive_fail < 40:
                return
            self.breaking = True
        try:
            waits = [60, 180, 600]
            if self.break_round >= len(waits):
                self.paused.clear()
                self.state = "paused"
                self.log("The site has stopped responding or keeps refusing pages (probably blocking this crawler for speed). Crawl PAUSED. "
                         "Lower Threads / set a URL-per-second limit, then press Pause/Resume, or Stop to analyse what was crawled.")
                self.break_round = 0
            else:
                w = waits[self.break_round]
                self.break_round += 1
                self.log("The site stopped responding or is refusing pages (%d failures in a row). Waiting %d minute(s) before trying again..." %
                         (self.consecutive_fail, w // 60))
                self.paused.clear()
                end = time.time() + w
                while time.time() < end and not self.stop_flag:
                    time.sleep(1)
                self.backoff = max(self.backoff, 2.0)
                if not self.stop_flag:
                    self.paused.set()
            self.consecutive_fail = 0
        finally:
            self.breaking = False

    def _recheck_forbidden(self):
        """Pages that got 403 Forbidden while other pages worked are often fine: the site's bot protection blocked the
        crawler for a while. Re-fetch a few slowly; if they load now, fetch all of them again slowly before analysis."""
        con = DB.connect(self.path)
        rows = con.execute(
            "SELECT id, slim FROM urls WHERE done=1 AND internal=1 AND json_extract(slim,'$.status')=403 AND "
            "COALESCE(json_extract(slim,'$.found_type'),'') NOT IN ('image','css','js','media')").fetchall()
        con.close()
        con = DB.connect(self.path)
        # pages that loaded fine, this session or (after a Resume) earlier: 403s among them point to bot protection
        ok = self.ok_pages or con.execute("SELECT COUNT(*) FROM urls WHERE internal=1 AND status BETWEEN 200 AND 299").fetchone()[0]
        con.close()
        if len(rows) < 5 or ok < 5:
            return
        sample = random.sample(rows, min(6, len(rows)))
        self.log("%d pages answered 403 Forbidden. Checking a few again slowly to see if the site was only blocking the "
                 "crawler..." % len(rows))
        ok = 0
        for uid, slim in sample:
            if self.stop_flag:
                return
            time.sleep(3)
            r = fetch.get(json.loads(slim)["url"], self.cfg, self.ua, want_body=False)
            ok += 1 if r["status"] and r["status"] != 403 else 0
        if ok < 2:
            self.log("They still answer 403 Forbidden, so they are reported as client errors.")
            return
        self.log("%d of %d now load normally: the site was blocking the crawler, not broken. Fetching all %d again "
                 "slowly (at most 2 per second)..." % (ok, len(sample), len(rows)))
        keys = ("url", "internal", "depth", "found_from", "found_type", "sources", "blocked", "robots_rule")
        with self.cv:
            for uid, slim in rows:
                sl = json.loads(slim)
                self.info[uid] = {k: sl.get(k) for k in keys}
                self.queue.append(uid)
                self.done -= 1
        if not self.rate.gap or self.rate.gap < 0.5:
            self.rate = fetch.RateLimit(2.0)
        self.recent_pages.clear()
        self.wall = False
        threads = [threading.Thread(target=self.worker, daemon=True) for _ in range(min(2, self.cfg["threads"]))]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        con = DB.connect(self.path)
        self.writer.flush()
        left = con.execute("SELECT COUNT(*) FROM urls WHERE done=1 AND internal=1 AND json_extract(slim,'$.status')=403").fetchone()[0]
        con.close()
        self.log("Re-check finished: %d pages still answer 403 Forbidden." % left)

    def _check_after_stop(self):
        """Stop and double-check: drop the URLs still waiting (Resume finds them again from the database), then
        let the end-of-crawl re-checks run. Pressing Stop again during them stops for good."""
        with self.cv:
            self.queue.clear()
            self.low.clear()
            self.sitemap_pending.clear()
            for t in self.tpl.values():
                self.rpending -= len(t["held"])
                t["held"] = []
                if t["verdict"] is None:
                    t["verdict"] = "render"     # sample never finished: Chrome reads each re-checked page of this type
            self.rpending = max(0, self.rpending)
            self.no_new = True
            self.stop_flag = False
        self.log("Crawling stopped at %d URLs. Double-checking flagged pages before the report "
                 "(press Stop again to skip this)..." % self.done)

    def _verify_flagged(self):
        """Report a page problem only when it shows up twice. Pages flagged with a check a busy site can trip
        (issues.VERIFY: missing H1 or title, soft 404, redirects, schema errors...) are fetched again slowly, the
        way they were crawled, and the second result replaces the first. A problem with many pages is checked on
        a sample first: if every sample page still has it, it is real on that template and the rest stay as they are."""
        from .issues import VERIFY
        con = DB.connect(self.path)
        by_fid = {}
        for fid in VERIFY:
            by_fid[fid] = [uid for (uid,) in con.execute(
                "SELECT f.uid FROM flags f JOIN urls u ON u.id=f.uid WHERE f.fid=? AND f.site=0 AND u.internal=1 AND "
                "COALESCE(json_extract(u.slim,'$.found_type'),'') NOT IN ('image','css','js','media')", (fid,))]
        con.close()
        by_fid = {f: u for f, u in by_fid.items() if u}
        if not by_fid:
            return
        cap = int(self.cfg.get("verify_max", 3000) or 0)
        if not cap:
            return
        sample = {f: random.sample(u, min(VERIFY_SAMPLE, len(u))) for f, u in by_fid.items()}
        self.log("Double-checking pages flagged for: %s. Fetching them again slowly before they are reported..."
                 % ", ".join("%s (%d)" % (f.replace("|", ": "), len(u)) for f, u in by_fid.items()))
        time.sleep(10)      # let a busy site settle first
        first = sorted(set(x for u in sample.values() for x in u))[:cap]
        self._refetch(first)
        con = DB.connect(self.path)
        gone = {}
        for fid, uids in sample.items():
            still = {uid for (uid,) in con.execute("SELECT uid FROM flags WHERE fid=? AND site=0", (fid,))}
            gone[fid] = [u for u in uids if u not in still]
        con.close()
        rest, checked = [], set(first)
        for fid, uids in by_fid.items():
            n = len(sample[fid])
            if gone[fid]:
                self.log("%s: %d of %d pages checked again are fine now." % (fid.replace("|", ": "), len(gone[fid]), n))
                rest += [u for u in uids if u not in checked]
            elif len(uids) > n:
                self.log("%s: all %d sample pages still have it, so the other %d are kept as found."
                         % (fid.replace("|", ": "), n, len(uids) - n))
        rest = sorted(set(rest))[:max(0, cap - len(first))]
        if rest:
            self.log("Fetching the other %d flagged pages again..." % len(rest))
            self._refetch(rest)
        con = DB.connect(self.path)
        left = {fid: con.execute("SELECT COUNT(*) FROM flags WHERE fid=? AND site=0", (fid,)).fetchone()[0] for fid in by_fid}
        con.close()
        self.log("Double-check finished: " + ", ".join("%s %d -> %d" % (f.replace("|", ": "), len(by_fid[f]), left[f])
                                                       for f in by_fid) + ".")

    def _refetch(self, uids):
        """Crawl these already-crawled URLs again, slowly (at most 2 per second), Chrome included when needed."""
        con = DB.connect(self.path)
        rows = con.execute("SELECT id, slim FROM urls WHERE id IN (%s)" % ",".join("?" * len(uids)), uids).fetchall()
        con.close()
        keys = ("url", "internal", "depth", "found_from", "found_type", "sources", "blocked", "robots_rule")
        with self.cv:
            for uid, slim in rows:
                sl = json.loads(slim)
                self.info[uid] = {k: sl.get(k) for k in keys}
                # read in Chrome the first time: read in Chrome again, even if its page type is now checked by sample
                self.info[uid]["rerender"] = sl.get("rendered_word_count") is not None
                self.queue.append(uid)
                self.done -= 1
            self.render_done = False
        if not self.rate.gap or self.rate.gap < 0.5:
            self.rate = fetch.RateLimit(2.0)
        self.backoff = 0
        self.recent_pages.clear()
        self.wall = False
        rthreads = []
        if self.cfg["rendering"] == "smart":
            rthreads = [threading.Thread(target=self.render_worker, daemon=True) for _ in range(min(2, render_threads(self.cfg)))]
        threads = [threading.Thread(target=self.worker, daemon=True) for _ in range(min(2, self.cfg["threads"]))]
        for th in rthreads + threads:
            th.start()
        self._join(threads)
        with self.cv:
            self.render_done = True
            self.cv.notify_all()
        self._join(rthreads)
        self.writer.flush()

    def _join(self, threads):
        """Wait for these threads to finish their pages. Their last step, shutting Chrome down, can hang inside
        Playwright on macOS: once a thread has finished its work, give it 20s to close and move on (daemon thread)."""
        for th in threads:
            while th.is_alive() and th not in self.closing:
                th.join(0.5)
            th.join(20)

    def process(self, uid, info):
        rec = dict(info)
        url = rec["url"]
        while time.time() < self.cool_until and not self.stop_flag:
            time.sleep(0.5)
        self.rate.wait()
        if self.backoff:
            time.sleep(self.backoff)
        internal = rec["internal"]
        ltype = rec.get("found_type")
        resource = ltype in ("image", "css", "js", "media")
        if resource or not internal:
            # images / CSS / JS / external links: status + size from headers only (no download). Fall back to a
            # streamed GET (body not read) when HEAD is refused or gives no size, as many CDNs do.
            res = fetch.get(url, self.cfg, self.ua, want_body=False, method="HEAD")
            if res["status"] in (0, 400, 403, 405, 501) or (resource and 200 <= res["status"] < 300 and not res["size"]):
                res = fetch.get(url, self.cfg, self.ua, want_body=resource, max_bytes=25 * 1024 * 1024)
        else:
            res = fetch.get(url, self.cfg, self.ua, want_body=True)
        page = internal and not resource
        if internal:
            # another site rate-limiting or timing out says nothing about this one: never slow the crawl for it
            self._throttle(res["status"], res.get("error", ""), page, url)
        elif res["status"] == 429 and not res.get("bot_block"):
            res["bot_block"] = "rate limit"     # the other site refused the crawler for speed; the link is not broken
        if (internal or res["status"] != 429) \
                and (res["status"] in (429, 503) or (res["status"] == 0 and res.get("error") in self.PUSHBACK_ERRORS)
                     # the site's own host already answered: a failed lookup is this computer's network blipping
                     or (internal and res["status"] == 0 and res.get("error") == "DNS lookup failed" and self.ok_pages)
                or (page and res["status"] == 403 and self.wall)) \
                and info.get("tries", 0) < (5 if res["status"] == 403 else 3) and not self.stop_flag:
            info["tries"] = info.get("tries", 0) + 1
            if res.get("error") == "DNS lookup failed":
                time.sleep(3 * info["tries"])      # give the network a moment even when the queue is nearly empty
            return "retry"
        if res["status"] != 0 and self.break_round and self.consecutive_fail == 0:
            self.break_round = 0
        h = res["headers"]
        rec.update({
            "status": res["status"], "status_text": "Rate limited by that site (429)" if res.get("bot_block") == "rate limit"
            else ("Blocked by %s bot protection" % res["bot_block"]) if res.get("bot_block")
            else res.get("reason") or res["error"] or "", "error": res["error"], "bot_block": res.get("bot_block") or "",
            "response_time": res["elapsed"], "http_version": res["http_version"], "headers": h, "cookies": res["cookies"],
            "size": res["size"], "transferred": res["transferred"], "content_type": h.get("content-type", ""),
            "last_modified": h.get("last-modified", ""), "kind": content_kind(h.get("content-type", ""), url),
        })
        depth = rec["depth"] if rec["depth"] is not None else 0
        if res["status"] == 0:
            rec["status_text"] = res["error"] or "No response"
            return self.finish(uid, rec, None, None, None, None)
        if 300 <= res["status"] < 400:
            target = fetch.location(url, h)
            rec["redirect_url"] = target
            rec["redirect_type"] = "HTTP Redirect"
            self.finish(uid, rec, None, None, None, None)
            if target:
                self.consider(target, depth, url, "redirect")
            return
        refresh = h.get("refresh", "")
        if refresh and "url=" in refresh.lower():
            rec["http_refresh"] = fetch.location(url, {"location": refresh.split("=", 1)[1].strip(" '\"")})
        body = res["body"]
        if not internal or body is None:
            return self.finish(uid, rec, None, None, None, None)
        if rec["kind"] == "unknown" and body[:200].lstrip().lower().startswith((b"<!doctype html", b"<html")):
            rec["kind"] = "html"
        if rec["kind"] != "html" or not (200 <= res["status"] < 300):
            return self.finish(uid, rec, None, None, None, None)
        if (res["error"].startswith("Read error") or b"</html" not in body[-4096:].lower()) \
                and not info.get("cut") and not self.stop_flag:
            info["cut"] = True      # the server cut the page off mid-way (overloaded): fetch it once more
            return "retry"
        html = fetch.decode(body, h)
        page = P.parse(html, url, h, self.cfg)
        rec["html_size"] = len(body)
        mr = page.get("meta_refresh", "")
        if mr:
            m = re.search(r"url\s*=\s*['\"]?([^'\";]+)", mr, re.I)
            if m:
                target = fetch.location(url, {"location": m.group(1).strip()})
                if self.normalize(target) != url:
                    rec["meta_refresh_url"] = target
        if self.cfg["custom_search"]:
            rec["custom_search"] = P.custom_search(html, page.get("text", ""), self.cfg["custom_search"])
        if self.cfg["custom_extraction"]:
            rec["custom_extract"] = P.custom_extract(html, self.cfg["custom_extraction"])
        rpage, render = None, None
        if self.cfg["rendering"] == "smart" and needs_render(page):
            # HTML is missing its H1 or nearly all its text: Chrome reads this page on the side while
            # the HTML crawl carries on at full speed
            rec["render_needed"] = True
            self.discover(page, url, depth)
            page["text"] = (page.get("text") or "")[:3000]
            item = zlib.compress(pickle.dumps((uid, rec, page, depth), protocol=pickle.HIGHEST_PROTOCOL), 3)
            key = template(url)
            with self.cv:
                t = self.tpl[key]
                if t["verdict"] == "js" and not rec.get("rerender"):
                    skip = True
                else:
                    skip = False
                    # keep memory flat on huge sites: if Chrome falls far behind, the HTML crawl waits for it
                    while len(self.rq) >= 2000 and not self.stop_flag:
                        self.cv.wait(0.5)
                    self.rpending += 1
                    if t["verdict"] is None and t["queued"] >= TPL_SAMPLE:
                        t["held"].append(item)          # wait for this page type's sample to decide
                    else:
                        t["queued"] += 1
                        rec["tpl_sample"] = key
                        self.rq.append(item if t["verdict"] else zlib.compress(pickle.dumps(
                            (uid, rec, page, depth), protocol=pickle.HIGHEST_PROTOCOL), 3))
                    self.cv.notify_all()
            if skip:
                self._skip(uid, rec, page, depth, key, discovered=True)
            return
        if self.cfg["rendering"] == "js":
            go = False
            with self.lock:
                if not self.cfg["render_limit"] or self.rendered < self.cfg["render_limit"]:
                    self.rendered += 1
                    go = True
                    full = self.rendered <= self.cfg.get("render_full", 100)
            if go:
                rpage, render = self._render(url, rec, page, full)
        self._store(uid, rec, page, rpage, render, depth, discovered=False)

    def _render(self, url, rec, page, full):
        """Render one page in Chrome. Returns (rendered parse, render facts)."""
        h = rec.get("headers") or {}
        rb = self.robots_for(url) if self.cfg["robots"] != "ignore" else None
        rr = R.render(url, self.cfg, rb, self.token, self.dir / "shots", self.ua, fast=not full)
        if not full and page.get("framework") and (not rr.get("ok") or not P.has_h1(rr.get("html", ""))):
            # the app may not have finished (slow API, busy site): one more try with the full wait
            # before the page is judged on a half-built DOM
            rr = R.render(url, self.cfg, rb, self.token, self.dir / "shots", self.ua, fast=False)
        if rr.get("ok") and (page.get("h1") or page.get("titles")) and \
                self.normalize(rr.get("final_url") or url) != url:
            # the server sent this page itself, yet the browser ended up somewhere else: often the app's data call
            # failed for a moment and it fell back (a shop sending a product page to search). Look once more.
            time.sleep(3)
            again = R.render(url, self.cfg, rb, self.token, self.dir / "shots", self.ua, fast=False)
            if again.get("ok"):
                rr = again
        if not rr.get("ok"):
            return None, {"ok": False, "error": rr.get("error")}
        rpage = P.parse(rr["html"], rr.get("final_url") or url, h, self.cfg, rendered=True)
        raw_links = {l["url"] for l in page.get("links", [])}
        rpage["js_links"] = [l for l in rpage.get("links", []) if l["url"] not in raw_links]
        fu = self.normalize(rr.get("final_url") or url)
        if fu and fu != url:
            rec["js_redirect"] = fu
        return rpage, {k: v for k, v in rr.items() if k != "html"}

    def render_worker(self):
        """Smart mode: render the pages the HTML crawl queued, store them, follow their JavaScript links."""
        try:
            while True:
                with self.cv:
                    while not self.rq and not self.render_done:
                        self.cv.wait(0.5)
                    if not self.rq:
                        return
                    item = self.rq.popleft()
                    self.cv.notify_all()
                uid, rec, page, depth = pickle.loads(zlib.decompress(item))
                rpage = render = None
                try:
                    if not self.stop_flag:
                        with self.lock:
                            self.rendered += 1
                            full = self.rendered <= min(self.cfg.get("render_full", 100), 20)
                        rpage, render = self._render(rec["url"], rec, page, full)
                        if rpage is None and not self.stop_flag:
                            time.sleep(2)            # busy site: one more go before giving up on this page
                            rpage, render = self._render(rec["url"], rec, page, True)
                except Exception as e:
                    render = {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:200])}
                try:
                    self._store(uid, rec, page, rpage, render, depth, discovered=True)
                except Exception as e:
                    self.log("Error on %s: %s" % (rec["url"], e))
                finally:
                    release = []
                    with self.cv:
                        self.rpending -= 1
                        key = rec.get("tpl_sample")
                        if key:
                            release = self._sample_result(key, rpage)
                        self.cv.notify_all()
                    for kind, it in release:
                        u, r, pg, dp = pickle.loads(zlib.decompress(it))
                        if kind == "skip":
                            try:
                                self._skip(u, r, pg, dp, key, discovered=True)
                            finally:
                                with self.cv:
                                    self.rpending -= 1
                                    self.cv.notify_all()
        finally:
            self.closing.add(threading.current_thread())
            R.close()

    def _sample_result(self, key, rpage):
        """Count one rendered sample page of a page type (caller holds the lock). When the sample is complete,
        decide: if Chrome found an H1 on every sample page, the rest of this type are not rendered (their H1 is
        added by JavaScript, like the sample's); if any sample page had no H1 even in Chrome, every page of this
        type is rendered so each real missing H1 is found. Returns held pages to skip."""
        t = self.tpl[key]
        if t["verdict"]:
            return []
        if rpage is None:
            t["failed"] += 1
        elif rpage.get("h1"):
            t["js_h1"] += 1
        else:
            t["no_h1"] += 1
        if t["js_h1"] + t["no_h1"] + t["failed"] < TPL_SAMPLE:
            return []
        held, t["held"] = t["held"], []
        if t["no_h1"] == 0 and t["js_h1"] >= TPL_SAMPLE - 3:
            t["verdict"] = "js"
            self.log("Page type %s: Chrome found the H1 on all %d rendered sample pages%s, so it is added by JavaScript "
                     "on this template. The other pages of this type are read as HTML and marked 'checked by sample'."
                     % (key, t["js_h1"], " (%d more could not be rendered)" % t["failed"] if t["failed"] else ""))
            return [("skip", it) for it in held]
        t["verdict"] = "render"
        if t["no_h1"]:
            self.log("Page type %s: %d of %d sample pages have no H1 even in Chrome, so every page of this type is "
                     "rendered to find each one." % (key, t["no_h1"], t["js_h1"] + t["no_h1"] + t["failed"]))
        else:
            self.log("Page type %s: %d of %d sample pages could not be rendered in Chrome, too many to judge this "
                     "type by sample, so every page of this type is rendered." % (key, t["failed"], TPL_SAMPLE))
        for it in held:
            self.rq.append(it)
        return []

    def _skip(self, uid, rec, page, depth, key, discovered):
        rec["render_skipped"] = key
        rec.pop("render_needed", None)
        self._store(uid, rec, page, None, None, depth, discovered=discovered)

    def _store(self, uid, rec, page, rpage, render, depth, discovered):
        url = rec["url"]
        sig = None
        if self.cfg["near_duplicates"]:
            s = minhash.signature((rpage or page).get("text", ""))
            if s:
                import numpy as np
                sig = np.array(s, dtype=np.uint64).tobytes()
        for pg in (page, rpage):
            if pg:
                pg["text"] = (pg.get("text") or "")[:3000]
        self.finish(uid, rec, page, rpage, render, sig)
        # discovery after the page is stored
        if rec.get("meta_refresh_url") and self.cfg["crawl_meta_refresh"]:
            self.consider(rec["meta_refresh_url"], depth + 1, url, "redirect")
        if rec.get("http_refresh") and self.normalize(rec["http_refresh"]) != url:
            self.consider(rec["http_refresh"], depth + 1, url, "redirect")
        if rec.get("js_redirect"):
            self.consider(rec["js_redirect"], depth + 1, url, "redirect")
        if not discovered:
            self.discover(page, url, depth)
        if rpage:
            for l in rpage["js_links"]:
                self.consider(l["url"], depth + 1, url, "hyperlink", l["nofollow"])

    def finish(self, uid, rec, page, rpage, render, sig):
        slim, heavy, links, flags = local.build(rec, page, rpage, render, self.cfg, self)
        self.writer.put("done", uid, slim, heavy, [(uid,) + row for row in links], flags, sig)

    def discover(self, page, url, depth):
        for l in page.get("links", []):
            self.consider(l["url"], depth + 1, url, "hyperlink", l["nofollow"])
        for c in page.get("canonicals", []):
            if c:
                self.consider(c, depth + 1, url, "canonical")
        for n in page.get("next", []):
            self.consider(n, depth + 1, url, "next")
        for n in page.get("prev", []):
            self.consider(n, depth + 1, url, "prev")
        for hl in page.get("hreflang", []):
            self.consider(hl["href"], depth + 1, url, "hreflang")
        for im in page.get("images", []):
            self.consider(im["url"], depth + 1, url, "image")
        for r in page.get("resources", []):
            self.consider(r["url"], depth + 1, url, r["type"])

    # ---------- control ----------
    def _control(self):
        f = self.dir / "control"
        while self.state in ("running", "paused", "starting"):
            try:
                cmd = f.read_text().strip() if f.exists() else ""
            except Exception:
                cmd = ""
            if cmd in ("stop", "stop_check"):
                self.stop_flag = True
                self.check_on_stop = cmd == "stop_check" and not self.no_new
                self.paused.set()
                with self.cv:
                    self.cv.notify_all()
                self.log("Stop requested. No new pages will be crawled; flagged pages are double-checked before the report."
                         if self.check_on_stop else "Stop requested.")
                f.unlink(missing_ok=True)
            elif cmd == "pause" and self.state == "running":
                self.paused.clear()
                self.state = "paused"
                self.log("Paused.")
                f.unlink(missing_ok=True)
            elif cmd == "resume" and self.state == "paused":
                self.paused.set()
                self.state = "running"
                self.log("Resumed.")
                f.unlink(missing_ok=True)
            self.save_progress()
            time.sleep(1)

    # ---------- run ----------
    def _pick_rendering(self):
        """Auto rendering: look at the first page. If a JavaScript framework builds it (Svelte, Next.js, React...),
        render every page in Chrome, because the server HTML is missing H1s, links and content. Otherwise HTML only."""
        url = self.start if self.cfg["mode"] == "spider" else next((u.strip() for u in self.cfg["list_urls"] if u.strip()), "")
        fw = ""
        if url:
            if not re.match(r"^https?://", url, re.I):
                url = "https://" + url
            res = fetch.get(url, self.cfg, self.ua, want_body=True)
            if res.get("body"):
                fw = P.framework(fetch.decode(res["body"], res["headers"]))
        self.cfg["rendering"] = "smart" if fw else "text"
        if fw:
            # JS shops often take ~3 s to send each page: more requests side by side keep the crawl at 5+ URL/s,
            # with a speed cap (unless one was set) so bot protection is not triggered
            self.cfg["threads"] = max(self.cfg["threads"], 16)
            if not self.cfg.get("max_urls_per_sec"):
                self.cfg["max_urls_per_sec"] = 8
                self.rate = fetch.RateLimit(8)
        self.writer.put("meta", "cfg", self.cfg)
        if fw:
            self.log("This site is built with %s (JavaScript). Every URL is read as HTML at full speed; pages whose HTML is "
                     "missing the H1 or nearly all text are also opened in Chrome (%d at a time), so H1s, content and "
                     "links are read the way Google sees them." % (fw, render_threads(self.cfg)))
        else:
            self.log("This site sends normal HTML, so it is crawled HTML-only (fast).")

    def run(self, resume=False):
        self.writer.start()
        self.id_offset = 0
        self.prev_elapsed = 0.0
        self.done_session = 0
        self.limit_hit = False
        self.discovering = False
        con = DB.connect(self.path)
        if resume:
            for uid, url, done, slim in con.execute("SELECT id, url, done, slim FROM urls ORDER BY id"):
                self.seen[url] = uid
                info = json.loads(slim or "{}")
                if done:
                    self.done += 1
                else:
                    self.info[uid] = info
                    (self.low if "sitemap" in (info.get("sources") or []) else self.queue).append(uid)
                if info.get("found_type") in RESOURCE_TYPES or not info.get("internal", True):
                    self.resources += 1
                else:
                    self.pages += 1
            self.prev_elapsed = (DB.get_meta(con, "progress") or {}).get("elapsed", 0)
            # links found earlier but skipped (URL limit hit, crawl stopped): pick them up again
            TYPE = {"Hyperlink": "hyperlink", "Image": "image", "CSS": "css", "JS": "js", "IFRAME": "iframe", "MEDIA": "media",
                    "Canonical": "canonical", "Rel Next": "next", "Rel Prev": "prev", "Hreflang": "hreflang",
                    "HTTP Redirect": "redirect", "Meta Refresh": "redirect", "HTTP Refresh": "redirect", "JavaScript Redirect": "redirect"}
            self._pending_links = con.execute(
                "SELECT l.dst, s.url, json_extract(s.slim,'$.depth'), l.type, l.nofollow FROM links l JOIN urls s ON s.id=l.src "
                "LEFT JOIN urls d ON d.url=l.dst WHERE d.id IS NULL ORDER BY s.id").fetchall()
            self._pending_links = [(dst, src, (dp or 0) + 1, TYPE.get(t, "hyperlink"), nf) for dst, src, dp, t, nf in self._pending_links]
            self._pending_sm = [u for (u,) in con.execute(
                "SELECT DISTINCT m.url FROM sitemap_urls m LEFT JOIN urls d ON d.url=m.url WHERE d.id IS NULL")]
            for k, v in (DB.get_meta(con, "robots") or {}).items():
                self.robots[k] = RB.Robots(v["text"], v["status"])
            had_sitemaps = con.execute("SELECT count(*) FROM sitemap_urls").fetchone()[0] > 0
            con.execute("DELETE FROM flags WHERE site=1")
            con.commit()
            self.log("Resuming: %d done, %d still to crawl." % (self.done, len(self.queue) + len(self.low)))
        else:
            had_sitemaps = False
        con.close()
        self.state = "running"
        self.writer.put("meta", "started_at", self.started_at)
        if self.cfg.get("rendering") == "auto" or (self.cfg.get("rendering") == "text" and not resume):
            # "HTML only" too: on a JavaScript site the HTML has no H1 or product text, so every page would be
            # reported as missing them. Such a site always gets Chrome for the pages that need it.
            picked = self.cfg.get("rendering")
            self._pick_rendering()
            if picked == "text" and self.cfg["rendering"] == "smart":
                self.log("HTML only was selected, but this site adds its H1s and text with JavaScript, so HTML only would "
                         "report pages as missing them. Switched to Smart rendering.")
        ctl = threading.Thread(target=self._control, daemon=True)
        ctl.start()
        try:
            sm_thread = None
            if self.cfg["mode"] == "spider":
                rb = self.robots_for(self.start)
                cd = rb.crawl_delay(self.token)
                if cd:
                    self.log("robots.txt asks for Crawl-delay %ss (reported, not enforced; set a URL/s limit to be polite)." % cd)
                if not resume:
                    self.consider(self.start, 0, "", "start", source="start")
                if self.cfg["crawl_sitemaps"] and not had_sitemaps:
                    self.discovering = True

                    def sm():
                        try:
                            data = SM.discover(self.start, rb.sitemaps, self.cfg, self.ua, self.log)
                            rows = [(u, s, data["lastmod"].get(u, "")) for u, sms in data["urls"].items() for s in sms]
                            hl = [(u, a["lang"], a["href"]) for u, alts in data["hreflang"].items() for a in alts]
                            self.writer.put("sitemaps", rows, hl)
                            self.writer.put("meta", "sitemaps", data["sitemaps"])
                            with self.cv:
                                self.sitemap_pending.extend(data["urls"])
                                self.cv.notify_all()
                        finally:
                            self.discovering = False
                            with self.cv:
                                self.cv.notify_all()
                    sm_thread = threading.Thread(target=sm, daemon=True)
                    sm_thread.start()
            elif not resume:
                for u in self.cfg["list_urls"]:
                    u = u.strip()
                    if u:
                        self.consider(u if re.match(r"^https?://", u, re.I) else "https://" + u, 0, "", "list", source="list")
            if resume:
                for dst, src, dp, lt, nf in self._pending_links:
                    self.consider(dst, dp, src, lt, nofollow=bool(nf))
                self.sitemap_pending.extend(self._pending_sm)
                self.log("Resume picked up %d new URLs to crawl." % (len(self.queue) + len(self.low)))
            rthreads = []
            if self.cfg["rendering"] == "smart":
                rthreads = [threading.Thread(target=self.render_worker, daemon=True) for _ in range(render_threads(self.cfg))]
                for th in rthreads:
                    th.start()
            threads = [threading.Thread(target=self.worker, daemon=True) for _ in range(self.cfg["threads"])]
            for th in threads:
                th.start()
            while True:
                for th in threads:
                    th.join(0.5)
                if not any(th.is_alive() and th not in self.closing for th in threads):
                    if (self.queue or self.low or self.discovering or self.sitemap_pending) and not self.stop_flag:
                        threads = [threading.Thread(target=self.worker, daemon=True) for _ in range(self.cfg["threads"])]
                        for th in threads:
                            th.start()
                        continue
                    break
            with self.cv:
                self.render_done = True
                self.cv.notify_all()
            self._join(rthreads)
            self.writer.flush()
            stopped = self.stop_flag
            if stopped and self.check_on_stop:
                self._check_after_stop()
            if not self.stop_flag:
                self._recheck_forbidden()
                self.writer.flush()
            if not self.stop_flag:
                self._verify_flagged()
                self.writer.flush()
            checked = stopped and self.check_on_stop and not self.stop_flag
            self.stop_flag = self.stop_flag or stopped
            if self.stop_flag:
                self.state = "stopped"
                self.log("Crawl stopped: %d URLs crawled. Press Resume to continue, or run analysis on what was crawled." % self.done)
            self.state = "analysing"
            self.save_progress()
            self.writer.flush()
            self.log("Crawl finished: %d URLs. Running crawl analysis..." % self.done)
            from . import site
            site.run(self.path, self, self.log, limit_hit=self.limit_hit, stopped=self.stop_flag, checked=checked)
            if self.cfg.get("psi_key") and not self.stop_flag:
                self.state = "pagespeed"
                self.save_progress()
                from . import psi
                psi.run_db(self.path, self.cfg, self.log)
                site.run(self.path, self, self.log, limit_hit=self.limit_hit, stopped=self.stop_flag, checked=checked)
            self.state = "stopped" if self.stop_flag else "done"
            self.log("Done in %s." % _fmt(time.time() - self.started_at + self.prev_elapsed))
        except Exception as e:
            import traceback
            self.state = "error"
            self.log("Crawl failed: %s" % e)
            self.log(traceback.format_exc()[-1200:])
        finally:
            self.writer.put("meta", "finished_at", time.time())
            self.save_progress()
            self.writer.close()


def _fmt(s):
    s = int(s)
    return "%dh %dm" % (s // 3600, s % 3600 // 60) if s >= 3600 else "%dm %ds" % (s // 60, s % 60)


def create(cfg):
    """Create the crawl folder + database with its config. Returns the id."""
    cfg = C.make(cfg)
    start = cfg["start"].strip() or (cfg["list_urls"][0] if cfg["list_urls"] else "")
    cid = new_id(start)
    d = CRAWLS / cid
    d.mkdir(parents=True, exist_ok=True)
    con = DB.init(d / "crawl.db")
    if start and not re.match(r"^https?://", start, re.I):
        start = "https://" + start
    cfg["start"] = start if cfg["mode"] == "spider" else cfg["start"]
    DB.set_meta(con, "cfg", cfg)
    DB.set_meta(con, "state", "queued")
    DB.set_meta(con, "created", time.time())
    DB.set_meta(con, "progress", {"state": "queued", "done": 0, "total": 0, "queued": 0, "elapsed": 0, "rate": 0,
                                  "id": cid, "start": start, "logs": []})
    con.commit()
    con.close()
    (d / "meta.json").write_text(json.dumps({"start": start, "mode": cfg["mode"], "created": time.time()}))
    return cid


def list_saved():
    out = []
    for d in sorted(CRAWLS.glob("*/crawl.db"), key=lambda p: p.stat().st_mtime, reverse=True):
        info = {"id": d.parent.name, "size": d.stat().st_size + sum(f.stat().st_size for f in d.parent.glob("crawl.db-*")),
                "mtime": d.stat().st_mtime}
        meta = d.parent / "meta.json"
        if meta.exists():
            try:
                info.update(json.loads(meta.read_text()))
            except Exception:
                pass
        out.append(info)
    return out
