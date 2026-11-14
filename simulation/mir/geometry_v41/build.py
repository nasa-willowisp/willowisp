#!/usr/bin/env python3
"""Kvant-1 TGK fire scene: parts -> CAD/mesh -> assembly -> simulation conditions.

Run with the cad-skills environment (OCP 7.9 + cad_program + cadkit):

    export CADSKILLS=/path/to/cad-skills       # checkout with its .venv (OCP 7.9, cad_program, cadkit)
    $CADSKILLS/.venv/bin/python build.py [--scenario baseline] [--skip-fds]

Stage 1  1_parts/parameters.json           every dimension, with a source and a tag
Stage 2  2_cad/<PART>.json|.step|.stl       one cad_program feature program per part (mm),
                                            built on OCC; STEP in mm, STL in m
Stage 3  3_assembly/kvant1_scene.asm.json   the cad_program.assembly/1 of all parts
         3_assembly/kvant1_scene.step       named multi-body STEP
         3_assembly/gas_domain.step|.stl    fluid volume = shells' interiors - equipment - TGK
         3_assembly/scene.json              viewer input (triangles per part, m)
         3_assembly/report.json             volumes and checks
Stage 4  4_conditions/conditions.json       BC / IC / source, tagged (input)
         4_conditions/kvant1_<scenario>.fds FDS input generated from the gas domain
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CADSKILLS = os.environ.get("CADSKILLS")
if not CADSKILLS:
    sys.exit("set CADSKILLS to a cad-skills checkout (with its .venv), then run build.py with $CADSKILLS/.venv/bin/python")
sys.path.insert(0, os.path.join(CADSKILLS, "cad_program", "src"))
sys.path.insert(0, os.path.join(CADSKILLS, "python"))

import numpy as np  # noqa: E402
from cad_program import assembly as cp_assembly  # noqa: E402
from cadkit import occ as ck_occ  # noqa: E402
from cadkit.inp import write_ascii_stl  # noqa: E402

# ------------------------------------------------------------------ stage 1: parameters

def load_params():
    raw = json.load(open(os.path.join(HERE, "1_parts", "parameters.json")))
    P = {k: v["value"] for k, v in raw["parameters"].items()}
    P["interior_items"] = raw.get("interior_items", [])
    P["gyrodynes"] = raw.get("gyrodynes")
    P["extinguisher"] = raw.get("extinguisher")
    return P, raw


# ------------------------------------------------------------------ program helpers

FRAME_XZ = {"id": "XZ", "op": "frame", "origin": [0, 0, 0], "normal": [0, -1, 0], "x_dir": [1, 0, 0]}


def yz_frame(x):
    # sketch u = world Y, v = world Z, normal +X
    return {"id": "YZ", "op": "frame", "origin": [x, 0, 0], "normal": [1, 0, 0], "x_dir": [0, 1, 0]}


def poly_path(points):
    pts = [[round(a, 3), round(b, 3)] for a, b in points]
    segs = [{"line": {"to": p}} for p in pts[1:]] + [{"line": {"to": "start"}}]
    return {"path": {"start": pts[0], "segments": segs}}


def program(pid, intent, features, several=False):
    p = {"schema": "feature_program/0.1", "dialect": "parametric/2", "id": pid, "units": "mm",
         "intent": intent, "parameters": {}, "formulas": {}, "features": features}
    if several:
        p["several"] = True
    return p


def revolved(pid, intent, profile):
    """Body of revolution about world X from a closed (x, r) profile."""
    return program(pid, intent, [
        FRAME_XZ,
        {"id": "Section", "op": "sketch", "frame": "XZ", "loops": [poly_path(profile)]},
        {"id": "Body", "op": "revolve", "profile": "Section", "axis": "x", "angle": 360},
    ])


def offset_contour(inner, t, outward):
    """Not general: the contours here are axis-aligned steps; caller builds outer by hand."""
    raise NotImplementedError


def ellipse_arc(xc, a, b, r_start, n=24):
    """(x, r) points along the ellipse from r = r_start on the left side over the top to r = 0."""
    t0 = math.asin(min(1.0, r_start / b))      # parameter where r = r_start (left side: x < xc)
    pts = []
    for k in range(n + 1):
        t = (math.pi - t0) - (math.pi - t0) * k / n   # from pi - t0 down to 0
        pts.append((xc + a * math.cos(t), b * math.sin(t)))
    return pts


# ------------------------------------------------------------------ stage 2: parts

def geometry(P):
    """Axial stations (mm) read off the profiles."""
    kv, core, soy = P["kv_gas_profile"], P["core_gas_profile"], P["soyuz_gas_profile"]
    return {"x_kv0": kv[0][0], "x_end": kv[-1][0], "x_core0": core[0][0], "x_soy1": soy[-1][0],
            "r_max": max(r for _, r in kv + core + soy), "x_lo0": P["lo_x0"], "x_lo1": P["lo_x1"]}


def closed_on_axis(profile):
    """(x, r) wall contour -> closed region down to the axis."""
    return [(profile[0][0], 0)] + [tuple(p) for p in profile] + [(profile[-1][0], 0)]


def offset_outward(pts, t):
    """Offset an open (x, r) polyline by t to its outward side (left normal of the travel
    direction, i.e. away from the gas when the contour runs with +x along the top), mitred."""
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
    # the open ends stay on their end planes
    out[0] = (pts[0][0], out[0][1])
    out[-1] = (pts[-1][0], out[-1][1])
    return out


def shell_profile(inner, t):
    pts = [tuple(p) for p in inner] + list(reversed(offset_outward(inner, t)))
    out = []
    for p in pts:                       # drop points that collapse onto their neighbour
        if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > 1.0:
            out.append(p)
    if math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= 1.0:
        out.pop()
    return out


def gas_programs(P, G):
    return {name: revolved(name.lower(), f"{name}: gas volume, revolve of the inner contour about world X",
                           closed_on_axis(P[key]))
            for name, key in (("KV_GAS", "kv_gas_profile"), ("CORE_GAS", "core_gas_profile"),
                              ("SOYUZ_GAS", "soyuz_gas_profile"))}


def hull_profiles(P, G):
    t = P["wall_t"]
    return {"KV_HULL": shell_profile(P["kv_gas_profile"], t),
            "CORE_PRK_HULL": shell_profile(P["core_gas_profile"], t),
            "SOYUZ_OM_HULL": shell_profile(P["soyuz_gas_profile"], t)}


def segment_loop(r, d, side, clip=None):
    """Circle segment (u = world Y, v = world Z) beyond a chord at distance d from the axis.
    clip: for the ceiling, also stay inside |y| <= clip (the side banks own the corners)."""
    r3 = lambda p: [round(p[0], 3), round(p[1], 3)]  # noqa: E731
    s = math.sqrt(r * r - d * d)
    if side == "ceil" and clip is not None and clip < s:
        h = math.sqrt(r * r - clip * clip)
        return {"path": {"start": r3((-clip, d)), "segments": [
            {"line": {"to": r3((clip, d))}}, {"line": {"to": r3((clip, h))}},
            {"arc": {"to": r3((-clip, h)), "radius": r, "turn": "ccw"}}, {"line": {"to": "start"}}]}}
    if side == "floor":   # z < -d
        start, mid, turn = (-s, -d), (s, -d), "cw"
    elif side == "ceil":  # z > d
        start, mid, turn = (s, d), (-s, d), "cw"
    elif side == "left":  # y > d
        start, mid, turn = (d, s), (d, -s), "ccw"
    else:                 # right, y < -d
        start, mid, turn = (-d, -s), (-d, s), "ccw"
    return {"path": {"start": r3(start), "segments": [
        {"line": {"to": r3(mid)}}, {"arc": {"to": "start", "radius": r, "turn": turn}}]}}


def bank_sides(P):
    return (("floor", P["eq_floor_d"]), ("ceil", P["eq_ceil_d"]),
            ("left", P["eq_side_d"]), ("right", P["eq_side_d"]))


def bank_program(name, side, d, P, x0, length, r=None, clip=None):
    return program(name.lower(), f"{name}: equipment bank, circle segment beyond a chord at {d} mm, "
                                 f"padded along the lab compartment", [
        yz_frame(x0),
        {"id": "Section", "op": "sketch", "frame": "YZ", "loops": [segment_loop(r or P["lo_r"], d, side, clip)]},
        {"id": "Bank", "op": "pad", "profile": "Section", "direction": "+n", "length": length}])


def wall_frame(fid, origin, normal):
    # sketch u = world X, v = world Z on a wall facing +-y
    return {"id": fid, "op": "frame", "origin": origin, "normal": normal, "x_dir": [1, 0, 0]}


def tgk_geometry(P):
    sgn = 1 if P["tgk_side"] == "left" else -1
    wall_y = sgn * P["eq_side_d"]
    return sgn, wall_y, wall_y - sgn * P["tgk_box_out"]


def traced(P):
    return P.get("kv_interior_mode", "banks") == "traced"


def interior_program(P, grow=False):
    """Kvant-1 equipment as one solid: the cone + LO interior revolved about world X, minus the
    walkway traced from the NASA cutaway and the work pit under its deck (pockets in y).
    grow=True gives the gas cutter: 50 mm past the hull and 30 mm into the aft bulkhead, so no
    cut face is coplanar or co-cylindrical with the gas body."""
    kv = P["kv_gas_profile"]
    (xn, rn), (xc, rc) = kv[3], kv[4]           # neck/cone joint (650, 750) and cone/LO joint (1710, 1900)
    g, x0, x1 = (50, xn + 10, P["lo_x1"] + 30) if grow else (0, xn, P["lo_x1"])
    r0 = rn + (x0 - xn) * (rc - rn) / (xc - xn)
    env = [(x0, 0), (x0, r0 + g), (xc, rc + g), (x1, rc + g), (x1, 0)]
    px0, pz0, px1, pz1 = P["kv_pit_xz"]
    pit = [(px0, pz0), (px1, pz0), (px1, pz1), (px0, pz1)]
    name = "kv_interior_cut" if grow else "kv_interior_eq"
    return program(name, "KV_INTERIOR_EQ: Kvant-1 cone + lab compartment interior, minus the walkway and "
                         "work pit traced from the NASA cutaway (1_parts/trace/)", [
        FRAME_XZ,
        {"id": "Envelope", "op": "sketch", "frame": "XZ", "loops": [poly_path(env)]},
        {"id": "Interior", "op": "revolve", "profile": "Envelope", "axis": "x", "angle": 360},
        {"id": "WalkwayXZ", "op": "sketch", "frame": "XZ", "loops": [poly_path(P["kv_walkway_xz"])]},
        {"id": "Walkway", "op": "pocket", "profile": "WalkwayXZ", "direction": "symmetric",
         "length": P["kv_walkway_half_width"]},
    ] + ([   # the work pit under the deck; kv_pit_half_width = 0 leaves the deck closed
        {"id": "PitXZ", "op": "sketch", "frame": "XZ", "loops": [poly_path(pit)]},
        {"id": "Pit", "op": "pocket", "profile": "PitXZ", "direction": "symmetric",
         "length": P["kv_pit_half_width"]},
    ] if P["kv_pit_half_width"] > 0 else []))


def sphere_program(name, center, radius, intent):
    """A true sphere: a half-disc (diameter + 180 deg arc) revolved about its diameter, in a
    frame at the centre (u = world X, v = world Z)."""
    r = radius
    return program(name.lower(), intent, [
        {"id": "C", "op": "frame", "origin": list(center), "normal": [0, -1, 0], "x_dir": [1, 0, 0]},
        {"id": "Half", "op": "sketch", "frame": "C", "loops": [{"path": {"start": [-r, 0], "segments": [
            {"arc": {"to": [r, 0], "turn": "cw", "center": [0, 0]}},
            {"line": {"to": "start"}}]}}]},
        {"id": "Ball", "op": "revolve", "profile": "Half", "axis": "x", "angle": 360}])


AXES = {"+x": (0, 1), "-x": (0, -1), "+y": (1, 1), "-y": (1, -1), "+z": (2, 1), "-z": (2, -1)}


def ext_resolve(P, spec):
    """Extinguisher nozzle position (m, world) and aim (axis, sign) from a preset name or a dict
    {"uvw": [u, v, w]} / {"abs": [x, y, z]} with "aim". (u, v, w) are metres from the candle face
    centre: u along +x, v along the flame jet (out from the TGK wall), w along +z."""
    E = P["extinguisher"]
    if isinstance(spec, str):
        name, spec = spec, E["presets"][spec]
    else:
        name = spec.get("name", "custom")
    sgn = 1 if P["tgk_side"] == "left" else -1
    c = np.array([P["tgk_x"], sgn * (P["eq_side_d"] - P["tgk_box_out"]), P["tgk_z"]]) / 1000.0
    if "abs" in spec:
        pos = np.array(spec["abs"], float)
    else:
        u, v, w = spec["uvw"]
        pos = c + np.array([u, -sgn * v, w])
    aim = spec.get("aim", "auto")
    if aim == "jet":
        ax = (1, -sgn)
    elif aim == "auto":
        d = c - pos
        k = int(np.argmax(np.abs(d)))
        ax = (k, 1 if d[k] > 0 else -1)
    else:
        ax = AXES[aim]
    return name, pos, ax, c


def extinguisher_program(P, pos, ax):
    """Display-only bottle + nozzle: nozzle tip at pos (m), body behind it, against the aim."""
    B = P["extinguisher"]["bottle"]
    n = [0.0, 0.0, 0.0]
    n[ax[0]] = -float(ax[1])                       # pointing back from the tip
    xd = [1.0, 0.0, 0.0] if ax[0] != 0 else [0.0, 0.0, 1.0]
    tip = [1000 * float(c) for c in pos]
    back = [tip[i] + n[i] * B["nozzle_len_mm"] for i in range(3)]
    return program("extinguisher", "EXTINGUISHER: display-only bottle and nozzle at the active position", [
        {"id": "Ft", "op": "frame", "origin": tip, "normal": n, "x_dir": xd},
        {"id": "Sn", "op": "sketch", "frame": "Ft", "loops": [{"circle": {"center": [0, 0], "radius": 30}}]},
        {"id": "Nozzle", "op": "pad", "profile": "Sn", "direction": "+n", "length": B["nozzle_len_mm"]},
        {"id": "Fb", "op": "frame", "origin": back, "normal": n, "x_dir": xd},
        {"id": "Sb", "op": "sketch", "frame": "Fb", "loops": [{"circle": {"center": [0, 0], "radius": B["dia_mm"] / 2}}]},
        {"id": "Bottle", "op": "pad", "profile": "Sb", "direction": "+n", "length": B["len_mm"]}])


def box_program(name, box, intent):
    x0, y0, z0, x1, y1, z1 = box
    return program(name.lower(), intent, [
        {"id": "F", "op": "frame", "origin": [x0, 0, 0], "normal": [1, 0, 0], "x_dir": [0, 1, 0]},
        {"id": "S", "op": "sketch", "frame": "F",
         "loops": [{"rectangle": {"center": [(y0 + y1) / 2, (z0 + z1) / 2], "size": [y1 - y0, z1 - z0]}}]},
        {"id": "Box", "op": "pad", "profile": "S", "direction": "+n", "length": x1 - x0}])


def parts(P, G):
    """{name: (program, role, note)} for every exported part."""
    out = {}
    for name, prof in hull_profiles(P, G).items():
        out[name] = (revolved(name.lower(), f"{name}: thin shell, revolve of an (x, r) profile about world X", prof),
                     "shell", "pressure hull (display/CAD; CFD uses its inner surface)")
    L = P["lo_x1"] - P["lo_x0"]
    if traced(P):
        out["KV_INTERIOR_EQ"] = (interior_program(P), "solid",
                                 "equipment, panels, gyrodyne bay and control-station desk: the Kvant-1 interior "
                                 "outside the walkway traced from the NASA cutaway")
    else:
        for side, d in bank_sides(P):
            name = f"EQ_{side.upper()}"
            out[name] = (bank_program(name, side, d, P, P["lo_x0"], L, clip=P["eq_side_d"]),
                         "solid", "equipment panels and racks (lumped solid)" + (
                             "; includes the six gyrodynes" if side == "ceil" else ""))
    pk_r = 1000
    out["PK_AIRLOCK"] = (program("pk_airlock", "PK_AIRLOCK: closed airlock chamber on the transfer-chamber floor", [
        {"id": "F", "op": "frame", "origin": [P["airlock_x"], 0, -pk_r - 50], "normal": [0, 0, 1], "x_dir": [1, 0, 0]},
        {"id": "S", "op": "sketch", "frame": "F", "loops": [{"circle": {"center": [0, 0], "radius": P["airlock_d"] / 2}}]},
        {"id": "Dome", "op": "pad", "profile": "S", "direction": "+n", "length": P["airlock_top_z"] + pk_r + 50}]),
        "solid", "airlock chamber, closed; starts 50 mm inside the hull so no sliver of gas is left under it")
    sgn, wall_y, front_y = tgk_geometry(P)
    n = [0, -sgn, 0]
    out["TGK_HOUSING"] = (program("tgk_housing", "TGK unit on the side panel face, axis normal to the wall", [
        wall_frame("W", [P["tgk_x"], wall_y + sgn * 30, P["tgk_z"]], n),
        {"id": "S", "op": "sketch", "frame": "W",
         "loops": [{"rectangle": {"center": [0, 0], "size": [P["tgk_box_x"], P["tgk_box_z"]]}}]},
        {"id": "Box", "op": "pad", "profile": "S", "direction": "+n", "length": P["tgk_box_out"] + 30}]),
        "solid", "TGK unit envelope; starts 30 mm inside the panel so it is fused to it")
    out["TGK_CARTRIDGE"] = (program("tgk_cartridge", "TGK cartridge (candle), room-facing end of the unit", [
        wall_frame("W", [P["tgk_x"], front_y + sgn * P["cart_len"], P["tgk_z"]], n),
        {"id": "S", "op": "sketch", "frame": "W", "loops": [{"circle": {"center": [0, 0], "radius": P["cart_d"] / 2}}]},
        {"id": "Can", "op": "pad", "profile": "S", "direction": "+n", "length": P["cart_len"]}]),
        "display", "inside the unit envelope (interferes with it by design)")
    gy = P["gyrodynes"]
    if gy:
        for k, x in enumerate(gy["x_mm"]["value"], 1):
            for side, sy in (("L", 1), ("R", -1)):
                n = f"GYRO_{k}{side}"
                out[n] = (sphere_program(n, (x, sy * gy["y_mm"]["value"], gy["z_mm"]["value"]),
                                         gy["dia_mm"]["value"] / 2, f"{n}: gyrodyne, sphere above the ceiling panels"),
                          "display", "gyrodyne (display only; inside the equipment solid, not in the CFD)")
    for it in P["interior_items"]:
        if "program" in it:   # v3g: a feature program file (path relative to this folder)
            prog = json.load(open(os.path.join(HERE, it["program"])))
            out[it["name"]] = (prog, "solid", "interior item (v3g): " + it["source"])
            continue
        out[it["name"]] = (box_program(it["name"], it["box"], f"{it['name']}: interior item, box in the aisle"),
                           "solid", "interior item (v3): " + it["source"])
    return out


def clipped_items(P):
    """Interior items clipped to the gas envelope (v3g): Soyuz parts traced from a mesh poke past
    the hull by up to half a trace cell; they are intersected with the gas body before use."""
    return {it["name"] for it in P["interior_items"] if it.get("clip_to_gas")}


# ------------------------------------------------------------------ OCC helpers

UNIFY = False


def fuse(a, b):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    alg = BRepAlgoAPI_Fuse(a, b)
    if not UNIFY:
        return alg.Shape()
    u = ShapeUpgrade_UnifySameDomain(alg.Shape(), True, True, False)
    u.Build()
    return u.Shape()


def common(a, b):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    return BRepAlgoAPI_Common(a, b).Shape()


def cut(a, b):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    return BRepAlgoAPI_Cut(a, b).Shape()


def write_step(shape, path):
    ck_occ.write_named_step({os.path.splitext(os.path.basename(path))[0]: shape}, path)


FALLBACK = []


def tris_m(shape, deflection_mm=10.0, angle=0.35):
    """Triangles in metres. Serial BRepMesh: the parallel mesher (cadkit.shape_tris) leaves the
    lab-compartment end faces untriangulated after the Booleans, and its UV-grid fallback then
    emits ~200k triangles."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS
    BRepMesh_IncrementalMesh(shape, deflection_mm, False, angle, False)
    out = []
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        face = TopoDS.Face_s(exp.Current())
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is None:                      # retry this face alone, finer
            BRepMesh_IncrementalMesh(face, deflection_mm / 4, False, angle / 2, False)
            tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is None:                      # last resort for this one face only
            out.append(ck_occ.uv_grid_tris(face))
            FALLBACK.append(BRep_Tool.Surface_s(face).DynamicType().Name())
            exp.Next()
            continue
        trsf = loc.Transformation()
        pts = np.array([[*tri.Node(i).Transformed(trsf).Coord()] for i in range(1, tri.NbNodes() + 1)])
        idx = np.array([tri.Triangle(i).Get() for i in range(1, tri.NbTriangles() + 1)]) - 1
        if face.Orientation() == TopAbs_REVERSED:
            idx = idx[:, ::-1]
        out.append(pts[idx])
        exp.Next()
    return np.concatenate(out) / 1000.0


