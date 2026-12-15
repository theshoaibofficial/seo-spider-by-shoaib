"""Extract everything we audit from one HTML document (raw or rendered)."""
import hashlib
import json
import re
from urllib.parse import urljoin, urlparse, urldefrag

import lxml.html
from lxml import etree

from . import htmlscan

_T_FONT = _D_FONT = None
try:
    from PIL import ImageFont
    for _f in ("/System/Library/Fonts/Supplemental/Arial.ttf", "C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/msttcorefonts/Arial.ttf",
               "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"):   # Liberation Sans has Arial's metrics
        try:
            _T_FONT, _D_FONT = ImageFont.truetype(_f, 20), ImageFont.truetype(_f, 14)
            break
        except Exception:
            continue
except Exception:
    pass

WS = re.compile(r"\s+")
LOREM = re.compile(r"lorem ipsum", re.I)
SOFT404 = re.compile(r"\b(page (was )?not found|404 error|error 404|page (does not|doesn't) exist|"
                     r"page (cannot|can't|could not|couldn't) be found|no longer available|nothing (was )?found here)\b", re.I)
URL_IN_CSS = re.compile(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", re.I)
SENT = re.compile(r"[.!?]+(?:\s|$)")


def px(text, kind="title"):
    font = _T_FONT if kind == "title" else _D_FONT
    if not text:
        return 0
    if font is None:
        return int(len(text) * (10 if kind == "title" else 7))
    try:
        return int(round(font.getlength(text)))
    except Exception:
        return int(len(text) * 10)


def clean(t):
    return WS.sub(" ", t or "").strip()


def _text(el):
    try:
        return clean(el.text_content())
    except Exception:
        return ""


def _syllables(word):
    w = word.lower()
    w = re.sub(r"[^a-z]", "", w)
    if not w:
        return 0
    if len(w) <= 3:
        return 1
    w = re.sub(r"(?:[^laeiouy]es|ed|[^laeiouy]e)$", "", w)
    w = re.sub(r"^y", "", w)
    n = len(re.findall(r"[aeiouy]{1,2}", w))
    return max(1, n)


def readability(text):
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", text)
    if len(words) < 30:
        return None, None
    sentences = max(1, len(SENT.findall(text)))
    syl = sum(_syllables(w) for w in words)
    wps = len(words) / sentences
    fre = 206.835 - 1.015 * wps - 84.6 * (syl / len(words))
    return round(fre, 1), round(wps, 1)


def readability_label(fre):
    if fre is None:
        return ""
    if fre >= 90: return "Very Easy"
    if fre >= 80: return "Easy"
    if fre >= 70: return "Fairly Easy"
    if fre >= 60: return "Normal"
    if fre >= 50: return "Fairly Difficult"
    if fre >= 30: return "Difficult"
    return "Very Difficult"


def _abs(base, href):
    href = (href or "").strip()
    if not href:
        return ""
    try:
        return urljoin(base, href)
    except Exception:
        return ""


def _position(el):
    """Where a link sits: header / nav / footer / aside / content."""
    for anc in el.iterancestors():
        tag = anc.tag if isinstance(anc.tag, str) else ""
        if tag in ("nav", "header", "footer", "aside"):
            return {"aside": "sidebar"}.get(tag, tag)
        role = (anc.get("role") or "").lower()
        if role == "navigation":
            return "nav"
        if role == "contentinfo":
            return "footer"
        if role == "banner":
            return "header"
        cls = ((anc.get("class") or "") + " " + (anc.get("id") or "")).lower()
        if re.search(r"(^|[\s_-])(menu|navbar|nav|breadcrumb)", cls):
            return "nav"
        if re.search(r"(^|[\s_-])footer", cls):
            return "footer"
        if re.search(r"(^|[\s_-])(sidebar|widget)", cls):
            return "sidebar"
    return "content"


def _jsonld(doc):
    items, errors = [], []
    for s in doc.xpath('//script[@type]'):
        if "ld+json" not in (s.get("type") or "").lower():
            continue
        raw = s.text or ""
        if not raw.strip():
            continue
        try:
            data = json.loads(raw)
        except Exception as e:
            try:
                data = json.loads(re.sub(r",\s*([}\]])", r"\1", raw.strip().rstrip(";")))
                errors.append("JSON-LD has a syntax error that Google may reject: " + str(e)[:120])
            except Exception:
                errors.append("JSON-LD parse error: " + str(e)[:160])
                continue
        if isinstance(data, list):
            items.extend(d for d in data if isinstance(d, dict))
        elif isinstance(data, dict):
            if isinstance(data.get("@graph"), list):
                items.extend(d for d in data["@graph"] if isinstance(d, dict))
            else:
                items.append(data)
    return items, errors


def _microdata(doc):
    out = []

    def props(scope):
        res = {"@type": [t.rsplit("/", 1)[-1] for t in (scope.get("itemtype") or "").split()]}
        for el in scope.iter():
            if el is scope or not isinstance(el.tag, str):
                continue
            # skip props owned by a nested scope
            owner = None
            for anc in el.iterancestors():
                if anc.get("itemscope") is not None:
                    owner = anc
                    break
            if owner is not scope:
                continue
            name = el.get("itemprop")
            if not name:
                continue
            if el.get("itemscope") is not None:
                val = props(el)
            else:
                val = el.get("content") or el.get("href") or el.get("src") or el.get("datetime") or _text(el)
            for n in name.split():
                if n in res:
                    if not isinstance(res[n], list):
                        res[n] = [res[n]]
                    res[n].append(val)
                else:
                    res[n] = val
        if len(res["@type"]) == 1:
            res["@type"] = res["@type"][0]
        return res

    for scope in doc.xpath("//*[@itemscope]"):
        if scope.get("itemprop") is not None:
            continue
        out.append(props(scope))
    return out


def _rdfa(doc):
    out = []
    for el in doc.xpath("//*[@typeof]"):
        if any(a.get("typeof") is not None for a in el.iterancestors()):
            continue
        out.append({"@type": el.get("typeof").split()[0].rsplit(":", 1)[-1]})
    return out


def content_root(doc, exclude):
    """Copy of <body> without nav/footer/header etc. (Screaming Frog's content area)."""
    body = doc.find("body")
    if body is None:
        body = doc
    import copy as _copy
    b = _copy.deepcopy(body)
    for bad in b.xpath("//script|//style|//noscript|//template|//svg|//iframe"):
        bad.drop_tree()
    for tag in exclude:
        for el in b.xpath("//" + tag):
            el.drop_tree()
    for el in b.xpath('//*[@role="navigation" or @role="contentinfo" or @role="banner"]'):
        if "nav" in exclude:
            el.drop_tree()
    return b


FRAMEWORKS = (("__NEXT_DATA__", "Next.js"), ("data-svelte", "Svelte"), ("__nuxt", "Nuxt"), ("ng-version=", "Angular"),
              ("data-reactroot", "React"), ("id=\"root\"></div>", "React"), ("id=\"app\"></div>", "Vue"), ("data-v-app", "Vue"),
              ("window.__remixContext", "Remix"), ("gatsby-", "Gatsby"))


def has_h1(html):
    return bool(re.search(r"<h1[\s>]", html or "", re.I))


def framework(html):
    """Name of the JavaScript framework that builds the page, or ''."""
    for marker, name in FRAMEWORKS:
        if marker in html:
            return name
    return ""


def parse(html, url, headers=None, cfg=None, rendered=False):
    """Returns a dict of page facts. `url` is the final (post-redirect) address."""
    cfg = cfg or {}
    headers = {k.lower(): v for k, v in (headers or {}).items()}
    out = {"rendered": rendered}
    if not html or not html.strip():
        out["empty"] = True
        return out
    try:
        doc = lxml.html.document_fromstring(html)
    except Exception as e:
        out["parse_error"] = str(e)[:200]
        return out

    base_el = doc.xpath("//base[@href]")
    base = _abs(url, base_el[0].get("href")) if base_el else url
    out["base_href"] = base_el[0].get("href") if base_el else ""

    if not rendered:
        out["scan"] = htmlscan.scan(html)

    # titles & meta
    titles = [clean(t.text_content()) for t in doc.xpath("//title") if not any(
        a.tag == "svg" for a in t.iterancestors())]
    out["titles"] = titles
    metas = {}
    for m in doc.xpath("//meta"):
        name = (m.get("name") or m.get("property") or "").strip().lower()
        if name:
            metas.setdefault(name, []).append(clean(m.get("content")))
        he = (m.get("http-equiv") or "").strip().lower()
        if he:
            metas.setdefault("http-equiv:" + he, []).append(clean(m.get("content")))
        if m.get("charset"):
            metas.setdefault("charset", []).append(m.get("charset"))
    out["descriptions"] = metas.get("description", [])
    out["keywords"] = metas.get("keywords", [])
    out["meta_robots"] = metas.get("robots", []) + ["googlebot: " + v for v in metas.get("googlebot", [])]
    out["viewport"] = (metas.get("viewport") or [""])[0]
    out["charset"] = (metas.get("charset") or metas.get("http-equiv:content-type") or [""])[0]
    out["meta_refresh"] = (metas.get("http-equiv:refresh") or [""])[0]
    out["og"] = {k: v[0] for k, v in metas.items() if k.startswith("og:") or k.startswith("twitter:")}
    html_el = doc.xpath("/html")
    out["lang"] = (html_el[0].get("lang") or "").strip() if html_el else ""
    out["amp_html"] = bool(html_el and (html_el[0].get("amp") is not None or html_el[0].get("⚡") is not None))

    # link elements
    canon, hreflang, nxt, prv, amphtml, mobile_alt, canon_bad_attr = [], [], [], [], [], [], []
    for l in doc.xpath("//link[@rel]"):
        rel = (l.get("rel") or "").lower().split()
        href = l.get("href")
        if "canonical" in rel:
            canon.append(href or "")
            if l.get("hreflang") or l.get("media") or l.get("lang") or l.get("type"):
                canon_bad_attr.append(href or "")
        if "alternate" in rel and l.get("hreflang") is not None:
            hreflang.append({"lang": l.get("hreflang").strip(), "href": _abs(base, href)})
        if "alternate" in rel and l.get("media") and "max-width" in (l.get("media") or ""):
            mobile_alt.append(_abs(base, href))
        if "next" in rel:
            nxt.append(_abs(base, href))
        if "prev" in rel or "previous" in rel:
            prv.append(_abs(base, href))
        if "amphtml" in rel:
            amphtml.append(_abs(base, href))
    out["canonicals_raw"] = canon
    out["canonicals"] = [_abs(base, c) for c in canon]
    out["canonical_bad_attr"] = canon_bad_attr
    out["hreflang"] = hreflang
    out["next"], out["prev"] = nxt, prv
    out["amphtml"], out["mobile_alt"] = amphtml, mobile_alt

    # headings, in order
    heads = []
    for h in doc.xpath("//h1|//h2|//h3|//h4|//h5|//h6"):
        txt = _text(h)
        alt_txt = " ".join(clean(i.get("alt")) for i in h.xpath(".//img[@alt]")).strip()
        heads.append({"level": int(h.tag[1]), "text": txt or alt_txt, "alt_only": (not txt and bool(alt_txt)),
                      "has_img_alt": bool(alt_txt)})
    out["headings"] = heads
    out["h1"] = [h["text"] for h in heads if h["level"] == 1]
    out["h2"] = [h["text"] for h in heads if h["level"] == 2]
    out["h1_alt"] = any(h["has_img_alt"] for h in heads if h["level"] == 1)

    # ids on the page (for broken bookmark checks)
    out["ids"] = list({e.get("id") for e in doc.xpath("//*[@id]")} | {e.get("name") for e in doc.xpath("//a[@name]")})[:5000]

    # links
    links = []
    uncrawlable = 0
    limit = int(cfg.get("max_links_per_url", 10000))
    for a in doc.xpath("//a|//area"):
        href = a.get("href")
        if href is None:
            if a.get("onclick") or a.get("data-href") or a.get("ng-href"):
                uncrawlable += 1
            continue
        h = href.strip()
        if h.lower().startswith("javascript:"):
            uncrawlable += 1
            continue
        if h.lower().startswith(("mailto:", "tel:", "sms:", "data:", "ftp:", "whatsapp:", "skype:")):
            continue
        absu = _abs(base, h)
        if not absu.lower().startswith(("http://", "https://")):
            if h and not h.startswith("#"):
                uncrawlable += 1
            continue
        anchor = _text(a)
        alt = ""
        if not anchor:
            imgs = a.xpath(".//img")
            if imgs:
                alt = clean(imgs[0].get("alt"))
        rel = (a.get("rel") or "").lower().split()
        target = (a.get("target") or "").lower()
        links.append({
            "url": absu, "raw": h, "anchor": anchor, "alt": alt, "img": bool(a.xpath(".//img")),
            "rel": " ".join(rel), "nofollow": "nofollow" in rel, "target": target,
            "unsafe_blank": target == "_blank" and "noopener" not in rel and "noreferrer" not in rel,
            "pos": _position(a), "path_type": _path_type(h), "aria": clean(a.get("aria-label") or a.get("title")),
        })
        if len(links) >= limit:
            break
    out["links"] = links
    out["uncrawlable_links"] = uncrawlable

    # resources
    res = []
    for s in doc.xpath("//script[@src]"):
        res.append({"url": _abs(base, s.get("src")), "type": "js", "raw": s.get("src")})
    for l in doc.xpath("//link[@rel][@href]"):
        rel = (l.get("rel") or "").lower()
        if "stylesheet" in rel:
            res.append({"url": _abs(base, l.get("href")), "type": "css", "raw": l.get("href")})
        elif "icon" in rel:
            res.append({"url": _abs(base, l.get("href")), "type": "image", "raw": l.get("href")})
    for f in doc.xpath("//iframe[@src]"):
        res.append({"url": _abs(base, f.get("src")), "type": "iframe", "raw": f.get("src")})
    for m in doc.xpath("//video[@src]|//audio[@src]|//video/source[@src]|//audio/source[@src]"):
        res.append({"url": _abs(base, m.get("src")), "type": "media", "raw": m.get("src")})
    for m in doc.xpath("//video[@poster]"):
        res.append({"url": _abs(base, m.get("poster")), "type": "image", "raw": m.get("poster")})

    # images
    imgs = []
    for i, im in enumerate(doc.xpath("//img")):
        src = im.get("src") or im.get("data-src") or im.get("data-lazy-src") or ""
        srcset = im.get("srcset") or im.get("data-srcset") or ""
        if not src and srcset:
            src = srcset.split(",")[0].strip().split(" ")[0]
        if not src or src.startswith("data:"):
            continue
        has_alt = im.get("alt") is not None
        decorative = (im.get("role") or "").lower() in ("presentation", "none") or im.get("aria-hidden") == "true"
        imgs.append({
            "url": _abs(base, src), "raw": src, "alt": clean(im.get("alt")) if has_alt else None,
            "has_alt": has_alt, "decorative": decorative,
            "width": im.get("width"), "height": im.get("height"),
            "loading": (im.get("loading") or "").lower(), "index": i,
            "srcset": [_abs(base, p.strip().split(" ")[0]) for p in srcset.split(",") if p.strip()][:6],
            "in_link": any(a.tag == "a" for a in im.iterancestors()),
        })
    out["images"] = imgs
    bg = []
    for el in doc.xpath("//*[@style]"):
        for u in URL_IN_CSS.findall(el.get("style") or ""):
            if not u.startswith("data:"):
                bg.append(_abs(base, u))
    for st in doc.xpath("//style"):
        for u in URL_IN_CSS.findall(st.text or ""):
            if not u.startswith("data:") and re.search(r"\.(jpe?g|png|gif|webp|avif|svg)(\?|$)", u, re.I):
                bg.append(_abs(base, u))
    out["background_images"] = list(dict.fromkeys(bg))[:200]
    res.extend({"url": u, "type": "image", "raw": u} for u in out["background_images"])
    out["resources"] = res

    # forms
    forms = []
    for f in doc.xpath("//form"):
        act = f.get("action")
        forms.append({"action": _abs(base, act) if act else url, "method": (f.get("method") or "get").lower()})
    out["forms"] = forms

    # content area
    croot = content_root(doc, cfg.get("content_exclude", ["nav", "footer"]))
    text = clean(croot.text_content())
    out["text"] = text[:200000]
    words = re.findall(r"\w+", text, re.UNICODE)
    out["word_count"] = len(words)
    fre, wps = readability(text)
    out["flesch"], out["words_per_sentence"] = fre, wps
    out["readability"] = readability_label(fre)
    out["text_ratio"] = round(100.0 * len(text) / max(1, len(html)), 1)
    out["content_hash"] = hashlib.md5(" ".join(words).lower().encode("utf-8", "ignore")).hexdigest() if words else ""
    out["lorem"] = bool(LOREM.search(text) or any(LOREM.search(t) for t in titles))
    title0 = titles[0] if titles else ""
    h10 = out["h1"][0] if out["h1"] else ""
    out["soft404_text"] = bool(SOFT404.search(title0) or SOFT404.search(h10) or
                               (out["word_count"] < 150 and SOFT404.search(text[:2000])))
    out["page_hash"] = hashlib.md5(html.encode("utf-8", "ignore")).hexdigest()

    # structured data
    if cfg.get("structured_data", True):
        jl, jl_err = _jsonld(doc)
        out["jsonld"] = jl
        out["jsonld_errors"] = jl_err
        out["microdata"] = _microdata(doc)
        out["rdfa"] = _rdfa(doc)

    # misc
    out["iframes"] = len(doc.xpath("//iframe"))
    out["plugins"] = len(doc.xpath("//object|//embed|//applet"))
    out["ajax_fragment_meta"] = bool(doc.xpath('//meta[@name="fragment"][@content="!"]'))
    out["html_bytes"] = len(html.encode("utf-8", "ignore"))
    out["framework"] = framework(html)
    out["dom_nodes"] = sum(1 for _ in doc.iter())
    return out


def _path_type(h):
    if h.startswith("//"):
        return "protocol-relative"
    if re.match(r"^[a-z][a-z0-9+.-]*:", h, re.I):
        return "absolute"
    if h.startswith("/"):
        return "root-relative"
    return "path-relative"


def custom_search(html, text, rules):
    out = {}
    for r in rules or []:
        hay = html if r.get("scope", "html") == "html" else text
        val = r.get("value", "")
        if not val:
            continue
        if r.get("type") == "regex":
            try:
                n = len(re.findall(val, hay))
            except re.error:
                n = 0
        else:
            n = hay.count(val)
        out[r["name"]] = n
    return out


def custom_extract(html, rules):
    out = {}
    if not rules:
        return out
    try:
        doc = lxml.html.document_fromstring(html)
    except Exception:
        return out
    for r in rules:
        vals = []
        try:
            if r.get("type") == "regex":
                vals = [m if isinstance(m, str) else m[0] for m in re.findall(r["value"], html)]
            else:
                if r.get("type") == "css":
                    from lxml.cssselect import CSSSelector
                    els = CSSSelector(r["value"])(doc)
                else:
                    els = doc.xpath(r["value"])
                for e in els:
                    if isinstance(e, str):
                        vals.append(clean(e))
                    elif r.get("what") == "html":
                        vals.append(etree.tostring(e, encoding="unicode")[:2000])
                    elif r.get("what") == "inner":
                        vals.append(((e.text or "") + "".join(etree.tostring(c, encoding="unicode") for c in e))[:2000])
                    elif r.get("what") == "attr":
                        vals.append(e.get(r.get("attr", "")) or "")
                    else:
                        vals.append(_text(e))
        except Exception as ex:
            vals = ["ERROR: " + str(ex)[:100]]
        out[r["name"]] = vals[:20]
    return out
