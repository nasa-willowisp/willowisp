#!/usr/bin/env python3
"""Build the run library bundle (index.json + flow files + viewer page + fly-in page) for the app: Kvant-1
geometry v4.1, run family ext360 (control + nozzle presets P1-P7; contract in README.md).

    python simulation/mir/library/export.py --out data/sim     # real ext360 runs -> the app's bundle
    python simulation/mir/library/export.py --geo <mir_geometry> --out <dir>
    python simulation/mir/library/export.py --geo <g> --flow <g>/viewer/flow_ext360 --out <dir>
    python simulation/mir/library/export.py --mock             # synthetic -> library/mock/index.json
    python simulation/mir/library/export.py --extra <runs>/demo_cache/cached_demo_runs.json \
        --into simulation/mir/sample_bundle                    # add free-point runs to a bundle's index.json

Real mode reads the run folders <geo>/runs/ext360_<id>/ directly (<chid>_hrr.csv, <chid>_devc.csv,
<chid>.out or run.log), so postprocess.py need not be rerun. <geo> is the mir_geometry working
folder (default: $MIR_GEOMETRY_DIR, else Eric's local_dev/modeling/mir_geometry when it exists,
else simulation/mir/geometry_v41, which has no runs). The run list comes from
<geo>/4_conditions/ext360/ext360_inputs.json when present, else the 8 ids of the family.

Status per run: "done" when the .out / run.log has "STOP: FDS completed successfully";
"running" / "failed" otherwise (see run_status); "pending" when there is no run folder with CSVs.
Every done run with a discharge also gets derived metrics (see add_derived): knockdown_mean_hrr_kw,
knockdown_pct, min_hrr_after_discharge_kw, crew_co2_excess and outcome (reached / partial / missed, from the
agent at the flame). Flow files listed in
<geo>/viewer/flow/index.json (or --flow DIR/index.json) for these run ids are copied to <out>/viewer/flow/, and then the v4.1
viewer page (geometry_v41/make_viewer.py) is written to <out>/viewer/index.html, because the router
serves flow files only next to the page it serves; with no flow files no page is written and the
router assembles the current one itself. The fly-in page (--flyin) goes to <out>/flyin.html.

Extra runs (--extra MANIFEST) are free-point runs outside the preset family: the manifest maps run
folders <folder> (default: next to the manifest) to {about, xyz, aim, uvw_asked, agent, flow_l_s,
start_s, duration_s, agent_kg}. Each becomes a run with a short id (ext360full_C2_CO2q3 -> ext360_C2_CO2q3)
whose params.ext is {position: "pt" (the app's key for a free point), agent, flow_l_s, start_s,
duration_s, uvw, xyz, aim}; the app matches them by the nozzle's coordinates (mir_goal_a.js findRun).
With --into BUNDLE they are merged into BUNDLE/index.json (runs already there are kept, a run with the
same id is replaced, factors are widened) and nothing else in the bundle is written; their derived
metrics use <geo>/runs/ext360_control as the control. They carry "seed": false, so /mir/main does not add
them to a first visit's job list (they open when the matching card is run).

Mock mode writes the same 8 runs as "done" with made-up, clearly synthetic numbers (no flow
files) so the UI can be built before FDS finishes. It is deterministic: rerunning it gives the
same bytes. Standard library only (the open-air mask is read from the .npz with zipfile).
"""
import argparse
import base64
import csv
import datetime
import json
import math
import os
import re
import shutil
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
MIR = os.path.dirname(HERE)
REPO_GEO = os.path.join(MIR, "geometry_v41")
VIEWER_BUILDER = os.path.join(REPO_GEO, "make_viewer.py")   # the v4.1 page the router serves flow next to
DEFAULT_OUT = os.path.join(HERE, "dist")
MOCK_OUT = os.path.join(HERE, "mock")
_EAGER = "/Users/eric/ws/0_misc/school/nasa_apps/local_dev"
_FLYIN_EAGER = _EAGER + "/modeling/mir_exterior/viewer/mir_fire_flyin.html"
DEFAULT_FLYIN = _FLYIN_EAGER if os.path.exists(_FLYIN_EAGER) else None   # Eric's Mac path; None elsewhere
_GEO_EAGER = _EAGER + "/modeling/mir_geometry"
DEFAULT_GEO = os.environ.get("MIR_GEOMETRY_DIR") or (_GEO_EAGER if os.path.isdir(_GEO_EAGER) else REPO_GEO)
RUNS_DIR = None   # run_status fallback; build_v41 passes <geo>/runs

