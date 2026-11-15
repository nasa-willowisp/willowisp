#!/usr/bin/env python3
"""Stage 4: gas domain + conditions.json -> FDS input files, one per scenario.

    python simulation/mir/simulation/make_inputs.py
    python simulation/mir/simulation/make_inputs.py --reuse-grid   # no CadQuery: reuse inputs/fds_grid.npz

Reads  geometry/cad/gas_domain.step, geometry/cad/report.json, geometry/parts.json,
       simulation/conditions.json (BC / IC / fire source / scenarios / sweeps, every value tagged)
Writes simulation/inputs/kvant1_<scenario>.fds   FDS 6.11 input (geometry as voxelised &OBST)
       simulation/inputs/fds_grid.npz            the voxel grid, used by analysis/flow3d.py

The gas domain is voxelised on a uniform grid (conditions.json mesh.dx_m); every cell whose
centre is outside the gas is an &OBST. Fire source, fan duct and open boundary are placed on
cell faces found by walking the grid, so they always sit on a solid face.

Extinguisher runs (scenarios with extinguisher.enabled, the ext_* sweep): local extinction on,
a finer mesh slab around the fire (extinguisher.fire_zone_mesh), and an agent nozzle at one of
the positions P1-P6. --reuse-grid skips the voxelisation (the grid only changes with the CAD).

Goal A cases (goal_a_conditions / write_goal_a, CLI --goal-a): one run from a normalised setup dict
(see rag/goal_a.py): continuous discharge from ignition + start_s to T_END, any catalog agent, numeric flow_l_s, a preset
nozzle (P1-P6) or an explicit xyz + aim, fan on/off, core hatch closed (sealed Kvant-1 with a small
leak), and a velocity device at the flame base. The ext_* scenarios and their burst discharge are
unchanged.

    python simulation/mir/simulation/make_inputs.py --goal-a '{"nozzle": {"spot": "P5"}, ...}' --out case.fds

TODO / doubts (Goal A):
  - The explicit nozzle body and vent are placed on the local grid (0.1 m inside the fire-zone slab,
    0.2 m outside); a body that straddles the x = 1.8 / 3.8 mesh boundary is not special-cased.
  - Hatch closed: &ZONE LEAK_AREA 0.001 m2 is ESTIMATED and not run through FDS here; check that the
    pressure zone is recognised (the OPEN vent stays on the core side, outside the sealed zone).
  - The fan duct vent sits on the bulkhead at x = 0; with the hatch closed the fan is simply off.
  - A flow above what the nozzle cell can pass is not limited; the mass flux is flow / vent area.
"""
import copy
import json
import math
import os
import sys

import numpy as np

from scenarios import agent_mass_flow, apply_scenario, load, normalise_inputs, value

HERE = os.path.dirname(os.path.abspath(__file__))
MIR = os.path.dirname(HERE)
CAD = os.path.join(MIR, "geometry", "cad")
INPUTS = os.path.join(HERE, "inputs")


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


def fire_cell(V, xj, zj, sgn):
    """Gas-side face of the TGK unit nearest (xj, zj): walk from the aisle toward the wall in each
    nearby (x, z) column and keep the first column whose wall-ward neighbour is the unit."""
    F, dx = V["fluid"], V["dx"]
    k0, j0, i0 = cell_index(V, (xj, 0.0, zj))
    best = None
    for di in (0, -1, 1):
        for dk in (0, -1, 1):
            i, k, j = i0 + di, k0 + dk, j0
            while 0 < j < V["ny"] - 1 and F[k, j + sgn, i]:
                j += sgn
            face = V["y0"] + (j + (1 if sgn > 0 else 0)) * dx
            if best is None or sgn * face < sgn * best[0]:
                best = (face, i, k)
    return best


def snap(V, axis, v):
    o = (V["x0"], V["y0"], V["z0"])[axis]
    return o + round((v - o) / V["dx"]) * V["dx"]


