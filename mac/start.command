#!/bin/zsh
cd "$(dirname "$0")" || exit 1
if [ "$(uname -m)" != "arm64" ]; then
  echo "This copy is for Apple Silicon Macs (M1 or newer). On an Intel Mac, run it from the source code."
  read -k1 "?Press any key to close."; exit 1
fi
xattr -dr com.apple.quarantine . 2>/dev/null   # so macOS does not block each bundled file one by one
echo "Starting SEO Spider by Shoaib..."
./python/bin/python3.11 -W ignore launcher.py || { echo "\nSomething went wrong. Please send a photo of this window."; read -k1 "?Press any key to close."; }
