"""Launcher for the Windows and Mac packages: starts SEO Spider by Shoaib on this computer only and opens it in the browser."""
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

APP = Path(__file__).resolve().parent / "app"
os.chdir(APP)
sys.path.insert(0, str(APP))


def is_ours(port):
    try:
        return b"<title>SEO Spider by Shoaib<" in urllib.request.urlopen("http://127.0.0.1:%d/" % port, timeout=2).read(5000)
    except Exception:
        return False


def is_free(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) != 0


def main():
    port = 8765
    while not is_free(port):
        if is_ours(port):
            print("SEO Spider by Shoaib is already running. Opening it.")
            webbrowser.open("http://127.0.0.1:%d/" % port)
            return
        port += 1
    import logging
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    import server
    url = "http://127.0.0.1:%d/" % port

    def opener():
        for _ in range(60):
            if is_ours(port):
                break
            time.sleep(0.5)
        print("\n  SEO Spider by Shoaib is running:  %s\n\n  Keep this window open while you use it.\n"
              "  Close this window to stop it.\n" % url, flush=True)
        if not os.environ.get("SPIDER_NO_BROWSER"):
            webbrowser.open(url)
    threading.Thread(target=opener, daemon=True).start()
    server.app.run(host="127.0.0.1", port=port, threaded=True, debug=False)


if __name__ == "__main__":
    main()