def nozzle(V, P, E):
    """Agent outlet for extinguisher position E['position']: (vent XBs, bracket OBST XBs, outward axis).

    All positions are set relative to the TGK unit's cells (V['tgk_box']) and the faces found by
    walking the screening grid, so they follow the unit when it moves. f is the nozzle cell size."""
    pos = E["positions"][E["position"]]
    f = value(E["nozzle_cell_m"])
    x0, x1, y0, y1, z0, z1 = V["tgk_box"]
    sgn = 1 if P["tgk_side"] == "left" else -1
    y_face = y0 if sgn > 0 else y1                           # room-facing side of the unit
    out = -sgn                                               # +/-1: from the unit into the room along y
    # the panel face behind the unit (the unit's box reaches into the panel, so walk to it beside the unit)
    y_wall = face_toward(V, (x0 - V["dx"] / 2, y_face - out * V["dx"] / 2, z0 + V["dx"] / 2), 1, -out)
    yspan = lambda a, b: (min(a, b), max(a, b))              # noqa: E731
    kind = pos["kind"]
    if kind == "ring":
        xa, xb, za, zb = x0 - f, x1 + f, z0 - f, z1 + f
        rects = [(xa, x0, za, zb), (x1, xb, za, zb), (x0, x1, za, z0), (x0, x1, z1, zb)]
        return [(a, b, y_wall, y_wall, c, d) for a, b, c, d in rects], [], "y"
    if kind == "bracket":
        g = pos["gap_m"]
        tip = yspan(y_face, y_face + out * f)
        if pos["dir"] == "+x":
            xn, ob = x0 - g, (x0 - g - f, x0 - g)
        else:
            xn, ob = x1 + g, (x1 + g, x1 + g + f)
        return ([(xn, xn, *tip, z0, z0 + f)],
                [(*ob, *yspan(y_face + out * f, y_wall), z0, z0 + f)], "x")
    if kind == "face" and pos["dir"] == "+z":
        yc = y_face + out * 1.5 * f
        zf = face_toward(V, (x0 + f / 2, yc, z0 + f / 2), 2, -1)
        return [(x0, x0 + f, *yspan(y_face + out * f, y_face + out * 2 * f), zf, zf)], [], "z"
    if kind == "face" and pos["dir"] in ("+y", "-y"):
        yf = face_toward(V, (x0 + f / 2, 0.0, z0 + f / 2), 1, out)
        return [(x0, x0 + f, yf, yf, z0, z0 + f)], [], "y"
    if kind == "fan":
        dx = V["dx"]
        zf = snap(V, 2, P["fan_z"] / 1000 - dx / 2)
        h = max(dx, round(P["fan_size"] / 2000 / dx) * dx)
        ya, za = h, zf                                       # the cell beside the fan duct, same bulkhead
        xf = face_toward(V, (P["fan_x"] / 1000 + 1.5 * dx, ya + dx / 2, za + dx / 2), 0, -1)
        return [(xf, xf, ya, ya + dx, za, za + dx)], [], "x"
    raise ValueError(f"unknown nozzle position {pos}")


