#!/usr/bin/env python3
"""Build the run library bundle (index.json + viewer + flow files + fly-in page) for the app.

    python simulation/mir/library/export.py                  # real runs -> simulation/mir/library/dist/
    python simulation/mir/library/export.py --out data/sim   # the app's default WILLOWISP_SIM_DIR
    python simulation/mir/library/export.py --mock           # synthetic index -> simulation/mir/library/mock/index.json

Real mode reads analysis/out/results.json (analysis/probes.py) and resolves every scenario's
parameters from simulation/conditions.json (scenarios.load + apply_scenario). Status: "done" when
results.json has it with completed true, "failed" / "running" when completed is false (see run_status), "pending" when only the
input .fds exists. It copies viewer/dist/flow/* to <out>/viewer/flow/, viewer/dist/index.html to
<out>/viewer/index.html and the fly-in page (--flyin) to <out>/flyin.html when they exist.

Status "running" = still being written by FDS (completed false, no error line in run.log, t_last_s
below t_end_s); "failed" = a real crash (FDS error / STOP line, or it stopped short with no STOP).
Every done run with a discharge also gets derived metrics (see add_derived): knockdown_mean_hrr_kw,
knockdown_pct, min_hrr_after_discharge_kw, crew_co2_excess and outcome.

Mock mode writes every scenario id as "done" with made-up, clearly synthetic numbers (no flow
files) so the UI can be built before the FDS runs finish. It is deterministic: rerunning it gives
the same bytes. Standard library only (scenarios.py is stdlib too).
"""
import argparse
import datetime
import json
import math
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MIR = os.path.dirname(HERE)
SIM = os.path.join(MIR, "simulation")
INPUTS = os.path.join(SIM, "inputs")
RUNS_DIR = os.path.join(MIR, "runs")   # FDS output folders (run.log lives here)
RESULTS = os.path.join(MIR, "analysis", "out", "results.json")
VIEWER_DIST = os.path.join(MIR, "viewer", "dist")
DEFAULT_OUT = os.path.join(HERE, "dist")
MOCK_OUT = os.path.join(HERE, "mock")
_FLYIN_EAGER = "/Users/eric/ws/0_misc/school/nasa_apps/local_dev/modeling/mir_exterior/viewer/mir_fire_flyin.html"
DEFAULT_FLYIN = _FLYIN_EAGER if os.path.exists(_FLYIN_EAGER) else None   # Eric's Mac path; None elsewhere
sys.path.insert(0, SIM)
from scenarios import agent_mass_flow, apply_scenario, load, value  # noqa: E402

SCHEMA = "willowisp.mir.library/1"
CASE = "mir_kvant1_1997"
ATMOSPHERES = {"cabin": {"o2": 0.21, "p_kpa": 101.325, "label": "Mir cabin"},
               "moon": {"o2": 0.30, "p_kpa": 70.3, "label": "Moon Base"}}
MOCK_GENERATED = "2026-11-15T00:00:00+09:00"   # fixed so --mock is byte-for-byte repeatable
SCENARIO_LABELS = {
    "baseline": "Baseline · 20 kW · fan on · 5 min burn",
    "fan_off": "Fan off",
    "short_90s": "Short burn · 90 s",
    "long_14min": "Long burn · 14 min",
    "hrr_40kw": "Bigger fire · 40 kW",
    "moon_base": "Moon Base atmosphere · 30 % O2, 70.3 kPa",
    "ext_control": "Control · extinction on, no discharge",
}
VARIANT_LABELS = {"fan_off": "fan off", "late": "late discharge", "hrr40": "40 kW fire", "moon": "Moon Base"}
PROBES = ("soyuz_hatch", "core_hatch", "module_center", "opposite_wall", "soyuz_om", "core_ro")
CREW = ("core_hatch", "module_center", "soyuz_hatch")


# ---------------------------------------------------------------- params
def _num(v):
    f = float(v)
    return int(f) if f.is_integer() else round(f, 6)


