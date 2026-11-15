#!/usr/bin/env python3
"""Stage 4: gas domain + conditions.json -> FDS input files, one per scenario (lunar habitat rack fire).

    python simulation/moon/simulation/make_inputs.py
    python simulation/moon/simulation/make_inputs.py --reuse-grid   # no CadQuery: reuse inputs/fds_grid.npz

Reads  geometry/cad/gas_domain.step, geometry/parts.json,
       simulation/conditions.json (BC / IC / fire source / scenarios, every value tagged)
Writes simulation/inputs/moon_<scenario>.fds   FDS 6.11 input (geometry as voxelised &OBST)
       simulation/inputs/fds_grid.npz          the voxel grid, used by analysis/flow3d.py

Same approach as simulation/mir/simulation/make_inputs.py: the gas domain is voxelised on a uniform
grid, every cell whose centre is outside the gas is an &OBST, and the fire, the HVAC vents and the
relief vent are placed on cell faces found by walking the grid, so they always sit on a solid face.
The domain box edges are FDS solid walls: the cabin is closed. A small relief vent (OPEN) keeps the
adiabatic, sealed cabin from an unphysical pressure rise; scenario `sealed` turns it off.
"""
import json
import math
import os
import sys

import numpy as np

from scenarios import apply_scenario, load, value

HERE = os.path.dirname(os.path.abspath(__file__))
MOON = os.path.dirname(HERE)
CAD = os.path.join(MOON, "geometry", "cad")
INPUTS = os.path.join(HERE, "inputs")


def voxelise(gas, x0, x1, y0, y1, z0, z1, dx):
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN
    nx, ny, nz = round((x1 - x0) / dx), round((y1 - y0) / dx), round((z1 - z0) / dx)
    clf = BRepClass3d_SolidClassifier(gas)
    jit = (0.0011, 0.0013, 0.0017)   # m; keeps cell centres off faces that sit on the grid
    fluid = np.zeros((nz, ny, nx), dtype=bool)
    for k in range(nz):
        for j in range(ny):
            for i in range(nx):
                p = gp_Pnt(1000 * (x0 + (i + .5) * dx + jit[0]), 1000 * (y0 + (j + .5) * dx + jit[1]),
                           1000 * (z0 + (k + .5) * dx + jit[2]))
                clf.Perform(p, 1e-3)
                fluid[k, j, i] = clf.State() == TopAbs_IN
    return dict(fluid=fluid, nx=nx, ny=ny, nz=nz, x0=x0, y0=y0, z0=z0, dx=dx)