def write_fds(path, scenario, C, V, P):
    v = value
    IC, B, S = C["initial_conditions"], C["boundaries"], C["fire_source"]
    E = C.get("extinguisher", {})
    ext = bool(E.get("enabled"))
    T = S["timing"]
    dx = V["dx"]
    t_ign, ramp, burn = v(T["fan_spinup_s"]), v(T["ramp_s"]), v(T["burn_s"])
    reac = "&REAC FUEL='%s', SOOT_YIELD=%g, CO_YIELD=%g" % (
        v(S["flame"]["fuel_surrogate"]), v(S["flame"]["soot_yield"]), v(S["flame"]["co_yield"]))
    # fire source: one vent cell on the room-facing end of the TGK unit (the gas side is -sgn in y)
    sgn = 1 if P["tgk_side"] == "left" else -1
    xj, zj = P["tgk_x"] / 1000, P["tgk_z"] / 1000
    y_face, i_v, k_v = fire_cell(V, xj, zj, sgn)
    xa, za = V["x0"] + i_v * dx, V["z0"] + k_v * dx
    if ext:
        X = E["extinction"]
        reac += ", CRITICAL_FLAME_TEMPERATURE=%g" % v(X["critical_flame_temperature_c"])
        # without an AIT, FDS re-ignites extinguished fuel wherever it meets O2; the hot candle jet
        # (above the AIT) is the pilot
        reac += ", AUTO_IGNITION_TEMPERATURE=%g" % v(X["auto_ignition_temperature_c"])
    if ext:
        Z = E["fire_zone_mesh"]
        meshes = mesh_lines_zone(V, Z["x0_m"], Z["x1_m"], v(Z["dx_m"]))
    else:
        meshes = mesh_lines(V, C["mesh"].get("n_mpi", 1))
    L = [f"&HEAD CHID='kvant1_{scenario}', TITLE='Kvant-1 TGK fire 1997, scenario {scenario} (generated by make_inputs.py)' /",
         *meshes,
         "&DUMP NFRAMES=%d, DT_PL3D=%g, PLOT3D_QUANTITY(1:5)='TEMPERATURE','U-VELOCITY','V-VELOCITY','W-VELOCITY','VISIBILITY' /" % (
             C["mesh"].get("nframes", 450), C["mesh"].get("dt_plot3d_s", 20)),
         f"&TIME T_END={v(T['t_end_s'])} /",
         "&MISC GVEC=%g,%g,%g, TMPA=%g, P_INF=%g, Y_O2_INFTY=%.4f /" % (
             *v(IC["gravity_m_s2"]), v(IC["temperature_c"]), v(IC["pressure_pa"]),
             o2_mass_fraction(v(IC["o2_volume_fraction"]))),
         reac + " /  fuel surrogate (real fuel unknown)",
         "&SPEC ID='O2_JET', FORMULA='O2' /  tracer for the candle's O2 (does not feed the burner; ambient O2 is in lumped AIR)",
         "&SURF ID='PANEL', DEFAULT=.TRUE., COLOR='GRAY 80' /  adiabatic inert panels"]
    if ext and E.get("agent"):
        ag = E["agents"][E["agent"]]
        if ag.get("fds_declare"):   # a primitive species outside FDS's default simple chemistry (He, Ar, SF6)
            L.append(ag["fds_declare"] + "  primitive species for the agent")
        L.append(ag["fds_spec"] + f"  extinguishing agent: {E['agent']}")
    # the fire vent releases the fuel surrogate (sized to the HRR) and the candle's O2 together
    area = dx * dx
    o2_rate = v(S["o2_jet"]["o2_total_kg"]) / burn
    fuel_rate = v(S["flame"]["hrr_kw"]) / v(S["flame"]["heat_of_combustion_kj_kg"])
    if ext:
        L.append("&COMB EXTINCTION_MODEL='EXTINCTION 2' /  local extinction on: critical flame temperature on the "
                 "REAC line, calibrated to the FLEX N2 limit")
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
    r = max(rr for _, rr in P["core_gas_profile"]) / 1000
    L.append("&VENT XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f, SURF_ID='OPEN' /  rest of the core module (working compartment)" % (
        V["x0"], V["x0"], -r - dx, r + dx, -r - dx, r + dx))
    agent = ext and E.get("agent")
    if agent:
        D = E["discharge"]
        t0, dur, rr = v(D["start_s"]), v(D["duration_s"]), v(D["ramp_s"])
        X = E.get("explicit_nozzle")
        if X:
            vents, brackets = explicit_nozzle(V, E, X["xyz"], X["aim"])
            label = "explicit nozzle (%g,%g,%g) aim %s" % (*X["xyz"], X["aim"])
        else:
            vents, brackets, _ = nozzle(V, P, E)
            pos = E["positions"][E["position"]]
            label = "%s %s (%s)" % (E["position"], pos["label"], pos["dir"])
        area = sum(vent_area(xb) for xb in vents)
        mdot = agent_mass_flow(C)
        cont = bool(E.get("continuous"))
        if cont:
            # Goal A: on from ignition + start_after_ignition_s to the end of the run (unlimited supply, no stop)
            t_end = v(T["t_end_s"])
            t0 = t_ign + v(D["start_after_ignition_s"])
            for t, f in ((t0, 0), (t0 + rr, 1), (t_end, 1)):
                L.append(f"&RAMP ID='AGENT', T={t:.1f}, F={f}. /")
            dur = t_end - t0
            note = ", continuous from %g s (ignition + %g s)" % (t0, t0 - t_ign)
        else:
            for t, f in ((t0, 0), (t0 + rr, 1), (t0 + dur, 1), (t0 + dur + rr, 0)):
                L.append(f"&RAMP ID='AGENT', T={t:.1f}, F={f}. /")
            note = " for %g s" % dur
        L.append("&SURF ID='AGENT', SPEC_ID(1)='AGENT', MASS_FLUX(1)=%.5f, RAMP_MF(1)='AGENT', TMP_FRONT=%g, COLOR='CYAN' /"
                 "  %s %s: %.1f g/s over %.3f m2%s (%.0f g)" % (
                     mdot / area, v(D["temperature_c"]), E["agent"], E["flow"], mdot * 1000, area, note, mdot * 1000 * dur))
        if cont:
            L.append("! agent mass used = flow x time: %.5f kg/s x %g s = %.3f kg" % (mdot, dur, mdot * dur))
        for xb in brackets:
            L.append("&OBST XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f, SURF_ID='PANEL' /  nozzle bracket" % xb)
        for xb in vents:
            L.append("&VENT XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f, SURF_ID='AGENT' /  %s" % (*xb, label))
    devices = [(dev, C["outputs"]["quantities"]) for dev in C["outputs"]["devices"]]
    if ext:
        q_extra = [q for q in E["probe_quantities"] if agent or ":AGENT" not in q]
        devices += [(dev, q_extra) for dev in E["probes"]]
        crew_q = [q for q in E["crew_quantities"] if agent or ":AGENT" not in q]
        devices += [(dev, crew_q) for dev in C["outputs"]["devices"] if dev["id"] in E["crew_probes"]]
    for dev, quantities in devices:
        for qty in quantities:
            tag = qty.split(":")[-1].replace(" ", "_").lower()
            spec = ""
            if qty.startswith("VOLUME FRACTION:"):
                spec = f", SPEC_ID='{qty.split(':')[1]}'"
                qty = "VOLUME FRACTION"
            L.append("&DEVC ID='%s_%s', QUANTITY='%s'%s, XYZ=%.2f,%.2f,%.2f /" % (
                dev["id"], tag, qty, spec, *dev["xyz"]))
    if E.get("goal_a"):
        fb = next(p for p in E["probes"] if p["id"] == "flame_base")
        L.append("&DEVC ID='flame_base_velocity', QUANTITY='VELOCITY', XYZ=%.2f,%.2f,%.2f /  jet speed at the flame, m/s" % tuple(fb["xyz"]))
    for s in (C["outputs"]["slices"] if C["outputs"].get("write_slices", True) else []):
        for qty in ("TEMPERATURE", "VISIBILITY", "VELOCITY"):
            L.append(f"&SLCF PB{s['axis'].upper()}={s['at']}, QUANTITY='{qty}'"
                     + (", VECTOR=.TRUE." if qty == "VELOCITY" else "") + " /")
        L.append(f"&SLCF PB{s['axis'].upper()}={s['at']}, QUANTITY='VOLUME FRACTION', SPEC_ID='O2_JET' /")
        if agent:
            L.append(f"&SLCF PB{s['axis'].upper()}={s['at']}, QUANTITY='VOLUME FRACTION', SPEC_ID='AGENT' /")
    if E.get("hatch_closed"):
        L.append("! core hatch closed: the hatch throat slab is solid, the Kvant-1 side is a sealed pressure zone")
        L += hatch_obst_lines(V)
        L.append("&ZONE ID='KVANT', XYZ=3.0,0.0,0.0, LEAK_AREA(0)=0.001 /  sealed module, small leak to ambient so "
                 "pressure stays bounded, ESTIMATED")
    L.append("! ---- geometry: solid cells of the voxelised gas domain (dx = %.2f m)" % dx)
    L += obst_lines(V)
    L.append("&TAIL /")
    open(path, "w").write("\n".join(L) + "\n")
    return len(L)


