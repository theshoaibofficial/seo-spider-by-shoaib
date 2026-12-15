"""Run one crawl as its own process:  python3 -m spider.run <crawl_id> [--resume]
The web app starts this detached, so crawls keep going if the web server restarts."""
import os
import sys
import traceback
from pathlib import Path

from . import crawler


def main():
    cid = sys.argv[1]
    resume = "--resume" in sys.argv
    d = crawler.CRAWLS / cid
    (d / "pid").write_text(str(os.getpid()))
    logf = open(d / "crawl.log", "a", buffering=1)
    try:
        c = crawler.Crawl(cid, log=lambda line: logf.write(line + "\n"))
        c.run(resume=resume)
    except Exception:
        logf.write(traceback.format_exc())
        raise
    finally:
        try:
            (d / "pid").unlink()
        except Exception:
            pass


if __name__ == "__main__":
    main()
