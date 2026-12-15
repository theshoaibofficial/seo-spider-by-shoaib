"""JavaScript rendering with headless Chromium (one browser per crawler thread).
Gives the rendered HTML plus things only a browser can see: console errors, resources
blocked by robots.txt, JS redirects, mobile layout facts, image display sizes, axe-core."""
import glob
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

H1_WAIT = 12     # extra seconds a rendered page gets to show its H1

_local = threading.local()
AXE = Path(__file__).resolve().parent.parent / "vendor" / "axe.min.js"
MOBILE = {"width": 412, "height": 823}
# fast renders skip what does not change the HTML: images, video, fonts and analytics / ads / chat trackers
SKIP_TYPES = ("media", "font")
TRACKERS = re.compile(r"(google-analytics|googletagmanager|doubleclick|googlesyndication|googleadservices|connect\.facebook|"
                      r"facebook\.net|hotjar|clarity\.ms|bat\.bing|analytics\.tiktok|snap\.licdn|static\.ads-twitter|"
                      r"criteo|taboola|outbrain|cdn\.segment|mixpanel|amplitude|fullstory|nr-data|newrelic|"
                      r"intercom|zopim|tawk\.to|js\.driftt|hs-scripts|hs-analytics|klaviyo|attn\.tv|crazyegg|"
                      r"mouseflow|luckyorange|cloudflareinsights|quantserve|scorecardresearch|adroll|"
                      r"maps\.googleapis|maps\.gstatic|recaptcha|fonts\.googleapis|fonts\.gstatic|youtube|vimeo)", re.I)


def chrome_path():
    if os.name == "nt":
        # the portable Windows build ships its own Chromium; otherwise Chrome or Edge (always on Windows 10/11)
        root = Path(__file__).resolve().parent.parent
        hits = glob.glob(str(root / "browser" / "**" / "chrome-headless-shell.exe"), recursive=True)
        for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            if os.environ.get(v):
                hits += [os.path.join(os.environ[v], "Google/Chrome/Application/chrome.exe"),
                         os.path.join(os.environ[v], "Microsoft/Edge/Application/msedge.exe")]
        return next((h for h in hits if os.path.exists(h)), None)
    hits = glob.glob(str(Path.home() / "Library/Caches/ms-playwright/chromium-*/chrome-mac*/*.app/Contents/MacOS/*"))
    if hits:
        return sorted(hits)[-1]
    mac = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    return mac if Path(mac).exists() else None


def _browser():
    b = getattr(_local, "browser", None)
    if b is None:
        from playwright.sync_api import sync_playwright
        _local.pw = sync_playwright().start()
        import os
        # Chromium's own sandbox: a hostile page that exploits the renderer stays contained
        kw = {"headless": True, "chromium_sandbox": os.environ.get("SPIDER_CHROME_SANDBOX", "1") == "1"}
        cp = chrome_path()
        if cp:
            kw["executable_path"] = cp
        b = _local.pw.chromium.launch(**kw)
        _local.browser = b
    return b


def _fast_ctx(b, ua):
    """Fast renders share one browser context per thread so the site's JS and CSS come from the cache
    (about 40% quicker). Cookies and storage are wiped after every page, and the context is replaced
    every 200 pages to keep memory flat."""
    ctx = getattr(_local, "ctx", None)
    if ctx is not None and (_local.ctx_ua != ua or _local.ctx_uses >= 200):
        try:
            ctx.close()
        except Exception:
            pass
        ctx = None
    if ctx is None:
        ctx = b.new_context(viewport=MOBILE, device_scale_factor=2, is_mobile=True, has_touch=True,
                            user_agent=ua, ignore_https_errors=True)
        _local.ctx, _local.ctx_ua, _local.ctx_uses = ctx, ua, 0
    _local.ctx_uses += 1
    return ctx


def close():
    c = getattr(_local, "ctx", None)
    if c is not None:
        try:
            c.close()
        except Exception:
            pass
        _local.ctx = None
    b = getattr(_local, "browser", None)
    if b is not None:
        try:
            b.close()
            _local.pw.stop()
        except Exception:
            pass
        _local.browser = None


