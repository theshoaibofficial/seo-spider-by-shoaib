"""Structured data validation without AI:
1. Schema.org vocabulary (vendor/schemaorg.jsonld): unknown types / properties are errors,
   properties used on a type that does not expect them are warnings (as validator.schema.org does).
2. Google rich-result requirements for the common feature types: missing required = error,
   missing recommended = warning (per developers.google.com/search/docs/appearance/structured-data)."""
import json
from pathlib import Path

VOCAB = Path(__file__).resolve().parent.parent / "vendor" / "schemaorg.jsonld"
_types, _props, _parents, _enum_values = {}, {}, {}, set()
_loaded = False


def _ids(v):
    if v is None:
        return []
    if isinstance(v, dict):
        return [v.get("@id", "")]
    if isinstance(v, list):
        return [x.get("@id", "") for x in v if isinstance(x, dict)]
    return []


def _load():
    global _loaded
    if _loaded:
        return
    _loaded = True
    try:
        g = json.loads(VOCAB.read_text())["@graph"]
    except Exception:
        return
    for x in g:
        t = x.get("@type")
        ts = t if isinstance(t, list) else [t]
        name = x["@id"].replace("schema:", "")
        if "rdfs:Class" in ts:
            _types[name] = True
            _parents[name] = [p.replace("schema:", "") for p in _ids(x.get("rdfs:subClassOf"))]
        elif "rdf:Property" in ts:
            _props[name] = [d.replace("schema:", "") for d in _ids(x.get("schema:domainIncludes"))]
        else:
            _enum_values.add(name)       # enumeration members (InStock, NewCondition, ...)


# properties Google documents that are not in the schema.org vocabulary
GOOGLE_EXTRA_PROPS = {"query-input", "target-input", "actionStatus-input"}
# nested types Google evaluates for rich results (others only at top level)
NESTED_RICH = {"Offer", "AggregateOffer", "AggregateRating", "Review", "Rating", "ListItem", "Question", "Answer"}


def ancestors(t):
    seen, stack = set(), [t]
    while stack:
        c = stack.pop()
        if c in seen:
            continue
        seen.add(c)
        stack.extend(_parents.get(c, []))
    return seen


# Google rich result features: type -> (required, recommended)
GOOGLE = {
    "Product": (["name"], ["image", "description", "offers", "review", "aggregateRating", "brand", "sku"]),
    "Offer": (["price|priceSpecification"], ["priceCurrency", "availability", "url", "priceValidUntil"]),
    "AggregateOffer": (["lowPrice"], ["priceCurrency", "highPrice", "offerCount"]),
    "AggregateRating": (["ratingValue", "ratingCount|reviewCount"], ["bestRating", "worstRating"]),
    "Review": (["author", "reviewRating"], ["datePublished"]),
    "Rating": (["ratingValue"], ["bestRating", "worstRating"]),
    "BreadcrumbList": (["itemListElement"], []),
    "ListItem": (["position"], ["name", "item"]),
    "Article": ([], ["headline", "image", "datePublished", "dateModified", "author"]),
    "NewsArticle": ([], ["headline", "image", "datePublished", "dateModified", "author"]),
    "BlogPosting": ([], ["headline", "image", "datePublished", "dateModified", "author"]),
    "Organization": ([], ["name", "url", "logo", "sameAs", "address", "telephone"]),
    "LocalBusiness": (["name", "address"], ["telephone", "url", "openingHoursSpecification", "geo", "priceRange", "image"]),
    "Event": (["name", "startDate", "location"], ["description", "endDate", "image", "offers", "organizer", "eventStatus"]),
    "FAQPage": (["mainEntity"], []),
    "Question": (["name", "acceptedAnswer"], []),
    "Answer": (["text"], []),
    "Recipe": (["name", "image"], ["recipeIngredient", "recipeInstructions", "author", "totalTime", "aggregateRating", "nutrition"]),
    "VideoObject": (["name", "thumbnailUrl", "uploadDate"], ["description", "contentUrl", "embedUrl", "duration"]),
    "JobPosting": (["title", "description", "datePosted", "hiringOrganization", "jobLocation|applicantLocationRequirements"],
                   ["validThrough", "employmentType", "baseSalary", "identifier"]),
    "SoftwareApplication": (["name", "offers", "aggregateRating|review"], ["applicationCategory", "operatingSystem"]),
    "Course": (["name", "description"], ["provider"]),
    "HowTo": (["name", "step"], []),
    "ImageObject": (["contentUrl|url"], ["license", "creator"]),
    "WebSite": ([], ["name", "url"]),
    "PostalAddress": ([], ["streetAddress", "addressLocality", "addressRegion", "postalCode", "addressCountry"]),
    "ProductGroup": (["name"], ["productGroupID", "variesBy", "hasVariant"]),
}