HATCH_X = (-0.2, 0.0)       # the core-module hatch throat: gas cells with centres at x = -0.1


def hatch_obst_lines(V):
    """&OBST lines that close the hatch throat slab (the open cells of the slab at x in [-0.2, 0])."""
    dx = V["dx"]
    i0 = round((HATCH_X[0] - V["x0"]) / dx)
    i1 = round((HATCH_X[1] - V["x0"]) / dx)
    W = dict(V, fluid=np.ones_like(V["fluid"]))     # obst_lines emits the non-fluid cells: the slab's gas cells
    W["fluid"][:, :, i0:i1] = ~V["fluid"][:, :, i0:i1]
    return [ln + "  core hatch closed" for ln in obst_lines(W)]


def local_dx(V, E, x):
    """Cell size at x: the fire-zone dx inside the fire-zone slab, else the screening dx."""
    Z = E["fire_zone_mesh"]
    return value(Z["dx_m"]) if Z["x0_m"] <= x < Z["x1_m"] else V["dx"]


def explicit_nozzle(V, E, xyz, aim):
    """One-cell nozzle at xyz aiming along aim ('+x'...'-z'): (vent XBs, body OBST XBs).

    The point is snapped to the local grid: the cell containing it across the aim axis, the nearest
    grid line along it. The body cell sits behind that line, the vent is on its face pointing at aim."""
    axis, sgn = "xyz".index(aim[1]), 1 if aim[0] == "+" else -1
    f = local_dx(V, E, xyz[0])
    o = (V["x0"], V["y0"], V["z0"])
    lo, hi = [0.0] * 3, [0.0] * 3
    for a in range(3):
        if a == axis:
            plane = o[a] + round((xyz[a] - o[a]) / f) * f
            lo[a], hi[a] = (plane - f, plane) if sgn > 0 else (plane, plane + f)
        else:
            lo[a] = o[a] + math.floor((xyz[a] - o[a]) / f + 1e-9) * f
            hi[a] = lo[a] + f
    plane = hi[axis] if sgn > 0 else lo[axis]
    front = [(lo[a] + hi[a]) / 2 for a in range(3)]
    front[axis] = plane + sgn * V["dx"] / 2
    k, j, i = cell_index(V, front)
    if not (0 <= i < V["nx"] and 0 <= j < V["ny"] and 0 <= k < V["nz"]) or not V["fluid"][k, j, i]:
        raise ValueError(f"explicit nozzle {xyz} aim {aim}: the cell in front of the vent is not gas")
    vent = [(lo[a], hi[a]) for a in range(3)]
    vent[axis] = (plane, plane)
    flat = lambda r: tuple(c for ab in r for c in ab)      # noqa: E731
    return [flat(vent)], [flat(list(zip(lo, hi)))]


