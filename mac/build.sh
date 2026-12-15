#!/bin/zsh
# Builds the portable Mac zip (Apple Silicon). Downloads Python and the packages into cache/ the first time.
set -e
cd "$(dirname "$0")"; W=$PWD; B=$W/build/SEO-Spider-by-Shoaib; PY=python3.11
mkdir -p cache/wheels
[ -f cache/python.tar.gz ] || curl -L -f -o cache/python.tar.gz "https://github.com/astral-sh/python-build-standalone/releases/download/20261211/cpython-3.11.18%2B20261211-aarch64-apple-darwin-install_only_stripped.tar.gz"
rm -rf build; mkdir -p $B/app/crawls
tar xzf cache/python.tar.gz -C $B
$B/python/bin/$PY -m pip download -q --disable-pip-version-check --only-binary=:all: --find-links cache/wheels -d cache/wheels -r requirements.txt
$B/python/bin/$PY -m pip install -q --disable-pip-version-check --no-index --no-compile --find-links cache/wheels -r requirements.txt
grep -lI '^#!.*/build/' $B/python/bin/* | xargs rm -f  # pip helper scripts: unused, and they hard-code this Mac's path
cp ../server.py $B/app/; cp -R ../spider ../ui ../vendor $B/app/
cp ../windows/launcher.py README.txt $B/
cp start.command "$B/Start SEO Spider.command"; chmod +x "$B/Start SEO Spider.command"
find $B \( -name __pycache__ -o -name .DS_Store \) -prune -exec rm -rf {} +
cd build; rm -f ../SEO-Spider-by-Shoaib-Mac.zip; zip -qry -X ../SEO-Spider-by-Shoaib-Mac.zip SEO-Spider-by-Shoaib
