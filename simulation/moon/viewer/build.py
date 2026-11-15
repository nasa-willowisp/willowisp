#!/usr/bin/env python3
"""Build the moon 3D viewer page: the v4.1 Mir viewer (simulation/mir/geometry_v41/viewer_template.html) with the moon geometry.

    python simulation/moon/viewer/build.py                 # viewer/dist/index.html and bundle/viewer/index.html
    python simulation/moon/viewer/build.py --out DIR       # only DIR/index.html

Embeds geometry/cad/scene.json, geometry/parts.json and simulation/conditions.json. The 3-D flow results are NOT embedded:
the page fetches flow/index.json and flow/flow_<id>.b64.txt next to itself (the sim app serves them from
simulation/moon/bundle/viewer/flow/).
The page speaks the same mir:* postMessage protocol as the Mir viewer (rag/static/sim_viewer.js).
"""
import argparse
import base64
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
MOON = os.path.dirname(HERE)
DEFAULT_OUTS = [os.path.join(HERE, "dist"), os.path.join(MOON, "bundle", "viewer")]

PAGE_HEAD = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
             '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
             '<style>body{margin:0}[hidden]{display:none!important}</style></head><body>')
PAGE_TAIL = "</body></html>"


def embed(rel):
    path = os.path.join(MOON, rel)
    if not os.path.exists(path):
        return "{}"
    with open(path, encoding="utf-8") as f:
        return json.dumps(json.load(f), separators=(",", ":")).replace("</", "<\\/")


def assemble():
    with open(os.path.join(HERE, "template.html"), encoding="utf-8") as f:
        html = f.read()
    for key, rel in (("__SCENE__", "geometry/cad/scene.json"), ("__PARAMS__", "geometry/parts.json"),
                     ("__COND__", "simulation/conditions.json")):
        assert key in html, key
        html = html.replace(key, embed(rel))
    ext = os.path.join(HERE, "assets", "hdu_exterior.glb")   # NASA HDU exterior model (display only); optional
    b64 = base64.b64encode(open(ext, "rb").read()).decode() if os.path.isfile(ext) else ""
    html = html.replace("__EXTERIOR__", b64)
    return PAGE_HEAD + html + PAGE_TAIL


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", metavar="DIR", help="write DIR/index.html only (default: viewer/dist and bundle/viewer)")
    args = ap.parse_args()
    page = assemble()
    for d in ([args.out] if args.out else DEFAULT_OUTS):
        os.makedirs(d, exist_ok=True)
        out = os.path.join(d, "index.html")
        with open(out, "w", encoding="utf-8") as f:
            f.write(page)
        print(out, len(page) // 1024, "KB")


if __name__ == "__main__":
    main()
