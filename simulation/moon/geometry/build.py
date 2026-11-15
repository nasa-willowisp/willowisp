#!/usr/bin/env python3
"""Stage 1-3: lunar habitat, parts.json -> CAD solids -> assembly + gas (fluid) domain.

    python simulation/moon/geometry/build.py

Reads  geometry/parts.json   every dimension, with a source and a CONFIRMED/SECONDARY/ESTIMATED tag
Writes geometry/cad/<PART>.step / .stl   one solid per part (STEP in mm, STL in m)
       geometry/cad/scene.step           all parts as named bodies
       geometry/cad/gas_domain.step/.stl the fluid volume: interior minus racks and deck
       geometry/cad/report.json          volumes and checks
       geometry/cad/scene.json           triangles per part, for a viewer

Same pipeline and file layout as simulation/mir/geometry/build.py (the meshing helpers are copied from it, so
the case folder stays self-contained).

Frame: z = up (gravity is -z), z = 0 at the lower floor, hull axis = z. The airlock points to -x.
Levels: lower 0..lower_h, deck lower_h..lower_h+deck_t, upper above it.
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


def revolve_z(profile):
    """Solid of revolution about the world z axis from a closed (r, z) polygon (mm)."""
    pts = [(float(r), float(z)) for r, z in profile]
    # Workplane "XZ": local x = world X, local y = world Z; revolve about local y = world Z
    return cq.Workplane("XZ").polyline(pts).close().revolve(360, (0, 0, 0), (0, 1, 0)).val()


def closed_on_axis(profile):
    return [(0, profile[0][1])] + [tuple(p) for p in profile if p[0] > 0] + [(0, profile[-1][1])]


def outer_profile(P):
    """The gas profile pushed out by the wall thickness (floor down, wall and chamfer out, top up)."""
    t = P["wall_t"]
    (_, z0), (r, _), (_, z_wall), (r_ch, z_ch), (_, z_top) = P["gas_profile"]
    return [(0, z0 - t), (r + t, z0 - t), (r + t, z_wall), (r_ch + 0.7 * t, z_ch + 0.7 * t), (0, z_top + t)]


def at_angle(wp_solid, deg):
    return wp_solid.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), deg)


def rack(P, angle, z0, z_extra=0.0):
    """Box on the wall at `angle` degrees, standing on z0. z_extra lowers the bottom (cutters)."""
    h = P["rack_h"] + z_extra
    s = (cq.Workplane("XY").box(P["rack_radial"], P["rack_width"], h, centered=(True, True, False))
         .translate((P["rack_center_r"], 0, z0 - z_extra)))
    return at_angle(s.val(), angle)


def stair_center(P):
    a = math.radians(P["stair_angle_deg"])
    return (P["stair_radius"] * math.cos(a), P["stair_radius"] * math.sin(a))


def deck(P, extra_r=0.0):
    z0 = P["lower_h"]
    d = cq.Workplane("XY").circle(P["hab_r"] + extra_r).extrude(P["deck_t"]).translate((0, 0, z0))
    sx, sy = stair_center(P)
    hole = cq.Workplane("XY").circle(P["stair_d"] / 2).extrude(P["deck_t"] + 20).translate((sx, sy, z0 - 10))
    return d.cut(hole).val()


def tube(P, r_in, x_start, x_end):
    """Cylinder along x at the airlock height, from x_start to x_end (the airlock points to -x)."""
    L = abs(x_end - x_start)
    s = (cq.Workplane("YZ").circle(r_in).extrude(L).translate((min(x_start, x_end), 0, P["airlock_z"])))
    return s.val()


def parts(P):
    r, t = P["hab_r"], P["wall_t"]
    gas_p = P["gas_profile"]
    airlock_gas = tube(P, P["airlock_r"], -(r + P["airlock_len"]), -(r - 100))
    airlock_out = tube(P, P["airlock_r"] + t, -(r + P["airlock_len"] + t), -(r - 100))
    hull = revolve_z(outer_profile(P)).cut(revolve_z(closed_on_axis(gas_p))).cut(airlock_gas)
    out = {"HAB_HULL": (hull, "shell"),
           "AIRLOCK_HULL": (airlock_out.cut(airlock_gas), "shell"),
           "DECK_MID": (deck(P), "solid")}
    z_up = P["lower_h"] + P["deck_t"]
    for i, a in enumerate(P["rack_lower_angles_deg"]):
        name = "RACK_BATTERY" if a == P["fire_rack_angle_deg"] else f"RACK_LOWER_{i + 1}"
        out[name] = (rack(P, a, 0.0), "solid")
    for i, a in enumerate(P["rack_upper_angles_deg"]):
        out[f"RACK_UPPER_{i + 1}"] = (rack(P, a, z_up), "solid")
    fc = P["fire_cell"]
    fa = math.radians(P["fire_rack_angle_deg"])
    fire = (cq.Workplane("XY").box(fc, fc, fc).translate((P["fire_r"] * math.cos(fa), P["fire_r"] * math.sin(fa), P["fire_z"])).val())
    out["FIRE_CELL"] = (fire, "display")
    return out


def gas_domain(P, solids):
    """Hull interior + airlock tube, minus racks and the deck (the deck keeps its stairwell hole).
    Cutters reach 50 mm below the floor and past the wall so no cut face is coplanar with the gas body."""
    g = revolve_z(closed_on_axis(P["gas_profile"]))
    g = g.fuse(tube(P, P["airlock_r"], -(P["hab_r"] + P["airlock_len"]), -(P["hab_r"] - 100)))
    z_up = P["lower_h"] + P["deck_t"]
    for a in P["rack_lower_angles_deg"]:
        g = g.cut(rack(P, a, 0.0, z_extra=50))
    for a in P["rack_upper_angles_deg"]:
        g = g.cut(rack(P, a, z_up, z_extra=60))
    g = g.cut(deck(P, extra_r=50))
    return g.clean()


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
        tri = triangles_m(shape)
        write_stl(os.path.join(OUT, f"{name}.stl"), tri, name)
        report["parts"][name] = {"volume_m3": round(shape.Volume() / 1e9, 4), "bbox_mm": bbox_mm(shape), "role": role}
        scene["parts"].append({"name": name, "role": role, "tris": np.round(tri.reshape(-1), 4).tolist()})
        asm.add(shape, name=name)
    asm.export(os.path.join(OUT, "scene.step"))
    cq.exporters.export(cq.Workplane().add(gas), os.path.join(OUT, "gas_domain.step"))
    tg = triangles_m(gas)
    write_stl(os.path.join(OUT, "gas_domain.stl"), tg, "gas_domain")
    scene["parts"].append({"name": "GAS_DOMAIN", "role": "gas", "tris": np.round(tg.reshape(-1), 4).tolist()})

    interior = revolve_z(closed_on_axis(P["gas_profile"])).Volume() / 1e9
    airlock = math.pi * (P["airlock_r"] / 1000) ** 2 * (P["airlock_len"] + 100) / 1000
    racks = sum(v["volume_m3"] for k, v in report["parts"].items() if k.startswith("RACK_"))
    deck_v = report["parts"]["DECK_MID"]["volume_m3"]
    report["checks"] = {
        "interior_volume_m3": round(interior, 2),
        "airlock_volume_m3": round(airlock, 2),
        "rack_volume_m3": round(racks, 2),
        "deck_volume_m3": round(deck_v, 2),
        "gas_domain_volume_m3": round(gas.Volume() / 1e9, 2),
        "free_fraction": round(gas.Volume() / 1e9 / (interior + airlock), 3),
        "note": "No published volume to compare against yet: all inputs are ESTIMATED (see parts.json).",
    }
    json.dump(report, open(os.path.join(OUT, "report.json"), "w"), indent=1)
    json.dump(scene, open(os.path.join(OUT, "scene.json"), "w"))
    c = report["checks"]
    print(f"interior {c['interior_volume_m3']} m3, gas domain {c['gas_domain_volume_m3']} m3 "
          f"(free {c['free_fraction']}), {len(solids)} parts -> {os.path.relpath(OUT)}")


if __name__ == "__main__":
    main()
