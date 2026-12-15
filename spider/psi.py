"""Google PageSpeed Insights API (free with a Google API key): Lighthouse lab data + Chrome UX field data."""
from concurrent.futures import ThreadPoolExecutor

import requests

API = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"


def run_one(url, key, strategy="mobile"):
    params = {"url": url, "strategy": strategy, "category": "performance"}
    if key:
        params["key"] = key
    try:
        r = requests.get(API, params=params, timeout=120)
        data = r.json()
    except Exception as e:
        return {"error": "Request failed: %s" % e}
    if "error" in data:
        return {"error": data["error"].get("message", "API error")[:200]}
    lh = data.get("lighthouseResult") or {}
    au = lh.get("audits") or {}
    perf = (lh.get("categories") or {}).get("performance") or {}

    def nv(k):
        v = (au.get(k) or {}).get("numericValue")
        return round(v, 3 if k == "cumulative-layout-shift" else 0) if v is not None else None
    out = {
        "score": round(perf["score"] * 100) if perf.get("score") is not None else None,
        "metrics": {"fcp": nv("first-contentful-paint"), "lcp": nv("largest-contentful-paint"), "tbt": nv("total-blocking-time"),
                    "cls": nv("cumulative-layout-shift"), "si": nv("speed-index"), "tti": nv("interactive"),
                    "ttfb": nv("server-response-time")},
        "total_kb": round(((au.get("total-byte-weight") or {}).get("numericValue") or 0) / 1024),
        "opportunities": [],
    }
    for aid, a in au.items():
        sc = a.get("score")
        d = a.get("details") or {}
        ms = d.get("overallSavingsMs") or (a.get("metricSavings") or {}).get("LCP") or 0
        by = d.get("overallSavingsBytes") or 0
        if sc is not None and sc < 0.9 and (ms > 0 or by > 0):
            out["opportunities"].append({"id": aid, "title": a.get("title", aid), "ms": round(ms), "kb": round(by / 1024)})
    out["opportunities"].sort(key=lambda x: (-x["ms"], -x["kb"]))
    le = (data.get("loadingExperience") or {}).get("metrics") or {}
    if le:
        f = lambda k: (le.get(k) or {}).get("percentile")
        cls = f("CUMULATIVE_LAYOUT_SHIFT_SCORE")
        out["field"] = {"lcp": f("LARGEST_CONTENTFUL_PAINT_MS"), "inp": f("INTERACTION_TO_NEXT_PAINT"),
                        "cls": round(cls / 100.0, 2) if cls is not None else None, "fcp": f("FIRST_CONTENTFUL_PAINT_MS"),
                        "ttfb": f("EXPERIMENTAL_TIME_TO_FIRST_BYTE"),
                        "overall": (data.get("loadingExperience") or {}).get("overall_category")}
    return out


def run(c, log=print):
    cfg = c.cfg
    if not cfg.get("psi_key"):
        return
    urls = [u for u in c.order if c.recs[u].get("indexable") and c.recs[u].get("kind") == "html"]
    urls.sort(key=lambda u: -(c.recs[u].get("link_score") or 0))
    urls = urls[: cfg.get("psi_limit", 50)]
    log("PageSpeed Insights: testing %d pages (%s)..." % (len(urls), cfg.get("psi_strategy", "mobile")))

    def one(u):
        if c.stop_flag:
            return
        c.recs[u]["psi"] = run_one(u, cfg["psi_key"], cfg.get("psi_strategy", "mobile"))
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(one, urls))
    errs = [c.recs[u]["psi"]["error"] for u in urls if (c.recs[u].get("psi") or {}).get("error")]
    if errs:
        log("PageSpeed errors on %d pages, e.g. %s" % (len(errs), errs[0]))


def run_db(path, cfg, log=print):
    """Database mode: test the top pages by link score, store results in slim + PageSpeed flags (site=2)."""
    import json
    from . import db as DB
    if not cfg.get("psi_key"):
        return
    con = DB.connect(path)
    rows = con.execute("SELECT id, url, json_extract(slim,'$.link_score') FROM urls WHERE indexable=1 AND kind='html' "
                       "ORDER BY json_extract(slim,'$.link_score') DESC LIMIT ?", (int(cfg.get("psi_limit", 50)),)).fetchall()
    log("PageSpeed Insights: testing %d pages (%s)..." % (len(rows), cfg.get("psi_strategy", "mobile")))
    results = {}

    def one(row):
        results[row[0]] = run_one(row[1], cfg["psi_key"], cfg.get("psi_strategy", "mobile"))
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(one, rows))
    con.execute("DELETE FROM flags WHERE site=2")
    errs = 0
    for uid, ps in results.items():
        slim = json.loads(con.execute("SELECT slim FROM urls WHERE id=?", (uid,)).fetchone()[0])
        if ps.get("error"):
            errs += 1
            slim["psi_error"] = ps["error"]
        else:
            m, f = ps.get("metrics", {}), ps.get("field") or {}
            slim.update({"psi_score": ps.get("score"), "psi_fcp": m.get("fcp"), "psi_lcp": m.get("lcp"), "psi_tbt": m.get("tbt"),
                         "psi_cls": m.get("cls"), "psi_si": m.get("si"), "psi_field_lcp": f.get("lcp"), "psi_field_inp": f.get("inp"),
                         "psi_field_cls": f.get("cls"), "psi_kb": ps.get("total_kb"), "psi_opps": ps.get("opportunities", [])[:15]})
            fl = ["PageSpeed|All"]
            sc = ps.get("score")
            if sc is not None and sc < 50:
                fl.append("PageSpeed|Performance Score Poor")
            elif sc is not None and sc < 90:
                fl.append("PageSpeed|Performance Score Needs Improvement")
            if (m.get("lcp") or 0) > 4000:
                fl.append("PageSpeed|LCP Poor")
            if (m.get("cls") or 0) > 0.25:
                fl.append("PageSpeed|CLS Poor")
            if (m.get("tbt") or 0) > 600:
                fl.append("PageSpeed|TBT Poor")
            fl += ["PageSpeed|" + o["title"] for o in ps.get("opportunities", [])]
            con.executemany("INSERT INTO flags(fid, uid, site) VALUES (?,?,2)", [(x, uid) for x in fl])
        con.execute("UPDATE urls SET slim=? WHERE id=?", (json.dumps(slim), uid))
    con.commit()
    con.close()
    if errs:
        log("PageSpeed errors on %d pages (check the API key / quota)." % errs)
