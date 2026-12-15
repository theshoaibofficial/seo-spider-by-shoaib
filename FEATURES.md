# SEO Spider by Shoaib: feature map against Screaming Frog SEO Spider

No AI, no tokens. Every finding is a fixed rule you can read in `spider/local.py` (per-page checks), `spider/site.py` (site-wide checks) and `spider/issues.py`
(what each issue means and how to fix it).

Run: `python3 -W ignore server.py` then open http://localhost:8765
Tests: `python3 -W ignore tests/run_tests.py` (crawls `tests/site`, which has known problems planted, and checks every filter)

## Big sites (database mode)

- Every page is written to a SQLite database (`crawls/<id>/crawl.db`) as it is crawled; only the URL index and queue
  live in memory. Measured: about 250 MB of RAM at 25k URLs. Analysis of 24k URLs / 188k links took 6 seconds.
- Each crawl runs as its own process, so it keeps going if the web app restarts. Interrupted or stopped crawls can be
  resumed, with a higher URL limit if you like (links that were skipped at the limit are picked up again).
- Only pages count toward Max URLs; images/CSS/JS are checked with header-only requests. Images/CSS/JS on other
  domains (CDNs, YouTube thumbnails) are skipped by default; on one store they were 80% of all requests.
- Sitemap-only URLs are queued after the linked pages, so a big sitemap cannot use up the URL limit first.
- Speed depends on the site's server: measured 5 pages/s at 5 threads on one store (17 min for 5,000 pages).
  At 10 threads that site's firewall started refusing connections. The crawler now treats refused connections,
  timeouts, 429 and 503 as pushback: it slows down, retries each URL up to 3 times, and if the site stops answering it
  waits 1, 3, then 10 minutes and finally pauses with a message, instead of reporting thousands of false "No Response" pages.