MOBILE_JS = r"""
() => {
  const vw = window.innerWidth;
  const sw = Math.max(document.documentElement.scrollWidth, document.body ? document.body.scrollWidth : 0);
  // legible font share (Lighthouse: >= 60% of text at >= 12px)
  let total = 0, small = 0;
  const walker = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = walker.nextNode())) {
    const t = n.nodeValue.trim();
    if (!t || !n.parentElement) continue;
    const cs = getComputedStyle(n.parentElement);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    const r = n.parentElement.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    total += t.length;
    if (parseFloat(cs.fontSize) < 12) small += t.length;
  }
  // tap targets under 24x24 (WCAG 2.2 target size minimum), links inside sentences exempt
  const smallTargets = [];
  document.querySelectorAll('a[href],button,input:not([type=hidden]),select,textarea,[role=button]').forEach(el => {
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) return;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none') return;
    if (el.tagName === 'A' && cs.display === 'inline' && el.parentElement &&
        (el.parentElement.textContent || '').trim().length > (el.textContent || '').trim().length + 20) return;
    if (r.width < 24 || r.height < 24) smallTargets.push((el.innerText || el.getAttribute('aria-label') || el.tagName).trim().slice(0, 40) + ' (' + Math.round(r.width) + 'x' + Math.round(r.height) + ')');
  });
  const dpr = window.devicePixelRatio || 1;
  const imgs = [];
  document.querySelectorAll('img').forEach(im => {
    const r = im.getBoundingClientRect();
    if (!im.currentSrc || !im.naturalWidth || r.width < 2) return;
    imgs.push({src: im.currentSrc, nw: im.naturalWidth, nh: im.naturalHeight, dw: Math.round(r.width), dh: Math.round(r.height),
               above_fold: r.top < window.innerHeight});
  });
  return {vw, sw, overflow: sw > vw + 1, font_total: total, font_small: small,
          small_targets: smallTargets.length, small_target_list: smallTargets.slice(0, 15), dpr, imgs: imgs.slice(0, 300)};
}
"""


BUSY = ("document", "script", "fetch", "xhr", "stylesheet")


def _settle(page, live, cap_ms):
    """Wait until the page has had no script / API / CSS request in flight for 0.7s (capped). Unlike
    network-idle this ignores long-lived chat and analytics connections, which keep many shops busy forever."""
    end = time.time() + cap_ms / 1000.0
    while time.time() < end:
        page.wait_for_timeout(100)
        if live["n"] <= 0 and time.time() - live["last"] >= 1.0:
            return


