#!/usr/bin/env python3
"""Build the 3D viewer page: viewer/dist/index.html (+ dist/flow/ from analysis/flow3d.py).

    python simulation/mir/viewer/build.py
    python -m http.server -d simulation/mir/viewer/dist 8000     # then open http://localhost:8000

The page embeds the geometry (geometry/cad/scene.json), the parameters, the conditions, the
geometry report and the probe results; the 3D flow snapshots are fetched from dist/flow/, which is
why it has to be served over http rather than opened as a file.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
MIR = os.path.dirname(HERE)


def embed(rel):
    p = os.path.join(MIR, rel)
    if not os.path.exists(p):
        return "{}"
    return json.dumps(json.load(open(p)), separators=(",", ":")).replace("</", "<\\/")


def main():
    html = open(os.path.join(HERE, "template.html")).read()
    for key, rel in (("__SCENE__", "geometry/cad/scene.json"), ("__PARAMS__", "geometry/parts.json"),
                     ("__COND__", "simulation/conditions.json"), ("__REPORT__", "geometry/cad/report.json"),
                     ("__RESULTS__", "analysis/out/results.json")):
        html = html.replace(key, embed(rel))
    page = ("<!doctype html><html><head><meta charset=\"utf-8\"><meta name=\"viewport\" "
            "content=\"width=device-width,initial-scale=1,viewport-fit=cover\"><style>body{margin:0}"
            "[hidden]{display:none!important}</style></head><body>" + html + "</body></html>")
    os.makedirs(os.path.join(HERE, "dist"), exist_ok=True)
    out = os.path.join(HERE, "dist", "index.html")
    open(out, "w").write(page)
    print(f"{os.path.relpath(out)} ({len(page) // 1024} KB)")


if __name__ == "__main__":
    main()
