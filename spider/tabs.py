"""Tab layout: filters per tab and table columns. Columns map to keys of the slim record, so
filtering, sorting and searching run inside SQLite and stay fast at 100k+ rows."""
import json

BASE = [("Address", "url"), ("Status Code", "status"), ("Status", "status_text"), ("Indexability", "indexability"),
        ("Indexability Status", "indexability_status")]
IDX = [("Indexability", "indexability"), ("Indexability Status", "indexability_status")]

INTERNAL_COLS = BASE[:2] + [("Content Type", "content_type")] + BASE[2:] + [
    ("Title 1", "title1"), ("Title 1 Length", "title_len"), ("Meta Description 1", "desc1"), ("Meta Description 1 Length", "desc_len"),
    ("H1-1", "h1_1"), ("H2-1", "h2_1"), ("Meta Robots 1", "meta_robots1"), ("X-Robots-Tag 1", "x_robots"),
    ("Canonical Link Element 1", "canon1"), ("Size (bytes)", "size"), ("Word Count", "word_count"), ("Text Ratio", "text_ratio"),
    ("Crawl Depth", "crawl_depth"), ("Folder Depth", "folder_depth"), ("Link Score", "link_score"), ("Inlinks", "inlinks"),
    ("Unique Inlinks", "unique_inlinks"), ("% of Total", "pct_of_total"), ("Outlinks", "outlinks"), ("Unique Outlinks", "unique_outlinks"),
    ("External Outlinks", "external_outlinks"), ("Unique External Outlinks", "unique_external_outlinks"),
    ("Closest Similarity Match", "closest_match"), ("No. Near Duplicates", "near_dup_count"), ("Hash", "page_hash"),
    ("Response Time", "response_time"), ("Last Modified", "last_modified"), ("Redirect URL", "redirect_url"),
    ("Redirect Type", "redirect_type"), ("HTTP Version", "http_version"), ("Language", "lang")]
EXTERNAL_COLS = [("Address", "url"), ("Content Type", "content_type"), ("Status Code", "status"), ("Status", "status_text"),
                 ("Crawl Depth", "crawl_depth"), ("Inlinks", "inlinks"), ("Response Time", "response_time")]
RESP_COLS = BASE + [("Content Type", "content_type"), ("Inlinks", "inlinks"), ("Response Time", "response_time"),
                    ("Redirect URL", "redirect_url"), ("Meta Refresh URL", "meta_refresh_url"), ("JS Redirect", "js_redirect"),
                    ("Redirect Hops", "redirect_hops"), ("Robots.txt Rule", "robots_rule")]
SEC_COLS = BASE + [("HSTS", "hsts"), ("Content-Security-Policy", "csp"), ("X-Content-Type-Options", "xcto"),
                   ("X-Frame-Options", "xfo"), ("Referrer-Policy", "refpol"), ("Mixed Content", "mixed_count")]
URL_COLS = BASE + [("Canonical Link Element 1", "canon1"), ("Parameters", "params"), ("Broken Bookmarks", "broken_bookmarks")]
TITLE_COLS = [("Address", "url"), ("Occurrences", "title_count"), ("Title 1", "title1"), ("Title 1 Length", "title_len"),
              ("Title 1 Pixel Width", "title_px"), ("Title 2", "title2"), ("H1-1", "h1_1")] + IDX
DESC_COLS = [("Address", "url"), ("Occurrences", "desc_count"), ("Meta Description 1", "desc1"),
             ("Meta Description 1 Length", "desc_len"), ("Meta Description 1 Pixel Width", "desc_px"),
             ("Meta Description 2", "desc2")] + IDX
KW_COLS = [("Address", "url"), ("Occurrences", "kw_count"), ("Meta Keywords 1", "kw1")] + IDX