def group_of(sid):
    if sid == "moon_base" or sid.endswith("_moon"):
        return "moon"
    if sid == "ext_control":
        return "control"
    if sid.startswith("ext_"):
        return "extinguisher"
    return "scenario"


def params_of(Cs):
    IC, S = Cs["initial_conditions"], Cs["fire_source"]
    o2 = value(IC["o2_volume_fraction"])
    p_kpa = value(IC["pressure_pa"]) / 1000
    atm = "moon" if abs(o2 - 0.30) < 1e-6 and abs(p_kpa - 70.3) < 1e-6 else "cabin"
    fan = value(Cs["boundaries"]["cabin_fan"]["volume_flow_m3_s"])
    E = Cs.get("extinguisher", {})
    ext = None
    if E.get("enabled") and E.get("agent"):
        D = E["discharge"]
        ext = {"position": E["position"], "agent": E["agent"],
               "flow_l_s": _num(round(value(E["flows"][E["flow"]]) * 1000, 6)),
               "start_s": _num(value(D["start_s"])), "duration_s": _num(value(D["duration_s"]))}
    return {"atmosphere": atm, "o2": _num(o2), "p_kpa": _num(p_kpa), "fan_on": fan > 0,
            "fan_flow_m3_s": _num(fan), "hrr_kw": _num(value(S["flame"]["hrr_kw"])),
            "burn_s": _num(value(S["timing"]["burn_s"])), "t_end_s": _num(value(S["timing"]["t_end_s"])),
            "ext": ext}


def label_of(sid, C, params):
    if sid in SCENARIO_LABELS:
        return SCENARIO_LABELS[sid]
    ext = params.get("ext")
    if ext:
        pos = C["extinguisher"]["positions"][ext["position"]]["label"]
        lab = f"{ext['position']} {pos} · {ext['agent']} · {ext['flow_l_s']:g} L/s"
        m = re.match(r"ext_P\d_[A-Za-z0-9]+_q\d+_(.+)$", sid)
        if m:
            lab += " · " + VARIANT_LABELS.get(m.group(1), m.group(1).replace("_", " "))
        return lab
    return sid.replace("_", " ")


def positions_of(C):
    """Nozzle centre of each position: centre of the bounding box of the AGENT vents in
    inputs/kvant1_ext_<P>_CO2_q20.fds (make_inputs.nozzle() writes them, tagged SURF_ID='AGENT')."""
    out = {}
    for p, d in C["extinguisher"]["positions"].items():
        xyz = None
        path = os.path.join(INPUTS, f"kvant1_ext_{p}_CO2_q20.fds")
        if os.path.exists(path):
            boxes = []
            for line in open(path, encoding="utf-8"):
                m = re.match(r"&VENT XB=([-0-9.,]+), SURF_ID='AGENT'", line)
                if m:
                    boxes.append([float(v) for v in m.group(1).split(",")])
            if boxes:
                xyz = [round((min(b[2 * a] for b in boxes) + max(b[2 * a + 1] for b in boxes)) / 2, 4)
                       for a in range(3)]
        out[p] = {"label": d["label"], "about": d.get("about", ""), "dir": d["dir"], "xyz": xyz}
    return out


def factors_of(runs, positions):
    def levels(get):
        seen = []
        for r in runs:
            v = get(r["params"])
            if v is not None and v not in seen:
                seen.append(v)
        return seen
    ext = lambda k: (lambda p: (p["ext"] or {}).get(k))   # noqa: E731
    pos = levels(ext("position"))
    return {"atmosphere": [a for a in ATMOSPHERES if a in levels(lambda p: p["atmosphere"])],
            "fan_on": [v for v in (True, False) if v in levels(lambda p: p["fan_on"])],
            "hrr_kw": sorted(levels(lambda p: p["hrr_kw"])),
            "ext_position": ([None] if any(r["params"]["ext"] is None for r in runs) else [])
            + [p for p in positions if p in pos],
            "ext_agent": levels(ext("agent")),
            "ext_flow_l_s": sorted(levels(ext("flow_l_s"))),
            "discharge_start_s": sorted(levels(ext("start_s")))}


