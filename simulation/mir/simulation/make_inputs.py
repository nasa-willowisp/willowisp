#!/usr/bin/env python3
"""Stage 4: gas domain + conditions.json -> FDS input files, one per scenario.

    python simulation/mir/simulation/make_inputs.py

Reads  geometry/cad/gas_domain.step, geometry/cad/report.json, geometry/parts.json,
       simulation/conditions.json (BC / IC / fire source / scenarios, every value tagged)
Writes simulation/inputs/kvant1_<scenario>.fds   FDS 6.11 input (geometry as voxelised &OBST)
       simulation/inputs/fds_grid.npz            the voxel grid, used by analysis/flow3d.py

The gas domain is voxelised on a uniform grid (conditions.json mesh.dx_m); every cell whose
centre is outside the gas is an &OBST. Fire source, fan duct and open boundary are placed on
cell faces found by walking the grid, so they always sit on a solid face.
"""
import copy
import json
import math
import os

import cadquery as cq
import numpy as np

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
    L = [f"&HEAD CHID='kvant1_{scenario}', TITLE='Kvant-1 TGK fire 1997, scenario {scenario} (generated by make_inputs.py)' /",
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
    xj, zj = P["tgk_x"] / 1000, P["tgk_z"] / 1000
    y_face, i_v, k_v = fire_cell(V, xj, zj, sgn)
    xa, za = V["x0"] + i_v * dx, V["z0"] + k_v * dx
    area = dx * dx
    o2_rate = v(S["o2_jet"]["o2_total_kg"]) / burn
    fuel_rate = v(S["flame"]["hrr_kw"]) / v(S["flame"]["heat_of_combustion_kj_kg"])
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
    for dev in C["outputs"]["devices"]:
        for qty in C["outputs"]["quantities"]:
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




def main():
    raw = json.load(open(os.path.join(MIR, "geometry", "parts.json")))
    P = {k: v["value"] for k, v in raw["parameters"].items()}
    report = json.load(open(os.path.join(CAD, "report.json")))
    C0 = json.load(open(os.path.join(HERE, "conditions.json")))
    gas = cq.importers.importStep(os.path.join(CAD, "gas_domain.step")).val().wrapped
    dx = C0["mesh"]["dx_m"]
    r_max = max(r for _, r in P["kv_gas_profile"] + P["core_gas_profile"] + P["soyuz_gas_profile"])
    half = math.ceil((r_max + P["wall_t"] + 1) / 1000 / dx) * dx
    x0 = math.ceil(P["core_gas_profile"][0][0] / 1000 / dx - 1e-9) * dx   # a cell face inside the gas: the OPEN vent must see gas
    x1 = math.ceil(P["soyuz_gas_profile"][-1][0] / 1000 / dx) * dx
    V = voxelise(gas, x0, x1, half, dx)
    force_solid_box(V, report["parts"]["TGK_HOUSING"]["bbox_mm"])
    os.makedirs(INPUTS, exist_ok=True)
    np.savez_compressed(os.path.join(INPUTS, "fds_grid.npz"), fluid=V["fluid"],
                        origin=np.array([V["x0"], V["y0"], V["z0"]]), dx=V["dx"])
    vol = V["fluid"].sum() * dx ** 3
    print(f"voxel gas volume {vol:.2f} m3 (exact {report['checks']['gas_domain_volume_m3']} m3), "
          f"grid {V['nx']}x{V['ny']}x{V['nz']}, dx {dx} m")
    for s in C0["scenarios"]:
        n = write_fds(os.path.join(INPUTS, f"kvant1_{s}.fds"), s, apply_scenario(C0, s), V, P)
        print(f"  inputs/kvant1_{s}.fds ({n} lines)")


if __name__ == "__main__":
    main()