def hcols(n):
    return [("Address", "url"), ("Occurrences", "h%d_count" % n), ("H%d-1" % n, "h%d_1" % n), ("H%d-1 Length" % n, "h%d_len" % n),
            ("H%d-2" % n, "h%d_2" % n), ("Heading Order", "heading_order")] + ([("H1 Note", "h1_note")] if n == 1 else []) + IDX


CONTENT_COLS = [("Address", "url"), ("Word Count", "word_count"), ("Average Words Per Sentence", "wps"),
                ("Flesch Reading Ease Score", "flesch"), ("Readability", "readability"), ("Closest Similarity Match", "closest_match"),
                ("No. Near Duplicates", "near_dup_count"), ("Exact Duplicate Of", "exact_dup_of"), ("Language", "lang")] + IDX
IMAGE_COLS = [("Address", "url"), ("Content Type", "content_type"), ("Status Code", "status"), ("Size (bytes)", "size"),
              ("Used On Pages", "used_on"), ("Alt Text", "alt_text"), ("Missing Alt (instances)", "missing_alt"),
              ("Width Attr", "img_w"), ("Height Attr", "img_h"), ("Background", "background"), ("Rendered Size", "rendered_size")]
CANON_COLS = [("Address", "url"), ("Canonical Link Element 1", "canon1"), ("Canonicals (all)", "canon_all"),
              ("HTTP Canonical", "canon_http"), ("Meta Robots 1", "meta_robots1")] + IDX
PAG_COLS = [("Address", "url"), ("rel=\"next\"", "next"), ("rel=\"prev\"", "prev"), ("Canonical Link Element 1", "canon1")] + IDX
DIR_COLS = [("Address", "url"), ("Meta Robots 1", "meta_robots1"), ("Meta Robots 2", "meta_robots2"), ("X-Robots-Tag 1", "x_robots"),
            ("Meta Refresh", "meta_refresh"), ("Directives", "directives")] + IDX
HL_COLS = [("Address", "url"), ("Title 1", "title1"), ("Hreflang", "hreflang_all")] + IDX
JS_COLS = [("Address", "url"), ("Word Count", "raw_word_count"), ("Rendered Word Count", "rendered_word_count"),
           ("Word Count Change", "word_count_change"), ("JS Word Count %", "js_word_pct"), ("HTML Title", "html_title"),
           ("Rendered Title", "rendered_title"), ("HTML H1", "html_h1"), ("Rendered H1", "rendered_h1"),
           ("HTML Canonical", "html_canonical"), ("Rendered Canonical", "rendered_canonical"),
           ("Unique JS Outlinks", "js_outlinks_unique"), ("Console Errors", "console_errors"), ("Blocked Resources", "blocked_resources")]
LINK_COLS = [("Address", "url"), ("Indexability", "indexability"), ("Crawl Depth", "crawl_depth"), ("Link Score", "link_score"),
             ("Unique Inlinks", "unique_inlinks"), ("Unique JS Inlinks", "unique_js_inlinks"), ("% of Total", "pct_of_total"),
             ("Outlinks", "outlinks"), ("Unique Outlinks", "unique_outlinks"), ("Unique JS Outlinks", "unique_js_outlinks"),
             ("External Outlinks", "external_outlinks"), ("Unique External Outlinks", "unique_external_outlinks")]
SD_COLS = [("Address", "url"), ("Errors", "sd_errors"), ("Warnings", "sd_warnings"), ("Rich Result Errors", "sd_rich_errors"),
           ("Rich Result Warnings", "sd_rich_warnings"), ("Parse Errors", "sd_parse_errors"), ("Formats", "sd_formats"),
           ("Types", "sd_types")]
SM_COLS = BASE + [("Content Type", "content_type"), ("Sitemaps", "in_sitemaps"), ("Unique Inlinks", "unique_inlinks"),
                  ("Crawl Depth", "crawl_depth")]
