#!/usr/bin/env bash
# Put the third-party inputs in sources/ (git-ignored). Neither file is ours to commit:
#  1. Mir 3D model (CC BY-NC 4.0, tashtego on Sketchfab). Sketchfab needs a login, so download it by hand:
#     https://sketchfab.com/3d-models/mir-station-with-soyuz-and-progress-docked-bd6ac084ae5645848a67597b17665579
#     -> Download 3D model -> glTF Binary (.glb) -> save as sources/mir_station_with_soyuz_and_progress_docked.glb
#  2. Archival footage: Jerry Linenger interview + 24 Feb 1997 fire-damage video, NASA / RSC Energia footage as compiled
#     and remastered by "Retro Space HD" on YouTube (z_eBITUQqbI). Downloaded here with yt-dlp, 720p.
#     The intro's cut points (seconds) refer to this exact upload.
set -euo pipefail
VIDEO="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$VIDEO/sources/footage"
GLB="$VIDEO/sources/mir_station_with_soyuz_and_progress_docked.glb"
if [[ -f "$GLB" ]]; then echo "ok   model: $GLB"; else echo "TODO model: download it by hand (see the top of this script) to $GLB"; fi
CLIP="$VIDEO/sources/footage/retro_space_hd_remaster.mp4"
if [[ -f "$CLIP" ]]; then echo "ok   footage: $CLIP"; else
  command -v yt-dlp >/dev/null || { echo "install yt-dlp first (brew install yt-dlp)"; exit 1; }
  yt-dlp -f "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720]" --merge-output-format mp4 \
    -o "$CLIP" "https://www.youtube.com/watch?v=z_eBITUQqbI"
  echo "ok   footage: $CLIP"
fi