def flatten(summary):
    m = {k: v for k, v in summary.items() if k != "extinguisher"}
    m.update(summary.get("extinguisher") or {})
    return m


def _index(runs, C, mock, generated, note=None):
    pos = positions_of(C)
    idx = {"schema": SCHEMA, "mock": mock, "generated": generated, "case": CASE}
    if note:
        idx["note"] = note
    idx.update({"atmospheres": ATMOSPHERES, "positions": pos, "factors": factors_of(runs, pos), "runs": runs})
    return idx


# ---------------------------------------------------------------- status
_ERR_LINE = re.compile(r"ERROR|forrtl|Segmentation|Numerical Instability|STOP: (?!FDS completed successfully)", re.I)


def run_status(sid, summary, t_end_s, runs_dir=None):
    """done | running | failed for a run that has results. "running" = FDS is still writing it."""
    if summary.get("completed"):
        return "done"
    log = os.path.join(runs_dir or RUNS_DIR, sid, "run.log")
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
        out, back = m.get("t_out_after_discharge_s"), m.get("reignited_s")
        if out is not None and back is None:
            m["outcome"] = "out"
        elif out is not None:
            m["outcome"] = "relit"
        elif (m["knockdown_pct"] or 0) >= 0.2:
            m["outcome"] = "reduced"
        else:
            m["outcome"] = "none"


# ---------------------------------------------------------------- real
def build_real(results_path=RESULTS, flow_dir=os.path.join(VIEWER_DIST, "flow")):
    C = load()
    res = {}
    if os.path.exists(results_path):
        res = json.load(open(results_path, encoding="utf-8")).get("scenarios", {})
    flow_index = {}
    fi = os.path.join(flow_dir, "index.json")
    if os.path.exists(fi):
        flow_index = json.load(open(fi, encoding="utf-8"))
    runs, skipped, fire_end = [], [], {}
    for sid in C["scenarios"]:
        Cs = apply_scenario(C, sid)
        params = params_of(Cs)
        r = res.get(sid)
        if r is not None:
            status = run_status(sid, r.get("summary", {}), params["t_end_s"])
        elif os.path.exists(os.path.join(INPUTS, f"kvant1_{sid}.fds")):
            status = "pending"
        else:
            skipped.append(sid)
            continue
        flow = None
        if sid in flow_index:
            f = flow_index[sid]
            flow = {"file": f.get("file", f"flow/flow_{sid}.b64.txt"), "frames": f.get("frames"), "bytes": f.get("bytes")}
        fire_end[sid] = value(Cs["fire_source"]["timing"]["fan_spinup_s"]) + params["burn_s"]
        runs.append({"id": sid, "label": label_of(sid, C, params), "group": group_of(sid), "params": params,
                     "status": status, "metrics": flatten(r["summary"]) if r else {},
                     "series": {"hrr": r.get("hrr", []) if r else []}, "flow": flow})
    add_derived(runs, fire_end)
    extra = sorted(set(res) - set(C["scenarios"]))
    gen = datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")
    return _index(runs, C, False, gen), skipped, extra


# ---------------------------------------------------------------- mock
POS_EFF = {"P1": 1.0, "P2": 0.8, "P3": 0.6, "P4": 0.5, "P5": 0.3, "P6": 0.15}
AGENT_EFF = {"CO2": 1.0, "N2": 0.7, "He": 0.5}


def _r(v, n=1):
    return None if v is None else round(v, n)


