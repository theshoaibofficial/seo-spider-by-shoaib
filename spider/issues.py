"""Every issue the tool reports: tab|filter -> (type, priority, what it means, how to fix).
Types follow Screaming Frog: Issue (an error to fix), Warning (check it), Opportunity (could be better).
Thresholds in the text are the defaults; they come from config.py."""

I, W, O = "Issue", "Warning", "Opportunity"
H, M, L = "High", "Medium", "Low"

ISSUES = {
    # Response codes
    "Response Codes|Internal No Response": (I, H, "Internal URLs that gave no response (timeout, DNS failure, connection refused).",
        "Check the server and the link. Fix or remove links to these URLs."),
    "Response Codes|Internal Client Error (4xx)": (I, H, "Internal URLs that return 4xx (for example 404 Not Found or 410 Gone).",
        "Update or remove the links pointing to them (see Inlinks), or redirect the URL to the right page."),
    "Response Codes|Internal Server Error (5xx)": (I, H, "Internal URLs where the server failed with a 5xx error.",
        "Check server logs. Search engines drop pages that keep returning 5xx."),
    "Response Codes|Internal Redirect Loop": (I, H, "Redirects that end up back at a URL already in the chain, so the page never loads.",
        "Point the redirect straight at the final, working URL."),
    "Response Codes|Internal Blocked by Robots.txt": (W, M, "Internal URLs that robots.txt stops search engines from crawling.",
        "Fine if intended. If these pages should rank, remove the Disallow rule."),
    "Response Codes|Internal Blocked Resource": (W, H, "Files (JS, CSS, images) needed to render pages but blocked by robots.txt (JS rendering mode).",
        "Allow these files in robots.txt so Google can render the page as users see it."),
    "Response Codes|Internal Redirect Chain": (W, L, "Internal redirects that take 2 or more hops to reach the final URL.",
        "Redirect the first URL straight to the final one and update links to point at the final URL."),
    "Response Codes|Internal Redirection (3xx)": (W, L, "Internal URLs that redirect. Links to them waste crawl budget and add load time.",
        "Update internal links (see Inlinks) to point at the final URL."),
    "Response Codes|Internal Redirection (Meta Refresh)": (W, L, "Pages that redirect with a meta refresh tag instead of an HTTP redirect.",
        "Use a 301 redirect on the server instead."),
    "Response Codes|Internal Redirection (HTTP Refresh)": (W, L, "Pages that redirect with a Refresh HTTP header.",
        "Use a 301 redirect instead."),
    "Response Codes|Internal Redirection (JavaScript)": (W, L, "Pages that send the browser elsewhere with JavaScript (JS rendering mode).",
        "Use a server-side 301 redirect; not every crawler runs JavaScript."),
    "Response Codes|External No Response": (W, L, "Links to other sites that gave no response.",
        "Check the link; replace or remove it if the site is gone."),
    "Response Codes|External Client Error (4xx)": (W, L, "Links to other sites that return 4xx (broken outbound links).",
        "Replace with a working URL or remove the link. Some sites return 403/429 to bots; check those in a browser."),
    "Response Codes|External Blocked by Bot Protection": (O, L, "Links to other sites whose bot protection (Cloudflare and similar) "
        "refused the crawler with a challenge page or a rate limit (429). Not a broken link: these usually open fine in a browser.",
        "Nothing to fix. Open a few in a browser if you want to be sure."),
    "Response Codes|Internal Blocked by Bot Protection": (W, H, "Your own pages answered the crawler with a bot-protection "
        "challenge (Cloudflare and similar), so they could not be audited. Google may be challenged too.",
        "Allow the crawler (and Googlebot) through the firewall, or lower the crawl speed, then crawl again."),
    "Response Codes|External Server Error (5xx)": (W, L, "Links to other sites that return a 5xx error.",
        "Recheck later; replace the link if it stays broken."),

    # Security
    "Security|HTTP URLs": (I, H, "Internal pages served over insecure HTTP.", "Serve every page over HTTPS and 301 redirect HTTP to HTTPS."),
    "Security|Mixed Content": (I, H, "HTTPS pages that load images, scripts, styles or frames over HTTP. Browsers block or warn about these.",
        "Load every resource over HTTPS."),
    "Security|Form URL Insecure": (I, H, "HTTPS pages with a form that submits to an HTTP URL.", "Change the form action to HTTPS."),
    "Security|Form On HTTP URL": (I, H, "Forms on pages served over HTTP, so anything typed is sent unencrypted.", "Move the page to HTTPS."),
    "Security|Unsafe Cross-Origin Links": (O, L, "Links to other sites that open in a new tab (target=_blank) without rel=noopener.",
        "Add rel=\"noopener\" (modern browsers already default to it, so this is low risk)."),
    "Security|Protocol-Relative Resource Links": (O, L, "Resources linked as //example.com/file, which can load over HTTP.",
        "Use full https:// URLs."),
    "Security|Missing HSTS Header": (O, L, "HTTPS pages without a Strict-Transport-Security header.",
        "Add Strict-Transport-Security: max-age=31536000; includeSubDomains"),
    "Security|Missing Content-Security-Policy Header": (O, L, "Pages without a Content-Security-Policy header (protects against XSS).",
        "Add a CSP header suited to the site."),
    "Security|Missing X-Content-Type-Options Header": (O, L, "Pages without X-Content-Type-Options: nosniff.", "Add X-Content-Type-Options: nosniff"),
    "Security|Missing X-Frame-Options Header": (O, L, "Pages that can be framed by other sites (no X-Frame-Options or CSP frame-ancestors).",
        "Add X-Frame-Options: SAMEORIGIN or a CSP frame-ancestors rule."),
    "Security|Missing Secure Referrer-Policy Header": (O, L, "No Referrer-Policy header, or an unsafe one (unsafe-url, no-referrer-when-downgrade).",
        "Add Referrer-Policy: strict-origin-when-cross-origin"),
    "Security|Bad Content Type": (W, L, "The Content-Type header is missing or does not match the file (for example a .css file not sent as text/css).",
        "Send the correct Content-Type for each file."),

    # URL
    "URL|Non ASCII Characters": (O, L, "URLs with characters outside ASCII.", "Use plain ASCII (or properly encoded) URLs where possible."),
    "URL|Underscores": (O, L, "URLs with underscores. Google treats hyphens as word separators, not underscores.", "Use hyphens in new URLs; do not change old ones just for this."),
    "URL|Uppercase": (O, L, "URLs with uppercase letters. URLs are case sensitive, which can create duplicates.", "Use lowercase URLs and redirect uppercase variants."),
    "URL|Multiple Slashes": (W, L, "URLs with // in the path, usually a template bug.", "Fix the link that creates the double slash."),
    "URL|Repetitive Path": (O, L, "URLs where a folder repeats (for example /shop/shop/), often a relative-link bug that creates endless URLs.",
        "Fix the relative link; use root-relative or absolute links."),
    "URL|Contains A Space": (W, L, "URLs with a space, which is invalid in a URL.", "Replace spaces with hyphens."),
    "URL|Internal Search": (W, L, "Internal search result URLs being crawled.", "Usually keep them out of the index (noindex or robots.txt)."),
    "URL|Parameters": (O, L, "URLs with query parameters, which can create many duplicate URLs.", "Make sure parameter URLs canonicalise to the clean URL."),
    "URL|GA Tracking Parameters": (W, L, "Internal links with utm_ / gclid tracking parameters. These reset analytics sessions and create duplicates.",
        "Remove tracking parameters from internal links."),
    "URL|Over 115 Characters": (O, L, "URLs longer than 115 characters.", "Shorter URLs are easier to share; only change if cheap to redirect."),
    "URL|Broken Bookmark": (W, L, "Links to #anchors that do not exist on the target page.", "Fix the anchor id or the link."),

    # Titles
    "Page Titles|Missing": (I, H, "Pages with no <title> or an empty one.", "Write a unique, descriptive title for each page."),
    "Page Titles|Duplicate": (O, M, "Indexable pages sharing the same title.", "Give each page a unique title that describes it."),
    "Page Titles|Over 60 Characters": (O, M, "Titles over 60 characters; Google may cut them off.", "Keep the important words first; aim for 30 to 60 characters."),
    "Page Titles|Below 30 Characters": (O, M, "Titles under 30 characters; space to describe the page is being wasted.", "Add the product type, brand or location."),
    "Page Titles|Over 561 Pixels": (O, M, "Titles wider than about 561px; Google will truncate them.", "Shorten the title."),
    "Page Titles|Below 200 Pixels": (O, L, "Titles narrower than 200px.", "Use more of the space."),
    "Page Titles|Same As H1": (O, L, "The title exactly matches the H1.", "Fine, but a varied title can target more searches."),
    "Page Titles|Multiple": (I, M, "Pages with more than one <title>. Browsers and Google use only one.", "Keep one title."),
    "Page Titles|Outside <head>": (I, H, "A <title> placed after <head> was closed. Google can ignore it.", "Move the title into <head> and fix whatever closes <head> early (see Validation)."),

    # Meta description
    "Meta Description|Missing": (O, L, "Pages with no meta description. Google writes its own snippet instead.", "Write a description that sells the click."),
    "Meta Description|Duplicate": (O, L, "Indexable pages sharing the same meta description.", "Write unique descriptions."),
    "Meta Description|Over 155 Characters": (O, L, "Descriptions over 155 characters may be cut off.", "Aim for 70 to 155 characters."),
    "Meta Description|Below 70 Characters": (O, L, "Descriptions under 70 characters.", "Add detail: benefits, price, delivery, location."),
    "Meta Description|Over 985 Pixels": (O, L, "Descriptions wider than about 985px.", "Shorten it."),
    "Meta Description|Below 400 Pixels": (O, L, "Descriptions narrower than 400px.", "Add detail."),
    "Meta Description|Multiple": (I, M, "More than one meta description on the page.", "Keep one."),
    "Meta Description|Outside <head>": (I, H, "Meta description placed outside <head>; it will be ignored.", "Move it into <head>."),

    # Headings
    "H1|Missing": (I, M, "Pages with no H1 heading.", "Add one H1 that says what the page is about."),
    "H1|Duplicate": (O, L, "Indexable pages sharing the same H1.", "Make H1s unique to each page."),
    "H1|Over 70 Characters": (O, L, "H1s longer than 70 characters.", "Keep the main heading short."),
    "H1|Multiple": (O, M, "Pages with more than one H1.", "Fine in HTML5, but one clear H1 is simpler for users and search engines."),
    "H1|Alt Text In H1": (O, L, "The H1 uses an image's alt text (for example a logo).", "Use a text H1 that describes the page."),
    "H1|Non-Sequential": (O, L, "Another heading comes before the H1.", "Make the H1 the first heading on the page."),
    "H2|Missing": (O, L, "Pages with no H2.", "Use H2s to structure longer pages."),
    "H2|Duplicate": (O, L, "Indexable pages sharing the same first H2.", "Use headings specific to the page."),
    "H2|Over 70 Characters": (O, L, "H2s longer than 70 characters.", "Keep subheadings short."),
    "H2|Non-Sequential": (O, L, "Headings skip a level (for example H2 then H4).", "Use headings in order for screen readers."),

    # Content
    "Content|Exact Duplicates": (I, H, "Indexable pages whose main content is identical to another page.", "Merge them, or canonicalise / noindex the copies."),
    "Content|Near Duplicates": (W, M, "Indexable pages whose main content is 90%+ similar to another page.", "Make the content distinct or canonicalise to the main version."),
    "Content|Low Content Pages": (O, M, "Indexable pages with under 200 words in the main content (menus and footer excluded).", "Add useful content, or noindex thin pages."),
    "Content|Soft 404 Pages": (W, H, "Pages that return 200 OK but say the page was not found.", "Return a real 404/410, or redirect to a relevant page."),
    "Content|Readability Difficult": (O, L, "Flesch reading ease 30 to 49.", "Use shorter sentences and simpler words."),
    "Content|Readability Very Difficult": (O, L, "Flesch reading ease under 30.", "Use shorter sentences and simpler words."),
    "Content|Lorem Ipsum Placeholder": (W, M, "Placeholder 'lorem ipsum' text was found.", "Replace it with real content."),

    # Images
    "Images|Over 100 KB": (O, M, "Images larger than 100 KB.", "Compress and serve WebP/AVIF at the size shown."),
    "Images|Missing Alt Attribute": (W, M, "Images with no alt attribute at all.", "Add alt text that describes the image, or alt=\"\" if it is purely decorative."),
    "Images|Missing Alt Text": (O, L, "Images with an empty alt (alt=\"\"). Correct for decorative images; wrong for products and content images.",
        "Describe meaningful images; leave alt empty only for decoration."),
    "Images|Alt Text Over 100 Characters": (O, L, "Alt text over 100 characters.", "Keep alt text short and descriptive."),
    "Images|Background Images": (O, L, "Images set with CSS background-image. Google does not index these as images.", "Use <img> for meaningful images."),
    "Images|Missing Size Attributes": (O, L, "<img> without width and height attributes, which can cause layout shift (CLS).", "Add width and height."),
    "Images|Incorrectly Sized Images": (O, L, "Images more than 1.5x larger than the size shown on screen (JS rendering mode).", "Serve a resized image (srcset)."),

    # Canonicals
    "Canonicals|Missing": (O, L, "Indexable pages with no canonical tag or header.", "Add a self-referencing canonical."),
    "Canonicals|Multiple": (O, L, "More than one canonical on the page (all pointing to the same URL).", "Keep one."),
    "Canonicals|Multiple Conflicting": (I, H, "More than one canonical, pointing to different URLs. Google may ignore all of them.", "Keep one correct canonical."),
    "Canonicals|Non-Indexable Canonical": (I, H, "The canonical points to a URL that redirects, errors, is blocked or is noindex.", "Point the canonical at the final, indexable URL."),
    "Canonicals|Canonical Is Relative": (O, L, "The canonical uses a relative URL.", "Use an absolute URL to avoid mistakes."),
    "Canonicals|Canonicalised To Unlinked URL": (W, M, "The page is linked from the site, but its canonical points to a different URL that no crawled page links to and no sitemap lists. Google gets mixed signals and may ignore the canonical.", "Point the canonical at the URL the site links to (usually the page itself), or link to and list the canonical URL instead."),
    "Canonicals|Unlinked": (O, L, "Canonical URLs that no internal link points to.", "Link to the canonical version internally."),
    "Canonicals|Invalid Attribute In Annotation": (I, M, "The canonical tag also has hreflang/media/type attributes, which Google may treat as a different signal.", "Remove the extra attributes."),
    "Canonicals|Contains Fragment URL": (I, H, "The canonical URL contains #fragment.", "Remove the fragment."),
    "Canonicals|Outside <head>": (I, H, "The canonical is outside <head>; Google ignores it.", "Move it into <head>."),

    # Pagination
    "Pagination|Pagination URL Not In Anchor Tag": (I, M, "A rel=next/prev URL that the page does not link to with a normal <a href>.", "Link to paginated pages with <a href>."),
    "Pagination|Non-200 Pagination URLs": (I, H, "rel=next/prev points to a URL that does not return 200.", "Fix the pagination URLs."),
    "Pagination|Unlinked Pagination URLs": (I, M, "Paginated URLs that no internal link points to.", "Link to them with <a href>."),
    "Pagination|Non-Indexable": (W, M, "Paginated pages (page 2+) that are non-indexable, so products only on those pages may not be found.", "Let page 2+ be indexable and self-canonical."),
    "Pagination|Multiple Pagination URLs": (I, M, "More than one rel=next or rel=prev on the page.", "Keep one of each."),
    "Pagination|Pagination Loop": (I, M, "rel=next/prev points back to the same page.", "Fix the sequence."),
    "Pagination|Sequence Error": (I, M, "Page A says next is B, but B does not say prev is A.", "Make next/prev consistent."),

    # Directives
    "Directives|Noindex": (W, H, "Pages telling search engines not to index them.", "Fine if intended; remove if the page should rank."),
    "Directives|Nofollow": (W, H, "Pages telling search engines not to follow any of their links.", "Usually a mistake on public pages."),
    "Directives|None": (W, H, "Pages with robots 'none' (noindex + nofollow).", "Remove if the page should rank."),
    "Directives|NoSnippet": (W, L, "Pages blocking Google from showing a text snippet.", "Remove unless intended."),
    "Directives|NoImageIndex": (W, L, "Images on these pages cannot be indexed.", "Remove if you want image search traffic."),
    "Directives|Unavailable_After": (W, L, "Pages set to drop out of search after a date.", "Check the date is intended."),
    "Directives|Outside <head>": (I, H, "Meta robots placed outside <head>.", "Move it into <head>."),

    # Hreflang
    "Hreflang|Non-200 Hreflang URLs": (I, H, "Hreflang points to URLs that do not return 200.", "Point hreflang at live, indexable URLs."),
    "Hreflang|Unlinked Hreflang URLs": (O, L, "Hreflang URLs that no internal link points to.", "Link to language versions."),
    "Hreflang|Missing Return Links": (I, H, "Page A lists page B, but B does not list A back. Google ignores one-way hreflang.", "Add the return annotation."),
    "Hreflang|Inconsistent Language & Region Return Links": (I, M, "The language code used for a page differs between annotations.", "Use the same code everywhere for each page."),
    "Hreflang|Non-Canonical Return Links": (I, H, "Hreflang points to URLs that canonicalise elsewhere.", "Use canonical URLs in hreflang."),
    "Hreflang|Noindex Return Links": (I, H, "Hreflang points to noindex pages.", "Point at indexable pages."),
    "Hreflang|Incorrect Language & Region Codes": (I, H, "Invalid language (ISO 639-1) or region (ISO 3166-1) codes, e.g. en-UK instead of en-GB.", "Fix the codes."),
    "Hreflang|Multiple Entries": (I, M, "The same language code points to more than one URL.", "One URL per code."),
    "Hreflang|Missing Self Reference": (O, L, "The page's hreflang set does not include itself.", "Add a self-referencing hreflang."),
    "Hreflang|Not Using Canonical": (I, M, "Pages with hreflang that canonicalise to another URL.", "Put hreflang on canonical URLs only."),
    "Hreflang|Missing X-Default": (O, L, "No x-default annotation.", "Add an x-default for users matching no language."),
    "Hreflang|Outside <head>": (I, H, "Hreflang link placed outside <head>.", "Move it into <head>."),

    # JavaScript
    "JavaScript|Noindex Only In Original HTML": (I, H, "The server HTML says noindex but JavaScript removes it. Google may never render the page.", "Do not rely on JS to change robots directives."),
    "JavaScript|Nofollow Only In Original HTML": (I, H, "The server HTML says nofollow but JavaScript removes it.", "Fix it in the server HTML."),
    "JavaScript|Canonical Mismatch": (I, H, "The canonical in the server HTML differs from the rendered one.", "Output one canonical in the server HTML."),
    "JavaScript|Uses Old AJAX Crawling Scheme URLs": (I, M, "Links using #! URLs (deprecated by Google).", "Use real URLs with the History API."),
    "JavaScript|Uses Old AJAX Crawling Scheme Meta Fragment Tag": (I, M, "Pages with <meta name=fragment content=!> (deprecated).", "Remove it and serve real URLs."),
    "JavaScript|Pages With Blocked Resources": (W, H, "Pages that need files blocked by robots.txt to render.", "Allow those files in robots.txt."),
    "JavaScript|Contains JavaScript Links": (O, L, "Links that only exist after JavaScript runs.", "Put important links in the server HTML."),
    "JavaScript|Contains JavaScript Content": (O, L, "Noticeable content only appears after JavaScript runs.", "Server-render important content."),
    "JavaScript|Page Title Only In Rendered HTML": (W, M, "The title only appears after JavaScript.", "Put the title in the server HTML."),
    "JavaScript|Page Title Updated By JavaScript": (W, L, "JavaScript changes the title.", "Make the server title final."),
    "JavaScript|Meta Description Only In Rendered HTML": (W, L, "The description only appears after JavaScript.", "Put it in the server HTML."),
    "JavaScript|Meta Description Updated By JavaScript": (W, L, "JavaScript changes the description.", "Make the server value final."),
    "JavaScript|H1 Only In Rendered HTML": (W, M, "The H1 only appears after JavaScript.", "Put the H1 in the server HTML."),
    "JavaScript|H1 Updated By JavaScript": (W, L, "JavaScript changes the H1.", "Make the server H1 final."),
    "JavaScript|Canonical Only In Rendered HTML": (W, M, "The canonical only appears after JavaScript.", "Put it in the server HTML."),
    "JavaScript|Pages With JavaScript Errors": (W, L, "Pages logging JavaScript errors in the browser console.", "See the Rendered tab for the errors."),

    # Links
    "Links|Pages With High Crawl Depth": (O, L, "Indexable pages 5+ clicks from the start page.", "Link to important pages from higher up (menus, categories)."),
    "Links|Pages Without Internal Outlinks": (W, L, "Pages with no links to other internal pages (dead ends).", "Add navigation or related links."),
    "Links|Internal Nofollow Outlinks": (W, L, "Pages using rel=nofollow on links to their own site.", "Remove nofollow from internal links."),
    "Links|Internal Outlinks With No Anchor Text": (O, L, "Internal links with no text, image alt or aria-label.", "Give every link a readable name."),
    "Links|Non-Descriptive Anchor Text In Internal Outlinks": (O, L, "Internal links like 'click here' or 'read more'.", "Use text that says where the link goes."),
    "Links|Pages With High External Outlinks": (O, L, "Pages with over 100 unique links to other sites.", "Check they are all needed."),
    "Links|Pages With High Internal Outlinks": (O, L, "Pages with over 1,000 unique internal links.", "Trim mega menus and link lists."),
    "Links|Follow & Nofollow Internal Inlinks To Page": (O, L, "Pages linked internally with both follow and nofollow links.", "Be consistent; drop internal nofollow."),
    "Links|Internal Nofollow Inlinks Only": (W, M, "Pages that only receive nofollow internal links, so they get no internal link value.", "Link to them normally."),
    "Links|Outlinks To Localhost": (I, H, "Links to localhost or 127.0.0.1 left over from development.", "Fix the links."),
    "Links|Non-Indexable Page Inlinks Only": (O, L, "Pages only linked from non-indexable pages.", "Link to them from indexable pages."),
    "Links|Pages With Uncrawlable Internal Outlinks": (O, L, "Links that are not real <a href> links (javascript:, onclick, empty href).", "Use <a href> with a real URL."),

    # Structured data
    "Structured Data|Validation Errors": (W, M, "Types or properties that are not part of schema.org (often typos). Google ignores them.", "Fix the markup (see Structured Data Details)."),
    "Structured Data|Validation Warnings": (O, L, "Properties used on a type that does not expect them.", "Check against schema.org."),
    "Structured Data|Parse Errors": (I, H, "JSON-LD that is not valid JSON, so it is ignored entirely.", "Fix the JSON syntax."),
    "Structured Data|Rich Result Validation Errors": (O, L, "The markup is valid, but Google needs more properties before it can show a rich result for it (for example stars for SoftwareApplication). Only matters if you want that rich result.", "Add the required properties."),
    "Structured Data|Rich Result Validation Warnings": (O, L, "Missing properties Google recommends.", "Add them where you have the data."),
    "Structured Data|Missing": (O, L, "Indexable pages with no structured data.", "Add relevant schema (Product, Organization, BreadcrumbList...)."),

    # Sitemaps
    "Sitemaps|URLs Not In Sitemap": (O, L, "Indexable pages found by crawling that are not in the XML sitemap.", "Add them, so search engines find them faster."),
    "Sitemaps|Orphan URLs": (W, M, "URLs in the sitemap that no crawled page links to.", "Link to them, or remove them from the sitemap if they are dead."),
    "Sitemaps|Non-Indexable URLs In Sitemap": (I, M, "Sitemap URLs that redirect, error, are blocked, noindex or canonicalised.", "List only final, indexable URLs."),
    "Sitemaps|URLs In Multiple Sitemaps": (O, L, "URLs listed in more than one sitemap.", "List each URL once."),

    # Mobile
    "Mobile|Viewport Not Set": (I, H, "No <meta name=viewport>; phones show the desktop layout zoomed out.", "Add <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"),
    "Mobile|Content Not Sized Correctly": (I, M, "On a phone the page is wider than the screen (sideways scrolling). JS rendering mode.", "Find the element that overflows and constrain its width."),
    "Mobile|Illegible Font Size": (I, M, "Over 40% of text is smaller than 12px on a phone. JS rendering mode.", "Use at least 16px body text."),
    "Mobile|Unsupported Plugins": (I, M, "<object>/<embed> content most phones cannot play.", "Use HTML5."),
    "Mobile|Target Size": (O, L, "Tap targets smaller than 24x24px (WCAG 2.2 minimum). JS rendering mode.", "Make buttons and links bigger or space them out."),
    "Mobile|Mobile Alternate Link": (O, L, "Pages pointing to a separate mobile site (m-dot).", "Responsive design is recommended."),

    # Validation
    "Validation|Invalid HTML Elements In <head>": (I, H, "An element not allowed in <head> (like <img> or <div>) closes <head> early, so tags after it (title, canonical, hreflang) are ignored by Google.",
        "Move that element into <body>."),
    "Validation|<body> Element Preceding <html>": (I, M, "A <body> tag appears before <html>.", "Fix the template."),
    "Validation|<head> Not First In <html> Element": (I, M, "Something comes before <head> inside <html>.", "Make <head> the first element."),
    "Validation|Missing <head> Tag": (W, L, "No <head> tag.", "Add <head>."),
    "Validation|Multiple <head> Tags": (I, H, "More than one <head>. Tags in the second may be ignored.", "Keep one."),
    "Validation|Missing <body> Tag": (W, L, "No <body> tag.", "Add <body>."),
    "Validation|Multiple <body> Tags": (I, M, "More than one <body>.", "Keep one."),
    "Validation|HTML Document Over 2MB": (W, M, "HTML over 2 MB is slow and may be cut off by crawlers.", "Reduce inline code and markup."),
    "Validation|Resource Over 2MB": (W, M, "Scripts or stylesheets over 2 MB.", "Split or minify them."),

    # PageSpeed
    "PageSpeed|Performance Score Poor": (I, H, "Lighthouse performance score under 50.", "See the opportunities for this URL."),
    "PageSpeed|Performance Score Needs Improvement": (W, M, "Lighthouse performance score 50 to 89.", "See the opportunities for this URL."),
    "PageSpeed|LCP Poor": (I, H, "Largest Contentful Paint over 4s (lab).", "Speed up the main image or text block."),
    "PageSpeed|CLS Poor": (I, M, "Cumulative Layout Shift over 0.25 (lab).", "Reserve space for images, ads and banners."),
    "PageSpeed|TBT Poor": (W, M, "Total Blocking Time over 600ms (lab).", "Reduce JavaScript."),
}


