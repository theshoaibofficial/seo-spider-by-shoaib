"""robots.txt per RFC 9309 / Google's rules: the most specific user-agent group applies,
the longest matching rule wins, and on a tie Allow wins. Supports * and $."""
import re
from urllib.parse import urlparse, unquote


def _pattern(path):
    # percent-decode for comparison, keep * and $
    esc = ""
    for ch in path:
        if ch == "*":
            esc += ".*"
        else:
            esc += re.escape(ch)
    if esc.endswith(re.escape("$")):
        esc = esc[: -len(re.escape("$"))] + "$"
    return re.compile(esc)


class Robots:
    def __init__(self, text="", status=200):
        self.status = status
        self.groups = []          # [(agents[], rules[(allow, raw, regex)], delay)]
        self.sitemaps = []
        self.text = text or ""
        # 4xx = no restrictions; 5xx/unreachable = treat as full disallow (Google)
        self.disallow_all = status >= 500 or status == 0
        self._parse(self.text)

    def _parse(self, text):
        agents, rules, delay = [], [], None
        last_was_agent = False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, val = line.split(":", 1)
            key, val = key.strip().lower(), val.strip()
            if key == "user-agent":
                if not last_was_agent and agents:
                    self.groups.append((agents, rules, delay))
                    agents, rules, delay = [], [], None
                agents.append(val.lower())
                last_was_agent = True
                continue
            last_was_agent = False
            if key == "sitemap":
                self.sitemaps.append(val)
            elif key in ("allow", "disallow") and agents:
                if val == "" and key == "disallow":
                    continue            # "Disallow:" with nothing = allow all
                rules.append((key == "allow", val, _pattern(val)))
            elif key == "crawl-delay" and agents:
                try:
                    delay = float(val)
                except ValueError:
                    pass
        if agents:
            self.groups.append((agents, rules, delay))

    def _group(self, token):
        token = token.lower()
        best, best_len = None, -1
        star = None
        for g in self.groups:
            for a in g[0]:
                if a == "*":
                    star = g if star is None else star
                elif token.startswith(a) or a in token:
                    if len(a) > best_len:
                        best, best_len = g, len(a)
        if best is not None:
            # merge every group naming the same agent (RFC 9309)
            name = [a for a in best[0] if a != "*"]
            rules = []
            for g in self.groups:
                if any(a in name for a in g[0]):
                    rules.extend(g[1])
            return rules, best[2]
        if star is not None:
            rules = []
            for g in self.groups:
                if "*" in g[0]:
                    rules.extend(g[1])
            return rules, star[2]
        return [], None

    def allowed(self, url, token="*"):
        """Returns (allowed, matched_rule_text)."""
        if self.disallow_all:
            return False, "robots.txt unreachable (5xx)"
        p = urlparse(url)
        path = unquote(p.path or "/") + (("?" + p.query) if p.query else "")
        if path.endswith("/robots.txt") or p.path == "/robots.txt":
            return True, ""
        rules, _ = self._group(token)
        best = None
        for allow, raw, rx in rules:
            if rx.match(path):
                ln = len(raw)
                if best is None or ln > best[0] or (ln == best[0] and allow and not best[1]):
                    best = (ln, allow, raw)
        if best is None:
            return True, ""
        return best[1], ("Allow: " if best[1] else "Disallow: ") + best[2]

    def crawl_delay(self, token="*"):
        return self._group(token)[1]
