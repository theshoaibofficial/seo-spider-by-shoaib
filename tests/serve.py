"""Test server for tests/site: static files plus a redirect chain and a loop."""
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from functools import partial
from pathlib import Path

REDIRECTS = {"/old/redirect1": "/old/redirect2", "/old/redirect2": "/tools.html",
             "/loop-a": "/loop-b", "/loop-b": "/loop-a"}


FLAKY = {"n": 0}
GLITCH = {}     # path -> requests so far: these pages misbehave on the first request only (a busy shop)


def page(handler, html, status=200):
    body = html.encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "text/html")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class H(SimpleHTTPRequestHandler):
    def do_GET(self):
        p = self.path.split("?")[0]
        if p in ("/robots.txt", "/sitemap.xml") and port != 8799:
            # the fixtures name port 8799: serve them with the port this server really runs on
            fp = Path(self.directory) / p.lstrip("/")
            body = fp.read_bytes().replace(b"127.0.0.1:8799", b"127.0.0.1:%d" % port)
            self.send_response(200)
            self.send_header("Content-Type", "application/xml" if p.endswith(".xml") else "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if p == "/flaky.html":
            # fails twice with 503 (server busy), then works: the crawler must retry, not report a 5xx
            FLAKY["n"] += 1
            if FLAKY["n"] <= 2:
                self.send_response(503)
                self.end_headers()
                return
            body = b"<!doctype html><html><head><title>Flaky page that recovers after two failures</title></head><body><h1>Flaky</h1><a href='/'>Home</a></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if p in ("/p/glitch-redirect", "/glitch-noh1.html"):
            GLITCH[p] = GLITCH.get(p, 0) + 1
            if GLITCH[p] == 1 and p.startswith("/p/"):
                # product lookup failed for a moment: the shop sends the visitor to search
                self.send_response(307)
                self.send_header("Location", "/search/glitch-redirect")
                self.end_headers()
                return
            if GLITCH[p] == 1:
                return page(self, "<!doctype html><html><head></head><body><div id='app'></div></body></html>")
            return page(self, "<!doctype html><html><head><title>Glitch test page that works the second time</title>"
                              "</head><body><h1>Works now</h1><p>Normal page.</p><a href='/'>Home</a></body></html>")
        if p.startswith("/search/"):
            return page(self, "<!doctype html><html><head><title>Search results page for the test site</title></head>"
                              "<body><h2>No Results Found</h2><a href='/'>Home</a></body></html>")
        if p in REDIRECTS:
            self.send_response(301)
            self.send_header("Location", REDIRECTS[p])
            self.end_headers()
            return
        return super().do_GET()

    def log_message(self, *a):
        pass


port = int(sys.argv[1]) if len(sys.argv) > 1 else 8799
ThreadingHTTPServer(("127.0.0.1", port), partial(H, directory=str(Path(__file__).parent / "site"))).serve_forever()
