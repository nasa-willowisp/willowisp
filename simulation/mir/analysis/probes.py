#!/usr/bin/env python3
"""Collect FDS probe results from mir/runs/<scenario>/ into analysis/out/results.json.

    python simulation/mir/analysis/probes.py

Per scenario: HRR history, every probe's history (decimated), and summary numbers that can be
compared with what the crew reported (flame ~1 m for minutes, dense smoke filling the station,
route to the Soyuz blocked).
"""
import csv
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MIR = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(MIR, "simulation"))
from scenarios import agent_mass_flow, apply_scenario, load, value  # noqa: E402

CREW = ("core_hatch", "module_center", "soyuz_hatch")
C_ALL = load()


def extinguisher_summary(C, t_hrr, hrr, t, series):
    """Numbers for one extinguisher run (scenarios with extinguisher.enabled). Times are s after the
    discharge starts; 'out' means HRR below 10 % of the design HRR, 'reignited' back above 50 %."""
    E, S = C["extinguisher"], C["fire_source"]
    q_fire = value(S["flame"]["hrr_kw"])
    t_fire_end = value(S["timing"]["fan_spinup_s"]) + value(S["timing"]["burn_s"])
    D = E["discharge"]
    t0, t1 = value(D["start_s"]), value(D["start_s"]) + value(D["duration_s"])
    out = {"position": E.get("position"), "agent": E.get("agent"), "flow": E.get("flow")}
    if E.get("agent"):
        out["agent_kg"] = round(agent_mass_flow(C) * value(D["duration_s"]), 3)
    t_out = next((round(a - t0, 1) for a, h in zip(t_hrr, hrr) if t0 <= a < t_fire_end and h < 0.1 * q_fire), None)
    out["t_out_after_discharge_s"] = t_out
    if t_out is not None:
        back = [a for a, h in zip(t_hrr, hrr) if t0 + t_out < a < t_fire_end and h > 0.5 * q_fire]
        out["reignited_s"] = round(back[0] - t0, 1) if back else None
    after = [h for a, h in zip(t_hrr, hrr) if t0 <= a < t_fire_end]
    out["mean_hrr_after_discharge_kw"] = round(sum(after) / len(after), 2) if after else None
    win = [i for i, a in enumerate(t) if t0 <= a <= t1 + 10]
    for k, f, name in (("flame_base_oxygen", min, "flame_base_min_o2"), ("flame_base_agent", max, "flame_base_max_agent")):
        if series.get(k) and win:
            out[name] = round(f(series[k][i] for i in win), 4)
    for p in CREW:
        for k, name in (("agent", "max_agent"), ("carbon_dioxide", "max_co2"), ("oxygen", "min_o2")):
            s = series.get(f"{p}_{k}")
            if s:
                out[f"{p}_{name}"] = round((min if k == "oxygen" else max)(s), 4)
    return out


def read_csv(path):
    rows = list(csv.reader(open(path)))
    head = [h.strip() for h in rows[1]]
    data = [[float(x) for x in r] for r in rows[2:] if r and r[0].strip()]
    return head, data


def decimate(data, n=150):
    step = max(1, len(data) // n)
    out = data[::step]
    if out[-1] is not data[-1]:
        out.append(data[-1])
    return out


def first_time(times, values, test):
    for t, v in zip(times, values):
        if test(v):
            return round(t, 1)
    return None


def main():
    res = {"scenarios": {}, "notes": [
        "Visibility < 3 m is used as 'smoke blocks the route' (a rough wayfinding threshold).",
        "FDS caps visibility at 30 m, so 30 means clear air.",
        "Coarse grid (dx = 0.2 m): trends and timing, not local flame structure."]}
    for d in sorted(glob.glob(os.path.join(MIR, "runs", "*"))):
        name = os.path.basename(d)
        devc = glob.glob(os.path.join(d, "*_devc.csv"))
        hrr = glob.glob(os.path.join(d, "*_hrr.csv"))
        if not devc or not hrr:
            continue
        hh, hd = read_csv(hrr[0])
        dh, dd = read_csv(devc[0])
        done = "STOP: FDS completed successfully" in open(os.path.join(d, "run.log")).read()
        t = [r[0] for r in dd]
        series = {}
        for j, k in enumerate(dh[1:], start=1):
            series[k] = [row[j] for row in dd]
        summ = {"completed": done, "t_last_s": round(t[-1], 1),
                "peak_hrr_kw": round(max(r[1] for r in hd), 1)}
        for probe in ("soyuz_hatch", "core_hatch", "module_center", "opposite_wall", "soyuz_om", "core_ro"):
            vis, tmp = series.get(f"{probe}_visibility"), series.get(f"{probe}_temperature")
            if vis:
                summ[f"{probe}_vis_below_3m_s"] = first_time(t, vis, lambda v: v < 3)
                summ[f"{probe}_min_vis_m"] = round(min(vis), 2)
            if tmp:
                summ[f"{probe}_max_temp_c"] = round(max(tmp), 1)
            co = series.get(f"{probe}_carbon_monoxide")
            if co:
                summ[f"{probe}_max_co_ppm"] = round(max(co) * 1e6, 0)
        if name in C_ALL["scenarios"]:
            Cs = apply_scenario(C_ALL, name)
            if Cs.get("extinguisher", {}).get("enabled"):
                summ["extinguisher"] = extinguisher_summary(Cs, [r[0] for r in hd], [r[1] for r in hd], t, series)
        res["scenarios"][name] = {
            "summary": summ,
            "hrr": [[round(r[0], 1), round(r[1], 2)] for r in decimate(hd)],
            "t": [round(x, 1) for x in [r[0] for r in decimate(dd)]],
            "probes": {k: [round(v, 5) for v in [row[j] for row in decimate(dd)]]
                       for j, k in enumerate(dh[1:], start=1)},
        }
    os.makedirs(os.path.join(HERE, "out"), exist_ok=True)
    out = os.path.join(HERE, "out", "results.json")
    json.dump(res, open(out, "w"))
    for k, v in res["scenarios"].items():
        print(k, json.dumps(v["summary"]))


if __name__ == "__main__":
    main()