PSI_COLS = [("Address", "url"), ("Performance Score", "psi_score"), ("FCP (ms)", "psi_fcp"), ("LCP (ms)", "psi_lcp"),
            ("TBT (ms)", "psi_tbt"), ("CLS", "psi_cls"), ("Speed Index (ms)", "psi_si"), ("Field LCP (ms)", "psi_field_lcp"),
            ("Field INP (ms)", "psi_field_inp"), ("Field CLS", "psi_field_cls"), ("Page Size (KB)", "psi_kb"), ("Error", "psi_error")]
MOB_COLS = [("Address", "url"), ("Viewport", "viewport"), ("Page Width (px)", "sw"), ("Screen Width (px)", "vw"),
            ("Small Text %", "small_text_pct"), ("Small Tap Targets", "small_targets"), ("Plugins", "plugins"),
            ("Mobile Alternate", "mobile_alt")]
A11Y_COLS = [("Address", "url"), ("Violations", "axe_count"), ("Critical/Serious", "axe_serious"), ("Rules", "axe_rules")]
VAL_COLS = BASE + [("Invalid In Head", "invalid_in_head"), ("<head> Tags", "head_tags"), ("<body> Tags", "body_tags"),
                   ("HTML Size (bytes)", "html_size"), ("Content Type", "content_type"), ("Size (bytes)", "size")]

KIND_FILTERS = ["All", "HTML", "JavaScript", "CSS", "Images", "PDF", "Media", "Fonts", "XML", "Other", "Unknown"]
RC = ["All", "Blocked by Robots.txt", "Blocked Resource", "No Response", "Success (2xx)", "Redirection (3xx)",
      "Redirection (JavaScript)", "Redirection (Meta Refresh)", "Redirection (HTTP Refresh)", "Redirect Chain",
      "Redirect Loop", "Blocked by Bot Protection", "Client Error (4xx)", "Server Error (5xx)"]