def goal_a_conditions(C0, setup):
    """Conditions for one Goal A run: extinguisher enabled, extinction on, fire-zone mesh, t_end 360 s
    (the ext_* sweep base), then the setup applied on top. C0 is scenarios.load()."""
    C = copy.deepcopy(C0)
    for dotted, val in C["sweeps"]["base_changes"].items():
        node = C
        keys = dotted.split(".")
        for k in keys[:-1]:
            node = node[k]
        tgt = node[keys[-1]]
        if isinstance(tgt, dict) and "value" in tgt:
            tgt["value"] = val
        else:
            node[keys[-1]] = val
    E = C["extinguisher"]
    E["goal_a"] = True
    mode = setup.get("mode", "discharge")
    closed = setup.get("hatch") == "closed" or mode == "hatch_closed"
    if closed:
        E["hatch_closed"] = True
    if closed or not setup.get("fan_on", True) or mode == "fan_off":
        C["boundaries"]["cabin_fan"]["volume_flow_m3_s"] = 0.0
    nz, agent, flow = setup.get("nozzle"), setup.get("agent"), setup.get("flow_l_s")
    if mode == "none" or not (nz and agent and flow):
        E["position"] = E["agent"] = E["flow"] = None
        return C
    # consistency: the setup must pass the same checks as raw card edits
    edits = {"mode": mode, "agent": agent, "flow_l_s": flow, "nozzle": {k: nz[k] for k in ("spot", "xyz", "aim") if nz.get(k)}}
    if setup.get("start_s") is not None:
        edits["start_s"] = setup["start_s"]
    normalise_inputs(C, edits)
    E["agent"], E["flow_l_s"], E["continuous"] = agent, float(flow), True
    E["flow"] = "%g L/s" % float(flow)
    if setup.get("start_s") is not None:
        E["discharge"]["start_after_ignition_s"]["value"] = float(setup["start_s"])
    spot, xyz, aim = nz.get("spot"), nz.get("xyz"), nz.get("aim")
    if spot:
        E["position"] = spot
        if xyz is None and (aim is None or aim == E["positions"][spot]["dir"]):
            return C
    if xyz is None:                              # preset with a different aim: aim from the preset's own outlet
        E["explicit_nozzle"] = {"xyz": None, "aim": aim, "preset": spot}
    else:
        E["explicit_nozzle"] = {"xyz": [float(c) for c in xyz], "aim": aim or "+x"}
    return C


