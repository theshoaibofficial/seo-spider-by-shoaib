# SEO Spider by Shoaib

A website crawler for SEO audits. It crawls a site, lists the problems it finds, gives a health score, and exports PDF and Excel reports. No AI and no paid API needed.

## Download and run

1. **Windows 10 or 11 (64-bit):** [SEO-Spider-by-Shoaib-Windows.zip](downloads/SEO-Spider-by-Shoaib-Windows.zip). Extract All, then double-click `Start SEO Spider.bat`.
2. **Mac (Apple Silicon, M1 or newer):** [SEO-Spider-by-Shoaib-Mac.zip](downloads/SEO-Spider-by-Shoaib-Mac.zip). Unzip, then double-click `Start SEO Spider.command`. The first time, allow it in System Settings > Privacy & Security > Open Anyway.

Both run only on your own computer, with nothing to install and no login. JavaScript pages, screenshots and PDF reports need Google Chrome (Edge also works on Windows). Each zip has a README with the full steps.

## Run from the source code

Works on Mac (including Intel), Windows and Linux with Python 3.9 or newer:

```
pip install -r requirements.txt
python3 -W ignore server.py
```

Then open http://localhost:8765. On Windows use `python` instead of `python3`.

## Build the zips (on an Apple Silicon Mac)

```
zsh mac/build.sh
zsh windows/build.sh
```

Full feature list: [FEATURES.md](FEATURES.md)