TABS = [
    ("Internal", KIND_FILTERS, INTERNAL_COLS),
    ("External", KIND_FILTERS, EXTERNAL_COLS),
    ("Security", ["All", "HTTP URLs", "HTTPS URLs", "Mixed Content", "Form URL Insecure", "Form On HTTP URL",
                  "Unsafe Cross-Origin Links", "Protocol-Relative Resource Links", "Missing HSTS Header",
                  "Missing Content-Security-Policy Header", "Missing X-Content-Type-Options Header",
                  "Missing X-Frame-Options Header", "Missing Secure Referrer-Policy Header", "Bad Content Type"], SEC_COLS),
    ("Response Codes", ["All"] + ["Internal " + x for x in RC] + ["External " + x for x in RC if x not in
                                                                   ("Redirect Chain", "Redirect Loop", "Blocked Resource")], RESP_COLS),
    ("URL", ["All", "Non ASCII Characters", "Underscores", "Uppercase", "Multiple Slashes", "Repetitive Path", "Contains A Space",
             "Internal Search", "Parameters", "Broken Bookmark", "GA Tracking Parameters", "Over 115 Characters"], URL_COLS),
    ("Page Titles", ["All", "Missing", "Duplicate", "Over 60 Characters", "Below 30 Characters", "Over 561 Pixels",
                     "Below 200 Pixels", "Same As H1", "Multiple", "Outside <head>"], TITLE_COLS),
    ("Meta Description", ["All", "Missing", "Duplicate", "Over 155 Characters", "Below 70 Characters", "Over 985 Pixels",
                          "Below 400 Pixels", "Multiple", "Outside <head>"], DESC_COLS),
    ("Meta Keywords", ["All", "Missing", "Duplicate", "Multiple"], KW_COLS),
    ("H1", ["All", "Missing", "Duplicate", "Over 70 Characters", "Multiple", "Alt Text In H1", "Non-Sequential"], hcols(1)),
    ("H2", ["All", "Missing", "Duplicate", "Over 70 Characters", "Multiple", "Non-Sequential"], hcols(2)),
    ("Content", ["All", "Exact Duplicates", "Near Duplicates", "Low Content Pages", "Soft 404 Pages", "Readability Difficult",
                 "Readability Very Difficult", "Lorem Ipsum Placeholder"], CONTENT_COLS),
    ("Images", ["All", "Over 100 KB", "Missing Alt Attribute", "Missing Alt Text", "Alt Text Over 100 Characters",
                "Background Images", "Missing Size Attributes", "Incorrectly Sized Images"], IMAGE_COLS),
    ("Canonicals", ["All", "Contains Canonical", "Self Referencing", "Canonicalised", "Missing", "Multiple", "Multiple Conflicting",
                    "Non-Indexable Canonical", "Canonicalised To Unlinked URL", "Canonical Is Relative", "Unlinked", "Invalid Attribute In Annotation",
                    "Contains Fragment URL", "Outside <head>"], CANON_COLS),
    ("Pagination", ["All", "Contains Pagination", "First Page", "Paginated 2+ Pages", "Pagination URL Not In Anchor Tag",
                    "Non-200 Pagination URLs", "Unlinked Pagination URLs", "Non-Indexable", "Multiple Pagination URLs",
                    "Pagination Loop", "Sequence Error"], PAG_COLS),
    ("Directives", ["All", "Index", "Noindex", "Follow", "Nofollow", "None", "NoArchive", "NoSnippet", "Max-Snippet",
                    "Max-Image-Preview", "Max-Video-Preview", "NoODP", "NoYDIR", "NoImageIndex", "NoTranslate",
                    "Unavailable_After", "Refresh", "Outside <head>"], DIR_COLS),
    ("Hreflang", ["All", "Contains Hreflang", "Non-200 Hreflang URLs", "Unlinked Hreflang URLs", "Missing Return Links",
                  "Inconsistent Language & Region Return Links", "Non-Canonical Return Links", "Noindex Return Links",
                  "Incorrect Language & Region Codes", "Multiple Entries", "Missing Self Reference", "Not Using Canonical",
                  "Missing X-Default", "Missing", "Outside <head>"], HL_COLS),
    ("JavaScript", ["All", "Pages With Blocked Resources", "Contains JavaScript Links", "Contains JavaScript Content",
                    "Noindex Only In Original HTML", "Nofollow Only In Original HTML", "Canonical Only In Rendered HTML",
                    "Canonical Mismatch", "Page Title Only In Rendered HTML", "Page Title Updated By JavaScript",
                    "Meta Description Only In Rendered HTML", "Meta Description Updated By JavaScript",
                    "H1 Only In Rendered HTML", "H1 Updated By JavaScript", "Uses Old AJAX Crawling Scheme URLs",
                    "Uses Old AJAX Crawling Scheme Meta Fragment Tag", "Pages With JavaScript Errors"], JS_COLS),
    ("Links", ["All", "Pages With High Crawl Depth", "Pages Without Internal Outlinks", "Internal Nofollow Outlinks",
               "Internal Outlinks With No Anchor Text", "Non-Descriptive Anchor Text In Internal Outlinks",
               "Pages With High External Outlinks", "Pages With High Internal Outlinks",
               "Follow & Nofollow Internal Inlinks To Page", "Internal Nofollow Inlinks Only", "Outlinks To Localhost",
               "Non-Indexable Page Inlinks Only", "Pages With Uncrawlable Internal Outlinks"], LINK_COLS),
    ("Structured Data", ["All", "Contains Structured Data", "Missing", "Validation Errors", "Validation Warnings",
                         "Parse Errors", "Rich Result Validation Errors", "Rich Result Validation Warnings",
                         "JSON-LD URLs", "Microdata URLs", "RDFa URLs"], SD_COLS),
    ("Sitemaps", ["All", "URLs In Sitemap", "URLs Not In Sitemap", "Orphan URLs", "Non-Indexable URLs In Sitemap",
                  "URLs In Multiple Sitemaps"], SM_COLS),
    ("PageSpeed", ["All", "Performance Score Poor", "Performance Score Needs Improvement", "LCP Poor", "CLS Poor", "TBT Poor"], PSI_COLS),
    ("Mobile", ["All", "Viewport Not Set", "Content Not Sized Correctly", "Illegible Font Size", "Unsupported Plugins",
                "Target Size", "Mobile Alternate Link"], MOB_COLS),
    ("Accessibility", ["All", "All Violations"], A11Y_COLS),
    ("Validation", ["All", "Invalid HTML Elements In <head>", "<body> Element Preceding <html>",
                    "<head> Not First In <html> Element", "Missing <head> Tag", "Multiple <head> Tags", "Missing <body> Tag",
                    "Multiple <body> Tags", "HTML Document Over 2MB", "Resource Over 2MB"], VAL_COLS),
    ("Custom Search", ["All"], [("Address", "url"), ("Status Code", "status"), ("Matches", "custom_search")]),
    ("Custom Extraction", ["All"], [("Address", "url"), ("Status Code", "status"), ("Extracted", "custom_extract")]),
]
TAB_MAP = {t[0]: t for t in TABS}