SCHEMA = "willowisp.mir.library/1"
CASE = "mir_kvant1_1997"
FAMILY = "ext360"
CONTROL_ID = "ext360_control"
ATMOSPHERES = {"cabin": {"o2": 0.21, "p_kpa": 101.325, "label": "Mir cabin"}}
MOCK_GENERATED = "2026-11-15T00:00:00+09:00"   # fixed so --mock is byte-for-byte repeatable
CAVEAT = ("The candle O2 is only a tracer, so the flame burns cabin O2 and every extinguisher result "
          "is a best case. Extinction at 0.2 m is coarse: read out / not out and the ranking, not the seconds.")
# Grid of geometry v4.1 (4_conditions/fds_grid.npz: origin, dx; 2 meshes split at x = 3.6 m).
GEOMETRY = {"version": "v4.1", "origin": [-4.2, -2.2, -2.2], "dx": 0.2, "shape": [77, 22, 22],
            "candle_xyz": [2.8, 1.1, -0.7], "jet_axis": "-y", "candle_cell": [34, 15, 7]}
# Fixed conditions of the family (SA-4: only the nozzle position varies).
PARAMS = {"atmosphere": "cabin", "o2": 0.21, "p_kpa": 101.325, "fan_on": True, "fan_flow_m3_s": 0.065,
          "hrr_kw": 20, "burn_s": 300, "t_end_s": 360}
EXT = {"agent": "CO2", "flow_l_s": 20, "start_s": 60, "duration_s": 20}
IGNITION_S = 30
FIRE_END_S = IGNITION_S + PARAMS["burn_s"]
CO2_DENSITY = 1.808   # kg/m3 (4_conditions/conditions.json extinguisher.agents)
AGENT_DENSITY = {"CO2": CO2_DENSITY, "N2": 1.145, "He": 0.1633}   # kg/m3 at 25 C, 1 atm (agent_kg of extra runs)
FREE_POINT = "pt"     # ext.position of a nozzle that is a free point, not a preset (mir_goal_a.js KEY)
# v4.1 presets (1_parts/parameters.json extinguisher.presets, resolved by build.py into
# 4_conditions/ext_all.json). xyz_m is the point asked for; xyz is the nozzle cell centre FDS uses
# (the &OBST of kvant1_ext_<P>.fds); uvw / aim_spec are what the app sends for the preset.
PRESETS = {
    "P1": {"label": "co-flow panel", "about": "TGK panel just forward of the unit, blowing with the jet",
           "uvw": [-0.3, -0.2, 0.0], "aim_spec": "jet", "aim": "-y", "xyz_m": [2.5, 1.3, -0.7], "xyz": [2.5, 1.3, -0.7]},
    "P2": {"label": "forward bracket", "about": "bracket 0.5 m forward, level with the face, blowing with the fan",
           "uvw": [-0.5, 0.0, 0.0], "aim_spec": "+x", "aim": "+x", "xyz_m": [2.3, 1.1, -0.7], "xyz": [2.3, 1.1, -0.7]},
    "P3": {"label": "above the unit", "about": "panel 0.4 m above the unit, blowing down",
           "uvw": [0.0, -0.2, 0.4], "aim_spec": "-z", "aim": "-z", "xyz_m": [2.8, 1.3, -0.3], "xyz": [2.7, 1.3, -0.3]},
    "P4": {"label": "opposite panel", "about": "opposite (right) panel, blowing back into the jet",
           "uvw": [0.0, 2.6, 0.0], "aim_spec": "+y", "aim": "+y", "xyz_m": [2.8, -1.5, -0.7], "xyz": [2.7, -1.5, -0.7]},
    "P5": {"label": "aft bracket", "about": "bracket 0.5 m aft, blowing against the fan",
           "uvw": [0.5, 0.0, 0.0], "aim_spec": "-x", "aim": "-x", "xyz_m": [3.3, 1.1, -0.7], "xyz": [3.3, 1.1, -0.7]},
    "P6": {"label": "core-hatch vent", "about": "beside the vent at the core hatch, flooding with the fan",
           "uvw": [-2.7, 0.8, 1.0], "aim_spec": "+x", "aim": "+x", "xyz_m": [0.1, 0.3, 0.3], "xyz": [0.1, 0.3, 0.3]},
    "P7": {"label": "crew position", "about": "aisle centre, where the crew fought the fire",
           "uvw": [-1.1, 1.1, 0.3], "aim_spec": "auto", "aim": "+x", "xyz_m": [1.7, 0.0, -0.4], "xyz": [1.7, 0.1, -0.3]},
}
RUN_IDS = [CONTROL_ID] + [f"{FAMILY}_{p}" for p in PRESETS]
PROBES = ("soyuz_hatch", "core_hatch", "module_center", "opposite_wall", "soyuz_om", "core_ro")
CREW = ("core_hatch", "module_center", "soyuz_hatch")


# ---------------------------------------------------------------- index parts
def _num(v):
    f = float(v)
    return int(f) if f.is_integer() else round(f, 6)