# Still a filter in its tab (with this text), but left out of the issue list and the dashboard: these are
# taste or best-practice notes that do not hurt rankings, and listing them buried the real problems.
NOT_LISTED = {
    "Response Codes|External Blocked by Bot Protection",
    "Structured Data|Validation Warnings", "Structured Data|Rich Result Validation Warnings",
    "Security|Missing Content-Security-Policy Header", "Security|Missing X-Content-Type-Options Header",
    "Security|Missing X-Frame-Options Header", "Security|Missing Secure Referrer-Policy Header", "Security|Unsafe Cross-Origin Links",
    "Page Titles|Same As H1", "Page Titles|Below 200 Pixels", "Meta Description|Below 400 Pixels",
    "H1|Non-Sequential", "H2|Duplicate", "H2|Over 70 Characters", "H2|Non-Sequential",
    "Content|Readability Difficult", "Content|Readability Very Difficult",
    "Images|Missing Alt Text", "Images|Background Images", "Canonicals|Canonical Is Relative", "Canonicals|Multiple",
    "URL|Non ASCII Characters", "URL|Parameters", "Links|Follow & Nofollow Internal Inlinks To Page",
}


def prio_rank(p):
    return {"High": 0, "Medium": 1, "Low": 2}.get(p, 3)


def type_rank(t):
    return {"Issue": 0, "Warning": 1, "Opportunity": 2}.get(t, 3)