def filter_counts(con):
    return {fid: n for fid, n in con.execute("SELECT fid, COUNT(DISTINCT uid) FROM flags GROUP BY fid")}


def tab_filters(name, counts):
    base = list(TAB_MAP[name][1])
    seen = set(base)
    for fid in counts:
        t, f = fid.split("|", 1)
        if t == name and f not in seen:
            base.append(f)
            seen.add(f)
    return [{"name": f, "count": counts.get(name + "|" + f, 0)} for f in base]


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, list):
        if v and isinstance(v[0], list):
            return "; ".join("=".join(str(x) for x in e[:2]) for e in v)
        return " ".join(str(x) for x in v)
    if isinstance(v, dict):
        return "; ".join("%s: %s" % (k, ", ".join(x) if isinstance(x, list) else x) for k, x in v.items())
    return v


def _where(tab, flt, q):
    sql = " FROM urls u WHERE u.id IN (SELECT uid FROM flags WHERE fid=?)"
    args = [tab + "|" + flt]
    if q:
        cols = TAB_MAP[tab][2]
        ors = ["u.url LIKE ?"] + ["CAST(json_extract(u.slim,'$.%s') AS TEXT) LIKE ?" % k for _, k in cols if k != "url"]
        sql += " AND (" + " OR ".join(ors) + ")"
        args += ["%" + q + "%"] * len(ors)
    return sql, args


def rows(con, tab, flt, q="", sort=None, desc=False, offset=0, limit=500):
    cols = TAB_MAP[tab][2]
    where, args = _where(tab, flt, q)
    total = con.execute("SELECT COUNT(*)" + where, args).fetchone()[0]
    order = " ORDER BY u.id"
    if sort is not None and 0 <= sort < len(cols):
        key = cols[sort][1]
        expr = "u.url" if key == "url" else "json_extract(u.slim,'$.%s')" % key
        order = " ORDER BY (%s IS NULL OR %s = ''), %s %s, u.id" % (expr, expr, expr, "DESC" if desc else "ASC")
    out = []
    for (slim,) in con.execute("SELECT u.slim" + where + order + " LIMIT ? OFFSET ?", args + [limit, offset]):
        s = json.loads(slim or "{}")
        out.append([_cell(s.get(k)) for _, k in cols])
    return {"columns": [c[0] for c in cols], "total": total, "rows": out}


def all_rows(con, tab, flt):
    cols = TAB_MAP[tab][2]
    where, args = _where(tab, flt, "")
    data = [[_cell(json.loads(s or "{}").get(k)) for _, k in cols] for (s,) in con.execute("SELECT u.slim" + where + " ORDER BY u.id", args)]
    return [c[0] for c in cols], data
