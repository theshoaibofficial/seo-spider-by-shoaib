#!/bin/zsh
# Builds the portable Windows zip on a Mac. Downloads Python and the packages into cache/ the first time.
set -e
cd "$(dirname "$0")"; W=$PWD; B=$W/build/SEO-Spider-by-Shoaib
mkdir -p cache
[ -f cache/python-3.11.9-embed-amd64.zip ] || curl -L -f -o cache/python-3.11.9-embed-amd64.zip https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip
[ -d cache/wheels ] || { python3 -m pip download -q --only-binary=:all: --platform win_amd64 --python-version 3.11 --implementation cp --abi cp311 -d cache/wheels -r requirements.txt colorama greenlet || { rm -rf cache/wheels; exit 1; }; }
rm -rf "$W/build"; mkdir -p $B/python/Lib/site-packages $B/app
unzip -q cache/python-3.11.9-embed-amd64.zip -d $B/python
for w in cache/wheels/*.whl; do unzip -qo $w -d $B/python/Lib/site-packages; done
printf 'python311.zip\r\n.\r\nLib\\site-packages\r\n..\\app\r\n' > $B/python/python311._pth
cp ../server.py $B/app/; cp -R ../spider ../ui ../vendor $B/app/; mkdir $B/app/crawls
cp launcher.py $B/
cp README.txt $B/README.txt
sed 's/$/\r/' start.bat > "$B/Start SEO Spider.bat"
sed -i '' 's/$/\r/' $B/README.txt
find $B \( -name __pycache__ -o -name .DS_Store \) -prune -exec rm -rf {} +
cd build; rm -f ../SEO-Spider-by-Shoaib-Windows.zip; zip -qr -X ../SEO-Spider-by-Shoaib-Windows.zip SEO-Spider-by-Shoaib