def _has(obj, req):
    for alt in req.split("|"):
        v = obj.get(alt)
        if v not in (None, "", [], {}):
            return True
    return False


def _type_names(obj):
    t = obj.get("@type")
    ts = t if isinstance(t, list) else [t] if t else []
    out = []
    for x in ts:
        if isinstance(x, str):
            out.append(x.replace("https://schema.org/", "").replace("http://schema.org/", "").replace("schema:", ""))
    return out


def validate_item(obj, fmt, path="", errors=None, warnings=None, rich_e=None, rich_w=None, types=None):
    _load()
    errors = errors if errors is not None else []
    warnings = warnings if warnings is not None else []
    rich_e = rich_e if rich_e is not None else []
    rich_w = rich_w if rich_w is not None else []
    types = types if types is not None else []
    tnames = _type_names(obj)
    label = (path + " > " if path else "") + ("/".join(tnames) or "(no @type)")
    if not tnames and not path:
        errors.append(label + ": item has no @type")
    known = [t for t in tnames if t in _types]
    for t in tnames:
        types.append(t)
        if _types and t not in _types:
            errors.append("%s: '%s' is not a schema.org type" % (label, t))
    allowed_domains = set()
    for t in known:
        allowed_domains |= ancestors(t)
    for k, v in obj.items():
        if k.startswith("@"):
            continue
        prop = k.replace("schema:", "").rsplit("/", 1)[-1]
        if prop in GOOGLE_EXTRA_PROPS:
            pass
        elif _props and prop not in _props:
            errors.append("%s: property '%s' is not part of schema.org" % (label, prop))
        elif known and _props.get(prop) and not (set(_props[prop]) & allowed_domains):
            warnings.append("%s: '%s' is not a property of %s" % (label, prop, "/".join(known)))
        vals = v if isinstance(v, list) else [v]
        for sub in vals:
            if isinstance(sub, dict) and (sub.get("@type") or len(sub) > 1):
                if "@type" in sub:
                    validate_item(sub, fmt, label + "." + prop, errors, warnings, rich_e, rich_w, types)
    for t in tnames:
        if path and t not in NESTED_RICH:
            continue
        rule = GOOGLE.get(t)
        if not rule:
            # inherit LocalBusiness rules for its subtypes (Store, HardwareStore, ...)
            if "LocalBusiness" in ancestors(t) and t != "LocalBusiness":
                rule = GOOGLE["LocalBusiness"]
            else:
                continue
        req, rec = rule
        for r in req:
            if not _has(obj, r):
                rich_e.append("%s: missing required '%s'" % (label, r.replace("|", "' or '")))
        for r in rec:
            if not _has(obj, r):
                rich_w.append("%s: missing recommended '%s'" % (label, r))
    if "Product" in tnames:
        offers = obj.get("offers")
        if not (offers or obj.get("review") or obj.get("aggregateRating")):
            rich_e.append("%s: Product needs one of 'offers', 'review' or 'aggregateRating'" % label)
    return errors, warnings, rich_e, rich_w, types


def validate_page(page):
    """Returns dict with errors, warnings, rich_errors, rich_warnings, types, formats, parse_errors."""
    res = {"errors": [], "warnings": [], "rich_errors": [], "rich_warnings": [], "types": [], "formats": [],
           "parse_errors": list(page.get("jsonld_errors") or [])}
    for fmt, items in (("JSON-LD", page.get("jsonld") or []), ("Microdata", page.get("microdata") or []),
                       ("RDFa", page.get("rdfa") or [])):
        if items:
            res["formats"].append(fmt)
        for it in items:
            if fmt == "RDFa":
                res["types"].extend(_type_names(it))
                continue
            validate_item(it, fmt, "", res["errors"], res["warnings"], res["rich_errors"], res["rich_warnings"], res["types"])
    for k in ("errors", "warnings", "rich_errors", "rich_warnings"):
        res[k] = list(dict.fromkeys(res[k]))[:60]
    res["types"] = list(dict.fromkeys(res["types"]))
    return res
