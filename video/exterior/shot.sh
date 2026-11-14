#!/usr/bin/env bash
# One still of the fly-in page with headless Chrome (software WebGL).
# usage: exterior/shot.sh <out.png> "<query string>" [W,H]     e.g. exterior/shot.sh out/x.png "t=15&clean" 1920,1080
# Query options are listed in README.md. Set CHROME to your Chrome/Chromium binary if it is not the macOS default.
set -euo pipefail
VIDEO="$(cd "$(dirname "$0")/.." && pwd)"
CHROME="${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
"$CHROME" --headless=new --use-angle=swiftshader --enable-unsafe-swiftshader \
  --user-data-dir="$(mktemp -d)" --window-size="${3:-1600,900}" --hide-scrollbars --virtual-time-budget=20000 \
  --screenshot="$1" "file://$VIDEO/out/viewer/mir_fire_flyin.html?dpr=1&$2" >/dev/null 2>&1
