#!/usr/bin/env python3
"""Build the run library bundle of the lunar-habitat case (index.json + fields + solve log + flow files) for the app,
from finished FDS run folders; counterpart of simulation/mir/library/export.py and the same bundle formats.

    python simulation/moon/library/export.py                         # runs/baseline -> simulation/moon/bundle
    python simulation/moon/library/export.py --run-dir <dir> --run-id moon_g0 --gravity 0 --out <bundle>

    from export import export_run          # a job runner adds one live run to a bundle (loaded by file path)
    export_run(run_dir, "moon_g0", {"gravity_m_s2": 0}, out_dir)

Reads  <run_dir>/<chid>.fds .smv .out, <chid>_hrr.csv, <chid>_devc.csv, the 2-D slice files (.sf) and Plot3D files (.q);
       simulation/moon/simulation/inputs/fds_grid.npz (grid, gas cells); geometry/cad/gas_domain.stl (cut outlines).
Writes <out>/index.json            schema "willowisp.mir.library/1": geometry, atmospheres, factors, runs (id, label,
                                   group, params, status, metrics, series.hrr, flow); the run is replaced when its id
                                   is there, else appended, and the factor levels are widened
       <out>/fields/meta.json      shared by all runs (created on the first run; a later run must fit it: same grid)
       <out>/fields/<id>.bin .v.bin .series.json   the cuts (moon_fields.py documents the choices)
       <out>/solve/<id>.json       the FDS time-step log (simulation/mir/library/solve_log.py)
       <out>/viewer/flow/<id>.b64.txt + index.json   3-D iso-surfaces (moon_flow.py; needs scikit-image)
Nothing else in <out> is touched (viewer/index.html is not written here).

Metrics (summarize): completed, t_last_s, peak_hrr_kw, and per probe <probe>_vis_below_3m_s (run time in s, as Mir; ignition is at 30 s; null if
never), <probe>_min_vis_m, <probe>_max_temp_c, <probe>_max_co_ppm; per crew probe <probe>_min_o2 and crew_min_o2; outcome
is null (no extinguisher in this case). Standard library plus numpy; scikit-image only for the flow file.
"""
import argparse
import base64
import datetime
import glob
import importlib.util
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MOON = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(MOON))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import moon_fields as MF   # noqa: E402
import moon_flow as MFLOW  # noqa: E402

GRID = os.path.join(MOON, "simulation", "inputs", "fds_grid.npz")
STL = os.path.join(MOON, "geometry", "cad", "gas_domain.stl")
MIR_LIB = os.path.join(REPO, "simulation", "mir", "library")
DEFAULT_RUN = os.path.join(MOON, "runs", "baseline")
DEFAULT_OUT = os.path.join(MOON, "bundle")

SCHEMA = "willowisp.mir.library/1"
CASE = "moon_habitat"
FAMILY = "moon"
CONTROL_ID = "moon_baseline"
ATMOSPHERES = {"moon": {"o2": 0.30, "p_kpa": 70.3, "label": "Moon base"}}
CAVEAT = ("A designed test case, not a historical fire: the 20 kW ethylene fire stands in for a battery-rack fire and "
          "its heat release is a calibration knob, not a prediction. Cells are 0.2 m, so the plume is a few cells wide: "
          "read the trends between gravity levels, not the exact temperatures.")
PARAMS = {"gravity_m_s2": 1.62, "atmosphere": "moon", "o2": 0.30, "p_kpa": 70.3, "fan_on": True,
          "fan_flow_m3_s": 0.1, "hrr_kw": 20, "burn_s": 300, "t_end_s": 600, "ext": None}
IGNITION_S = 30
FIRE_XYZ = [0.1, -1.1, 0.9]      # centre of the gas cell above the BURNER vent (0..0.2, -1.2, 0.8..1.0)
CREW = ("upper_crew", "airlock_hatch")


