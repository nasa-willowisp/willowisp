#!/usr/bin/env python3
"""Build the 3D viewer page: viewer/dist/index.html (+ dist/flow/ from analysis/flow3d.py).

    python simulation/mir/viewer/build.py [--out DIR]
    python -m http.server -d simulation/mir/viewer/dist 8000     # then open http://localhost:8000

The page embeds the geometry (geometry/cad/scene.json), the parameters, the conditions, the
geometry report, the probe results and the extinguisher nozzle positions P1-P6; the 3D flow
snapshots are fetched from flow/ next to the page, which is why it has to be served over http
rather than opened as a file. --out only moves index.html; flow/ is written by analysis/flow3d.py
(into viewer/dist/flow) and copied into a bundle by library/export.py.
"""
import argparse
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
MIR = os.path.dirname(HERE)
INPUTS = os.path.join(MIR, "simulation", "inputs")

# the agent outlet lines written by make_inputs.write_fds() from nozzle():
#   &VENT XB=x0,x1,y0,y1,z0,z1, SURF_ID='AGENT' /  P1 co-flow ring (-y)
VENT_RE = re.compile(r"^&VENT\s+XB=([-\d.,\s]+?),\s*SURF_ID='AGENT'")


def dump(obj):
    return json.dumps(obj, separators=(",", ":")).replace("</", "<\\/")


def embed(rel):
    p = os.path.join(MIR, rel)
    if not os.path.exists(p):
        return "{}"
    with open(p, encoding="utf-8") as f:
        return dump(json.load(f))


def nozzles():
    """{P: {xyz, dir, label, about}}: centre of the bounding box of that nozzle's AGENT vents in
    simulation/inputs/kvant1_ext_<P>_CO2_q20.fds (world metres), blow direction from conditions.json."""
    with open(os.path.join(MIR, "simulation", "conditions.json"), encoding="utf-8") as f:
        positions = json.load(f).get("extinguisher", {}).get("positions", {})
    out = {}
    for p, d in positions.items():
        path = os.path.join(INPUTS, f"kvant1_ext_{p}_CO2_q20.fds")
        if not os.path.exists(path):
            print(f"  nozzle {p}: {os.path.relpath(path)} missing, marker skipped")
            continue
        boxes = []
        with open(path, encoding="utf-8") as f:
            for line in f:
                m = VENT_RE.match(line.strip())
                if m:
                    boxes.append([float(v) for v in m.group(1).split(",") if v.strip()])
        if not boxes or any(len(b) != 6 for b in boxes):
            print(f"  nozzle {p}: no AGENT &VENT in {os.path.basename(path)}, marker skipped")
            continue
        lo = [min(b[2 * a] for b in boxes) for a in range(3)]
        hi = [max(b[2 * a + 1] for b in boxes) for a in range(3)]
        out[p] = {"xyz": [round((lo[a] + hi[a]) / 2, 4) for a in range(3)], "dir": d.get("dir", "+x"),
                  "label": d.get("label", p), "about": d.get("about", "")}
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=os.path.join(HERE, "dist"), help="output directory (default viewer/dist)")
    args = ap.parse_args()
    with open(os.path.join(HERE, "template.html"), encoding="utf-8") as f:
        html = f.read()
    for key, rel in (("__SCENE__", "geometry/cad/scene.json"), ("__PARAMS__", "geometry/parts.json"),
                     ("__COND__", "simulation/conditions.json"), ("__REPORT__", "geometry/cad/report.json"),
                     ("__RESULTS__", "analysis/out/results.json")):
        html = html.replace(key, embed(rel))
    noz = nozzles()
    html = html.replace("__NOZZLES__", dump(noz))
    page = ("<!doctype html><html><head><meta charset=\"utf-8\"><meta name=\"viewport\" "
            "content=\"width=device-width,initial-scale=1,viewport-fit=cover\"><style>body{margin:0}"
            "[hidden]{display:none!important}</style></head><body>" + html + "</body></html>")
    os.makedirs(args.out, exist_ok=True)
    out = os.path.join(args.out, "index.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"{os.path.relpath(out)} ({len(page) // 1024} KB, nozzles {','.join(noz) or 'none'})")


if __name__ == "__main__":
    main()