def cell_index(V, p):
    return (int((p[2] - V["z0"]) // V["dx"]), int((p[1] - V["y0"]) // V["dx"]), int((p[0] - V["x0"]) // V["dx"]))


def face_toward(V, start_xyz, axis, step):
    """Walk from a gas cell along axis (0=x,1=y,2=z) by step (+1/-1) until the next cell is solid;
    return (world coordinate of that face, [lo, hi] of the start cell on the other two axes' grid)."""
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


def cell_lo(V, axis, v):
    o = (V["x0"], V["y0"], V["z0"])[axis]
    return o + ((v - o) // V["dx"]) * V["dx"]


def wall_vent_xb(V, start, axis, step):
    """XB (face on `axis`, one cell on the other two) of the solid face reached from `start`."""
    f = face_toward(V, start, axis, step)
    dx = V["dx"]
    lo = [cell_lo(V, a, start[a]) for a in range(3)]
    xb = []
    for a in range(3):
        xb += [f, f] if a == axis else [lo[a], lo[a] + dx]
    return xb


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


def o2_mass_fraction(xo2):
    return xo2 * 32.0 / (xo2 * 32.0 + (1 - xo2) * 28.013)


def write_fds(path, scenario, C, V, P, chid=None):
    v = value
    V = dict(V, fluid=V["fluid"].copy())   # this scenario may open a relief duct
    IC, B, S = C["initial_conditions"], C["boundaries"], C["fire_source"]
    T, fl = S["timing"], S["flame"]
    dx = V["dx"]
    t_ign, ramp, burn = v(T["fan_spinup_s"]), v(T["ramp_s"]), v(T["burn_s"])
    L = [f"&HEAD CHID='{chid or 'moon_' + scenario}', TITLE='Lunar habitat rack fire, scenario {scenario} (generated by make_inputs.py)' /",
         "&MESH IJK=%d,%d,%d, XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f /" % (
             V["nx"], V["ny"], V["nz"], V["x0"], V["x0"] + V["nx"] * dx, V["y0"], V["y0"] + V["ny"] * dx,
             V["z0"], V["z0"] + V["nz"] * dx),
         "&DUMP NFRAMES=%d, DT_DEVC=%g, DT_PL3D=%g, PLOT3D_QUANTITY(1:5)='TEMPERATURE','U-VELOCITY','V-VELOCITY','W-VELOCITY','VISIBILITY' /" % (
             C["mesh"].get("nframes", 300), C["mesh"].get("dt_devc_s", 2), C["mesh"].get("dt_plot3d_s", 20)),
         f"&TIME T_END={v(T['t_end_s'])} /",
         "&MISC GVEC=%g,%g,%g, TMPA=%g, P_INF=%g, Y_O2_INFTY=%.4f /" % (
             *v(IC["gravity_m_s2"]), v(IC["temperature_c"]), v(IC["pressure_pa"]), o2_mass_fraction(v(IC["o2_volume_fraction"]))),
         "&REAC FUEL='%s', SOOT_YIELD=%g, CO_YIELD=%g /  fuel surrogate (battery/cable fuel not modelled)" % (
             v(fl["fuel_surrogate"]), v(fl["soot_yield"]), v(fl["co_yield"])),
         "&COMB SUPPRESSION=.FALSE. /  no local extinction",
         "&SURF ID='PANEL', DEFAULT=.TRUE., COLOR='GRAY 80' /  adiabatic inert panels"]
    for t, f in ((t_ign, 0), (t_ign + ramp, 1), (t_ign + burn, 1), (t_ign + burn + ramp, 0)):
        L.append(f"&RAMP ID='FIRE', T={t:.1f}, F={f}. /")
    fuel_rate = v(fl["hrr_kw"]) / v(fl["heat_of_combustion_kj_kg"])
    L.append("&SURF ID='BURNER', SPEC_ID(1)='%s', MASS_FLUX(1)=%.5f, RAMP_MF(1)='FIRE', TMP_FRONT=%g, COLOR='RED' /  %g kW over %g s" % (
        v(fl["fuel_surrogate"]), fuel_rate / (dx * dx), v(IC["temperature_c"]), v(fl["hrr_kw"]), burn))
    # fire: one cell on the room-facing face of the battery rack (walk -y toward the rack at 270 deg)
    fa = math.radians(P["fire_rack_angle_deg"])
    fx, fy = math.cos(fa), math.sin(fa)
    if abs(fy) < 0.9:
        raise SystemExit("fire placement assumes the battery rack faces +/-y (fire_rack_angle_deg = 90 or 270)")
    fire_xb = wall_vent_xb(V, (0.01, 0.0, P["fire_z"] / 1000), 1, int(math.copysign(1, fy)))
    L.append("&VENT XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f, SURF_ID='BURNER' /  fire cell on the battery rack face" % tuple(fire_xb))
    # HVAC: supply on the lower level wall (angle 90, +y), return on the upper level wall (angle 270, -y)
    q = v(B["cabin_fan"]["volume_flow_m3_s"])
    if q > 0:
        sup = wall_vent_xb(V, (0.01, 1.0, 2.1), 1, +1)
        ret = wall_vent_xb(V, (0.01, -1.0, 4.5), 1, -1)
        L.append("&SURF ID='HVAC_SUPPLY', VOLUME_FLOW=%.3f, COLOR='BLUE' /  supply (negative = into the cabin)" % (-q))
        L.append("&SURF ID='HVAC_RETURN', VOLUME_FLOW=%.3f, COLOR='GREEN' /  return (positive = out of the cabin)" % q)
        L.append("&VENT XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f, SURF_ID='HVAC_SUPPLY' /" % tuple(sup))
        L.append("&VENT XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f, SURF_ID='HVAC_RETURN' /" % tuple(ret))
    if B["pressure_relief"]["enabled"]:
        # OPEN vents must sit on the mesh boundary: open the one wall cell between the cabin and the
        # domain edge (a one-cell duct) and put the OPEN vent on the domain edge
        rel = wall_vent_xb(V, (1.0, 0.01, 4.5), 0, +1)
        i = int(round((rel[0] - V["x0"]) / dx))
        if i + 1 != V["nx"]:
            raise SystemExit("relief wall is more than one cell from the domain edge; widen the grid margin")
        k, j, _ = cell_index(V, (rel[0], rel[2], rel[4]))
        V["fluid"][k, j, i] = True
        xe = V["x0"] + V["nx"] * dx
        L.append("&VENT XB=%.2f,%.2f,%.2f,%.2f,%.2f,%.2f, SURF_ID='OPEN' /  pressure relief: one-cell duct through the wall (%.2f m2)" % (
            xe, xe, rel[2], rel[3], rel[4], rel[5], dx * dx))
    for dev in C["outputs"]["devices"]:
        for qty in C["outputs"]["quantities"]:
            tag = qty.split(":")[-1].replace(" ", "_").lower()
            spec = ""
            if qty.startswith("VOLUME FRACTION:"):
                spec = f", SPEC_ID='{qty.split(':')[1]}'"
                qty = "VOLUME FRACTION"
            L.append("&DEVC ID='%s_%s', QUANTITY='%s'%s, XYZ=%.2f,%.2f,%.2f /" % (dev["id"], tag, qty, spec, *dev["xyz"]))
    for s in C["outputs"]["slices"]:
        for qty in ("TEMPERATURE", "VISIBILITY", "VELOCITY"):
            L.append(f"&SLCF PB{s['axis'].upper()}={s['at']}, QUANTITY='{qty}'" + (", VECTOR=.TRUE." if qty == "VELOCITY" else "") + " /")
    L.append("! ---- geometry: solid cells of the voxelised gas domain (dx = %.2f m)" % dx)
    L += obst_lines(V)
    L.append("&TAIL /")
    open(path, "w").write("\n".join(L) + "\n")
    return len(L)


def load_grid(path, dx):
    g = np.load(path)
    if abs(float(g["dx"]) - dx) > 1e-9:
        sys.exit(f"{path} has dx {float(g['dx'])} m, conditions.json mesh.dx_m is {dx}: rerun without --reuse-grid")
    F = g["fluid"].copy()
    nz, ny, nx = F.shape
    x0, y0, z0 = (round(float(c), 6) for c in g["origin"])
    return dict(fluid=F, nx=nx, ny=ny, nz=nz, x0=x0, y0=y0, z0=z0, dx=dx)


def write_job(path, chid, gravity_m_s2, t_end_s=None, scenario="baseline"):
    """FDS input for one app job: the baseline scenario with gravity set to (0, 0, -g) and CHID `chid`, on the saved voxel
    grid (inputs/fds_grid.npz; no CadQuery). t_end_s shortens or lengthens the run. Returns the number of lines written."""
    raw = json.load(open(os.path.join(MOON, "geometry", "parts.json")))
    P = {k: v["value"] for k, v in raw["parameters"].items()}
    C = apply_scenario(load(), scenario)
    g = float(gravity_m_s2)
    C["initial_conditions"]["gravity_m_s2"]["value"] = [0.0, 0.0, -g if g else 0.0]
    if t_end_s is not None:
        te = C["fire_source"]["timing"]["t_end_s"]
        if isinstance(te, dict):
            te["value"] = float(t_end_s)
        else:
            C["fire_source"]["timing"]["t_end_s"] = float(t_end_s)
    V = load_grid(os.path.join(INPUTS, "fds_grid.npz"), C["mesh"]["dx_m"])
    return write_fds(path, scenario, C, V, P, chid=chid)


def main():
    reuse = "--reuse-grid" in sys.argv[1:]
    raw = json.load(open(os.path.join(MOON, "geometry", "parts.json")))
    P = {k: v["value"] for k, v in raw["parameters"].items()}
    C0 = load()
    dx = C0["mesh"]["dx_m"]
    grid = os.path.join(INPUTS, "fds_grid.npz")
    if reuse:
        V = load_grid(grid, dx)
    else:
        import cadquery as cq
        gas = cq.importers.importStep(os.path.join(CAD, "gas_domain.step")).val().wrapped
        ext = P["hab_r"] + P["wall_t"] + 100
        x0 = -math.ceil((P["hab_r"] + P["airlock_len"] + 100) / 1000 / dx) * dx
        x1 = math.ceil(ext / 1000 / dx) * dx
        h = math.ceil(ext / 1000 / dx) * dx
        z1 = math.ceil((P["gas_profile"][-1][1] + 100) / 1000 / dx) * dx
        V = voxelise(gas, x0, x1, -h, h, 0.0, z1, dx)
    os.makedirs(INPUTS, exist_ok=True)
    if not reuse:
        np.savez_compressed(grid, fluid=V["fluid"], origin=np.array([V["x0"], V["y0"], V["z0"]]), dx=V["dx"])
    vol = V["fluid"].sum() * dx ** 3
    print(f"voxel gas volume {vol:.2f} m3, grid {V['nx']}x{V['ny']}x{V['nz']}, dx {dx} m{' (reused)' if reuse else ''}")
    for s in C0["scenarios"]:
        n = write_fds(os.path.join(INPUTS, f"moon_{s}.fds"), s, apply_scenario(C0, s), V, P)
        print(f"  inputs/moon_{s}.fds ({n} lines)")
    for f in sorted(os.listdir(INPUTS)):               # scenarios that are no longer in conditions.json
        if f.startswith("moon_") and f.endswith(".fds") and f[len("moon_"):-4] not in C0["scenarios"]:
            os.remove(os.path.join(INPUTS, f))
            print(f"  removed stale inputs/{f}")


if __name__ == "__main__":
    main()