- "Skip URLs with query strings" (Limits) removes filter/sort URLs, usually the biggest time sink on stores.
- Rendering defaults to Auto. The start page is checked first: a normal HTML site is crawled HTML-only, and a site
  built with a JavaScript framework (Svelte, Next.js, React, Vue, Nuxt, Angular...) gets Smart rendering:
  - every URL is read as HTML at full speed (16 requests side by side, capped at 8 URL/s unless a limit is set);
  - pages whose HTML has no H1 or under 150 words go to Chrome on the side (a few at a time);
  - per page type (URL shape, e.g. department/*/*), the first 20 such pages are rendered as a sample. If Chrome
    finds an H1 on every sample page, the rest of that type are "checked by sample": not reported for H1 or content,
    and the H1 tab notes "Added by JavaScript". If any sample page has no H1 even in Chrome, every page of that type
    is rendered so each real missing H1 is found;
  - link-based checks (orphans, inlinks, crawl depth) are not reported when pages were checked by sample, because
    those pages' JavaScript links were not read. The Full JavaScript render preset renders every page (slow).
- When a JavaScript site is still crawled text-only (rendering set to Text), findings that depend on content or links
  (duplicates, missing H1, orphans...) show as "Not checked".

## Downloads

CSV and Excel for every tab, filter, report and bulk export; one Excel workbook with every issue on its own sheet;
a PDF audit (cover with your brand name, summary, response codes, depth chart, every finding with how to fix and
example URLs, PageSpeed if available); XML sitemaps.

## Built

| Area | What it does |
|---|---|
| Crawl modes | Spider (follow links) and List (paste URLs). |
| Crawling | Multi-threaded, breadth-first, robots.txt per RFC 9309 (respect / ignore / ignore but report), every redirect hop recorded, include/exclude regex, URL rewriting (strip params, lowercase), limits (URLs, depth, folder depth, query strings, URL length, links per page, page size), threads, URL/s cap, timeout, 5xx retries, user-agent presets, custom headers, basic auth, subdomains, outside start folder. |
| Discovery | Links, canonicals, rel next/prev, hreflang, images, CSS, JS, iframes, media, meta refresh, HTTP refresh, XML sitemaps (robots.txt + common paths, indexes followed, gzip). |
| JavaScript rendering | Headless Chrome: rendered vs raw HTML comparison, JS-only links/content, JS redirects, console errors, resources blocked by robots.txt, screenshots, phone layout checks, axe-core accessibility (WCAG 2.2 AA + best practice). |
| Tabs and filters | Internal, External, Security, Response Codes, URL, Page Titles, Meta Description, Meta Keywords, H1, H2, Content, Images, Canonicals, Pagination, Directives, Hreflang, JavaScript, Links, Structured Data, Sitemaps, PageSpeed, Mobile, Accessibility, Validation, Custom Search, Custom Extraction. Same filter names and Issue / Warning / Opportunity types as Screaming Frog. |
| Lower window | URL Details, Issues, Inlinks, Outlinks, Image Details, Resources, SERP Snippet (pixel widths), Rendered Page, View Source, HTTP Headers, Cookies, Duplicate Details, Structured Data Details, Redirect Chain, Headings & Hreflang. |
| Right panel | Issues (sorted by type and priority, click to open), Overview of every filter, Site Structure (depth chart, sitemaps, robots.txt), Response Times. |
| Analysis | Indexability with reason, crawl depth (shortest click path), link score (internal PageRank, 0-100), inlinks/outlinks, exact duplicates (hash), near duplicates (MinHash 90%), redirect chains and loops, canonical checks, pagination sequence, hreflang return links and ISO codes, orphan URLs, Flesch readability, pixel widths. |
| Structured data | JSON-LD, Microdata, RDFa. Validated against the official schema.org vocabulary and Google's required/recommended properties for rich results. |
| Reports | Crawl Overview, Issues Overview, All Redirects, Redirect Chains, Redirects To Errors, Canonical Chains, Non-Indexable Canonicals, Insecure Content, SERP Summary, Orphan Pages, Hreflang, Pagination, Structured Data, HTTP Header Summary, Cookie Summary, Crawl Path, JS Console Log, Accessibility, PageSpeed. |
| Bulk exports | All Inlinks, All Outlinks, All Anchor Text, External Links, Links To Errors, Links To Redirects, Images Missing Alt, All Images, Duplicates. CSV and Excel. One-click Excel workbook with every issue on its own sheet. |
| XML sitemap generator | Indexable 200 pages, optional lastmod / images / noindex / canonicalised, split at 49,999 URLs. |
| Crawl comparison | Added / New / Removed / Missing per filter plus change detection (title, description, H1, status, indexability, canonical, word count, depth, inlinks). |
| Visualisations | Crawl tree (click path) and directory tree, collapsible, zoomable. |
| Saving | Every crawl is saved and can be reopened, compared or deleted. |
| PageSpeed | Google PageSpeed Insights API: Lighthouse lab scores, opportunities, real-user (CrUX) field data. Needs a free Google API key. |
| Custom | Custom search (contains / does not contain, text or regex, HTML or page text). Custom extraction (XPath, CSS, regex). |
| Safety notes | The app warns when a crawl hit its URL limit (link checks are partial) and when the site is built with a JS framework but was crawled text-only. |

## Not built

| Feature | Why |
|---|---|
| AI tab, embeddings, semantic similarity | Uses AI tokens; excluded by design. |
| Ahrefs / Moz / Majestic link metrics | Needs paid subscriptions to those services. |
| Google Analytics 4 / Search Console integration | Free APIs, but needs Google OAuth setup per account. Can be added. |
| Spelling and grammar | Needs a dictionary engine (LanguageTool). Can be added offline. |
| AMP tab | Google dropped the AMP requirement; rarely used now. |
| Scheduling | Not built in the app yet. A crawl can be started from cron: `python3 -m spider.run <id>` after `crawler.create(cfg)`. |
| 3D force-directed diagrams, word clouds | Cosmetic; the tree views cover structure. |

## Deliberate differences (to avoid useless findings)

- Duplicate titles, descriptions, H1s and content are only counted among indexable pages, so canonicalised or noindex variants do not create noise.
- An exact duplicate pair is reported once (Exact Duplicates), not again under Near Duplicates.
- `alt=""` is reported as a Warning (correct for decorative images), not an Issue. `role=presentation` / `aria-hidden` images are skipped.
- `<title>` inside inline SVG icons is ignored (it is a tooltip, not the page title).
- Links to localhost are not flagged when the site itself is local.
- In JavaScript mode, on-page checks use the rendered page (what Google indexes); raw-HTML checks (outside head, validation, JS comparisons) keep using the server HTML.
- Google-documented properties outside schema.org (`query-input`) are not errors; rich-result rules only apply to top-level items and the nested types Google evaluates.