def fluid_b64(npz_path):
    """The open-air mask of fds_grid.npz ('fluid', bool, shape (nz, ny, nx)) as base64 of packed
    bits in C order, read with zipfile (no numpy). None if the file is missing."""
    if not os.path.exists(npz_path):
        return None
    with zipfile.ZipFile(npz_path) as z:
        raw = z.read("fluid.npy")
    hlen = int.from_bytes(raw[8:10], "little") if raw[6] == 1 else int.from_bytes(raw[8:12], "little")
    start = (10 if raw[6] == 1 else 12) + hlen
    header = raw[start - hlen:start].decode("latin1")
    if "'|b1'" not in header or "True" in header.split("fortran_order")[1][:8]:
        raise ValueError(f"{npz_path}: fluid is not a C-order bool array")
    shape = re.search(r"'shape': \((\d+), (\d+), (\d+)\)", header)
    if shape and tuple(int(x) for x in shape.groups()) != tuple(GEOMETRY["shape"][::-1]):   # (nz, ny, nx)
        raise ValueError(f"{npz_path}: fluid has shape {shape.group(0)[9:]}, but GEOMETRY says {GEOMETRY['shape']} (nx, ny, nz); "
                         "the model was re-gridded: update GEOMETRY")
    data = raw[start:]
    out = bytearray((len(data) + 7) // 8)
    for n, b in enumerate(data):
        if b:
            out[n >> 3] |= 0x80 >> (n & 7)
    return base64.b64encode(bytes(out)).decode("ascii")


def geometry_of(geo):
    g = dict(GEOMETRY)
    b = fluid_b64(os.path.join(geo, "4_conditions", "fds_grid.npz")) or \
        fluid_b64(os.path.join(REPO_GEO, "4_conditions", "fds_grid.npz"))
    if b:
        g["fluid_b64"] = b
    return g


def positions():
    return {p: {"label": d["label"], "about": d["about"], "uvw": d["uvw"], "aim_spec": d["aim_spec"],
                "aim": d["aim"], "dir": d["aim"], "xyz": d["xyz"], "xyz_m": d["xyz_m"]}
            for p, d in PRESETS.items()}


def params_of(rid, extra=None):
    p = dict(PARAMS)
    if extra is not None:
        p["ext"] = dict(extra["ext"])
        return p
    pid = rid[len(FAMILY) + 1:]
    if pid in PRESETS:
        d = PRESETS[pid]
        p["ext"] = dict(position=pid, **EXT, uvw=d["uvw"], xyz=d["xyz"], aim=d["aim"])
    else:
        p["ext"] = None
    return p


def label_of(rid, extra=None):
    if extra is not None:
        return extra["label"]
    pid = rid[len(FAMILY) + 1:]
    if pid in PRESETS:
        return f"{pid} {PRESETS[pid]['label']} · CO2 · 20 L/s"
    return "Control · no discharge"


def factors_of(runs):
    exts = [r["params"]["ext"] for r in runs if r["params"]["ext"]]
    pos = [e["position"] for e in exts]

    def levels(key, first):
        out = [first]
        for e in exts:
            if e.get(key) is not None and e[key] not in out:
                out.append(e[key])
        return out
    flows = levels("flow_l_s", EXT["flow_l_s"])
    return {"atmosphere": ["cabin"], "fan_on": [True], "hrr_kw": [PARAMS["hrr_kw"]],
            "ext_position": ([None] if any(r["params"]["ext"] is None for r in runs) else [])
            + [p for p in PRESETS if p in pos],
            "ext_agent": levels("agent", EXT["agent"]), "ext_flow_l_s": flows[:1] + sorted(flows[1:]),
            "discharge_start_s": levels("start_s", EXT["start_s"])}


def _index(runs, geo, mock, generated, note=None):
    idx = {"schema": SCHEMA, "mock": mock, "generated": generated, "case": CASE}
    if note:
        idx["note"] = note
    idx.update({"family": FAMILY, "control": CONTROL_ID, "caveat": CAVEAT, "geometry": geometry_of(geo),
                "atmospheres": ATMOSPHERES, "positions": positions(), "factors": factors_of(runs), "runs": runs})
    return idx


# ---------------------------------------------------------------- status
_ERR_LINE = re.compile(r"ERROR|forrtl|Segmentation|Numerical Instability|STOP: (?!FDS completed successfully)", re.I)


def run_status(sid, summary, t_end_s, runs_dir=None):
    """done | running | failed for a run that has results. "running" = FDS is still writing it."""
    if summary.get("completed"):
        return "done"
    log = os.path.join(runs_dir or RUNS_DIR or ".", sid, "run.log")
    if os.path.exists(log):
        with open(log, encoding="utf-8", errors="replace") as f:
            if any(_ERR_LINE.search(line) for line in f):
                return "failed"
    t_last = summary.get("t_last_s")
    return "running" if t_last is not None and t_last < t_end_s else "failed"


# ---------------------------------------------------------------- derived metrics
KNOCKDOWN_WINDOW_S = 60.0


def _hrr_at(series, t):
    """Linear interpolation of [[t, kW], ...] at t (clamped to the ends)."""
    if t <= series[0][0]:
        return series[0][1]
    for (t0, h0), (t1, h1) in zip(series, series[1:]):
        if t0 <= t <= t1:
            return h0 if t1 == t0 else h0 + (h1 - h0) * (t - t0) / (t1 - t0)
    return series[-1][1]


def _window_mean(series, a, b):
    """Time-weighted mean of the piecewise-linear HRR series over [a, b]; None if b <= a or no series."""
    if not series or b <= a:
        return None
    ts = [a] + [t for t, _ in series if a < t < b] + [b]
    hs = [_hrr_at(series, t) for t in ts]
    area = sum((t1 - t0) * (h0 + h1) / 2 for t0, t1, h0, h1 in zip(ts, ts[1:], hs, hs[1:]))
    return area / (b - a)


# Outcome badge (desk decision D3): the CO2 agent fraction that reached the flame (flame_base probe, discharge
# start to discharge end + 10 s). HRR is not used: it sits inside the control's own noise in the ext360 runs.
AGENT_REACHED = 0.20   # FLEX CO2 level: "reached"
AGENT_PARTIAL = 0.05   # 5-20 %: "partial"; below: "missed"


def outcome_of(agent_at_flame):
    """"reached" | "partial" | "missed" from the peak agent fraction at the flame; None when it is not known."""
    if agent_at_flame is None:
        return None
    return "reached" if agent_at_flame >= AGENT_REACHED else "partial" if agent_at_flame >= AGENT_PARTIAL else "missed"


def add_derived(runs, fire_end):
    """Add outcome / knockdown metrics (in place) to every done run that has a discharge.

    fire_end = {run id: time the fuel burn ends, s}. The control is ext_control of the same
    atmosphere if present, else the cabin control, else none (knockdown_pct and crew_co2_excess
    then stay null). Runs without a discharge get "outcome": null (when they are done)."""
    controls = {r["params"]["atmosphere"]: r for r in runs
                if r["group"] == "control" and r["status"] == "done" and r["series"].get("hrr")}
    for r in runs:
        if r["status"] != "done":
            continue
        m, ext = r["metrics"], r["params"]["ext"]
        if not ext:
            m["outcome"] = None
            continue
        s0, hrr = ext["start_s"], r["series"].get("hrr") or []
        end = fire_end.get(r["id"], r["params"]["t_end_s"])
        mean60 = _window_mean(hrr, s0, s0 + KNOCKDOWN_WINDOW_S)
        m["knockdown_mean_hrr_kw"] = None if mean60 is None else round(mean60, 2)
        win = [h for t, h in hrr if s0 <= t <= end]
        m["min_hrr_after_discharge_kw"] = round(min(win), 2) if win else None
        ctl = controls.get(r["params"]["atmosphere"]) or controls.get("cabin")
        cmean = _window_mean(ctl["series"]["hrr"], s0, s0 + KNOCKDOWN_WINDOW_S) if ctl else None
        if mean60 is not None and cmean:
            m["knockdown_pct"] = round(min(1.0, max(0.0, 1 - mean60 / cmean)), 3)
        else:
            m["knockdown_pct"] = None
        c_co2, o_co2 = (ctl["metrics"].get("core_hatch_max_co2") if ctl else None), m.get("core_hatch_max_co2")
        m["crew_co2_excess"] = round(o_co2 - c_co2, 4) if c_co2 is not None and o_co2 is not None else None
        m["outcome"] = outcome_of(m.get("flame_base_max_agent"))


# ---------------------------------------------------------------- real (run folders)
def read_csv(path):
    rows = list(csv.reader(open(path, encoding="utf-8", errors="replace")))
    if len(rows) < 2:   # FDS has just created the file: no header yet
        return [], []
    head = [h.strip() for h in rows[1]]
    data = []
    for r in rows[2:]:
        if r and r[0].strip():
            try:
                data.append([float(x) for x in r])
            except ValueError:
                break   # a row FDS is still writing
    return head, data


def decimate(data, n=150):
    step = max(1, len(data) // n)
    out = data[::step]
    if data and out[-1] is not data[-1]:
        out.append(data[-1])
    return out


def _first_time(times, values, test):
    return next((round(t, 1) for t, v in zip(times, values) if test(v)), None)


def summarize(rid, hd, dh, dd, completed, ext=False):
    """postprocess.py's summary plus analysis/probes.py's extinguisher numbers, from the CSVs.
    'out' = HRR below 10 % of the design HRR after the discharge starts; 'reignited' = back above 50 %.
    The ext360 inputs have no CO2 probe: crew max_co2 is the agent fraction when the agent is CO2, 0 in the
    control and with another agent (no extinguisher CO2). ext: the run's params.ext (default: params_of(rid))."""
    t = [r[0] for r in dd]
    series = {k: [row[j] for row in dd] for j, k in enumerate(dh[1:], start=1)}
    m = {"completed": completed, "t_last_s": round(t[-1], 1) if t else 0.0,
         "peak_hrr_kw": round(max((r[1] for r in hd), default=0.0), 1)}
    for probe in PROBES:
        vis, tmp, co = (series.get(f"{probe}_{k}") for k in ("visibility", "temperature", "carbon_monoxide"))
        if vis:
            m[f"{probe}_vis_below_3m_s"] = _first_time(t, vis, lambda v: v < 3)
            m[f"{probe}_min_vis_m"] = round(min(vis), 2)
        if tmp:
            m[f"{probe}_max_temp_c"] = round(max(tmp), 1)
        if co:
            m[f"{probe}_max_co_ppm"] = round(max(co) * 1e6, 0)
    if ext is False:
        ext = params_of(rid)["ext"]
    q = PARAMS["hrr_kw"]
    t0 = ext["start_s"] if ext else EXT["start_s"]
    t1 = t0 + (ext.get("duration_s", EXT["duration_s"]) if ext else EXT["duration_s"])
    th, hh = [r[0] for r in hd], [r[1] for r in hd]
    t_out = next((round(a - t0, 1) for a, h in zip(th, hh) if t0 <= a < FIRE_END_S and h < 0.1 * q), None) if ext else None
    m["t_out_after_discharge_s"] = t_out
    if t_out is not None:
        back = [a for a, h in zip(th, hh) if t0 + t_out < a < FIRE_END_S and h > 0.5 * q]
        m["reignited_s"] = round(back[0] - t0, 1) if back else None
    after = [h for a, h in zip(th, hh) if t0 <= a < FIRE_END_S]
    m["mean_hrr_after_discharge_kw"] = round(sum(after) / len(after), 2) if after else None
    if ext:
        rho = AGENT_DENSITY.get(ext.get("agent", "CO2"), CO2_DENSITY)
        m["agent_kg"] = round(ext.get("flow_l_s", EXT["flow_l_s"]) / 1000 * rho * (t1 - t0), 3)
    co2_agent = bool(ext) and ext.get("agent", "CO2") == "CO2"
    win = [i for i, a in enumerate(t) if t0 <= a <= t1 + 10]
    for k, f, name in (("flame_base_oxygen", min, "flame_base_min_o2"), ("flame_base_agent", max, "flame_base_max_agent")):
        if series.get(k) and win:
            m[name] = round(f(series[k][i] for i in win), 4)
    for p in CREW:
        ag, o2 = series.get(f"{p}_agent"), series.get(f"{p}_oxygen")
        if ag:
            m[f"{p}_max_agent"] = round(max(ag), 4)
        m[f"{p}_max_co2"] = (round(max(ag), 4) if ag else None) if co2_agent else 0.0
        if o2:
            m[f"{p}_min_o2"] = round(min(o2), 4)
    return m


_DONE = "STOP: FDS completed successfully"


def read_run(rid, runs_dir, folder=None, ext=False):
    """(status, metrics, hrr series) of one run folder (<runs_dir>/<folder or rid>, CHID kvant1_<folder>);
    status "pending" when it has no CSVs. ext: the run's params.ext when it is not a preset run."""
    folder = folder or rid
    d = os.path.join(runs_dir, folder)
    chid = f"kvant1_{folder}"
    hrr, devc = os.path.join(d, f"{chid}_hrr.csv"), os.path.join(d, f"{chid}_devc.csv")
    if not (os.path.exists(hrr) and os.path.exists(devc)):
        return "pending", {}, []
    hh_, hd = read_csv(hrr)
    dh, dd = read_csv(devc)
    completed = False
    for f in (os.path.join(d, f"{chid}.out"), os.path.join(d, "run.log")):
        if os.path.exists(f) and _DONE in open(f, encoding="utf-8", errors="replace").read():
            completed = True
    m = summarize(rid, hd, dh, dd, completed, ext)
    return run_status(folder, m, PARAMS["t_end_s"], runs_dir), m, [[round(r[0], 1), round(r[1], 2)] for r in decimate(hd)]


def run_ids(geo):
    p = os.path.join(geo, "4_conditions", "ext360", "ext360_inputs.json")
    if os.path.exists(p):
        ids = [r["run_id"] for r in json.load(open(p, encoding="utf-8")).get("runs", [])]
        return [i for i in RUN_IDS if i in ids] + [i for i in ids if i not in RUN_IDS and i[len(FAMILY) + 1:] in PRESETS]
    return list(RUN_IDS)


def build_v41(geo, runs_dir=None, flow_dir=None):
    runs_dir = runs_dir or os.path.join(geo, "runs")
    fi = os.path.join(flow_dir or os.path.join(geo, "viewer", "flow"), "index.json")
    flow_index = json.load(open(fi, encoding="utf-8")) if os.path.exists(fi) else {}
    runs = []
    for rid in run_ids(geo):
        status, metrics, hrr = read_run(rid, runs_dir)
        f = flow_index.get(rid)
        flow = {"file": f.get("file", f"flow/flow_{rid}.b64.txt"), "frames": f.get("frames"), "bytes": f.get("bytes")} \
            if isinstance(f, dict) and status == "done" else None
        runs.append({"id": rid, "label": label_of(rid), "group": "control" if rid == CONTROL_ID else "extinguisher",
                     "params": params_of(rid), "status": status, "metrics": metrics, "series": {"hrr": hrr},
                     "flow": flow})
    add_derived(runs, {r["id"]: FIRE_END_S for r in runs})
    gen = datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")
    return _index(runs, geo, False, gen)


# ---------------------------------------------------------------- extra (free-point) runs
def short_id(folder):
    """ext360full_C2_CO2q3 -> ext360_C2_CO2q3 (bundle run ids are <family>_<suffix>)."""
    m = re.match(r"ext360(?:full)?_(.+)$", folder)
    if not m:
        raise ValueError(f"extra run folder {folder!r} is not ext360full_<suffix>")
    return f"{FAMILY}_{m.group(1)}"


AGENT_TEXT = {"CO2": "CO2", "N2": "N2", "He": "He"}


def load_extra(manifest):
    """[{id, folder, label, ext}] from a manifest {folder: {about, xyz, aim, uvw_asked, agent, flow_l_s,
    start_s, duration_s}} (runs/demo_cache/cached_demo_runs.json)."""
    out = []
    for folder, d in json.load(open(manifest, encoding="utf-8")).items():
        for k in ("xyz", "aim", "agent", "flow_l_s", "start_s", "duration_s"):
            if d.get(k) is None:
                raise ValueError(f"{manifest}: {folder} has no {k}")
        u = d.get("uvw_asked") or {}
        ext = {"position": FREE_POINT, "agent": d["agent"], "flow_l_s": _num(d["flow_l_s"]),
               "start_s": _num(d["start_s"]), "duration_s": _num(d["duration_s"]),
               "uvw": [_num(u.get(k, 0.0)) for k in "uvw"] if u else None,
               "xyz": [_num(v) for v in d["xyz"]], "aim": d["aim"]}
        about = d.get("about") or folder
        # "C2 ceiling, above the candle (as proposed)" -> "C2 ceiling, above the candle";
        # "C1 opposite wall, facing the jet, modified: N2 15 L/s (was CO2 5)" -> "C1 opposite wall, facing the jet (modified)"
        short = re.sub(r"\s*\(as proposed\)", "", about)
        short = re.sub(r",\s*modified:.*$", " (modified)", short)
        label = f"{short} · {AGENT_TEXT.get(d['agent'], d['agent'])} · {_num(d['flow_l_s'])} L/s"
        out.append({"id": short_id(folder), "folder": folder, "label": label, "about": about, "ext": ext})
    return out


def build_extra(extras, runs_dir, control_dir=None, flow_dir=None):
    """The index runs of the extra runs (derived metrics against <control_dir>/ext360_control when it is done)."""
    fi = os.path.join(flow_dir, "index.json") if flow_dir else None
    flow_index = json.load(open(fi, encoding="utf-8")) if fi and os.path.exists(fi) else {}
    runs = []
    for x in extras:
        status, metrics, hrr = read_run(x["id"], runs_dir, folder=x["folder"], ext=x["ext"])
        f = flow_index.get(x["id"])
        flow = {"file": f.get("file", f"flow/flow_{x['id']}.b64.txt"), "frames": f.get("frames"), "bytes": f.get("bytes")} \
            if isinstance(f, dict) and status == "done" else None
        runs.append({"id": x["id"], "label": x["label"], "group": "extinguisher", "params": params_of(x["id"], x),
                     "status": status, "metrics": metrics, "series": {"hrr": hrr}, "flow": flow,
                     "seed": False})   # not a first-visit job on /mir/main (sim_jobs.js seedRuns): opened when a card is run
    ctl = []
    if control_dir and os.path.isdir(os.path.join(control_dir, CONTROL_ID)):
        status, metrics, hrr = read_run(CONTROL_ID, control_dir)
        ctl = [{"id": CONTROL_ID, "group": "control", "params": params_of(CONTROL_ID), "status": status,
                "metrics": metrics, "series": {"hrr": hrr}}]
    add_derived(ctl + runs, {r["id"]: FIRE_END_S for r in ctl + runs})
    return runs


def merge_into(bundle, runs):
    """Merge runs into <bundle>/index.json: kept in place when the id is there, else appended; factors widened."""
    path = os.path.join(bundle, "index.json")
    text = open(path, encoding="utf-8").read()
    idx = json.loads(text)
    by = {r["id"]: r for r in runs}
    merged = [by.pop(r["id"], r) for r in idx["runs"]] + list(by.values())
    idx["runs"] = merged
    old, new = idx.get("factors") or {}, factors_of(merged)
    idx["factors"] = {k: list(old.get(k, [])) + [v for v in new.get(k, []) if v not in old.get(k, [])]
                      for k in list(old) + [k for k in new if k not in old]}   # widened: the levels already there are kept
    idx["generated"] = datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")
    if text.startswith("{\n"):   # an indented index (the committed sample bundle) stays indented, so its diffs read
        out = json.dumps(idx, indent=1) + "\n"
        with open(path, "w", encoding="utf-8") as f:
            f.write(out)
        return idx, len(out.encode())
    return idx, write_json(idx, path)


# ---------------------------------------------------------------- mock
# synthetic effectiveness per preset: > 3 puts the fire out, < 8 lets it re-ignite 30 s later
MOCK_EFF = {"P1": 20.0, "P2": 16.0, "P3": 6.0, "P4": 2.5, "P5": 12.0, "P6": 0.6, "P7": 9.0}


def _mock_one(rid, p):
    ext = p["ext"]
    eff = MOCK_EFF[ext["position"]] if ext else 0.0
    t_out = t_back = None
    if eff >= 3:
        t_out = round(min(120.0, 60.0 / eff + 1.0), 1)
        if eff < 8:
            t_back = round(t_out + 30.0, 1)
    t0, q, t_end = EXT["start_s"], p["hrr_kw"], p["t_end_s"]
    series = []
    for i in range(37):
        t = 10.0 * i
        h = 0.0 if t < IGNITION_S else q * min(1.0, (t - IGNITION_S) / 5.0)
        if t > FIRE_END_S:
            h = q * max(0.0, 1 - (t - FIRE_END_S) / 5.0)
        if h > 0:
            h *= 1 + 0.04 * math.sin(0.7 * i)
        if t_out is not None and t0 + t_out <= t < FIRE_END_S and (t_back is None or t < t0 + t_back):
            h = 0.3
        elif ext and t_out is None and eff >= 1.0 and t0 <= t < FIRE_END_S:
            h *= 0.5 if eff >= 2 else 0.9
        series.append([t, round(h, 2)])
    burnt = sum(1 for _, h in series if h > 1.0) * 10.0
    m = {"completed": True, "t_last_s": float(t_end), "peak_hrr_kw": round(q * 1.04, 1)}
    dist = {"soyuz_hatch": 3.0, "core_hatch": 2.8, "module_center": 0.2, "opposite_wall": 0.0, "soyuz_om": 5.1, "core_ro": 6.6}
    for probe in PROBES:
        arr = IGNITION_S + 10 + dist[probe] / 0.05
        m[f"{probe}_vis_below_3m_s"] = round(arr, 1) if burnt > 45 + dist[probe] * 15 and arr < t_end else None
        m[f"{probe}_min_vis_m"] = round(max(0.4, 30.0 * math.exp(-burnt / (60.0 + 40 * dist[probe]))), 2)
        m[f"{probe}_max_temp_c"] = round(25 + q * 1.5 * math.exp(-dist[probe]) * min(1.0, burnt / 120), 1)
        m[f"{probe}_max_co_ppm"] = float(round(4.0 * q * burnt / 60.0 / (1 + dist[probe])))
    m["t_out_after_discharge_s"] = t_out
    if t_out is not None:
        m["reignited_s"] = t_back
    win = [h for t, h in series if t0 <= t < FIRE_END_S]
    m["mean_hrr_after_discharge_kw"] = round(sum(win) / len(win), 2)
    if ext:
        m["agent_kg"] = round(EXT["flow_l_s"] / 1000 * CO2_DENSITY * EXT["duration_s"], 3)
    dil = min(0.6, 0.02 * eff)
    m["flame_base_min_o2"] = round(0.21 * (1 - dil) - 0.03, 4)
    if ext:
        m["flame_base_max_agent"] = round(dil, 4)
    for probe in CREW:
        share = 0.01 * (m.get("agent_kg") or 0) / (1 + dist[probe]) * (3.0 if ext and ext["position"] == "P6" else 1.0)
        if ext:
            m[f"{probe}_max_agent"] = round(share, 4)
        m[f"{probe}_max_co2"] = round(share, 4)
        m[f"{probe}_min_o2"] = round(0.21 - 0.004 - share * 0.21, 4)
    return m, {"hrr": series}


def build_mock():
    runs = []
    for rid in RUN_IDS:
        p = params_of(rid)
        metrics, series = _mock_one(rid, p)
        runs.append({"id": rid, "label": label_of(rid), "group": "control" if rid == CONTROL_ID else "extinguisher",
                     "params": p, "status": "done", "metrics": metrics, "series": series, "flow": None})
    add_derived(runs, {r["id"]: FIRE_END_S for r in runs})
    return _index(runs, REPO_GEO, True, MOCK_GENERATED,
                  note="synthetic numbers for UI development; not simulation results")


# ---------------------------------------------------------------- main
def write_json(obj, path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    text = json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return len(text.encode())


def write_viewer(out):
    """Write the v4.1 viewer page to <out>/viewer/index.html (make_viewer.py --out <out>/viewer).
    The router serves flow files only from the folder of the viewer page it serves."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("mir_make_viewer", VIEWER_BUILDER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    path = os.path.join(out, "viewer", "index.html")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(mod.page(mod.assemble()))
    return os.path.getsize(path)


def _copy(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst)
    return os.path.getsize(dst)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", help=f"bundle directory (default {os.path.relpath(DEFAULT_OUT)}; "
                                  f"with --mock, {os.path.relpath(MOCK_OUT)})")
    ap.add_argument("--mock", action="store_true", help="write a synthetic index.json for UI work")
    ap.add_argument("--geo", default=DEFAULT_GEO, help="mir_geometry folder with runs/ext360_*/ (default %(default)s)")
    ap.add_argument("--flow", metavar="DIR",
                    help="folder with the flow index.json and flow_<id>.b64.txt files (default <geo>/viewer/flow)")
    ap.add_argument("--flyin", default=DEFAULT_FLYIN,
                    help="fly-in page copied to <out>/flyin.html (default: Eric's Mac path if it exists)")
    ap.add_argument("--extra", metavar="MANIFEST", help="free-point runs to add (e.g. runs/demo_cache/cached_demo_runs.json)")
    ap.add_argument("--extra-runs", metavar="DIR", help="folder with the extra run folders (default: the manifest's folder)")
    ap.add_argument("--into", metavar="BUNDLE", help="with --extra: merge them into BUNDLE/index.json and write nothing else")
    a = ap.parse_args(argv)
    if a.extra:
        if not a.into:
            ap.error("--extra needs --into BUNDLE (the bundle whose index.json gets the runs)")
        runs = build_extra(load_extra(a.extra), a.extra_runs or os.path.dirname(os.path.abspath(a.extra)),
                           control_dir=os.path.join(a.geo, "runs"))
        idx, n = merge_into(a.into, runs)
        print(f"{len(runs)} extra runs ({', '.join(r['id'] + ' ' + r['status'] for r in runs)}) -> "
              f"{os.path.join(a.into, 'index.json')}: {len(idx['runs'])} runs, {n} bytes")
        return 0
    if a.mock:
        out = a.out or MOCK_OUT
        idx = build_mock()
        n = write_json(idx, os.path.join(out, "index.json"))
        print(f"mock: {len(idx['runs'])} runs (all 'done', synthetic) -> {os.path.join(out, 'index.json')} ({n} bytes)")
        return 0
    out = a.out or DEFAULT_OUT
    flow_dir = a.flow or os.path.join(a.geo, "viewer", "flow")
    idx = build_v41(a.geo, flow_dir=flow_dir)
    total, nflow = 0, 0
    for r in idx["runs"]:
        if r["flow"]:
            name = os.path.basename(r["flow"]["file"])
            src = os.path.join(flow_dir, name)
            r["flow"]["file"] = f"flow/{name}"        # the router serves flow only from <viewer>/flow/
            if os.path.exists(src):
                total += _copy(src, os.path.join(out, "viewer", r["flow"]["file"]))
                nflow += 1
            else:
                print(f"  flow file listed but missing, left out: {src}")
                r["flow"] = None
    if nflow:
        total += write_json({r["id"]: r["flow"] for r in idx["runs"] if r["flow"]},
                            os.path.join(out, "viewer", "flow", "index.json"))
        total += write_viewer(out)
    total += write_json(idx, os.path.join(out, "index.json"))
    counts = {}
    for r in idx["runs"]:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    copied = []
    if a.flyin is None:
        print("  fly-in page: no default path on this machine, skipped (pass --flyin <file>)")
    elif os.path.exists(a.flyin):
        total += _copy(a.flyin, os.path.join(out, "flyin.html"))
        copied.append("flyin.html")
    else:
        print(f"  not found, skipped: {a.flyin}")
    print(f"{len(idx['runs'])} runs: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
          + f"; {nflow} flow files{' + viewer page' if nflow else ''}; copied {', '.join(copied) or 'nothing else'}; {total} bytes -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
