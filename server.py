"""SEO Spider by Shoaib web app.

Run:     python3 -W ignore server.py   -> http://localhost:8765 (this computer only)
Crawls run as separate processes (spider/run.py), so they survive web restarts and can be resumed."""
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from flask import Flask, Response, jsonify, request, send_from_directory, abort, session

from spider import config as C, crawler, db as DB, reports as RP, tabs as T, fetch
from spider.issues import ISSUES, JS_SENSITIVE

ROOT = Path(__file__).resolve().parent
CRAWLS = crawler.CRAWLS
CRAWLS.mkdir(exist_ok=True)
app = Flask(__name__, static_folder=None)
_secret_file = ROOT / ".secret_key"
# signs the cookie that remembers which crawl is open
if not _secret_file.exists():
    _secret_file.write_text(secrets.token_hex(32))
    os.chmod(_secret_file, 0o600)
app.secret_key = _secret_file.read_text().strip()
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", MAX_CONTENT_LENGTH=20 * 1024 * 1024)
MAX_CRAWLS = int(os.environ.get("SPIDER_MAX_CRAWLS", "2"))
VALID_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-]{0,150}$")


_pdf_lock = threading.Lock()


@app.before_request
def same_origin():
    """State-changing requests must be JSON from this site. Browsers cannot send application/json
    cross-site without a CORS preflight (which this app never allows), and Origin must match."""
    if request.method == "POST" and request.path.startswith("/api/"):
        if not request.is_json:
            return jsonify({"error": "JSON required"}), 415
        origin = request.headers.get("Origin")
        if origin and origin.rstrip("/") != request.host_url.rstrip("/"):
            return jsonify({"error": "cross-site request blocked"}), 403


# ---------------- helpers ----------------
def cid_ok(cid):
    return bool(cid) and bool(VALID_ID.match(cid)) and (CRAWLS / cid / "crawl.db").exists()


def current():
    cid = request.args.get("id") or session.get("current")
    return cid if cid_ok(cid) else None


def ro(cid):
    return DB.connect(CRAWLS / cid / "crawl.db", readonly=True)


def _win_alive(pid):
    import ctypes
    from ctypes import wintypes as w
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = w.HANDLE
    k.OpenProcess.argtypes = (w.DWORD, w.BOOL, w.DWORD)
    k.GetExitCodeProcess.argtypes = (w.HANDLE, ctypes.POINTER(w.DWORD))
    k.QueryFullProcessImageNameW.argtypes = (w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD))
    k.CloseHandle.argtypes = (w.HANDLE,)
    h = k.OpenProcess(0x1000, False, pid)                # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code, n, buf = w.DWORD(), w.DWORD(1024), ctypes.create_unicode_buffer(1024)
        if not k.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != 259:      # STILL_ACTIVE
            return False
        # a reused pid belongs to some other program
        return bool(k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n))) and "python" in buf.value.lower()
    finally:
        k.CloseHandle(h)


def pid_alive(cid):
    f = CRAWLS / cid / "pid"
    if not f.exists():
        return False
    try:
        pid = int(f.read_text().strip())
        if os.name == "nt":          # os.kill(pid, 0) would send Ctrl+C on Windows
            return _win_alive(pid)
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def live_state(cid, con=None):
    close = con is None
    con = con or ro(cid)
    try:
        st = DB.get_meta(con, "state", "unknown")
    finally:
        if close:
            con.close()
    if st in ("running", "paused", "analysing", "pagespeed", "starting", "queued") and not pid_alive(cid):
        if st == "queued" and time.time() - (CRAWLS / cid / "crawl.db").stat().st_mtime < 20:
            return "queued"
        return "interrupted"
    return st


def running_crawls():
    out = []
    for d in CRAWLS.iterdir():
        if not d.is_dir() or not (d / "crawl.db").exists():
            continue
        if pid_alive(d.name) or ((d / "spawned").exists() and time.time() - (d / "spawned").stat().st_mtime < 60
                                 and not (d / "pid").exists() and not _finished(d)):
            out.append(d.name)
    return out


def _finished(d):
    try:
        con = DB.connect(d / "crawl.db", readonly=True)
        st = DB.get_meta(con, "state", "")
        con.close()
        return st in ("done", "stopped", "error")
    except Exception:
        return False


