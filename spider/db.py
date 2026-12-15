"""SQLite storage for one crawl (crawls/<id>/crawl.db). WAL mode: the crawler process writes,
the web server reads at the same time. Everything heavy lives on disk, so a crawl of
hundreds of thousands of URLs needs little RAM."""
import json
import queue
import sqlite3
import threading
import time
import zlib
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS urls (
  id INTEGER PRIMARY KEY,
  url TEXT UNIQUE NOT NULL,
  done INTEGER DEFAULT 0,
  internal INTEGER, kind TEXT, status INTEGER, indexable INTEGER,
  slim TEXT,            -- JSON: every field the tables, filters and reports use
  heavy BLOB            -- zlib JSON: full page facts, rendered page, headers, cookies, axe, structured data
);
CREATE TABLE IF NOT EXISTS links (
  src INTEGER, dst TEXT, type TEXT, anchor TEXT, alt TEXT, rel TEXT, nofollow INTEGER, pos TEXT,
  js INTEGER, target TEXT, frag TEXT, has_alt INTEGER, deco INTEGER, w TEXT, h TEXT, path_type TEXT, aria TEXT
);
CREATE TABLE IF NOT EXISTS flags (fid TEXT, uid INTEGER, site INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS sigs (uid INTEGER PRIMARY KEY, sig BLOB);
CREATE TABLE IF NOT EXISTS sitemap_urls (url TEXT, sitemap TEXT, lastmod TEXT);
CREATE TABLE IF NOT EXISTS sitemap_hreflang (url TEXT, lang TEXT, href TEXT);
"""
INDEXES = """
CREATE INDEX IF NOT EXISTS links_dst ON links(dst);
CREATE INDEX IF NOT EXISTS links_src ON links(src);
CREATE INDEX IF NOT EXISTS links_type ON links(type);
CREATE INDEX IF NOT EXISTS flags_fid ON flags(fid, uid);
CREATE INDEX IF NOT EXISTS flags_uid ON flags(uid);
CREATE INDEX IF NOT EXISTS sm_url ON sitemap_urls(url);
CREATE INDEX IF NOT EXISTS urls_done ON urls(done);
"""


def connect(path, readonly=False):
    path = str(path)
    if readonly:
        con = sqlite3.connect("file:%s?mode=ro" % path, uri=True, timeout=30, check_same_thread=False)
    else:
        con = sqlite3.connect(path, timeout=60, check_same_thread=False)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA cache_size=-64000")
    con.execute("PRAGMA temp_store=MEMORY")
    return con


def init(path):
    con = connect(path)
    con.executescript(SCHEMA)
    con.executescript(INDEXES)
    con.commit()
    return con


def pack(obj):
    return zlib.compress(json.dumps(obj, separators=(",", ":"), default=list).encode("utf-8"), 6)


def unpack(blob):
    if not blob:
        return {}
    return json.loads(zlib.decompress(blob).decode("utf-8"))


def get_meta(con, k, default=None):
    row = con.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    if not row:
        return default
    try:
        return json.loads(row[0])
    except Exception:
        return default


def set_meta(con, k, v):
    con.execute("INSERT OR REPLACE INTO meta(k, v) VALUES (?, ?)", (k, json.dumps(v, default=list)))


class Writer(threading.Thread):
    """Single writer thread: workers hand it finished pages; it commits in batches."""

    def __init__(self, path):
        super().__init__(daemon=True)
        self.path = path
        self.q = queue.Queue(maxsize=5000)
        self.stop_ev = threading.Event()
        self.flushed = threading.Event()
        self.error = None

    def put(self, op, *args):
        self.q.put((op, args))

    def run(self):
        con = connect(self.path)
        pending = 0
        last = time.time()
        while True:
            try:
                op, args = self.q.get(timeout=0.5)
            except queue.Empty:
                op = None
            if op == "__stop__":
                con.commit()
                con.close()
                self.flushed.set()
                return
            if op == "__flush__":
                con.commit()
                args[0].set()
                continue
            if op is not None:
                try:
                    self._apply(con, op, args)
                except Exception as e:
                    self.error = "%s: %s" % (type(e).__name__, e)
                pending += 1
            if pending and (pending >= 300 or time.time() - last > 1.0):
                con.commit()
                pending = 0
                last = time.time()

    def _apply(self, con, op, a):
        if op == "new":                 # (id, url, internal, kind, slim)
            con.execute("INSERT OR IGNORE INTO urls(id, url, done, internal, kind, slim) VALUES (?,?,0,?,?,?)",
                        (a[0], a[1], a[2], a[3], json.dumps(a[4], default=list)))
        elif op == "done":              # (id, slim, heavy, links, flags, sig)
            uid, slim, heavy, links, flags, sig = a
            con.execute("UPDATE urls SET done=1, internal=?, kind=?, status=?, indexable=?, slim=?, heavy=? WHERE id=?",
                        (1 if slim.get("internal") else 0, slim.get("kind"), slim.get("status"),
                         None if slim.get("indexable") is None else (1 if slim["indexable"] else 0),
                         json.dumps(slim, default=list), pack(heavy) if heavy else None, uid))
            con.execute("DELETE FROM links WHERE src=?", (uid,))
            con.execute("DELETE FROM flags WHERE uid=? AND site=0", (uid,))
            if links:
                con.executemany("INSERT INTO links VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", links)
            if flags:
                con.executemany("INSERT INTO flags(fid, uid, site) VALUES (?,?,0)", [(f, uid) for f in flags])
            if sig is not None:
                con.execute("INSERT OR REPLACE INTO sigs VALUES (?,?)", (uid, sig))
        elif op == "meta":
            set_meta(con, a[0], a[1])
        elif op == "sitemaps":          # rows for sitemap_urls, sitemap_hreflang
            con.executemany("INSERT INTO sitemap_urls VALUES (?,?,?)", a[0])
            if a[1]:
                con.executemany("INSERT INTO sitemap_hreflang VALUES (?,?,?)", a[1])
        elif op == "sql":
            con.execute(a[0], a[1])

    def flush(self):
        ev = threading.Event()
        self.q.put(("__flush__", (ev,)))
        ev.wait(120)

    def close(self):
        self.q.put(("__stop__", ()))
        self.flushed.wait(300)
