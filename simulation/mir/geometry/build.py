#!/usr/bin/env python3
"""Stage 1-3: parts.json -> CAD solids -> assembly + gas (fluid) domain.

    python simulation/mir/geometry/build.py

Reads  geometry/parts.json   every dimension, with a source and a CONFIRMED/SECONDARY/ESTIMATED tag
Writes geometry/cad/<PART>.step     one solid per part (mm)
       geometry/cad/<PART>.stl      surface mesh (m)
       geometry/cad/scene.step      all parts as named bodies (mm)
       geometry/cad/gas_domain.step the gas volume: module interiors minus equipment (mm)
       geometry/cad/gas_domain.stl  same, as a mesh (m)
       geometry/cad/report.json     volumes and checks against the published numbers
       geometry/cad/scene.json      triangles per part, for the viewer

Frame: x = Kvant-1 axis, x = 0 at the forward docking plane (mates to the Mir core aft port),
+x aft toward Soyuz TM-24; z = crew "up" (floor is -z); y = left when looking aft.
"""
from __future__ import annotations

import json
import math
import os

import cadquery as cq
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "cad")


def load_parts():
    raw = json.load(open(os.path.join(HERE, "parts.json")))
    return {k: v["value"] for k, v in raw["parameters"].items()}


# ------------------------------------------------------------------ primitives

def revolve_x(profile):
    """Solid of revolution about the world x axis from a closed (x, r) polygon (mm)."""
    pts = [(float(x), float(r)) for x, r in profile]
    # Workplane "XZ": local x = world X, local y = world Z; revolve about local x
    return cq.Workplane("XZ").polyline(pts).close().revolve(360, (0, 0, 0), (1, 0, 0)).val()


def closed_on_axis(profile):
    """Wall contour (x, r) -> closed region down to the axis."""
    return [(profile[0][0], 0)] + [tuple(p) for p in profile] + [(profile[-1][0], 0)]