def spawn(cid, resume=False):
    (CRAWLS / cid / "spawned").write_text(str(time.time()))
    cmd = [sys.executable] + (["-X", "utf8"] if os.name == "nt" else []) + ["-W", "ignore", "-m", "spider.run", cid] + (["--resume"] if resume else [])
    subprocess.Popen(cmd, cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=open(CRAWLS / cid / "stderr.log", "a"),
                     start_new_session=True)


def send(cols, rows, name, fmt):
    safe = re.sub(r"[^\w\-]+", "_", name).strip("_")[:90] or "export"
    if fmt == "xlsx":
        return Response(RP.to_xlsx([(name[:31], cols, rows)]), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="%s.xlsx"' % safe})
    if fmt == "json":
        return jsonify({"columns": cols, "rows": rows[:5000], "total": len(rows)})
    return Response(RP.to_csv(cols, rows), mimetype="text/csv", headers={"Content-Disposition": 'attachment; filename="%s.csv"' % safe})


# ---------------- pages ----------------
@app.route("/")
def index():
    return send_from_directory(ROOT / "ui", "index.html")


@app.route("/ui/<path:p>")
def ui_files(p):
    if p not in ("app.js", "d3.min.js"):
        abort(404)
    return send_from_directory(ROOT / "ui", p)


@app.route("/api/defaults")
def defaults():
    return jsonify({"config": C.DEFAULTS, "ua": list(C.UA_PRESETS)})


# ---------------- crawl control ----------------
@app.route("/api/crawl", methods=["POST"])
def start():
    return launch(request.get_json(silent=True) or {})


def launch(cfg):
    if shutil.disk_usage(str(CRAWLS)).free < 2 * 1024 ** 3:
        return jsonify({"error": "Less than 2 GB of disk left. Delete old crawls first."}), 507
    if len(running_crawls()) >= MAX_CRAWLS:
        return jsonify({"error": "%d crawl(s) already running. Wait, or stop one first." % MAX_CRAWLS}), 409
    if cfg.get("mode") == "list":
        cfg["list_urls"] = [u.strip() for u in re.split(r"[\s,]+", cfg.get("list_text", "")) if u.strip()][:200000]
        if not cfg["list_urls"]:
            return jsonify({"error": "Paste at least one URL."}), 400
    elif not (cfg.get("start") or "").strip():
        return jsonify({"error": "Enter a URL to crawl."}), 400
    for k in ("include", "exclude", "remove_params"):
        if isinstance(cfg.get(k), str):
            cfg[k] = [x.strip() for x in cfg[k].splitlines() if x.strip()]
    for k in ("include", "exclude"):
        for rx in cfg.get(k) or []:
            try:
                re.compile(rx)
            except re.error as e:
                return jsonify({"error": "Bad regex in %s: %s (%s)" % (k, rx, e)}), 400
    if isinstance(cfg.get("headers"), str):
        cfg["headers"] = {a.strip(): b.strip() for a, b in (l.split(":", 1) for l in cfg["headers"].splitlines() if ":" in l)}
    cfg.pop("list_text", None)
    from spider import netguard
    first = (cfg.get("start") or "").strip() if cfg.get("mode") != "list" else cfg["list_urls"][0]
    if first and not re.match(r"^https?://", first, re.I):
        first = "https://" + first
    why = netguard.check(first)
    if why:
        return jsonify({"error": "%s: %s" % (why, first)}), 400
    cid = crawler.create(cfg)
    spawn(cid)
    session["current"] = cid
    return jsonify({"id": cid})


@app.route("/api/<action>", methods=["POST"])
def control(action):
    if action not in ("pause", "resume", "stop", "stop_check"):
        abort(404)
    cid = current()
    if not cid:
        return jsonify({"error": "No crawl"}), 404
    if action == "resume" and live_state(cid) in ("interrupted", "stopped", "error", "done"):
        if len(running_crawls()) >= MAX_CRAWLS:
            return jsonify({"error": "Too many crawls running."}), 409
        extra = (request.get_json(silent=True) or {})
        if extra.get("max_urls"):
            con = DB.connect(CRAWLS / cid / "crawl.db")
            cfg = DB.get_meta(con, "cfg")
            cfg["max_urls"] = int(extra["max_urls"])
            DB.set_meta(con, "cfg", cfg)
            con.commit()
            con.close()
        spawn(cid, resume=True)
        return jsonify({"ok": True, "state": "resuming"})
    (CRAWLS / cid / "control").write_text(action)
    return jsonify({"ok": True})


@app.route("/api/status")
def status():
    cid = current()
    if not cid:
        return jsonify({"state": "none"})
    con = ro(cid)
    try:
        p = DB.get_meta(con, "progress") or {}
        p["state"] = live_state(cid, con)
        p["id"] = cid
        cfg = DB.get_meta(con, "cfg") or {}
        p["config"] = {k: cfg.get(k) for k in ("mode", "rendering", "threads", "max_urls", "user_agent", "robots", "start")}
        p["analysed"] = DB.get_meta(con, "analysed_at") is not None
    finally:
        con.close()
    return jsonify(p)


@app.route("/api/crawls")
def crawls():
    out = crawler.list_saved()
    run = set(running_crawls())
    for o in out:
        o["live"] = o["id"] in run
    return jsonify({"crawls": out, "current": session.get("current")})


@app.route("/api/open", methods=["POST"])
def open_crawl():
    cid = (request.get_json(silent=True) or {}).get("id")
    if not cid_ok(cid):
        return jsonify({"error": "Not found"}), 404
    session["current"] = cid
    return jsonify({"ok": True})


@app.route("/api/delete", methods=["POST"])
def delete_crawl():
    cid = (request.get_json(silent=True) or {}).get("id")
    if not cid_ok(cid):
        return jsonify({"error": "Not found"}), 404
    if pid_alive(cid):
        return jsonify({"error": "Stop the crawl first"}), 409
    shutil.rmtree(CRAWLS / cid)
    if session.get("current") == cid:
        session.pop("current", None)
    return jsonify({"ok": True})


# ---------------- sites (every crawled website, with its crawl history) ----------------
def _crawl_summary(cid):
    """Small summary of one crawl for the Sites page. Cached next to the database while it is unchanged."""
    from spider import score as SC
    d = CRAWLS / cid
    db = d / "crawl.db"
    key = max([db.stat().st_mtime] + [f.stat().st_mtime for f in d.glob("crawl.db-wal")])
    st = live_state(cid)
    busy = st in ("running", "paused", "analysing", "pagespeed", "starting", "queued")
    cache = d / "summary.json"
    if not busy and cache.exists():
        try:
            c = json.loads(cache.read_text())
            if c.get("_key") == key and c.get("_v") == 4:
                c["state"] = st
                return c
        except Exception:
            pass
    con = ro(cid)
    try:
        cfg = DB.get_meta(con, "cfg") or {}
        prog = DB.get_meta(con, "progress") or {}
        out = {"id": cid, "state": st, "start": cfg.get("start") or (cfg.get("list_urls") or [""])[0], "mode": cfg.get("mode", "spider"),
               "rendering": cfg.get("rendering", "text"), "started_at": DB.get_meta(con, "started_at") or db.stat().st_mtime,
               "done": prog.get("done", 0), "total": prog.get("total", 0), "analysed": DB.get_meta(con, "analysed_at") is not None}
        if out["analysed"] and not busy:
            sm = SC.summary(con)
            out.update({"score": sm["score"]["score"], "grade": sm["score"]["grade"], "pages": sm["counts"].get("html", 0),
                        "urls": sm["counts"].get("total", out["done"]),
                        "issues": {t: v["types"] for t, v in sm["by_type"].items()},
                        "top": [{"name": "%s: %s" % (i["tab"], i["name"]), "type": i["type"], "count": i["count"]} for i in sm["top"][:3]]})
    finally:
        con.close()
    if not busy:
        try:
            cache.write_text(json.dumps(dict(out, _key=key, _v=4)))
        except Exception:
            pass
    return out


def _host(u):
    from urllib.parse import urlparse
    h = (urlparse(u if re.match(r"^https?://", u or "", re.I) else "https://" + (u or "")).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


@app.route("/api/sites")
def sites_api():
    sites = {}
    for o in crawler.list_saved():
        if not cid_ok(o["id"]):
            continue
        try:
            c = _crawl_summary(o["id"])
        except Exception:
            continue
        h = _host(c["start"]) or o["id"]
        sites.setdefault(h, []).append(c)
    out = []
    for h, cs in sites.items():
        cs.sort(key=lambda c: c["started_at"], reverse=True)
        out.append({"host": h, "start": cs[0]["start"], "crawls": cs})
    out.sort(key=lambda x: x["crawls"][0]["started_at"], reverse=True)
    return jsonify({"sites": out, "current": session.get("current"), "running": len(running_crawls()), "max_running": MAX_CRAWLS})


@app.route("/api/recrawl", methods=["POST"])
def recrawl():
    """Start a new crawl of a site with exactly the settings of one of its earlier crawls."""
    cid = (request.get_json(silent=True) or {}).get("id")
    if not cid_ok(cid):
        return jsonify({"error": "Not found"}), 404
    con = ro(cid)
    try:
        cfg = dict(DB.get_meta(con, "cfg") or {})
    finally:
        con.close()
    if cfg.get("mode") == "list":
        cfg["list_text"] = "\n".join(cfg.get("list_urls") or [])
    if (request.get_json(silent=True) or {}).get("js"):
        # same site settings, rendered in Chrome (matches the "JavaScript site" preset)
        cfg.update({"rendering": "smart", "render_limit": 0, "render_wait": 5, "threads": max(int(cfg.get("threads") or 5), 16),
                    "max_urls_per_sec": cfg.get("max_urls_per_sec") or 8})
    return launch(cfg)


@app.route("/api/delete_site", methods=["POST"])
def delete_site():
    host = (request.get_json(silent=True) or {}).get("host", "")
    ids = []
    for o in crawler.list_saved():
        if cid_ok(o["id"]) and _host(o.get("start", "")) == host:
            ids.append(o["id"])
    if not ids:
        return jsonify({"error": "Not found"}), 404
    if any(pid_alive(i) for i in ids):
        return jsonify({"error": "Stop the running crawl first"}), 409
    for i in ids:
        shutil.rmtree(CRAWLS / i)
        if session.get("current") == i:
            session.pop("current", None)
    return jsonify({"ok": True, "deleted": len(ids)})


# ---------------- data ----------------
@app.route("/api/tabs")
def tabs_api():
    cid = current()
    counts = {}
    if cid:
        con = ro(cid)
        try:
            counts = T.filter_counts(con)
        finally:
            con.close()
    return jsonify({"tabs": [{"name": t[0], "filters": T.tab_filters(t[0], counts)} for t in T.TABS]})


@app.route("/api/rows")
def rows_api():
    cid = current()
    tab = request.args.get("tab", "Internal")
    flt = request.args.get("filter", "All")
    if tab not in T.TAB_MAP:
        abort(400)
    if not cid:
        return jsonify({"columns": [c[0] for c in T.TAB_MAP[tab][2]], "rows": [], "total": 0})
    sort = request.args.get("sort")
    con = ro(cid)
    try:
        data = T.rows(con, tab, flt, request.args.get("q", ""), int(sort) if sort not in (None, "") else None,
                      request.args.get("dir") == "desc", max(0, int(request.args.get("offset", 0))), max(1, min(2000, int(request.args.get("limit", 500)))))
        meta = ISSUES.get(tab + "|" + flt)
        if meta:
            data["issue"] = {"type": meta[0], "priority": meta[1], "desc": meta[2], "fix": meta[3]}
            if tab + "|" + flt in {i["id"] for i in DB.get_meta(con, "sample_unchecked") or []}:
                data["issue"] = {"type": "Unchecked", "priority": "", "fix": "Use the Full JavaScript render preset to check it.",
                                 "desc": "Some page types on this site were checked by sample, so their JavaScript links were not "
                                         "read and these URLs may well be linked. Not counted as a problem."}
            elif tab + "|" + flt in JS_SENSITIVE and RP.js_site(con):
                data["issue"] = {"type": "Unchecked", "priority": "", "fix": "Run a JavaScript crawl from the Sites page.",
                                 "desc": "This site adds content with JavaScript and this crawl read only the HTML the server sends, so "
                                         "these URLs may be fine in a browser. Not counted as a problem."}
        elif tab == "Accessibility":
            v = (DB.get_meta(con, "axe_rules") or {}).get(flt)
            if v:
                pr = {"critical": "High", "serious": "High", "moderate": "Medium"}.get(v.get("impact"), "Low")
                data["issue"] = {"type": "Warning", "priority": pr, "desc": "axe-core rule %s (%s)" % (v["id"], v["tags"]),
                                 "fix": v.get("url", "") if str(v.get("url", "")).startswith("https://dequeuniversity.com/") else ""}
    finally:
        con.close()
    return jsonify(data)


@app.route("/api/url")
def url_api():
    cid = current()
    if not cid:
        abort(404)
    con = ro(cid)
    try:
        d = RP.details(con, request.args.get("u", ""))
    finally:
        con.close()
    if d is None:
        return jsonify({"error": "URL not in crawl (yet)"}), 404
    d["crawl"] = cid
    return jsonify(d)


@app.route("/api/source")
def source_api():
    cid = current()
    u = request.args.get("u", "")
    if not cid:
        abort(404)
    con = ro(cid)
    try:
        ok = con.execute("SELECT 1 FROM urls WHERE url=?", (u,)).fetchone()
        cfg = C.make(DB.get_meta(con, "cfg"))
    finally:
        con.close()
    if not ok:
        abort(404)
    r = fetch.get(u, cfg, C.user_agent(cfg), want_body=True, max_bytes=5 * 1024 * 1024)
    body = fetch.decode(r["body"] or b"", r["headers"]) if r["body"] else ""
    if not body.strip():
        # redirects, errors and empty responses have no HTML: show what the server sent instead
        lines = ["(No HTML body. The server answered HTTP %s%s.)" % (r["status"] or "no response",
                                                                     (": " + r["error"]) if r["error"] else "")]
        if r["headers"].get("location"):
            lines.append("Redirects to: " + fetch.location(u, r["headers"]))
        lines += [""] + ["%s: %s" % kv for kv in sorted(r["headers"].items())]
        body = "\n".join(lines)
    return Response(body, mimetype="text/plain; charset=utf-8")


@app.route("/api/issues")
def issues_api():
    cid = current()
    if not cid:
        return jsonify({"issues": [], "counts": {}})
    con = ro(cid)
    try:
        analysed = DB.get_meta(con, "analysed_at") is not None and live_state(cid, con) not in ("running", "paused")
        if analysed:
            issues = DB.get_meta(con, "issues") or []
        else:
            # live view while crawling: per-page checks only (site-wide ones arrive after analysis)
            counts = T.filter_counts(con)
            issues = []
            for fid, n in counts.items():
                m = ISSUES.get(fid)
                if m and n:
                    t, f = fid.split("|", 1)
                    issues.append({"id": fid, "tab": t, "name": f, "type": m[0], "priority": m[1], "count": n, "desc": m[2], "fix": m[3]})
            from spider.issues import prio_rank, type_rank
            issues.sort(key=lambda x: (type_rank(x["type"]), prio_rank(x["priority"]), -x["count"]))
        if RP.js_site(con):
            # JS-built site crawled HTML-only: H1s, duplicates, orphans... are not checkable, so not listed
            issues = [i for i in issues if i["id"] not in JS_SENSITIVE]
        c = DB.get_meta(con, "counts") or {}
        if not analysed:
            c = {"internal": con.execute("SELECT COUNT(*) FROM urls WHERE internal=1 AND done=1").fetchone()[0],
                 "indexable": con.execute("SELECT COUNT(*) FROM urls WHERE indexable=1 AND kind='html'").fetchone()[0]}
        out = {"issues": issues, "counts": c, "analysed": analysed,
               "notices": (DB.get_meta(con, "notices") or []) if analysed else
               ["Crawl in progress: per-page checks update live. Duplicates, inlinks, orphans, chains and other site-wide checks "
                "appear when the crawl finishes."] + (["This site is built with JavaScript and is being crawled HTML-only, so H1s, "
                "duplicates, orphans and other checks that need the rendered page are not checked. Run a JavaScript crawl to check "
                "them."] if RP.js_site(con) else []),
               "response_times": DB.get_meta(con, "response_times") or [], "depth": DB.get_meta(con, "depth_dist") or [],
               "sitemaps": DB.get_meta(con, "sitemaps") or [], "params": DB.get_meta(con, "params") or [],
               "robots": [{"host": k, "status": v["status"], "text": v["text"][:20000]} for k, v in (DB.get_meta(con, "robots") or {}).items()]}
    finally:
        con.close()
    return jsonify(out)


@app.route("/api/dashboard")
def dashboard_api():
    """Health score, KPIs, top problems, and the trend against the previous crawl of the same site."""
    from spider import score as SC
    from urllib.parse import urlparse
    cid = current()
    if not cid:
        return jsonify({"empty": True})
    con = ro(cid)
    try:
        d = SC.summary(con)
        d["state"] = live_state(cid, con)
    finally:
        con.close()
    d["id"] = cid
    host = (urlparse(d["start"]).hostname or "").lower()
    prev = None
    if host and d["analysed"]:
        for o in crawler.list_saved():                      # newest first
            if o["id"] == cid or not cid_ok(o["id"]):
                continue
            if (urlparse(o.get("start", "")).hostname or "").lower() != host or o.get("mtime", 0) > (CRAWLS / cid / "crawl.db").stat().st_mtime:
                continue
            try:
                pc = ro(o["id"])
                if DB.get_meta(pc, "analysed_at") is not None:
                    ps = SC.summary(pc)
                    prev = {"id": o["id"], "score": ps["score"]["score"], "by_type": ps["by_type"],
                            "html": ps["counts"].get("html", 0), "when": ps["started_at"]}
                pc.close()
            except Exception:
                prev = None
            if prev:
                break
    d["previous"] = prev
    return jsonify(d)


@app.route("/api/live")
def live_api():
    """Live crawl feed: last URLs crawled and the latest errors."""
    cid = current()
    if not cid:
        return jsonify({"recent": [], "errors": []})
    con = ro(cid)
    try:
        recent = [{"url": u, "status": st, "type": json.loads(sl or "{}").get("content_type", "")[:30]}
                  for u, st, sl in con.execute("SELECT url, status, slim FROM urls WHERE done=1 ORDER BY id DESC LIMIT 12")]
        errors = [{"url": u, "status": st, "why": json.loads(sl or "{}").get("status_text", "")}
                  for u, st, sl in con.execute("SELECT url, status, slim FROM urls WHERE done=1 AND internal=1 AND "
                                               "(status >= 400 OR (status = 0 AND json_extract(slim,'$.blocked') IS NULL)) "
                                               "ORDER BY id DESC LIMIT 10")]
    finally:
        con.close()
    return jsonify({"recent": recent, "errors": errors})


BRAND_DIR = CRAWLS / "_branding"


@app.route("/api/branding", methods=["GET", "POST"])
def branding_api():
    """Agency name, colour and logo used on the PDF cover. The logo is re-encoded with Pillow, so only real
    image pixels are kept (no embedded scripts or metadata)."""
    BRAND_DIR.mkdir(parents=True, exist_ok=True)
    meta_f = BRAND_DIR / "brand.json"
    meta = json.loads(meta_f.read_text()) if meta_f.exists() else {"name": "", "color": "#4f46e5"}
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        name = str(data.get("name", ""))[:80]
        color = str(data.get("color", "#4f46e5"))
        if not re.match(r"^#[0-9a-fA-F]{6}$", color):
            return jsonify({"error": "Colour must look like #4f46e5"}), 400
        meta.update(name=name, color=color)
        logo = data.get("logo")
        if logo == "remove":
            (BRAND_DIR / "logo.png").unlink(missing_ok=True)
        elif logo:
            import base64
            import io
            from PIL import Image
            m = re.match(r"^data:image/(png|jpeg|jpg|webp);base64,(.+)$", logo, re.S)
            if not m:
                return jsonify({"error": "Logo must be a PNG, JPG or WebP image"}), 400
            raw = base64.b64decode(m.group(2), validate=False)
            if len(raw) > 2 * 1024 * 1024:
                return jsonify({"error": "Logo must be under 2 MB"}), 400
            try:
                Image.MAX_IMAGE_PIXELS = 25_000_000
                im = Image.open(io.BytesIO(raw))
                im.load()
                im = im.convert("RGBA")
                im.thumbnail((600, 200))
                im.save(BRAND_DIR / "logo.png", "PNG")
            except Exception:
                return jsonify({"error": "That file is not a readable image"}), 400
        meta_f.write_text(json.dumps(meta))
    meta["has_logo"] = (BRAND_DIR / "logo.png").exists()
    return jsonify(meta)


@app.route("/api/branding/logo")
def branding_logo():
    f = BRAND_DIR / "logo.png"
    if not f.exists():
        abort(404)
    return send_from_directory(BRAND_DIR, "logo.png")


@app.route("/api/reports")
def reports_list():
    return jsonify({"reports": [{"id": k, "name": v} for k, v in RP.REPORTS.items()]})


@app.route("/api/report/<name>")
def report_api(name):
    cid = current()
    if not cid or name not in RP.REPORTS:
        abort(404)
    con = ro(cid)
    try:
        cols, rows = RP.report(con, name)
    finally:
        con.close()
    return send(cols, rows, cid + "_" + name, request.args.get("fmt", "csv"))


@app.route("/api/export")
def export_api():
    cid = current()
    tab, flt = request.args.get("tab", "Internal"), request.args.get("filter", "All")
    if not cid or tab not in T.TAB_MAP:
        abort(404)
    con = ro(cid)
    try:
        cols, rows = T.all_rows(con, tab, flt)
    finally:
        con.close()
    return send(cols, rows, "%s_%s_%s" % (cid, tab, flt), request.args.get("fmt", "csv"))


@app.route("/api/export_all")
def export_all():
    cid = current()
    if not cid:
        abort(404)
    con = ro(cid)
    try:
        data = RP.full_workbook(con)
    finally:
        con.close()
    return Response(data, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="%s_all_issues.xlsx"' % cid})


@app.route("/api/pdf")
def pdf_api():
    cid = current()
    if not cid:
        abort(404)
    from spider import pdf
    if not _pdf_lock.acquire(timeout=1):
        return jsonify({"error": "Another PDF is being built. Try again in a moment."}), 429
    out = CRAWLS / cid / "audit.pdf"
    con = ro(cid)
    try:
        bm = json.loads((BRAND_DIR / "brand.json").read_text()) if (BRAND_DIR / "brand.json").exists() else {}
        logo = BRAND_DIR / "logo.png"
        pdf.build_pdf(con, out, request.args.get("brand") or bm.get("name", ""), color=bm.get("color", "#4f46e5"),
                      logo=logo if logo.exists() else None)
    finally:
        con.close()
        _pdf_lock.release()
    return Response(out.read_bytes(), mimetype="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="%s_audit.pdf"' % cid})


@app.route("/api/sitemap")
def sitemap_api():
    cid = current()
    if not cid:
        abort(404)
    a = request.args
    con = ro(cid)
    try:
        files, n = RP.sitemap_xml(con, a.get("images") == "1", a.get("lastmod", "1") == "1", a.get("noindex") == "1",
                                  a.get("canonicalised") == "1")
    finally:
        con.close()
    if a.get("info"):
        return jsonify({"urls": n, "files": len(files)})
    part = int(a.get("part", 0))
    if part >= len(files):
        abort(404)
    return Response(files[part], mimetype="application/xml",
                    headers={"Content-Disposition": 'attachment; filename="sitemap%s.xml"' % ("" if part == 0 else part + 1)})


@app.route("/api/compare")
def compare_api():
    a, b = request.args.get("a"), request.args.get("b")
    if not (cid_ok(a) and cid_ok(b)):
        return jsonify({"error": "Pick two saved crawls"}), 400
    ca, cb = ro(a), ro(b)
    try:
        res = RP.compare(ca, cb)
    finally:
        ca.close()
        cb.close()
    if request.args.get("fmt") == "csv":
        rows = [[f["id"], f["type"], f["priority"], f["previous"], f["current"], f["change"], len(f["added"]), len(f["new"]),
                 len(f["removed"]), len(f["missing"])] for f in res["filters"]]
        return send(["Filter", "Type", "Priority", "Previous", "Current", "Change", "Added", "New", "Removed", "Missing"], rows,
                    "compare_%s_vs_%s" % (a, b), "csv")
    if request.args.get("fmt") == "changes":
        return send(["Address", "Element", "Previous", "Current"], res["changes"], "changes_%s_vs_%s" % (a, b), "csv")
    return jsonify(res)


@app.route("/api/tree")
def tree_api():
    cid = current()
    if not cid:
        abort(404)
    con = ro(cid)
    try:
        cfg = DB.get_meta(con, "cfg") or {}
        sc = crawler.Scope(C.make(cfg), cfg.get("start") or "")
        data = RP.tree(con, sc.normalize(sc.start), sc.host, request.args.get("kind", "crawl"))
    finally:
        con.close()
    return jsonify(data)


@app.route("/shots/<cid>/<name>")
def shots(cid, name):
    if not cid_ok(cid) or not VALID_ID.match(name):
        abort(404)
    return send_from_directory(CRAWLS / cid / "shots", name)


@app.after_request
def headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    # no inline scripts allowed: injected markup from a crawled page cannot run JavaScript
    resp.headers["Content-Security-Policy"] = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                                               "img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'self'; "
                                               "font-src 'self' https://fonts.gstatic.com; "
                                               "base-uri 'none'; form-action 'self'; object-src 'none'")
    return resp


if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8765")), threaded=True, debug=False)