def write_goal_a(path, name, setup, C0, V, P):
    """Write one Goal A case. For a preset with another aim the preset outlet's centre is the point."""
    C = goal_a_conditions(C0, setup)
    X = C["extinguisher"].get("explicit_nozzle")
    if X and X["xyz"] is None:
        vents, _, _ = nozzle(V, P, C["extinguisher"] | {"position": X["preset"]})
        b = np.array(vents, dtype=float)
        X["xyz"] = [float((b[:, 2 * a].min() + b[:, 2 * a + 1].max()) / 2) for a in range(3)]
    return write_fds(path, name, C, V, P)


def vent_area(xb):
    """Area of a planar XB box (one extent is zero)."""
    ext = sorted(abs(xb[2 * a + 1] - xb[2 * a]) for a in range(3))
    return ext[1] * ext[2]


def mesh_lines_zone(V, xa, xb, dxf):
    """Screening grid outside [xa, xb], a finer slab (dxf, all of y and z) inside it.

    Mesh order and MPI_PROCESS: forward and aft coarse meshes share process 0, the fine slab is
    process 1 (about 28k and 39k cells at dx 0.2 / 0.1). analysis/flow3d.py places meshes by XB."""
    dx = V["dx"]
    r = round(dx / dxf)
    if abs(r * dxf - dx) > 1e-9:
        raise ValueError(f"fire-zone dx {dxf} must divide the screening dx {dx}")
    ia, ib = round((xa - V["x0"]) / dx), round((xb - V["x0"]) / dx)
    if abs(V["x0"] + ia * dx - xa) > 1e-9 or abs(V["x0"] + ib * dx - xb) > 1e-9 or not 0 < ia < ib < V["nx"]:
        raise ValueError(f"fire zone {xa}-{xb} m is not on the screening grid")
    yz = (V["y0"], V["y0"] + V["ny"] * dx, V["z0"], V["z0"] + V["nz"] * dx)
    fmt = "&MESH ID='%s', IJK=%d,%d,%d, XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f, MPI_PROCESS=%d /"
    return [fmt % ("FWD", ia, V["ny"], V["nz"], V["x0"], xa, *yz, 0),
            fmt % ("AFT", V["nx"] - ib, V["ny"], V["nz"], xb, V["x0"] + V["nx"] * dx, *yz, 0),
            fmt % ("FIRE_ZONE", (ib - ia) * r, V["ny"] * r, V["nz"] * r, xa, xb, *yz, 1)]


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