def bbox(shape):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    b = Bnd_Box()
    BRepBndLib.Add_s(shape, b)
    return [round(v, 1) for v in b.Get()]


# ------------------------------------------------------------------ stage 4: FDS

def voxelise(gas, x0, x1, half, dx):
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN
    nx, ny = round((x1 - x0) / dx), round(2 * half / dx)
    nz = ny
    y0 = z0 = -half
    clf = BRepClass3d_SolidClassifier(gas)
    jitter = (0.0011, 0.0013, 0.0017)   # m; keeps cell centres off faces that sit on the grid
    fluid = np.zeros((nz, ny, nx), dtype=bool)
    for k in range(nz):
        zc = z0 + (k + 0.5) * dx + jitter[2]
        for j in range(ny):
            yc = y0 + (j + 0.5) * dx + jitter[1]
            if math.hypot(yc, zc) > half:
                continue
            for i in range(nx):
                clf.Perform(gp_Pnt(1000 * (x0 + (i + 0.5) * dx + jitter[0]), 1000 * yc, 1000 * zc), 1e-3)
                fluid[k, j, i] = clf.State() == TopAbs_IN
    return dict(fluid=fluid, nx=nx, ny=ny, nz=nz, x0=x0, y0=y0, z0=z0, dx=dx)


def force_solid_box(V, bbox_mm):
    """Make a sub-cell object visible to FDS: snap its box to whole cells (at least one per axis)
    and mark those cells solid."""
    dx = V["dx"]
    lo = [v / 1000 for v in bbox_mm[:3]]
    hi = [v / 1000 for v in bbox_mm[3:]]
    rng = []
    for ax, o in enumerate((V["x0"], V["y0"], V["z0"])):
        a, b = round((lo[ax] - o) / dx), round((hi[ax] - o) / dx)
        if b <= a:
            a = int(((lo[ax] + hi[ax]) / 2 - o) // dx)
            b = a + 1
        rng.append((a, b))
    (i0, i1), (j0, j1), (k0, k1) = rng
    V["fluid"][k0:k1, j0:j1, i0:i1] = False
    return [V["x0"] + i0 * dx, V["x0"] + i1 * dx, V["y0"] + j0 * dx, V["y0"] + j1 * dx,
            V["z0"] + k0 * dx, V["z0"] + k1 * dx]


def cell_index(V, p):
    return (int((p[2] - V["z0"]) // V["dx"]), int((p[1] - V["y0"]) // V["dx"]), int((p[0] - V["x0"]) // V["dx"]))


def obst_lines(V):
    F, dx = V["fluid"], V["dx"]
    lines = []
    for k in range(V["nz"]):
        open_runs = {}
        for j in range(V["ny"] + 1):
            runs = []
            if j < V["ny"]:
                row, i = F[k, j], 0
                while i < V["nx"]:
                    if not row[i]:
                        i0 = i
                        while i < V["nx"] and not row[i]:
                            i += 1
                        runs.append((i0, i))
                    else:
                        i += 1
            new = {r: open_runs.get(r, j) for r in runs}
            for r, j0 in open_runs.items():
                if r not in new:
                    lines.append("&OBST XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f /" % (
                        V["x0"] + r[0] * dx, V["x0"] + r[1] * dx, V["y0"] + j0 * dx, V["y0"] + j * dx,
                        V["z0"] + k * dx, V["z0"] + (k + 1) * dx))
            open_runs = new
    return lines


def face_toward(V, start_xyz, axis, step):
    """Walk from a gas cell along axis (0=x,1=y,2=z) by step (+1/-1) until the next cell is solid;
    return the world coordinate of that face."""
    k, j, i = cell_index(V, start_xyz)
    idx = [i, j, k]
    if not V["fluid"][k, j, i]:
        raise ValueError(f"start point {start_xyz} is not in the gas")
    while True:
        nxt = list(idx)
        nxt[axis] += step
        if not V["fluid"][nxt[2], nxt[1], nxt[0]]:
            o = (V["x0"], V["y0"], V["z0"])[axis]
            return o + (idx[axis] + (1 if step > 0 else 0)) * V["dx"]
        idx = nxt


def wall_patch(V, x, z, wx, wz, sgn):
    """XB of a vent of about wx by wz m (whole cells, at least one) centred at (x, z) on the
    gas-side face of the side panel at sign sgn (+1 = left wall, +y; -1 = right wall, -y).
    Every column of the patch must end on the same face, or FDS would drop part of the vent."""
    dx = V["dx"]
    nx_, nz_ = max(1, round(wx / dx)), max(1, round(wz / dx))
    xa = snap(V, 0, x - nx_ * dx / 2)
    za = snap(V, 2, z - nz_ * dx / 2)
    faces = {round(face_toward(V, (xa + (i + 0.5) * dx, 0.0, za + (k + 0.5) * dx), 1, sgn), 4)
             for i in range(nx_) for k in range(nz_)}
    if len(faces) != 1:
        raise ValueError(f"patch at x={x}, z={z} straddles panel faces {sorted(faces)}")
    y = faces.pop()
    return (xa, xa + nx_ * dx, y, y, za, za + nz_ * dx)


def fire_cell(V, sgn):
    """Room-facing face of the TGK unit's voxel box (set by force_solid_box in main): one cell at
    the box's x/z centre. sgn = +1 for a unit on the left wall (+y), so its front faces -y.
    Earlier versions searched nearby columns from the aisle, which picked the pit wall once the
    traced deck and pit were added (v3c)."""
    x0, x1, y0, y1, z0, z1 = V["tgk_box"]
    dx = V["dx"]
    i = int(round(((x0 + x1) / 2 - dx / 2 - V["x0"]) / dx))
    k = int(round(((z0 + z1) / 2 - dx / 2 - V["z0"]) / dx))
    face = y0 if sgn > 0 else y1
    j_gas = int(round((face - V["y0"]) / dx)) - (1 if sgn > 0 else 0)
    if not V["fluid"][k, j_gas, i]:
        raise ValueError(f"no gas in front of the TGK unit at x={V['x0'] + i * dx:.2f}, z={V['z0'] + k * dx:.2f}")
    return face, i, k


def ext_cells(V, pos, ax):
    """Nozzle cell (one-cell OBST) and its discharge face for a nozzle at pos aimed along ax.
    Returns (obst_xb, vent_xb) or raises ValueError with the reason the position is invalid."""
    F, dx = V["fluid"], V["dx"]
    k, j, i = cell_index(V, pos)
    if not (0 <= i < V["nx"] and 0 <= j < V["ny"] and 0 <= k < V["nz"]) or not F[k, j, i]:
        raise ValueError("nozzle cell is not open air (wall, equipment or outside)")
    idx = [i, j, k]
    idx[ax[0]] += ax[1]
    fi, fj, fk = idx
    if not (0 <= fi < V["nx"] and 0 <= fj < V["ny"] and 0 <= fk < V["nz"]) or not F[fk, fj, fi]:
        raise ValueError("the cell the nozzle blows into is not open air")
    x0, x1, y0, y1, z0, z1 = V["tgk_box"]
    lo = (V["x0"] + i * dx, V["y0"] + j * dx, V["z0"] + k * dx)
    xb = [lo[0], lo[0] + dx, lo[1], lo[1] + dx, lo[2], lo[2] + dx]
    if xb[0] < x1 and xb[1] > x0 and xb[2] < y1 and xb[3] > y0 and xb[4] < z1 and xb[5] > z0:
        raise ValueError("nozzle cell overlaps the TGK unit")
    if V.get("candle_gas_cell") == (k, j, i):
        raise ValueError("nozzle cell is the candle's own cell (the flame source)")
    face = list(xb)
    a = ax[0]
    face[2 * a] = face[2 * a + 1] = xb[2 * a + 1] if ax[1] > 0 else xb[2 * a]
    return xb, face


def snap(V, axis, v):
    o = (V["x0"], V["y0"], V["z0"])[axis]
    return o + round((v - o) / V["dx"]) * V["dx"]


def get(C, dotted):
    node = C
    for part in dotted.split("."):
        node = node[part]
    return node


def apply_scenario(C, name):
    C = copy.deepcopy(C)
    for dotted, value in C["scenarios"][name]["changes"].items():
        keys = dotted.split(".")
        node = C
        for k in keys[:-1]:
            node = node[k]
        if isinstance(node[keys[-1]], dict) and "value" in node[keys[-1]]:
            node[keys[-1]]["value"] = value
        else:
            node[keys[-1]] = value
    return C


def write_fds(path, scenario, C, V, P):
    v = lambda d: d["value"] if isinstance(d, dict) and "value" in d else d  # noqa: E731
    IC, B, S = C["initial_conditions"], C["boundaries"], C["fire_source"]
    T = S["timing"]
    dx = V["dx"]
    t_ign, ramp, burn = v(T["fan_spinup_s"]), v(T["ramp_s"]), v(T["burn_s"])
    L = [f"&HEAD CHID='kvant1_{scenario}', TITLE='Kvant-1 TGK fire 1997, scenario {scenario} (generated by build.py)' /",
         *mesh_lines(V, C["mesh"].get("n_mpi", 1)),
         "&DUMP NFRAMES=%d, DT_PL3D=%g, PLOT3D_QUANTITY(1:5)='TEMPERATURE','U-VELOCITY','V-VELOCITY','W-VELOCITY','VISIBILITY' /" % (
             C["mesh"].get("nframes", 450), C["mesh"].get("dt_plot3d_s", 20)),
         f"&TIME T_END={v(T['t_end_s'])} /",
         "&MISC GVEC=%g,%g,%g, TMPA=%g, P_INF=%g, Y_O2_INFTY=%.4f /" % (
             *v(IC["gravity_m_s2"]), v(IC["temperature_c"]), v(IC["pressure_pa"]),
             o2_mass_fraction(v(IC["o2_volume_fraction"]))),
         "&REAC FUEL='%s', SOOT_YIELD=%g, CO_YIELD=%g /  fuel surrogate (real fuel unknown)" % (
             v(S["flame"]["fuel_surrogate"]), v(S["flame"]["soot_yield"]), v(S["flame"]["co_yield"])),
         "&SPEC ID='O2_JET', FORMULA='O2' /  tracer for the candle's O2 (does not feed the burner; ambient O2 is in lumped AIR)",
         "&SURF ID='PANEL', DEFAULT=.TRUE., COLOR='GRAY 80' /  adiabatic inert panels"]
    # fire source: one vent cell on the room-facing end of the TGK unit, releasing the fuel
    # surrogate (sized to the HRR) and the candle's O2 together
    sgn = 1 if P["tgk_side"] == "left" else -1
    y_face, i_v, k_v = fire_cell(V, sgn)
    xa, za = V["x0"] + i_v * dx, V["z0"] + k_v * dx
    area = dx * dx
    o2_rate = v(S["o2_jet"]["o2_total_kg"]) / burn
    fuel_rate = v(S["flame"]["hrr_kw"]) / v(S["flame"]["heat_of_combustion_kj_kg"])
    if C.get("combustion", {}).get("suppression"):
        L.append("&COMB SUPPRESSION=.TRUE. /  extinction model ON (FDS default criterion): compare only with a suppression-on control")
    else:
        L.append("&COMB SUPPRESSION=.FALSE. /  no local extinction: at this grid the 0g flame cell is too coarse for the extinction model")
    # one namelist per line: FDS reads only the first group on a line
    for t, f in ((t_ign, 0), (t_ign + ramp, 1), (t_ign + burn, 1), (t_ign + burn + ramp, 0)):
        L.append(f"&RAMP ID='FIRE', T={t:.1f}, F={f}. /")
    L.append("&SURF ID='CANDLE', SPEC_ID(1:2)='%s','O2_JET', MASS_FLUX(1:2)=%.5f,%.5f, RAMP_MF(1:2)='FIRE','FIRE', "
             "TMP_FRONT=%g, COLOR='RED' /  %g kW, %.2f kg O2 over %g s" % (
                 v(S["flame"]["fuel_surrogate"]), fuel_rate / area, o2_rate / area, v(S["o2_jet"]["temperature_c"]),
                 v(S["flame"]["hrr_kw"]), v(S["o2_jet"]["o2_total_kg"]), burn))
    L.append("&VENT XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f, SURF_ID='CANDLE' /" % (xa, xa + dx, y_face, y_face, za, za + dx))
    # intermodule ventilation: duct outlet on the Kvant-1 neck bulkhead, blowing +x
    fan = B["cabin_fan"]
    q = v(fan["volume_flow_m3_s"])
    if q > 0:
        zf = snap(V, 2, P["fan_z"] / 1000 - dx / 2)
        x_face = face_toward(V, (P["fan_x"] / 1000 + 1.5 * dx, 0.0, zf + dx / 2), 0, -1)
        h = max(dx, round(P["fan_size"] / 2000 / dx) * dx)   # half-width, whole cells
        hz = max(dx, round(P["fan_size"] / 1000 / dx) * dx)
        L.append("&SURF ID='FAN_SUPPLY', VOLUME_FLOW=%.3f, COLOR='BLUE' /  supply (negative = into the cabin)" % (-q))
        L.append("&VENT XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f, SURF_ID='FAN_SUPPLY' /" % (
            x_face, x_face, -h, h, zf, zf + hz))
    # Vozdukh CO2 scrubber: behind the panel, a fan draws cabin air through one grill and
    # returns it through the other (recirculating, net zero flow)
    voz = B.get("vozdukh_loop")
    if voz and v(voz["volume_flow_m3_s"]) > 0:
        q = v(voz["volume_flow_m3_s"])
        sv = 1 if voz["side"] == "left" else -1
        L.append("&SURF ID='VOZ_INTAKE', VOLUME_FLOW=%.3f, COLOR='GREEN' /  Vozdukh grill, cabin air in" % q)
        L.append("&SURF ID='VOZ_RETURN', VOLUME_FLOW=%.3f, COLOR='GREEN' /  Vozdukh grill, air back out" % (-q))
        for key, sid in (("intake_xz_m", "VOZ_INTAKE"), ("return_xz_m", "VOZ_RETURN")):
            gx, gz = voz[key]
            L.append("&VENT XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f, SURF_ID='%s' /" % (
                *wall_patch(V, gx, gz, voz["grill_m"], voz["grill_m"], sv), sid))
    # Elektron: cold-plate mounted behind the panel; only the share reaching the cabin air is
    # modelled, as a fixed heat flux on the panel face in front of it
    el = B.get("elektron_heat")
    if el and v(el["heat_w"]) > 0:
        se = 1 if el["side"] == "left" else -1
        xb = wall_patch(V, *el["center_xz_m"], *el["size_xz_m"], se)
        a = (xb[1] - xb[0]) * (xb[5] - xb[4])
        L.append("&SURF ID='ELEKTRON', NET_HEAT_FLUX=%.4f, COLOR='ORANGE' /  %g W over %.2f m2" % (
            v(el["heat_w"]) / 1000 / a, v(el["heat_w"]), a))
        L.append("&VENT XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f, SURF_ID='ELEKTRON' /" % xb)
    # station-to-Soyuz air hose (ROP-19): intake on the -x face of its PK stub, outlet on the +x
    # face of its stub inside the Soyuz orbital module; the hose between them is not modelled
    hose = B.get("soyuz_hose")
    if hose and v(hose["volume_flow_m3_s"]) > 0:
        q = v(hose["volume_flow_m3_s"])
        bi, bo = V["item_boxes"][hose["intake_item"]], V["item_boxes"][hose["outlet_item"]]
        L.append("&SURF ID='HOSE_INTAKE', VOLUME_FLOW=%.3f, COLOR='MAGENTA' /  Soyuz hose, station end (air in)" % q)
        L.append("&SURF ID='HOSE_OUTLET', VOLUME_FLOW=%.3f, COLOR='MAGENTA' /  Soyuz hose, ship end (air out)" % (-q))
        L.append("&VENT XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f, SURF_ID='HOSE_INTAKE' /" % (bi[0], bi[0], *bi[2:]))
        L.append("&VENT XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f, SURF_ID='HOSE_OUTLET' /" % (bo[1], bo[1], *bo[2:]))
    # Soyuz descent-module hatch: open in the base case; a thin plate closes it in a variant
    dmh = B.get("soyuz_dm_hatch")
    if dmh and dmh["state"] == "closed":
        xh = snap(V, 0, dmh["closed_plate_x_m"])
        L.append("&OBST XB=%.2f,%.2f,-0.60,0.60,-0.60,0.60, SURF_ID='PANEL' /  CA/BO hatch closed (thin plate)" % (xh, xh))
    # extinguisher (parametric): one-cell nozzle block + discharge vent on its aimed face
    EXT = C.get("extinguisher")
    ext_devs = []
    if EXT and EXT.get("enabled"):
        name, pos, ax, cface = ext_resolve(P, EXT["position"])
        obst, face = ext_cells(V, pos, ax)
        ag = EXT["agents"][EXT["agent"]]
        q, t0, tdur = v(EXT["flow_l_s"]) / 1000.0, v(EXT["start_s"]), v(EXT["duration_s"])
        L.append("&SPEC ID='AGENT', FORMULA='%s' /  extinguishing agent (%s)" % (ag["formula"], EXT["agent"]))
        for t, f in ((t0, 0), (t0 + 1, 1), (t0 + tdur, 1), (t0 + tdur + 1, 0)):
            L.append(f"&RAMP ID='EXT', T={t:.1f}, F={f}. /")
        L.append("&SURF ID='EXTINGUISHER', SPEC_ID(1)='AGENT', MASS_FLUX(1)=%.5f, RAMP_MF(1)='EXT', TMP_FRONT=%g, COLOR='RED' /"
                 "  %s %g L/s for %g s from t = %g s" % (q * ag["density_kg_m3"] / (dx * dx), v(EXT["temperature_c"]),
                                                       EXT["agent"], q * 1000, tdur, t0))
        L.append("&OBST XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f, SURF_ID='PANEL' /  extinguisher nozzle %s at (%.2f, %.2f, %.2f) m, aim %s%s" % (
            *obst, name, *pos, "+-"[ax[1] < 0], "xyz"[ax[0]]))
        L.append("&VENT XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f, SURF_ID='EXTINGUISHER' /" % tuple(face))
        sgn_ = 1 if P["tgk_side"] == "left" else -1
        ext_devs = [{"id": "flame_base", "xyz": [round(cface[0], 2), round(y_face - sgn_ * 0.15, 2), round(cface[2], 2)]}]
    r = max(rr for _, rr in P["core_gas_profile"]) / 1000
    L.append("&VENT XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f, SURF_ID='OPEN' /  rest of the core module (working compartment)" % (
        V["x0"], V["x0"], -r - dx, r + dx, -r - dx, r + dx))
    quantities = list(C["outputs"]["quantities"]) + (["VOLUME FRACTION:AGENT"] if ext_devs else [])
    for dev in list(C["outputs"]["devices"]) + ext_devs:
        for qty in quantities:
            tag = qty.split(":")[-1].replace(" ", "_").lower()
            spec = ""
            if qty.startswith("VOLUME FRACTION:"):
                spec = f", SPEC_ID='{qty.split(':')[1]}'"
                qty = "VOLUME FRACTION"
            L.append("&DEVC ID='%s_%s', QUANTITY='%s'%s, XYZ=%.2f,%.2f,%.2f /" % (
                dev["id"], tag, qty, spec, *dev["xyz"]))
    for s in C["outputs"]["slices"]:
        for qty in ("TEMPERATURE", "VISIBILITY", "VELOCITY"):
            L.append(f"&SLCF PB{s['axis'].upper()}={s['at']}, QUANTITY='{qty}'"
                     + (", VECTOR=.TRUE." if qty == "VELOCITY" else "") + " /")
        L.append(f"&SLCF PB{s['axis'].upper()}={s['at']}, QUANTITY='VOLUME FRACTION', SPEC_ID='O2_JET' /")
    L.append("! ---- geometry: solid cells of the voxelised gas domain (dx = %.2f m)" % dx)
    L += obst_lines(V)
    L.append("&TAIL /")
    open(path, "w").write("\n".join(L) + "\n")
    return len(L)


def write_ext_inputs(which, C0, V, P, specs=None):
    """Extinguisher inputs on top of the baseline: one per preset, or one per valid grid point.
    Invalid positions are skipped with the reason; everything goes to 4_conditions/ext_sweep.json."""
    base = apply_scenario(C0, "baseline")
    E = C0["extinguisher"]
    if specs is not None:
        pass
    elif which == "sweep":
        S = E["sweep"]
        specs = [{"name": f"u{u:+.1f}_v{v:+.1f}_w{w:+.1f}".replace(".", "p"), "uvw": [u, v, w], "aim": S.get("aim", "auto")}
                 for u in S["u_m"] for v in S["v_m"] for w in S["w_m"]]
    else:
        specs = list(P["extinguisher"]["presets"]) if which == "all" else [which]
    log = {"base": "baseline", "agent": E["agent"], "valid": [], "skipped": []}
    for spec in specs:
        name, pos, ax, _ = ext_resolve(P, spec)
        try:
            ext_cells(V, pos, ax)
        except ValueError as e:
            log["skipped"].append({"name": name, "xyz_m": np.round(pos, 3).tolist(), "reason": str(e)})
            continue
        C = copy.deepcopy(base)
        C["extinguisher"]["enabled"] = True
        C["extinguisher"]["position"] = spec
        scen = f"ext_{name}"
        write_fds(os.path.join(HERE, "4_conditions", f"kvant1_{scen}.fds"), scen, C, V, P)
        log["valid"].append({"name": name, "file": f"kvant1_{scen}.fds", "xyz_m": np.round(pos, 3).tolist(),
                             "aim": "+-"[ax[1] < 0] + "xyz"[ax[0]]})
    json.dump(log, open(os.path.join(HERE, "4_conditions", f"ext_{which}.json"), "w"), indent=1)
    print(f"extinguisher '{which}': {len(log['valid'])} inputs written, {len(log['skipped'])} positions skipped "
          f"(4_conditions/ext_{which}.json)")


def mesh_lines(V, n):
    """Split the domain along x into n MPI meshes of near-equal cell counts."""
    dx, nx = V["dx"], V["nx"]
    widths = [nx // n + (1 if k < nx % n else 0) for k in range(n)]
    out, i0 = [], 0
    for w in widths:
        out.append("&MESH IJK=%d,%d,%d, XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f /" % (
            w, V["ny"], V["nz"], V["x0"] + i0 * dx, V["x0"] + (i0 + w) * dx, V["y0"], V["y0"] + V["ny"] * dx,
            V["z0"], V["z0"] + V["nz"] * dx))
        i0 += w
    return out


def o2_mass_fraction(xo2):
    return xo2 * 32.0 / (xo2 * 32.0 + (1 - xo2) * 28.013)


# ------------------------------------------------------------------ main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="all")
    ap.add_argument("--skip-fds", action="store_true")
    ap.add_argument("--ext", default=None,
                    help="extinguisher inputs: a preset (P1..P7), 'all' presets, or 'sweep' (conditions.json "
                         "extinguisher.sweep grid); use with --scenario none to skip the standard scenarios")
    ap.add_argument("--ext-uvw", default=None,
                    help="one extinguisher input at u,v,w (m from the candle face centre; u aft, v along the jet, "
                         "w up), e.g. --ext-uvw=-0.6,0.8,0.2 (use = so a leading minus is not read as an option)")
    ap.add_argument("--aim", default="auto", help="aim for --ext-uvw: auto, jet, +x, -x, +y, -y, +z, -z")
    ap.add_argument("--ext-name", default=None, help="name for --ext-uvw (default from the numbers)")
    args = ap.parse_args()
    P, raw = load_params()
    G = geometry(P)

    # stage 2 + 3: programs, assembly, build
    prts = parts(P, G)
    if P["extinguisher"]:   # display-only bottle + nozzle at the active position of conditions.json
        Cx = json.load(open(os.path.join(HERE, "4_conditions", "conditions.json"))).get("extinguisher")
        if Cx:
            _, epos, eax, _ = ext_resolve(P, Cx["position"])
            prts["EXTINGUISHER"] = (extinguisher_program(P, epos, eax), "display",
                                    f"extinguisher at {Cx['position']} (display only; FDS nozzle is per scenario)")
    gas_progs = gas_programs(P, G)
    asm = {"format": "cad_program.assembly/1", "part": "KVANT1_TGK_SCENE",
           "title": "Mir Kvant-1 interior with TGK oxygen generator, Feb 1997 (simplified)",
           "intent": raw["frame"], "parameters": {},
           "bodies": [{"name": n, "program": pr} for n, (pr, _, _) in prts.items()]
                     + [{"name": n, "program": pr, "tool": True} for n, pr in gas_progs.items()]}
    os.makedirs(os.path.join(HERE, "2_cad"), exist_ok=True)
    os.makedirs(os.path.join(HERE, "3_assembly"), exist_ok=True)
    for f in os.listdir(os.path.join(HERE, "2_cad")):   # drop parts of an earlier version (kept in versions/)
        if os.path.splitext(f)[0] not in prts and f.endswith((".json", ".step", ".stl")):
            os.remove(os.path.join(HERE, "2_cad", f))
    for n, (pr, _, _) in prts.items():
        json.dump(pr, open(os.path.join(HERE, "2_cad", f"{n}.json"), "w"), indent=1)
    json.dump(asm, open(os.path.join(HERE, "3_assembly", "kvant1_scene.asm.json"), "w"), indent=1)

    # tool bodies are not exported by assembly.build, so build the gas programs one by one too
    from cad_program.occ import build as build_one
    shapes, record = cp_assembly.build({**asm, "bodies": [b for b in asm["bodies"] if not b.get("tool")]})
    gas_parts = {n: build_one(pr)[0] for n, pr in gas_progs.items()}
    for n in clipped_items(P):   # v3g: keep traced Soyuz items inside the Soyuz gas body
        shapes[n] = common(shapes[n], gas_parts["SOYUZ_GAS"])

    report = {"parts": {}, "checks": {}}
    scene = {"units": "m", "frame": raw["frame"], "parts": []}
    for n, shp in shapes.items():
        write_step(shp, os.path.join(HERE, "2_cad", f"{n}.step"))
        t = tris_m(shp)
        write_ascii_stl(os.path.join(HERE, "2_cad", f"{n}.stl"), t, n)
        role, note = prts[n][1], prts[n][2]
        report["parts"][n] = {"volume_m3": round(ck_occ.volume(shp) / 1e9, 4), "bbox_mm": bbox(shp),
                              "role": role, "note": note}
        scene["parts"].append({"name": n, "role": role, "tris": np.round(t.reshape(-1), 4).tolist()})
    ck_occ.write_named_step(shapes, os.path.join(HERE, "3_assembly", "kvant1_scene.step"))

    gas = fuse(fuse(gas_parts["KV_GAS"], gas_parts["CORE_GAS"]), gas_parts["SOYUZ_GAS"])
    # cutters: banks extended 30 mm past the LO ends and 50 mm past the cylinder wall, so no cut
    # face is coplanar or co-cylindrical with the gas body (those leave faces BRepMesh cannot mesh)
    if traced(P):
        gas = cut(gas, build_one(interior_program(P, grow=True))[0])
    else:
        for side, d in bank_sides(P):
            gas = cut(gas, build_one(bank_program("cut_" + side, side, d, P, P["lo_x0"] - 30,
                                                  P["lo_x1"] - P["lo_x0"] + 60, r=P["lo_r"] + 50))[0])
    for n in ("PK_AIRLOCK", "TGK_HOUSING", *(it["name"] for it in P["interior_items"])):
        gas = cut(gas, shapes[n])
    write_step(gas, os.path.join(HERE, "3_assembly", "gas_domain.step"))
    tg = tris_m(gas)
    write_ascii_stl(os.path.join(HERE, "3_assembly", "gas_domain.stl"), tg, "gas_domain")
    scene["parts"].append({"name": "GAS_DOMAIN", "role": "gas", "tris": np.round(tg.reshape(-1), 4).tolist()})

    kv_sealed = ck_occ.volume(gas_parts["KV_GAS"]) / 1e9
    eq = sum(report["parts"][n]["volume_m3"] for n in
             (("KV_INTERIOR_EQ",) if traced(P) else ("EQ_FLOOR", "EQ_CEIL", "EQ_LEFT", "EQ_RIGHT")))
    kv_free = ck_occ.volume(common(gas, gas_parts["KV_GAS"])) / 1e9   # Kvant-1 gas after every cut
    items = kv_sealed - eq - kv_free                                   # what the interior items take
    report["checks"] = {
        "kvant1_sealed_volume_m3": {"model": round(kv_sealed, 2), "published": P["kv_sealed_vol"],
                                    "source": "NASA RP-1357 p.162"},
        "kvant1_free_fraction": {"model": round(kv_free / kv_sealed, 3),
                                 "banks_only": round((kv_sealed - eq) / kv_sealed, 3),
                                 "other_solids_m3": round(items, 3),  # interior items + TGK unit + airlock dome
                                 "reference": "Mir core free/sealed 76/90 = 0.84 (TsPK)"},
        "core_section_volume_m3": {"model": round(ck_occ.volume(gas_parts["CORE_GAS"]) / 1e9, 2),
                                   "published": "PrK 7.0 (TsPK) + 1 m of RO + cone, not comparable"},
        "soyuz_om_volume_m3": {"model": round(ck_occ.volume(gas_parts["SOYUZ_GAS"]) / 1e9, 2),
                               "published": "5-6.5 habitable (connected_volumes.md)"},
        "gas_domain_volume_m3": round(ck_occ.volume(gas) / 1e9, 2),
        "soyuz_free_volume_m3": {
            "orbital_module": round(ck_occ.volume(common(gas, build_one(box_program(
                "om_cut", [5800, -1300, -1300, 9082, 1300, 1300], "OM region"))[0])) / 1e9, 2),
            "descent_module": round(ck_occ.volume(common(gas, build_one(box_program(
                "dm_cut", [9082, -1300, -1300, G["x_soy1"] + 10, 1300, 1300], "DM region"))[0])) / 1e9, 2),
            "published": "OM about 4 free (russianspaceweb) to 5 (Wikipedia) of 6 full (ROP-19); "
                         "DM 2.5 usable of 4 full (ROP-19 4 m3 CONFIRMED; 2.5 SECONDARY)"},
        "kvant1_length_mm": {"model": G["x_end"], "published": P["kv_length"]},
        "kvant1_max_outer_dia_mm": {"model": 2 * (P["lo_r"] + P["wall_t"]), "published_envelope": P["kv_max_dia"]},
        "stations_mm": G,
    }
    json.dump(report, open(os.path.join(HERE, "3_assembly", "report.json"), "w"), indent=1)
    json.dump(scene, open(os.path.join(HERE, "3_assembly", "scene.json"), "w"))
    report["checks"]["uv_grid_fallback_faces"] = FALLBACK
    print(json.dumps(report["checks"], indent=1))

    # stage 4
    if args.skip_fds:
        return
    C0 = json.load(open(os.path.join(HERE, "4_conditions", "conditions.json")))
    dx = C0["mesh"]["dx_m"]
    half = math.ceil((G["r_max"] + P["wall_t"] + 1) / 1000 / dx) * dx
    x0 = math.ceil(G["x_core0"] / 1000 / dx - 1e-9) * dx      # a cell face inside the gas: the OPEN vent must see gas
    x1 = math.ceil(G["x_soy1"] / 1000 / dx) * dx
    V = voxelise(gas, x0, x1, half, dx)
    report["checks"]["fds_tgk_unit_box_m"] = V["tgk_box"] = force_solid_box(V, report["parts"]["TGK_HOUSING"]["bbox_mm"])
    report["checks"]["fds_interior_item_boxes_m"] = V["item_boxes"] = {
        it["name"]: force_solid_box(V, it["box"]) for it in P["interior_items"] if "box" in it}
    # v3g: one connected gas region. Fluid cells that share no face with the main region (sealed
    # behind traced furniture or forced boxes) would be dead pockets FDS still solves; make them solid.
    from scipy import ndimage as nd
    lab, n_lab = nd.label(V["fluid"])
    main_lab = np.bincount(lab[:, :, 0].ravel())[1:].argmax() + 1   # region touching the OPEN core boundary
    pockets = V["fluid"] & (lab != main_lab)
    report["checks"]["fds_sealed_pockets_filled"] = {"cells": int(pockets.sum()), "regions": int(n_lab - 1),
                                                     "volume_m3": round(float(pockets.sum()) * dx ** 3, 3)}
    V["fluid"][pockets] = False
    xc = V["x0"] + (np.arange(V["nx"]) + 0.5) * dx
    for key, (xa, xb) in {"fds_soyuz_om_gas_m3": (5.8, 9.082), "fds_soyuz_dm_gas_m3": (9.082, 99.0)}.items():
        sel = (xc > xa) & (xc <= xb)
        report["checks"][key] = round(float(V["fluid"][:, :, sel].sum()) * dx ** 3, 2)
    print("pockets filled:", report["checks"]["fds_sealed_pockets_filled"],
          "Soyuz OM/DM voxel gas:", report["checks"]["fds_soyuz_om_gas_m3"], report["checks"]["fds_soyuz_dm_gas_m3"])
    vol = V["fluid"].sum() * dx ** 3
    print(f"voxel gas volume {vol:.2f} m3 vs B-rep {report['checks']['gas_domain_volume_m3']} m3; "
          f"mesh {V['nx']}x{V['ny']}x{V['nz']}")
    sgn = 1 if P["tgk_side"] == "left" else -1
    fy, fi, fk = fire_cell(V, sgn)
    V["candle_gas_cell"] = (fk, int(round((fy - V["y0"]) / dx)) - (1 if sgn > 0 else 0), fi)
    names = [] if args.scenario == "none" else list(C0["scenarios"]) if args.scenario == "all" else [args.scenario]
    for s in names:
        n = write_fds(os.path.join(HERE, "4_conditions", f"kvant1_{s}.fds"), s, apply_scenario(C0, s), V, P)
        print(f"wrote 4_conditions/kvant1_{s}.fds ({n} lines)")
    if args.ext and P["extinguisher"]:
        write_ext_inputs(args.ext, C0, V, P)
    if args.ext_uvw and P["extinguisher"]:
        u, v_, w = (float(t) for t in args.ext_uvw.split(","))
        nm = args.ext_name or f"u{u:+.2f}_v{v_:+.2f}_w{w:+.2f}".replace(".", "p")
        write_ext_inputs("custom", C0, V, P, specs=[{"name": nm, "uvw": [u, v_, w], "aim": args.aim}])
    report["checks"]["fds_voxel_gas_volume_m3"] = round(float(vol), 2)
    # grid + gas mask for the 3D flow post-processing (postprocess_flow.py)
    np.savez_compressed(os.path.join(HERE, "4_conditions", "fds_grid.npz"), fluid=V["fluid"],
                        origin=np.array([V["x0"], V["y0"], V["z0"]]), dx=V["dx"],
                        mesh_nx=np.array([int(l.split("IJK=")[1].split(",")[0]) for l in mesh_lines(V, C0["mesh"].get("n_mpi", 1))]))
    report["checks"]["fds_mesh"] = [V["nx"], V["ny"], V["nz"]]
    json.dump(report, open(os.path.join(HERE, "3_assembly", "report.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
