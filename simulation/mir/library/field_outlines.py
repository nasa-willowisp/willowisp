#!/usr/bin/env python3
"""Add the CAD outline of the gas domain to each cut of a field bundle's meta.json, so the field map draws the walls
smooth instead of as the 0.2 m voxel staircase FDS ran on.

    python simulation/mir/library/field_outlines.py                       # the committed sample bundle
    python simulation/mir/library/field_outlines.py --meta data/sim/fields/meta.json

Reads   simulation/mir/geometry_v41/3_assembly/gas_domain.stl (the CAD gas domain: module interiors minus equipment)
        <meta.json> planes {z|y|x: {ax: [u, v], sub: "z = −0.7 m, …", …}}
Writes  the same meta.json with, per plane, "at" (the cut coordinate, m) and "outline": closed loops [[u, v], …] in metres
        on the plane's own axes. rag/static/sim_fields.js clips the field image to the outline and draws the walls
        outside it; without "outline" it keeps drawing the voxel cells.

Display only: FDS solved on the voxel grid, so between the voxel wall and the CAD wall the map shows the nearest gas
cell's value. Standard library only.
"""
import argparse
import json
import os
import re
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
MIR = os.path.dirname(HERE)
STL = os.path.join(MIR, "geometry_v41", "3_assembly", "gas_domain.stl")
META = os.path.join(MIR, "sample_bundle", "fields", "meta.json")
AX = {"x": 0, "y": 1, "z": 2}


def read_stl(path):
    """Triangles [((x, y, z) * 3)] in the file's units (metres here), ASCII or binary."""
    raw = open(path, "rb").read()
    if raw[:5] == b"solid" and b"facet" in raw[:512]:
        nums = re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", raw)
        pts = [tuple(float(c) for c in v) for v in nums]
        return [pts[i:i + 3] for i in range(0, len(pts) - 2, 3)]
    n = struct.unpack_from("<I", raw, 80)[0]
    out = []
    for k in range(n):
        f = struct.unpack_from("<12f", raw, 84 + 50 * k)
        out.append([f[3:6], f[6:9], f[9:12]])
    return out


def section(tris, axis, at, uv):
    """Closed loops where the plane axis = at cuts the triangle mesh, as [[u, v], …] on axes uv."""
    a, (iu, iv) = AX[axis], (AX[uv[0]], AX[uv[1]])
    key = lambda p: (round(p[0], 6), round(p[1], 6))   # noqa: E731
    adj = {}
    for t in tris:
        d = [p[a] - at for p in t]
        pts = []
        for i in range(3):
            j = (i + 1) % 3
            if (d[i] > 0) != (d[j] > 0):
                f = d[i] / (d[i] - d[j])
                pts.append(key((t[i][iu] + f * (t[j][iu] - t[i][iu]), t[i][iv] + f * (t[j][iv] - t[i][iv]))))
        if len(pts) == 2 and pts[0] != pts[1]:
            adj.setdefault(pts[0], []).append(pts[1])
            adj.setdefault(pts[1], []).append(pts[0])
    used, loops = set(), []
    for start in adj:
        for first in adj[start]:
            if (start, first) in used:
                continue
            loop, prev, cur = [start], start, first
            used.add((start, first)); used.add((first, start))
            while cur != start:
                loop.append(cur)
                nxt = next((n for n in adj[cur] if (cur, n) not in used), None)
                if nxt is None:
                    break
                used.add((cur, nxt)); used.add((nxt, cur))
                prev, cur = cur, nxt
            if cur == start and len(loop) >= 3:
                loops.append(simplify(loop))
    return loops


def simplify(loop, eps=1e-4):
    """Drop points on a straight line between their neighbours (the mesh has many)."""
    out = []
    n = len(loop)
    for i, p in enumerate(loop):
        a, b = loop[i - 1], loop[(i + 1) % n]
        cross = (p[0] - a[0]) * (b[1] - a[1]) - (p[1] - a[1]) * (b[0] - a[0])
        if abs(cross) > eps * max(1e-9, ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5):
            out.append([round(p[0], 4), round(p[1], 4)])
    return out if len(out) >= 3 else [[round(p[0], 4), round(p[1], 4)] for p in loop]


def cut_at(plane, p):
    """The cut coordinate: "at" if present, else the number in its subtitle ("z = −0.7 m, seen from above")."""
    if isinstance(p.get("at"), (int, float)):
        return float(p["at"])
    m = re.search(rf"{plane}\s*=\s*([−\-]?\d+(?:\.\d+)?)", p.get("sub", ""))
    if not m:
        raise ValueError(f"plane {plane}: no cut position in {p.get('sub')!r}")
    return float(m.group(1).replace("−", "-"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--meta", default=META, help="the bundle's fields/meta.json (default: the sample bundle)")
    ap.add_argument("--stl", default=STL, help="the CAD gas domain mesh")
    a = ap.parse_args()
    meta = json.load(open(a.meta, encoding="utf-8"))
    tris = read_stl(a.stl)
    for plane, p in meta["planes"].items():
        p["at"] = cut_at(plane, p)
        p["outline"] = section(tris, plane, p["at"], p["ax"])
        print(f"{plane} = {p['at']} m: {len(p['outline'])} loops, {sum(len(l) for l in p['outline'])} points")
    with open(a.meta, "w", encoding="utf-8", newline="\n") as f:
        json.dump(meta, f, separators=(",", ":"))           # the bundle's own format: compact, ASCII
    print("wrote", a.meta)


if __name__ == "__main__":
    main()