# ---------------------------------------------------------------- loading helpers
def _load_mir(name):
    spec = importlib.util.spec_from_file_location("mir_" + name, os.path.join(MIR_LIB, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def write_json(obj, path, **kw):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    text = json.dumps(obj, separators=(",", ":"), ensure_ascii=False, **kw) + "\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return len(text.encode())


def load_grid(grid=GRID):
    g = np.load(grid)
    origin, dx = [round(float(v), 6) for v in g["origin"]], round(float(g["dx"]), 6)
    fluid_kji = g["fluid"].astype(bool)               # stored [k, j, i] (as in the Mir bundle's fluid_b64)
    return origin, dx, fluid_kji


def geometry_of(grid=GRID):
    origin, dx, fluid_kji = load_grid(grid)
    nz, ny, nx = fluid_kji.shape
    cell = [int((FIRE_XYZ[a] - origin[a]) // dx) for a in range(3)]
    return {"version": "moon-v1", "origin": origin, "dx": dx, "shape": [nx, ny, nz], "candle_xyz": FIRE_XYZ,
            "jet_axis": "+z", "candle_cell": cell,   # the fire is buoyant: the plume rises along +z
            "fluid_b64": base64.b64encode(np.packbits(fluid_kji.ravel(order="C")).tobytes()).decode("ascii")}


# ---------------------------------------------------------------- run entry
def label_of(p):
    g = float(p["gravity_m_s2"])
    name = "Moon" if abs(g - 1.62) < 1e-9 else "Orbit" if g == 0 else "Earth" if abs(g - 9.81) < 1e-9 else "Custom g"
    return f"{name} {g:g} m/s² · {p['hrr_kw']:g} kW · fan {'on' if p['fan_on'] else 'off'}"


def _first_after(t, v, test):
    return next((round(float(a), 1) for a, x in zip(t, v) if test(x)), None)   # run time, as in the Mir runs (ignition at 30 s)


def summarize(hrr, devc, completed):
    """Metrics of one run from the HRR and DEVC csv (head, units, data arrays); same names as the Mir runs."""
    hh, _, hd = hrr
    dh, _, dd = devc
    t = dd[:, 0] if dd.size else np.zeros(0)
    col = {k: dd[:, j] for j, k in enumerate(dh) if j}
    m = {"completed": completed, "t_last_s": round(float(t[-1]), 1) if t.size else 0.0,
         "peak_hrr_kw": round(float(hd[:, hh.index("HRR")].max()), 1) if hd.size else 0.0}
    probes = [k[:-len("_temperature")] for k in dh if k.endswith("_temperature")]
    for pr in probes:
        vis, tmp, co = (col.get(f"{pr}_{q}") for q in ("visibility", "temperature", "carbon_monoxide"))
        if vis is not None:
            m[f"{pr}_vis_below_3m_s"] = _first_after(t, vis, lambda v: v < 3)
            m[f"{pr}_min_vis_m"] = round(float(vis.min()), 2)
        if tmp is not None:
            m[f"{pr}_max_temp_c"] = round(float(tmp.max()), 1)
        if co is not None:
            m[f"{pr}_max_co_ppm"] = round(float(co.max()) * 1e6, 0)
    mins = []
    for pr in CREW:
        o2 = col.get(f"{pr}_oxygen")
        if o2 is not None:
            m[f"{pr}_min_o2"] = round(float(o2.min()), 4)
            mins.append(m[f"{pr}_min_o2"])
    if mins:
        m["crew_min_o2"] = min(mins)
    m["outcome"] = None
    return m


def decimate(rows, n=150):
    step = max(1, len(rows) // n)
    out = rows[::step]
    if rows and out[-1] is not rows[-1]:
        out.append(rows[-1])
    return out


def status_of(solve, t_end_s, t_last):
    if solve.get("completed"):
        return "done"
    return "running" if t_last < t_end_s else "failed"


# ---------------------------------------------------------------- bundle parts
def _outlines(meta, stl=STL):
    """Add "outline" (CAD section of the gas domain on each cut) to meta.planes, as simulation/mir/library/field_outlines.py."""
    fo = _load_mir("field_outlines")
    tris = fo.read_stl(stl)
    for p, pl in meta["planes"].items():
        pl["outline"] = fo.section(tris, p, pl["at"], pl["ax"])


def _meta_for(run_dir, chid, origin, dx, shape, solid, t_end_s, info, out_dir):
    path = os.path.join(out_dir, "fields", "meta.json")
    times = [float(t) if t % 1 else int(t) for t in np.arange(0, t_end_s + 1e-6, MF.STEP_S)]
    fresh = MF.make_meta(origin, dx, shape, times, info, [dict(key=k, name=n, label=lb, unit=u, scale=s, lo=lo, hi=hi)
                                                         for k, n, lb, u, s, lo, hi in MF.FIELDS])
    if os.path.exists(path):
        old = json.load(open(path, encoding="utf-8"))
        same = (old["times"] == fresh["times"] and old["order"] == fresh["order"] and old["layout"] == fresh["layout"]
                and all(old["planes"][p]["shape"] == fresh["planes"][p]["shape"] and old["planes"][p]["at"] == fresh["planes"][p]["at"]
                        for p in fresh["planes"]) and [f["key"] for f in old["fields"]] == [f["key"] for f in fresh["fields"]])
        if same:
            return old        # keeps its planes (solid, outline), scales and the runs already in it
        print("  fields/meta.json does not fit this run (grid, cuts or times differ): rebuilt, the other runs' fields are stale")
    try:
        _outlines(fresh)
    except Exception as e:   # display only: the map falls back to the voxel cells
        print("  outlines skipped:", e)
    return fresh


def export_fields(run_dir, chid, run_id, out_dir, t_end_s, grid=GRID):
    """Write fields/<id>.bin, .v.bin, .series.json and merge the run into fields/meta.json. Returns the byte sizes."""
    origin, dx, fluid_kji = load_grid(grid)
    fds = os.path.join(run_dir, chid + ".fds")
    shape = (fluid_kji.shape[2], fluid_kji.shape[1], fluid_kji.shape[0])
    solid = MF.solid_from_fds(fds, origin, dx, shape) if os.path.exists(fds) else ~fluid_kji.transpose(2, 1, 0)
    times = list(np.arange(0, t_end_s + 1e-6, MF.STEP_S))
    vals, vel, info = MF.build_cuts(run_dir, chid, origin, dx, solid, times)
    meta = _meta_for(run_dir, chid, origin, dx, shape, solid, t_end_s, info, out_dir)
    data, vdata = MF.encode_run(meta, vals, vel)
    fdir = os.path.join(out_dir, "fields")
    os.makedirs(fdir, exist_ok=True)
    sizes = {}
    for name, blob in ((f"{run_id}.bin", data), (f"{run_id}.v.bin", vdata)):
        with open(os.path.join(fdir, name), "wb") as f:
            f.write(blob)
        sizes["fields/" + name] = len(blob)
    sizes[f"fields/{run_id}.series.json"] = write_json(MF.series_doc(run_dir, chid), os.path.join(fdir, f"{run_id}.series.json"))
    if run_id not in meta["runs"]:
        meta["runs"].append(run_id)
    meta["geo"][run_id] = MF.read_geo(fds) if os.path.exists(fds) else {"vents": [], "probes": {}, "nozzle": None}
    meta["files"][run_id] = {"data": f"{run_id}.bin", "vel": f"{run_id}.v.bin", "series": f"{run_id}.series.json"}
    sizes["fields/meta.json"] = write_json(meta, os.path.join(fdir, "meta.json"))
    return sizes, (origin, dx, solid)


def export_solve(run_dir, chid, run_id, out_dir):
    out = glob_out(run_dir, chid)
    doc = _load_mir("solve_log").parse_file(out, run_id)
    n = write_json(doc, os.path.join(out_dir, "solve", run_id + ".json"))
    return doc, n


def glob_out(run_dir, chid):
    p = os.path.join(run_dir, chid + ".out")
    if not os.path.exists(p):
        outs = sorted(glob.glob(os.path.join(run_dir, "*.out")))
        if not outs:
            raise FileNotFoundError("no .out in %s" % run_dir)
        p = outs[0]
    return p


def _levels(old, new):
    return list(old) + [v for v in new if v not in old]


def merge_run(out_dir, run):
    """Put `run` into <out>/index.json (created with the case header when missing); factors widened. Returns its size."""
    path = os.path.join(out_dir, "index.json")
    if os.path.exists(path):
        idx = json.load(open(path, encoding="utf-8"))
        idx["runs"] = [run if r["id"] == run["id"] else r for r in idx["runs"]] \
            + ([] if any(r["id"] == run["id"] for r in idx["runs"]) else [run])
    else:
        idx = {"schema": SCHEMA, "mock": False, "generated": None, "case": CASE, "family": FAMILY, "control": CONTROL_ID,
               "caveat": CAVEAT, "geometry": geometry_of(), "atmospheres": ATMOSPHERES, "positions": {},
               "factors": {"gravity_m_s2": [1.62, 0, 9.81], "atmosphere": ["moon"], "fan_on": [True], "hrr_kw": [20]},
               "runs": [run]}
    f = idx["factors"]
    p = run["params"]
    for k in ("gravity_m_s2", "atmosphere", "fan_on", "hrr_kw"):
        f[k] = _levels(f.get(k, []), [p[k]])
    idx["generated"] = datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")
    return write_json(idx, path)


def export_run(run_dir, run_id, params, out_dir, label=None, group=None, flow=None, chid=None, grid=GRID):
    """Write fields, solve log, (flow) and the index entry of one finished or running FDS run into the bundle at out_dir.

    params: overrides of PARAMS, e.g. {"gravity_m_s2": 0, "fan_on": False}. flow: True / False / None (None = when
    scikit-image is available). Returns the index run dict. Re-runnable; replaces the run's files."""
    chid = chid or MF.find_chid(run_dir)
    p = dict(PARAMS)
    p.update(params or {})
    sizes, (origin, dx, solid) = export_fields(run_dir, chid, run_id, out_dir, p["t_end_s"], grid)
    solve, n = export_solve(run_dir, chid, run_id, out_dir)
    sizes[f"solve/{run_id}.json"] = n
    hrr = MF.read_csv(os.path.join(run_dir, f"{chid}_hrr.csv"))
    devc = MF.read_csv(os.path.join(run_dir, f"{chid}_devc.csv"))
    m = summarize(hrr, devc, bool(solve.get("completed")))
    status = status_of(solve, p["t_end_s"], m["t_last_s"])
    fl = None
    if status == "done" and flow is not False and (flow or MFLOW.have_skimage()):
        fdir = os.path.join(out_dir, "viewer", "flow")
        fl = MFLOW.build_flow(run_dir, chid, run_id, fdir, ~solid, origin, dx)
        if fl:
            sizes["viewer/flow/" + os.path.basename(fl["file"])] = os.path.getsize(os.path.join(fdir, os.path.basename(fl["file"])))
            ipath = os.path.join(fdir, "index.json")
            fi = json.load(open(ipath)) if os.path.exists(ipath) else {}
            fi[run_id] = fl
            sizes["viewer/flow/index.json"] = write_json(fi, ipath)
    if fl is None:   # flow skipped (no scikit-image / --no-flow): keep the entry and file a previous export left
        try:
            old = next(r for r in json.load(open(os.path.join(out_dir, "index.json")))["runs"] if r["id"] == run_id)["flow"]
            fl = old if old and os.path.exists(os.path.join(out_dir, "viewer", old["file"])) else None
        except (OSError, StopIteration, KeyError):
            fl = None
    rows = [[round(float(r[0]), 1), round(float(r[1]), 2)] for r in decimate(hrr[2].tolist())] if hrr[2].size else []
    run = {"id": run_id, "label": label or label_of(p), "group": group or ("control" if run_id == CONTROL_ID else "scenario"),
           "params": p, "status": status, "metrics": m, "series": {"hrr": rows}, "flow": fl}
    sizes["index.json"] = merge_run(out_dir, run)
    for k, v in sorted(sizes.items()):
        print(f"  wrote {os.path.join(out_dir, k)}  {v} bytes")
    print(f"{run_id}: {status}, {len(rows)} hrr points, flow {'%d frames' % fl['frames'] if fl else 'none'}")
    return run


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--run-dir", default=DEFAULT_RUN, help="the FDS run folder (default %(default)s)")
    ap.add_argument("--out", default=DEFAULT_OUT, help="the bundle directory (default %(default)s)")
    ap.add_argument("--run-id", default=CONTROL_ID, help="run id in the bundle (default %(default)s)")
    ap.add_argument("--gravity", type=float, help="gravity of the run, m/s2 (default 1.62)")
    ap.add_argument("--hrr-kw", type=float)
    ap.add_argument("--fan-off", action="store_true")
    ap.add_argument("--no-flow", action="store_true", help="skip the 3-D flow file")
    a = ap.parse_args(argv)
    params = {}
    if a.gravity is not None:
        params["gravity_m_s2"] = a.gravity
    if a.hrr_kw is not None:
        params["hrr_kw"] = a.hrr_kw
    if a.fan_off:
        params["fan_on"] = False
    export_run(a.run_dir, a.run_id, params, a.out, flow=False if a.no_flow else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