def load_grid(path, dx):
    g = np.load(path)
    if abs(float(g["dx"]) - dx) > 1e-9:
        sys.exit(f"{path} has dx {float(g['dx'])} m, conditions.json mesh.dx_m is {dx}: rerun without --reuse-grid")
    F = g["fluid"].copy()
    nz, ny, nx = F.shape
    x0, y0, z0 = (round(float(c), 6) for c in g["origin"])
    return dict(fluid=F, nx=nx, ny=ny, nz=nz, x0=x0, y0=y0, z0=z0, dx=dx)


def load_context():
    """(C0, V, P) from the stored grid: no CadQuery needed."""
    raw = json.load(open(os.path.join(MIR, "geometry", "parts.json")))
    P = {k: v["value"] for k, v in raw["parameters"].items()}
    report = json.load(open(os.path.join(CAD, "report.json")))
    C0 = load(os.path.join(HERE, "conditions.json"))
    V = load_grid(os.path.join(INPUTS, "fds_grid.npz"), C0["mesh"]["dx_m"])
    V["tgk_box"] = force_solid_box(V, report["parts"]["TGK_HOUSING"]["bbox_mm"])
    return C0, V, P


def main():
    if "--goal-a" in sys.argv[1:]:
        a = sys.argv[1:]
        setup = json.loads(a[a.index("--goal-a") + 1])
        out = a[a.index("--out") + 1] if "--out" in a else "goal_a.fds"
        C0, V, P = load_context()
        n = write_goal_a(out, os.path.splitext(os.path.basename(out))[0], setup, C0, V, P)
        print(f"{out} ({n} lines)")
        return
    reuse = "--reuse-grid" in sys.argv[1:]
    raw = json.load(open(os.path.join(MIR, "geometry", "parts.json")))
    P = {k: v["value"] for k, v in raw["parameters"].items()}
    report = json.load(open(os.path.join(CAD, "report.json")))
    C0 = load(os.path.join(HERE, "conditions.json"))
    dx = C0["mesh"]["dx_m"]
    grid_path = os.path.join(INPUTS, "fds_grid.npz")
    if reuse:
        V = load_grid(grid_path, dx)
    else:
        import cadquery as cq
        gas = cq.importers.importStep(os.path.join(CAD, "gas_domain.step")).val().wrapped
        r_max = max(r for _, r in P["kv_gas_profile"] + P["core_gas_profile"] + P["soyuz_gas_profile"])
        half = math.ceil((r_max + P["wall_t"] + 1) / 1000 / dx) * dx
        x0 = math.ceil(P["core_gas_profile"][0][0] / 1000 / dx - 1e-9) * dx   # a cell face inside the gas: the OPEN vent must see gas
        x1 = math.ceil(P["soyuz_gas_profile"][-1][0] / 1000 / dx) * dx
        V = voxelise(gas, x0, x1, half, dx)
    V["tgk_box"] = force_solid_box(V, report["parts"]["TGK_HOUSING"]["bbox_mm"])   # idempotent on a reused grid
    os.makedirs(INPUTS, exist_ok=True)
    if not reuse:
        np.savez_compressed(grid_path, fluid=V["fluid"],
                            origin=np.array([V["x0"], V["y0"], V["z0"]]), dx=V["dx"])
    vol = V["fluid"].sum() * dx ** 3
    print(f"voxel gas volume {vol:.2f} m3 (exact {report['checks']['gas_domain_volume_m3']} m3), "
          f"grid {V['nx']}x{V['ny']}x{V['nz']}, dx {dx} m{' (reused)' if reuse else ''}")
    for s in C0["scenarios"]:
        n = write_fds(os.path.join(INPUTS, f"kvant1_{s}.fds"), s, apply_scenario(C0, s), V, P)
        print(f"  inputs/kvant1_{s}.fds ({n} lines)")
    for f in sorted(os.listdir(INPUTS)):               # sweep runs that are no longer in conditions.json
        if f.startswith("kvant1_ext_") and f.endswith(".fds") and f[len("kvant1_"):-4] not in C0["scenarios"]:
            os.remove(os.path.join(INPUTS, f))
            print(f"  removed stale inputs/{f}")


if __name__ == "__main__":
    main()
