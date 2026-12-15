"""Site health score (0-100), fixed and published formula, no AI. Same idea as Ahrefs' Health Score:

    health = 100 x (pages with no Issue-type finding) / (pages crawled)

"Pages" are internal HTML URLs plus internal URLs that redirect or fail (images, CSS and JS are not
pages). An "Issue" is an error-level finding (see spider/issues.py); Warnings and Opportunities do not
lower the score but are shown next to it. If the site was crawled text-only but is built with
JavaScript, there is no score: the checks read the empty app shell, so it asks for a JavaScript-rendering crawl."""
from . import db as DB
from .issues import ISSUES, JS_SENSITIVE

PAGES_SQL = ("SELECT id FROM urls WHERE internal=1 AND done=1 AND (kind='html' OR status=0 OR status>=300) "
             "AND COALESCE(json_extract(slim,'$.found_type'),'') NOT IN ('image','css','js','media','iframe')")


def grade(score):
    if score is None:
        return ""
    return "Good" if score >= 85 else "Needs work" if score >= 60 else "Poor"


def compute(con):
    meta_issues = DB.get_meta(con, "issues") or []
    # On a JavaScript-built site crawled HTML-only, checks that depend on rendered content (H1s, duplicates...)
    # describe the empty app shell, not the page people see, so they are left out of the score until a
    # JavaScript-rendering crawl confirms them.
    js_site = bool(DB.get_meta(con, "js_site"))
    unverified = {i["id"] for i in DB.get_meta(con, "js_unchecked") or []}
    unverified |= {i["id"] for i in meta_issues if i.get("js_caveat")}      # crawls analysed before js_unchecked existed
    js_site = js_site or bool(unverified)
    unverified = {f for f in unverified if ISSUES.get(f, ("",))[0] == "Issue"}
    # smart rendering left link-based checks out (some page types were checked by sample): not scored either
    unverified |= {i["id"] for i in DB.get_meta(con, "sample_unchecked") or []}
    issue_fids = [f for f, m in ISSUES.items() if m[0] == "Issue" and f not in unverified]
    total = con.execute("SELECT COUNT(*) FROM (%s)" % PAGES_SQL).fetchone()[0]
    if not total:
        return {"score": None, "grade": "", "pages": 0, "pages_with_issues": 0, "lost": [], "js_caveat": False}
    q = ",".join("?" * len(issue_fids))
    bad = con.execute("SELECT COUNT(DISTINCT uid) FROM flags WHERE fid IN (%s) AND uid IN (%s)" % (q, PAGES_SQL),
                      issue_fids).fetchone()[0]
    lost = [{"id": f, "name": f.replace("|", ": "), "pages": n} for f, n in con.execute(
        "SELECT fid, COUNT(DISTINCT uid) n FROM flags WHERE fid IN (%s) AND uid IN (%s) GROUP BY fid ORDER BY n DESC LIMIT 8"
        % (q, PAGES_SQL), issue_fids)]
    score = int(round(100.0 * (total - bad) / total))
    if bad:
        score = min(score, 99)            # 100 only when no page has an error
    if total > bad:
        score = max(score, 1)
    caveat = js_site
    if caveat:
        # A JavaScript-built site crawled HTML-only: the main checks read the empty app shell, so any number
        # would be misleading. No score until a JavaScript-rendering crawl.
        score = None
    return {"score": score, "grade": "Needs JS crawl" if caveat else grade(score), "pages": total, "pages_with_issues": bad, "lost": lost, "js_caveat": caveat,
            "unverified": sorted(f.replace("|", ": ") for f in unverified)}


def for_db(con):
    return compute(con)


def summary(con):
    """Everything the dashboard shows, from one crawl database."""
    issues = DB.get_meta(con, "issues") or []
    counts = DB.get_meta(con, "counts") or {}
    sc = compute(con)
    if sc["js_caveat"]:
        issues = [i for i in issues if i["id"] not in JS_SENSITIVE]     # not checkable without JS rendering
    codes = {}
    for label, sql in (("2xx", "status BETWEEN 200 AND 299"), ("3xx", "status BETWEEN 300 AND 399"),
                       ("4xx", "status BETWEEN 400 AND 499"), ("5xx", "status >= 500"), ("No response", "status = 0")):
        codes[label] = con.execute("SELECT COUNT(*) FROM urls WHERE internal=1 AND done=1 AND " + sql).fetchone()[0]
    avg = con.execute("SELECT AVG(json_extract(slim,'$.response_time')) FROM urls WHERE internal=1 AND kind='html'").fetchone()[0]
    by_type = {t: {"types": 0, "urls": 0} for t in ("Issue", "Warning", "Opportunity")}
    for i in issues:
        if i["type"] in by_type:
            by_type[i["type"]]["types"] += 1
            by_type[i["type"]]["urls"] += i["count"]
    cfg = DB.get_meta(con, "cfg") or {}
    return {"score": sc, "counts": counts, "codes": codes, "avg_response": round(avg, 2) if avg else None,
            "by_type": by_type, "top": [i for i in issues if i["type"] in ("Issue", "Warning")][:10],
            "depth": DB.get_meta(con, "depth_dist") or [], "notices": DB.get_meta(con, "notices") or [],
            "start": cfg.get("start", ""), "rendering": cfg.get("rendering"), "started_at": DB.get_meta(con, "started_at"),
            "analysed": DB.get_meta(con, "analysed_at") is not None}