# axe-core rules that are not run or reported. link-in-text-block guesses from computed colours whether a link
# stands out from the text around it; it misfired on pages where the links are underlined or bold, and
# reviewers asked for it to be removed.
AXE_OFF = {"link-in-text-block"}

# Page checks that a busy or briefly failing site can trip on a page that is fine (for example a product page
# that sends the crawler to search for a moment). Pages flagged with these are fetched again slowly at the end
# of the crawl, and only a result that repeats is reported.
VERIFY = ("H1|Missing", "Page Titles|Missing", "JavaScript|Canonical Mismatch", "Content|Soft 404 Pages", "Structured Data|Validation Errors",
          "Structured Data|Parse Errors", "Response Codes|Internal Redirection (3xx)",
          "Response Codes|Internal Redirection (JavaScript)", "Response Codes|Internal Server Error (5xx)",
          "Response Codes|Internal Client Error (4xx)", "Response Codes|Internal No Response")

# On-page gaps that only matter for pages meant to be in Google: a noindex, canonicalised or blocked page is not
# reported for them (a "No results" search page with no H1 is not a problem to fix).
INDEXABLE_ONLY = {"H1|Missing", "H2|Missing", "Meta Description|Missing"}

# Checks that depend on content or links a JavaScript-built site may only add in the browser. On such a site
# crawled HTML-only they are not reported (see site.py) until a JavaScript-rendering crawl.
JS_SENSITIVE = {
    "Content|Exact Duplicates", "Content|Near Duplicates", "Content|Low Content Pages", "H1|Missing", "H1|Duplicate",
    "H2|Missing", "H2|Duplicate", "Sitemaps|Orphan URLs", "Canonicals|Unlinked", "Links|Pages Without Internal Outlinks",
    "Links|Pages With High Crawl Depth", "Pagination|Unlinked Pagination URLs", "Hreflang|Unlinked Hreflang URLs",
    "Structured Data|Missing", "Images|Missing Alt Attribute", "Page Titles|Duplicate", "Meta Description|Duplicate"}

# The JS_SENSITIVE checks that depend on every page's links (not just one page's own HTML)
LINK_SENSITIVE = {"Sitemaps|Orphan URLs", "Canonicals|Unlinked", "Links|Pages Without Internal Outlinks",
                  "Links|Pages With High Crawl Depth", "Pagination|Unlinked Pagination URLs", "Hreflang|Unlinked Hreflang URLs"}
