# Demo video: Mir exterior fly-in and archival intro

These scripts make the opening of the team video for the 23–24 Feb 1997 oxygen-candle fire in Mir's Kvant-1:

1. **Intro**: NASA astronaut Jerry Linenger's own words ("I did not expect smoke to spread so quickly... maybe ten
   times faster") over the 24 Feb 1997 fire-damage footage. The problem statement is typed on screen, and a whip
   transition leads into our 3D Mir.
2. **Fly-in**: a 16 s render of the whole station as it was on the fire day. It flies to Kvant-1, cuts the module
   open, and ends on the TGK fire inside our CFD geometry (`simulation/mir/geometry/cad`). The last frame matches the
   camera of the interior CFD viewer, so the video can cut straight into the simulation results.

Only code is committed here. The 3D model and the footage belong to other people and are fetched into `sources/`,
which git ignores. Everything generated goes to `out/`, which git also ignores.

## Rebuild

Requirements: Python 3 with `numpy` and `Pillow` (the repo `.venv` has both), `ffmpeg`, Google Chrome (or set
`CHROME`), Node 18+, `zsh`, and `yt-dlp` for the footage.

```bash
cd video
./fetch_sources.sh        # downloads the footage; prints how to get the Mir model (Sketchfab needs a login)
npm install               # puppeteer-core, used to drive headless Chrome for the frame capture
PY=../.venv/bin/python ./build_all.sh    # ~10 min; writes out/*.mp4
```

The steps one at a time:

| Step | Command | Output |
|---|---|---|
| Place Mir in the CFD frame and set it up as on 24 Feb 1997 | `python exterior/build_scene.py` | `out/scene/mir_1997-02-24.glb`, `out/scene/scene_config.json` (every number with a tag and source) |
| Interactive fly-in page (GLB and interior STLs embedded, about 10 MB) | `python exterior/make_viewer.py` | `out/viewer/mir_fire_flyin.html`: open it in a browser, then Play, scrub, or switch to Orbit |
| One still | `exterior/shot.sh out/x.png "t=15&clean" 1920,1080` | PNG |
| Render the fly-in | `node exterior/render_video.mjs 30 1920x1080 ["title=0"] [_notitle]` | `out/mir_fire_flyin[_notitle]_1920x1080.mp4` |
| Intro | `zsh intro/build_intro.sh footage` or `zsh intro/build_intro.sh render` | `out/intro_footage.mp4` (7.5 s: text over the footage) or `out/intro_render.mp4` (9.6 s: text over the Mir zoom-in) |

Fly-in page URL options: `t=<s>` start time, `clean` hides the UI, `title=0` hides the title, `earth=0` hides the
Earth, `ghost=0.3` fades the exterior instead of cutting it, `cam=x,y,z&tgt=x,y,z` sets a fixed camera, `autoplay`.

Where to edit:

- Camera path and timeline: `KEYS` in `exterior/flyin_template.html`.
- Labels: `exterior/labels.json`.
- Intro text and typing speed: `LINES_OVERLAY` in `intro/typed_card.py`.
- Intro cut points and shot lengths: the top of `intro/build_intro.sh`.

## What was changed in the model, and why

| Item | Downloaded model | Here | Source / tag |
|---|---|---|---|
| Kvant-1 aft port | Progress | Soyuz TM-24 (Soyuz meshes in the Progress pose) | moved there 7 Feb 1997, SECONDARY ([orbitalfocus Mir 1997 diary](https://orbitalfocus.uk/Diaries/StationsMir/1997.php)) |
| Core front port | Soyuz | Soyuz TM-25 | docked 12 Feb 1997, SECONDARY (same source) |
| Soyuz size | about 1.45× too large next to Kvant-1 | ×0.688 about the docking end, so the length is 7.48 m | Soyuz TM length from NASA RP-1357, CONFIRMED |
| Frame and scale | Sketchfab units | metres in the CFD frame (+x aft along Kvant-1, x = 0 at the core/Kvant-1 plane, +y up) at 13.49 m per model unit | Kvant-1 mapped onto the 5.8 m interior hull, ESTIMATED |

The model is an artist's model and not to scale overall: at this scale the core is about 16.8 m long, against a real
13.13 m. Use it as an illustration only, never as geometry for the CFD. Which radial port held Kvant-2, Kristall,
Spektr and Priroda in 1997 was not confirmed, so those modules have no labels.

## Credits and licences

- **Mir model**: "Mir Station with Soyuz and Progress docked"
  (https://sketchfab.com/3d-models/mir-station-with-soyuz-and-progress-docked-bd6ac084ae5645848a67597b17665579)
  by tashtego (https://sketchfab.com/tashtego), licensed under CC BY-NC 4.0
  (http://creativecommons.org/licenses/by-nc/4.0/). Modified: re-posed, Progress replaced by a Soyuz, Soyuz rescaled.
  Non-commercial use only, and the credit must go wherever it is shared. It is burned into the render.
- **Footage and audio**: Jerry Linenger interview (21 Mar 1997) and the 24 Feb 1997 onboard fire-damage video,
  NASA / RSC Energia. The copy used is the remaster by "Retro Space HD"
  (https://www.youtube.com/watch?v=z_eBITUQqbI). NASA-produced material is generally public domain, but Russian
  onboard video may not be. Before the final submission, check the original NASA source and credit it in the video
  description. The Space Apps collaborator terms ask the team to warrant that the video infringes no copyright.
- three.js r128 (MIT) is loaded from jsDelivr by the viewer page.
