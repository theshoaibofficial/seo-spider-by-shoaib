"""Crawl settings. Defaults follow Screaming Frog's documented defaults where they exist."""
import copy

UA_PRESETS = {
    "spider": "Mozilla/5.0 (compatible; SiteSpider/1.0; +local)",
    "chrome": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36",
    "googlebot-smartphone": "Mozilla/5.0 (Linux; Android 6.0.1; Nexus 5X Build/MMB29P) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Mobile Safari/537.36 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
    "googlebot-desktop": "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
    "bingbot": "Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)",
}
# robots.txt group each preset obeys
ROBOTS_TOKEN = {
    "spider": "SiteSpider", "chrome": "*", "googlebot-smartphone": "Googlebot",
    "googlebot-desktop": "Googlebot", "bingbot": "bingbot",
}

DEFAULTS = {
    "mode": "spider",              # spider | list
    "start": "",
    "list_urls": [],
    # what to crawl / store
    "crawl_images": True,
    "crawl_css": True,
    "crawl_js": True,
    "crawl_media": True,
    "crawl_external": True,        # check status of external links
    "crawl_external_resources": False,  # also check images/CSS/JS hosted on other domains (CDNs, YouTube thumbnails...)
    "crawl_canonicals": True,
    "crawl_pagination": True,
    "crawl_hreflang": True,
    "crawl_iframes": True,
    "crawl_meta_refresh": True,
    "crawl_sitemaps": True,        # fetch XML sitemaps and crawl their URLs (finds orphans)
    "follow_nofollow": False,
    "crawl_subdomains": False,
    "outside_start_folder": True,
    # limits
    "max_urls": 10000,
    "max_depth": 0,                # 0 = unlimited
    "max_folder_depth": 0,
    "max_query_strings": 0,
    "skip_query_urls": False,      # do not crawl internal URLs with ?query (filters / sorting)
    "max_redirects": 10,
    "max_url_length": 2000,
    "max_links_per_url": 10000,
    "max_page_mb": 50,
    # speed
    "threads": 5,                   # Screaming Frog default; raise only for sites that can take it
    "max_urls_per_sec": 0,         # 0 = unlimited
    "timeout": 20,
    "retries_5xx": 0,
    # identity
    "user_agent": "spider",
    "custom_ua": "",
    "headers": {},                 # extra request headers
    "basic_auth": "",              # user:pass
    "robots": "respect",           # respect | ignore | ignore_report
    # url rewriting / scope
    "include": [],                 # regexes; empty = everything
    "exclude": [],
    "remove_params": [],           # query keys to strip
    "lowercase": False,
    "crawl_fragments": False,
    # rendering
    "rendering": "auto",           # auto (JS when the site is built with a JS framework) | text | js
    "render_wait": 5,              # AJAX timeout seconds
    "render_limit": 0,             # max pages rendered with JS, 0 = every page (like Screaming Frog)
    "render_full": 100,            # first N rendered pages load everything (images, fonts) for screenshots and image checks;
                                   # the rest skip images, video, fonts and trackers, which is 2 to 3 times faster
    "screenshots": True,
    "accessibility": True,         # axe-core, JS mode only
    # pagespeed
    "psi_key": "",
    "psi_limit": 50,
    "psi_strategy": "mobile",
    # structured data
    "structured_data": True,
    # pages flagged with a problem a busy site can cause are fetched again at the end; 0 = off
    "verify_max": 3000,
    # duplicates
    "near_duplicates": True,
    "near_dup_threshold": 90,
    "content_exclude": ["nav", "footer", "header"],   # SF default excludes nav + footer; header added as it is chrome too
    # custom search / extraction
    "custom_search": [],           # [{name, mode: contains|not_contains, type: text|regex, scope: html|text, value}]
    "custom_extraction": [],       # [{name, type: xpath|css|regex, value, what: text|html|inner|attr, attr}]
    # preferences (thresholds)
    "title_min": 30, "title_max": 60, "title_px_min": 200, "title_px_max": 561,
    "desc_min": 70, "desc_max": 155, "desc_px_min": 400, "desc_px_max": 985,
    "h1_max": 70, "h2_max": 70,
    "url_max": 115,
    "alt_max": 100,
    "image_kb": 100,
    "low_content_words": 200,
    "high_crawl_depth": 5,
    "high_internal_outlinks": 1000,
    "high_external_outlinks": 100,
    "html_mb_max": 2,
    "non_descriptive_anchors": [
        "click here", "click", "here", "read more", "learn more", "more", "more info", "more information",
        "this page", "this link", "link", "go", "continue", "details", "view", "see more", "find out more",
        "start", "right here", "this", "page", "website", "info",
    ],
}


def make(overrides=None):
    cfg = copy.deepcopy(DEFAULTS)
    for k, v in (overrides or {}).items():
        if k in cfg and v is not None:
            cfg[k] = v
    for k in ("threads", "max_urls", "max_depth", "timeout", "max_redirects", "render_limit", "psi_limit"):
        cfg[k] = int(cfg[k] or 0)
    cfg["threads"] = max(1, min(cfg["threads"], 20))
    # hard caps so one user cannot exhaust the server (SPIDER_MAX_URLS raises the URL cap)
    import os
    caps = {"max_urls": int(os.environ.get("SPIDER_MAX_URLS", "500000")), "timeout": 60, "render_limit": 10000000, "render_full": 5000,
            "max_page_mb": 50, "psi_limit": 500, "max_links_per_url": 50000, "max_url_length": 10000,
            "render_wait": 30, "retries_5xx": 5, "max_redirects": 20}
    for k, hi in caps.items():
        try:
            cfg[k] = max(0 if k in ("retries_5xx", "render_wait", "render_limit", "render_full") else 1, min(int(float(cfg[k])), hi))
        except (TypeError, ValueError):
            cfg[k] = DEFAULTS[k]
    try:
        cfg["max_urls_per_sec"] = max(0.0, min(float(cfg.get("max_urls_per_sec") or 0), 100.0))
    except (TypeError, ValueError):
        cfg["max_urls_per_sec"] = 0
    cfg["list_urls"] = list(cfg.get("list_urls") or [])[:cfg["max_urls"]]
    for k in ("include", "exclude", "remove_params"):
        cfg[k] = [str(x)[:500] for x in (cfg.get(k) or [])][:200]
    cfg["custom_search"] = list(cfg.get("custom_search") or [])[:100]
    cfg["custom_extraction"] = list(cfg.get("custom_extraction") or [])[:100]
    return cfg


def user_agent(cfg):
    if cfg.get("custom_ua"):
        return cfg["custom_ua"]
    return UA_PRESETS.get(cfg["user_agent"], UA_PRESETS["spider"])


def robots_token(cfg):
    if cfg.get("custom_ua"):
        return "*"
    return ROBOTS_TOKEN.get(cfg["user_agent"], "*")
