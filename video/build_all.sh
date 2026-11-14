#!/usr/bin/env bash
# Rebuild everything from sources/: scene GLB -> fly-in page -> fly-in renders -> intro cuts. Outputs land in out/.
# Takes ~10 min (two 16 s renders at 1080p on software WebGL). Run ./fetch_sources.sh and `npm install` first.
set -euo pipefail
cd "$(dirname "$0")"
PY="${PY:-python3}"
"$PY" exterior/build_scene.py
"$PY" exterior/make_viewer.py
node exterior/render_video.mjs 30 1920x1080                 # with title -> out/mir_fire_flyin_1920x1080.mp4
node exterior/render_video.mjs 30 1920x1080 "title=0" _notitle   # no title, used by the intro
PY="$PY" zsh intro/build_intro.sh footage                   # out/intro_footage.mp4 (~7.5 s)
PY="$PY" zsh intro/build_intro.sh render                    # out/intro_render.mp4  (~9.6 s)
ls -la out/*.mp4