def render(url, cfg, robots=None, token="*", shot_dir=None, ua=None, fast=False):
    out = {"ok": False, "console_errors": [], "blocked_resources": [], "failed_resources": [], "error": ""}
    try:
        b = _browser()
    except Exception as e:
        out["error"] = "Browser could not start: " + str(e)[:150]
        return out
    ctx = page = None
    try:
        if fast:
            ctx = _fast_ctx(b, ua)
        else:
            ctx = b.new_context(viewport=MOBILE, device_scale_factor=2, is_mobile=True, has_touch=True,
                                user_agent=ua, ignore_https_errors=True)
        page = ctx.new_page()
        host = urlparse(url).netloc

        from . import netguard

        def route(r):
            u = r.request.url
            if u.startswith(("http://", "https://")) and netguard.check(u):
                return r.abort()          # never let a crawled page reach internal / metadata addresses
            if robots is not None and urlparse(u).netloc == host and cfg.get("robots") == "respect":
                ok, _ = robots.allowed(u, token)
                if not ok:
                    out["blocked_resources"].append(u)
                    return r.abort()
            if fast and (r.request.resource_type in SKIP_TYPES or TRACKERS.search(urlparse(u).netloc + urlparse(u).path[:12])):
                return r.abort()
            return r.continue_()

        page.route("**/*", route)
        live = {"n": 0, "last": time.time()}       # page requests in flight (fast mode wait)
        if fast:
            def _req(q, d):
                if q.resource_type in BUSY:
                    live["n"] += d
                    live["last"] = time.time()
            page.on("request", lambda q: _req(q, 1))
            page.on("requestfinished", lambda q: _req(q, -1))
            page.on("requestfailed", lambda q: _req(q, -1))
        if not fast:
            # JS errors come from full renders only: skipping fonts, maps and trackers can make a page's own script fail
            page.on("console", lambda m: m.type == "error" and len(out["console_errors"]) < 30 and
                    out["console_errors"].append(m.text[:300]))
            page.on("pageerror", lambda e: len(out["console_errors"]) < 30 and out["console_errors"].append(str(e)[:300]))

        def failed(resp):
            try:
                if resp.status >= 400 and len(out["failed_resources"]) < 50:
                    out["failed_resources"].append({"url": resp.url, "status": resp.status})
            except Exception:
                pass
        page.on("response", failed)
        to = max(15000, cfg["timeout"] * 1000)
        resp = page.goto(url, wait_until="domcontentloaded", timeout=to)
        try:
            page.wait_for_load_state("load", timeout=to)
        except Exception:
            pass      # an image or script that never finishes: carry on with what has loaded
        wait = int(cfg.get("render_wait", 5)) * 1000
        if fast:
            _settle(page, live, wait)
        else:
            try:
                page.wait_for_load_state("networkidle", timeout=wait)
            except Exception:
                pass
        try:
            page.wait_for_load_state("load", timeout=wait)    # the page may have reloaded itself (location pickers)
        except Exception:
            pass
        try:
            # shops that load the page's data from a slow API add the H1 last (some department pages: 5-10 s when
            # busy). Give it time before the page is judged; pages that already have one do not wait.
            if not page.query_selector("h1"):
                page.wait_for_selector("h1", state="attached", timeout=H1_WAIT * 1000)
                page.wait_for_timeout(500)
        except Exception:
            pass
        out["status"] = resp.status if resp else 0
        for _ in range(3):
            try:
                out["html"] = page.content()
                break
            except Exception:
                # the page sent itself elsewhere with JavaScript while we read it: wait for that page
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=10000)
                except Exception:
                    pass
        if "html" not in out:
            raise RuntimeError("page kept navigating")
        out["final_url"] = page.url
        out["fast"] = fast
        try:
            out["mobile"] = page.evaluate(MOBILE_JS)
        except Exception as e:
            out["mobile"] = {"error": str(e)[:100]}
        if cfg.get("screenshots") and shot_dir and not fast:
            name = hashlib.md5(url.encode()).hexdigest()[:16] + ".jpg"
            try:
                page.screenshot(path=str(Path(shot_dir) / name), type="jpeg", quality=55)
                out["screenshot"] = name
            except Exception:
                pass
        if cfg.get("accessibility") and AXE.exists():
            try:
                page.add_script_tag(content=AXE.read_text())
                res = page.evaluate("""async () => {
                  const r = await axe.run(document, {runOnly: {type: 'tag', values:
                    ['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa','best-practice']}, resultTypes: ['violations'],
                    rules: {'link-in-text-block': {enabled: false}}});
                  return r.violations.map(v => ({id: v.id, impact: v.impact, help: v.help, tags: v.tags,
                     url: v.helpUrl, nodes: v.nodes.length, sample: v.nodes.slice(0,3).map(n => n.target.join(' '))}));
                }""")
                out["axe"] = res
            except Exception as e:
                out["axe_error"] = str(e)[:150]
        out["ok"] = True
    except Exception as e:
        out["error"] = type(e).__name__ + ": " + str(e)[:200]
    finally:
        if fast:
            # every page is a first visit, like Googlebot: no cookies or storage carried to the next page
            try:
                if page is not None:
                    page.evaluate("() => { try { localStorage.clear(); sessionStorage.clear(); } catch (e) {} }")
                    page.close()
                ctx.clear_cookies()
            except Exception:
                _local.ctx_uses = 10 ** 6      # something went wrong: start a fresh context next time
        elif ctx is not None:
            try:
                ctx.close()
            except Exception:
                pass
    return out