def offset_outward(pts, t):
    """Offset an open (x, r) polyline by t to the side away from the gas (mitred corners)."""
    def nrm(a, b):
        dx, dr = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dr)
        return (-dr / L, dx / L)
    segs = [nrm(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
    out = []
    for i, p in enumerate(pts):
        if i == 0:
            n = segs[0]
        elif i == len(pts) - 1:
            n = segs[-1]
        else:
            n1, n2 = segs[i - 1], segs[i]
            k = 1 + n1[0] * n2[0] + n1[1] * n2[1]
            n = ((n1[0] + n2[0]) / k, (n1[1] + n2[1]) / k)
        out.append((p[0] + t * n[0], p[1] + t * n[1]))
    out[0] = (pts[0][0], out[0][1])        # open ends stay on their end planes
    out[-1] = (pts[-1][0], out[-1][1])
    return out


def shell_profile(inner, t):
    """Closed (x, r) polygon of a wall of thickness t outside the gas contour."""
    pts = [tuple(p) for p in inner] + list(reversed(offset_outward(inner, t)))
    out = []
    for p in pts:                           # drop points that collapse onto their neighbour
        if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > 1.0:
            out.append(p)
    if math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= 1.0:
        out.pop()
    return out


def yz_plane(x0):
    # sketch u = world Y, v = world Z, extrude along +X
    return cq.Plane(origin=(x0, 0, 0), xDir=(1e-12, 1, 0), normal=(1, 0, 0))


def bank(side, d, r, x0, length, clip=None):
    """Equipment bank: the circle segment beyond a chord at distance d from the axis,
    extruded along the lab compartment. clip: the ceiling bank stops at |y| = clip, where the
    side banks begin."""
    s = math.sqrt(r * r - d * d)
    wp = cq.Workplane(yz_plane(x0))
    if side == "ceil" and clip is not None and clip < s:
        h = math.sqrt(r * r - clip * clip)
        w = wp.moveTo(-clip, d).lineTo(clip, d).lineTo(clip, h).threePointArc((0, r), (-clip, h)).close()
    elif side == "floor":
        w = wp.moveTo(-s, -d).lineTo(s, -d).threePointArc((0, -r), (-s, -d)).close()
    elif side == "ceil":
        w = wp.moveTo(s, d).lineTo(-s, d).threePointArc((0, r), (s, d)).close()
    elif side == "left":
        w = wp.moveTo(d, s).lineTo(d, -s).threePointArc((r, 0), (d, s)).close()
    else:
        w = wp.moveTo(-d, -s).lineTo(-d, s).threePointArc((-r, 0), (-d, -s)).close()
    return w.extrude(length).val()


def bank_sides(P):
    return (("floor", P["eq_floor_d"]), ("ceil", P["eq_ceil_d"]),
            ("left", P["eq_side_d"]), ("right", P["eq_side_d"]))


def tgk_layout(P):
    sgn = 1 if P["tgk_side"] == "left" else -1
    wall_y = sgn * P["eq_side_d"]
    return sgn, wall_y, wall_y - sgn * P["tgk_box_out"]


def wall_plane(origin, sgn):
    # sketch u = world X, v = world Z, extrude away from the wall into the cabin
    return cq.Plane(origin=origin, xDir=(1, 0, 0), normal=(0, -sgn, 0))


def parts(P):
    """{name: (solid, role)} for every part."""
    t = P["wall_t"]
    out = {
        "KV_HULL": (revolve_x(shell_profile(P["kv_gas_profile"], t)), "shell"),
        "CORE_PRK_HULL": (revolve_x(shell_profile(P["core_gas_profile"], t)), "shell"),
        "SOYUZ_OM_HULL": (revolve_x(shell_profile(P["soyuz_gas_profile"], t)), "shell"),
    }
    L = P["lo_x1"] - P["lo_x0"]
    for side, d in bank_sides(P):
        out[f"EQ_{side.upper()}"] = (bank(side, d, P["lo_r"], P["lo_x0"], L, clip=P["eq_side_d"]), "solid")
    pk_r = 1000
    out["PK_AIRLOCK"] = (cq.Workplane(cq.Plane(origin=(P["airlock_x"], 0, -pk_r - 50), xDir=(1, 0, 0), normal=(0, 0, 1)))
                         .circle(P["airlock_d"] / 2).extrude(P["airlock_top_z"] + pk_r + 50).val(), "solid")
    sgn, wall_y, front_y = tgk_layout(P)
    out["TGK_HOUSING"] = (cq.Workplane(wall_plane((P["tgk_x"], wall_y + sgn * 30, P["tgk_z"]), sgn))
                          .rect(P["tgk_box_x"], P["tgk_box_z"]).extrude(P["tgk_box_out"] + 30).val(), "solid")
    out["TGK_CARTRIDGE"] = (cq.Workplane(wall_plane((P["tgk_x"], front_y + sgn * P["cart_len"], P["tgk_z"]), sgn))
                            .circle(P["cart_d"] / 2).extrude(P["cart_len"]).val(), "display")
    return out


def gas_domain(P, solids):
    """Union of the three interiors minus the equipment banks, airlock and TGK unit.
    The bank cutters run 30 mm past the lab-compartment ends and 50 mm past its wall, so no cut
    face is coplanar or co-cylindrical with the gas body (those leave faces the mesher drops)."""
    g = revolve_x(closed_on_axis(P["kv_gas_profile"]))
    g = g.fuse(revolve_x(closed_on_axis(P["core_gas_profile"])))
    g = g.fuse(revolve_x(closed_on_axis(P["soyuz_gas_profile"])))
    for side, d in bank_sides(P):
        g = g.cut(bank(side, d, P["lo_r"] + 50, P["lo_x0"] - 30, P["lo_x1"] - P["lo_x0"] + 60))
    for n in ("PK_AIRLOCK", "TGK_HOUSING"):
        g = g.cut(solids[n][0])
    return g.clean()


def interior_volumes(P):
    return {k: revolve_x(closed_on_axis(P[f"{k}_gas_profile"])).Volume() / 1e9 for k in ("kv", "core", "soyuz")}


# ------------------------------------------------------------------ meshing

def triangles_m(shape, deflection_mm=10.0, angle=0.35):
    """(n, 3, 3) triangles in metres. Serial BRepMesh: OCC's parallel mesher leaves the lab
    compartment's end faces unmeshed after the Booleans."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS
    w = shape.wrapped
    BRepMesh_IncrementalMesh(w, deflection_mm, False, angle, False)
    out = []
    exp = TopExp_Explorer(w, TopAbs_FACE)
    while exp.More():
        face = TopoDS.Face_s(exp.Current())
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is None:
            BRepMesh_IncrementalMesh(face, deflection_mm / 4, False, angle / 2, False)
            tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is None:
            raise RuntimeError("a face could not be meshed")
        trsf = loc.Transformation()
        pts = np.array([[*tri.Node(i).Transformed(trsf).Coord()] for i in range(1, tri.NbNodes() + 1)])
        idx = np.array([tri.Triangle(i).Get() for i in range(1, tri.NbTriangles() + 1)]) - 1
        if face.Orientation() == TopAbs_REVERSED:
            idx = idx[:, ::-1]
        out.append(pts[idx])
        exp.Next()
    return np.concatenate(out) / 1000.0


def write_stl(path, t, name):
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-30
    with open(path, "w") as f:
        f.write(f"solid {name}\n")
        for nn, tt in zip(n, t):
            f.write(f" facet normal {nn[0]:.6e} {nn[1]:.6e} {nn[2]:.6e}\n  outer loop\n")
            for v in tt:
                f.write(f"   vertex {v[0]:.6f} {v[1]:.6f} {v[2]:.6f}\n")
            f.write("  endloop\n endfacet\n")
        f.write(f"endsolid {name}\n")


def bbox_mm(shape):
    b = shape.BoundingBox()
    return [round(v, 1) for v in (b.xmin, b.ymin, b.zmin, b.xmax, b.ymax, b.zmax)]


# ------------------------------------------------------------------ main

def main():
    P = load_parts()
    os.makedirs(OUT, exist_ok=True)
    solids = parts(P)
    gas = gas_domain(P, solids)

    report = {"parts": {}, "checks": {}}
    scene = {"units": "m", "parts": []}
    asm = cq.Assembly()
    for name, (shape, role) in solids.items():
        cq.exporters.export(cq.Workplane().add(shape), os.path.join(OUT, f"{name}.step"))
        t = triangles_m(shape)
        write_stl(os.path.join(OUT, f"{name}.stl"), t, name)
        report["parts"][name] = {"volume_m3": round(shape.Volume() / 1e9, 4), "bbox_mm": bbox_mm(shape), "role": role}
        scene["parts"].append({"name": name, "role": role, "tris": np.round(t.reshape(-1), 4).tolist()})
        asm.add(shape, name=name)
    asm.export(os.path.join(OUT, "scene.step"))
    cq.exporters.export(cq.Workplane().add(gas), os.path.join(OUT, "gas_domain.step"))
    tg = triangles_m(gas)
    write_stl(os.path.join(OUT, "gas_domain.stl"), tg, "gas_domain")
    scene["parts"].append({"name": "GAS_DOMAIN", "role": "gas", "tris": np.round(tg.reshape(-1), 4).tolist()})

    V = interior_volumes(P)
    eq = sum(report["parts"][f"EQ_{s.upper()}"]["volume_m3"] for s, _ in bank_sides(P))
    report["checks"] = {
        "kvant1_sealed_volume_m3": {"model": round(V["kv"], 2), "published": P["kv_sealed_vol"], "source": "NASA RP-1357 p.162"},
        "kvant1_free_fraction": {"model": round((V["kv"] - eq) / V["kv"], 3), "reference": "Mir core free/sealed 76/90 = 0.84 (TsPK)"},
        "core_section_volume_m3": {"model": round(V["core"], 2), "published": "PrK 7.0 (TsPK) + 1 m of RO + cone, not comparable"},
        "soyuz_om_volume_m3": {"model": round(V["soyuz"], 2), "published": "5-6.5 habitable"},
        "gas_domain_volume_m3": round(gas.Volume() / 1e9, 2),
        "kvant1_length_mm": {"model": P["kv_gas_profile"][-1][0], "published": P["kv_length"]},
        "kvant1_max_outer_dia_mm": {"model": 2 * (P["lo_r"] + P["wall_t"]), "published_envelope": P["kv_max_dia"]},
    }
    json.dump(report, open(os.path.join(OUT, "report.json"), "w"), indent=1)
    json.dump(scene, open(os.path.join(OUT, "scene.json"), "w"))
    c = report["checks"]
    print(f"Kvant-1 sealed volume {c['kvant1_sealed_volume_m3']['model']} m3 (NASA 40), "
          f"gas domain {c['gas_domain_volume_m3']} m3, {len(solids)} parts -> {os.path.relpath(OUT)}")


if __name__ == "__main__":
    main()