def _mock_one(sid, Cs, p):
    """Made-up but self-consistent numbers. Smoke arrives later with the fan off, sooner with a
    bigger fire; an extinguisher run puts the fire out faster the higher pos x agent x flow."""
    t_ign = value(Cs["fire_source"]["timing"]["fan_spinup_s"])
    hrr, burn, t_end = p["hrr_kw"], p["burn_s"], p["t_end_s"]
    t_fire_end = t_ign + burn
    ext, E = p["ext"], Cs.get("extinguisher", {})
    base_o2 = p["o2"]
    # extinguisher effect: eff > 3 puts the fire out; eff < 8 lets it re-ignite 30 s later
    t_out = t_back = None
    eff = 0.0
    if ext:
        eff = POS_EFF[ext["position"]] * AGENT_EFF[ext["agent"]] * ext["flow_l_s"]
        eff *= (20.0 / hrr) * (0.7 if p["atmosphere"] == "moon" else 1.0) * (1.0 if p["fan_on"] else 1.2)
        if eff >= 3:
            t_out = round(min(120.0, 60.0 / eff + 1.0), 1)
            if eff < 8:
                t_back = round(t_out + 30.0, 1)
    t0 = ext["start_s"] if ext else None
    n = 40
    hrr_series = []
    for i in range(n):
        t = round(t_end * i / (n - 1), 1)
        h = 0.0 if t < t_ign else hrr * min(1.0, (t - t_ign) / 5.0)
        if t > t_fire_end:
            h = hrr * max(0.0, 1 - (t - t_fire_end) / 5.0)
        if h > 0:
            h *= 1 + 0.04 * math.sin(0.7 * i)
        if t_out is not None and t0 + t_out <= t < t_fire_end and (t_back is None or t < t0 + t_back):
            h = 0.3
        elif ext and t_out is None and eff >= 1.0 and t0 <= t < t_fire_end:
            h *= 0.5 if eff >= 2 else 0.9   # weak discharge: fire "reduced" (eff 2-3) or barely changed
        hrr_series.append([t, round(h, 2)])
    fired_s = min(burn, t_end - t_ign)
    if t_out is not None:
        fired_s = t0 - t_ign + t_out + (max(0.0, t_fire_end - t0 - t_back) if t_back is not None else 0.0)
    m = {"completed": True, "t_last_s": float(t_end), "peak_hrr_kw": round(hrr * 1.06, 1)}
    # smoke: arrival s after ignition grows with distance from the fire (x = 2.8 m) and with the fan off
    dist = {"soyuz_hatch": 3.0, "core_hatch": 2.8, "module_center": 0.2, "opposite_wall": 0.0,
            "soyuz_om": 5.1, "core_ro": 6.6}
    speed = (0.06 if p["fan_on"] else 0.012) * math.sqrt(hrr / 20.0)
    for probe in PROBES:
        arr = t_ign + 10 + dist[probe] / speed
        smoky = fired_s > 45 + dist[probe] * 15 and arr < t_end
        m[f"{probe}_vis_below_3m_s"] = _r(arr) if smoky else None
        m[f"{probe}_min_vis_m"] = round(max(0.4, 30.0 * math.exp(-fired_s / (60.0 + 40 * dist[probe]))) if fired_s > 0 else 30.0, 2)
        m[f"{probe}_max_temp_c"] = round(25 + hrr * 1.5 * math.exp(-dist[probe]) * min(1.0, fired_s / 120), 1)
        m[f"{probe}_max_co_ppm"] = float(round(4.0 * hrr * fired_s / 60.0 / (1 + dist[probe])))
    if E.get("enabled"):
        x = {"position": ext["position"] if ext else None, "agent": ext["agent"] if ext else None,
             "flow": E.get("flow") if ext else None}
        if ext:
            x["agent_kg"] = round(agent_mass_flow(Cs) * ext["duration_s"], 3)
        x["t_out_after_discharge_s"] = t_out
        if t_out is not None:
            x["reignited_s"] = t_back
        win = [h for t, h in hrr_series if (t0 if ext else 60) <= t < t_fire_end]
        x["mean_hrr_after_discharge_kw"] = round(sum(win) / len(win), 2) if win else None
        dil = min(0.6, 0.02 * eff)
        x["flame_base_min_o2"] = round(base_o2 * (1 - dil) - 0.03, 4)
        if ext:
            x["flame_base_max_agent"] = round(dil, 4)
        for probe in CREW:
            share = 0.01 * (x.get("agent_kg") or 0) / (1 + dist[probe])
            if ext:
                x[f"{probe}_max_agent"] = round(share, 4)
            co2 = 0.002 * hrr / 20 * min(1.0, fired_s / 120) + (share if ext and ext["agent"] == "CO2" else 0)
            x[f"{probe}_max_co2"] = round(co2, 4)
            x[f"{probe}_min_o2"] = round(base_o2 - 0.004 * hrr / 20 - share * base_o2, 4)
        m.update(x)
    return m, {"hrr": hrr_series}


