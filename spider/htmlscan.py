"""Token-level scan of the raw HTML, the way a browser builds <head>.

lxml repairs documents silently, so it cannot tell us whether a <title> or a meta robots
tag sat outside <head>, or whether <head> was closed early by an invalid element.
Browsers (and Google) end <head> at the first element that is not allowed there, so
anything after that point counts as "outside <head>"."""
from html.parser import HTMLParser

HEAD_OK = {"title", "meta", "link", "script", "style", "base", "noscript", "template"}
VOID = {"meta", "link", "base", "br", "img", "input", "hr", "source", "area", "col", "embed", "param", "track", "wbr"}


class _Scan(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.state = "before"      # before -> head -> after
        self.html_seen = False
        self.head_tags = 0
        self.body_tags = 0
        self.body_before_html = False
        self.head_not_first = False
        self.invalid_in_head = []  # element names that closed <head> early
        self.first_in_html = None
        self.out = []              # (what, outside_head)
        self._in_noscript = 0
        self._closed_last = False
        self._foreign = 0

    def handle_starttag(self, tag, attrs):
        self._closed_last = False
        if tag in ("svg", "math"):
            if self._foreign == 0 and self.state in ("before", "head") and not self._in_noscript:
                if self.state == "head":
                    self.invalid_in_head.append(tag)
                self.state = "after"
            self._foreign += 1
            return
        if self._foreign:
            return
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "html":
            self.html_seen = True
            return
        if tag == "body":
            if not self.html_seen:
                self.body_before_html = True
            self.body_tags += 1
            if self.state != "after":
                self.state = "after"
            return
        if tag == "head":
            self.head_tags += 1
            if self.first_in_html is None:
                self.first_in_html = "head"
            if self.state == "before":
                self.state = "head"
            return
        if self.first_in_html is None:
            self.first_in_html = tag
            if tag not in HEAD_OK:
                self.head_not_first = True
        if tag == "noscript":
            self._in_noscript += 1
        if self.state in ("before", "head") and tag not in HEAD_OK and not self._in_noscript:
            # an element not allowed in head: the browser closes head here
            if self.state == "head":
                self.invalid_in_head.append(tag)
            self.state = "after"
        outside = self.state == "after"
        kind = None
        if tag == "title":
            kind = "title"
        elif tag == "meta":
            name = a.get("name", "").lower()
            if name in ("description", "robots", "googlebot", "keywords", "viewport"):
                kind = "meta:" + name
            elif a.get("http-equiv", "").lower() == "refresh":
                kind = "meta:refresh"
        elif tag == "link":
            rel = a.get("rel", "").lower().split()
            if "canonical" in rel:
                kind = "canonical"
            elif "alternate" in rel and a.get("hreflang"):
                kind = "hreflang"
            elif "next" in rel or "prev" in rel:
                kind = "pagination"
        if kind:
            self.out.append((kind, outside))

    def handle_endtag(self, tag):
        if tag in ("svg", "math") and self._foreign:
            self._foreign -= 1
            return
        if self._foreign:
            return
        self._closed_last = tag in ("title", "script", "style", "template")
        if tag == "head" and self.state == "head":
            self.state = "after"
        if tag == "noscript" and self._in_noscript:
            self._in_noscript -= 1

    def handle_data(self, data):
        if self.state == "head" and data.strip() and not self._in_noscript:
            # text in head closes it (only real text, not whitespace)
            if self.lasttag not in ("title", "script", "style", "noscript", "template") or self._closed_last:
                self.invalid_in_head.append("#text")
                self.state = "after"


def scan(html):
    s = _Scan()
    try:
        s.feed(html)
        s.close()
    except Exception:
        pass
    outside = {}
    for kind, out in s.out:
        if out:
            outside[kind] = outside.get(kind, 0) + 1
    return {
        "outside_head": outside,
        "head_tags": s.head_tags,
        "body_tags": s.body_tags,
        "body_before_html": s.body_before_html,
        "head_not_first": s.head_not_first and s.head_tags > 0,
        "invalid_in_head": sorted(set(s.invalid_in_head)),
    }