def build_mock():
    C = load()
    runs, fire_end = [], {}
    for sid in C["scenarios"]:
        Cs = apply_scenario(C, sid)
        params = params_of(Cs)
        fire_end[sid] = value(Cs["fire_source"]["timing"]["fan_spinup_s"]) + params["burn_s"]
        metrics, series = _mock_one(sid, Cs, params)
        runs.append({"id": sid, "label": label_of(sid, C, params), "group": group_of(sid), "params": params,
                     "status": "done", "metrics": metrics, "series": series, "flow": None})
    add_derived(runs, fire_end)
    return _index(runs, C, True, MOCK_GENERATED,
                  note="synthetic numbers for UI development; not simulation results")


# ---------------------------------------------------------------- main
def write_json(obj, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    text = json.dumps(obj, separators=(",", ":"), ensure_ascii=False) + "\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return len(text.encode())


def _copy(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copyfile(src, dst)
    return os.path.getsize(dst)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", help=f"bundle directory (default {os.path.relpath(DEFAULT_OUT)}; "
                                  f"with --mock, {os.path.relpath(MOCK_OUT)})")
    ap.add_argument("--mock", action="store_true", help="write a synthetic index.json for UI work")
    ap.add_argument("--flyin", default=DEFAULT_FLYIN,
                    help="fly-in page copied to <out>/flyin.html (default: Eric's Mac path if it exists)")
    ap.add_argument("--results", default=RESULTS, help="results.json from analysis/probes.py")
    a = ap.parse_args(argv)
    if a.mock:
        out = a.out or MOCK_OUT
        idx = build_mock()
        n = write_json(idx, os.path.join(out, "index.json"))
        print(f"mock: {len(idx['runs'])} runs (all 'done', synthetic) -> {os.path.join(out, 'index.json')} ({n} bytes)")
        return 0
    out = a.out or DEFAULT_OUT
    idx, skipped, extra = build_real(a.results)
    total = write_json(idx, os.path.join(out, "index.json"))
    counts = {}
    for r in idx["runs"]:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    flow_src = os.path.join(VIEWER_DIST, "flow")
    nflow = 0
    if os.path.isdir(flow_src):
        for f in sorted(os.listdir(flow_src)):
            if f == "index.json" or f.endswith(".b64.txt"):
                total += _copy(os.path.join(flow_src, f), os.path.join(out, "viewer", "flow", f))
                nflow += 1
    copied = []
    for src, dst in ((os.path.join(VIEWER_DIST, "index.html"), os.path.join(out, "viewer", "index.html")),
                     (a.flyin, os.path.join(out, "flyin.html"))):
        if src is None:
            print("  fly-in page: no default path on this machine, skipped (pass --flyin <file>)")
        elif os.path.exists(src):
            total += _copy(src, dst)
            copied.append(os.path.relpath(dst, out))
        else:
            print(f"  not found, skipped: {src}")
    print(f"{len(idx['runs'])} runs: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
          + f"; {nflow} flow files; copied {', '.join(copied) or 'nothing else'}; {total} bytes -> {out}")
    if not os.path.exists(a.results):
        print(f"  no results file at {a.results}: every run is pending (run analysis/probes.py)")
    if skipped:
        print(f"  no input and no result, left out: {', '.join(skipped)}")
    if extra:
        print(f"  in results.json but not in conditions.json, left out: {', '.join(extra)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
