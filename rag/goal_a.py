"""Goal A (suppression) on the Mir page: the run setup schema, validation of the agent's setup cards, the library
match, KPI pass / fail, the agent context and the agent's tools. Spec: local_dev/agent_notes/goal-a-suppression/spec.md.

Every agent-editable input is declared once, in simulation/mir/simulation/conditions.json "agent_inputs" (type, unit,
bounds or enum, default, PSI ref) and the agent catalog extinguisher.agents (molar mass, crew toxicity, PSI backing).
scenarios.normalise_inputs / input_schema read it; this module, the propose_setup_runs tool schema and the Mir panel
controls are generated from it.

Setup (one run, normalised):
    {"nozzle": {"xyz": [x, y, z], "aim": "-x"} | None,      (a free point: there are no preset spots)
     "agent": <a key of extinguisher.agents> | None, "flow_l_s": float | None, "start_s": float | None,
     "mode": "discharge" | "none" | "fan_off" | "hatch_closed",
     "fan_on": bool, "hatch": "open" | "closed", "timing": "continuous"}
Discharge is continuous from start_s after ignition to the end of the run, with an unlimited supply (no duration).
For "none" the nozzle, agent and flow are empty. "fan_off" and "hatch_closed" still discharge; only the cabin
condition changes. Closing the core hatch also stops the intermodule fan (its duct runs through the hatchway).

KPI values (HRR vs baseline, crew CO2, crew min O2) are computed here from the run metrics, never by the model.
Targets are optional: the user states goals in chat, the agent passes them as numbers (propose_setup_runs "targets"),
and pass / fail is computed only for the targets given; with none, every pass is None and only values are reported.
Pure functions over a library dict ({"runs": [...]} as rag.mir_routes.library() returns); the HTTP routes are in
rag/mir_routes.py, the /api/ask wiring in rag/chat.py and rag/server.py.
"""
import functools
import json
import math
import sys

from . import config

SIMDIR = config.ROOT / "simulation" / "mir" / "simulation"
AIMS = ("+x", "-x", "+y", "-y", "+z", "-z")
MODES = ("discharge", "none", "fan_off", "hatch_closed")
TIMING = "continuous"          # the Goal A timing rule; library runs under any other rule never match exactly
# the KPI targets a user can state (all optional): heat release left <= X % of baseline, crew CO2 < Y %, crew min O2 > Z %
TARGET_KEYS = ("hrr_vs_baseline_pct", "crew_co2_pct", "crew_min_o2_pct")
# Measured 2026-11-15: one Goal A case (fire-zone mesh, 360 s simulated, 2 MPI processes, FDS 6.11.1) took about 5 min
# of wall time on Eric's Mac; rounded up for a busy machine.
FDS_MINUTES_PER_RUN = 6
QUICK_FLOWS = (2, 6, 20, 60)   # the stage-1 flow levels, offered as shortcuts; flow itself is any number within the bounds
NOZZLE_AREA_M2 = 0.01          # one fire-zone cell (simulation/mir/simulation/conditions.json extinguisher.nozzle_cell_m)


class Refused(ValueError):
    """A card's edits that cannot become a run; the message is the reason shown to the user and the model."""


# ---------------------------------------------------------------- setup normalisation

def scenarios():
    """simulation/mir/simulation/scenarios.py (stdlib only): the schema reader and validator."""
    if str(SIMDIR) not in sys.path:
        sys.path.insert(0, str(SIMDIR))
    import scenarios as sc  # noqa: PLC0415
    return sc


@functools.lru_cache(maxsize=4)
def _conditions_at(mtime: float) -> dict:
    return json.loads((SIMDIR / "conditions.json").read_text(encoding="utf-8"))


def conditions() -> dict:
    """conditions.json as written (re-read when it changes)."""
    return _conditions_at((SIMDIR / "conditions.json").stat().st_mtime)


def schema(C: dict | None = None) -> dict:
    """The agent-editable inputs, resolved: {"inputs": [...], "agents": {key: info}, "positions": {key: {label, dir}}}."""
    items = scenarios().input_schema(C or conditions())
    by = {i["key"]: i for i in items}
    return {"inputs": items, "agents": by["agent"].get("agents", {})}


def _inp(sch: dict, key: str) -> dict:
    items = sch["inputs"] if isinstance(sch, dict) else sch
    return next(i for i in items if i["key"] == key)


def mode_conditions(mode: str) -> dict:
    return {"discharge": {"fan_on": True, "hatch": "open"}, "none": {"fan_on": True, "hatch": "open"},
            "fan_off": {"fan_on": False, "hatch": "open"}, "hatch_closed": {"fan_on": False, "hatch": "closed"}}[mode]


def normalise(edits: dict, presets: dict, check_point=None, C: dict | None = None) -> tuple[dict, dict | None]:
    """Card edits -> (normalised setup, geometry check or None). Raises Refused with the reason.

    Levels, bounds and enums come from conditions.json (scenarios.normalise_inputs); the open-air check of an explicit
    xyz is done here with check_point(xyz) (rag.mir_routes, the voxel grid)."""
    if not isinstance(edits, dict):
        raise Refused("edits must be an object")
    e = dict(edits)
    if "flow" in e and "flow_l_s" not in e:
        e["flow_l_s"] = e.pop("flow")
    try:
        setup = scenarios().normalise_inputs(C or conditions(), e)
    except ValueError as err:
        raise Refused(str(err)) from None
    setup = {**setup, **mode_conditions(setup["mode"]), "timing": TIMING}
    geo = None
    nz = setup.get("nozzle")
    if nz and nz.get("xyz") is not None:
        geo = check_point(nz["xyz"]) if check_point else {"xyz": [round(float(v), 2) for v in nz["xyz"]], "checked": False}
        if geo.get("checked") and not geo.get("in_air"):
            raise Refused(f"nozzle at {geo['xyz']}: {geo.get('reason') or 'not in open cabin air'}")
        setup["nozzle"] = {**nz, "xyz": geo["xyz"]}
    return setup, geo


def page_patch(setup: dict, label: str | None = None) -> dict:
    """The patch for the Mir page's S.setup (the same set() the device panel calls): the nozzle is a point."""
    base = {"agent": setup["agent"], "flow": setup["flow_l_s"], "start_s": setup.get("start_s"), "fan": setup["fan_on"],
            "hatch": setup["hatch"], "mode": setup["mode"], "fire": 20, "discharge": "continuous"}
    nz = setup["nozzle"]
    if not nz:
        return {**base, "nozzle": None}
    return {**base, "nozzle": {"xyz": list(nz["xyz"]), "aim": nz["aim"], "label": label or "agent point", "source": "agent card"}}


def xyz_txt(xyz) -> str:
    return "(" + ", ".join(f"{float(v):.2f}" for v in xyz) + ")"


def describe(setup: dict) -> str:
    if setup["mode"] == "none":
        return "no discharge (baseline)"
    nz = setup["nozzle"]
    where = xyz_txt(nz["xyz"])
    tail = {"discharge": "", "fan_off": " · fan off", "hatch_closed": " · hatch closed"}[setup["mode"]]
    start = f" · from +{setup['start_s']:g} s" if setup.get("start_s") is not None else ""
    return f"{where} {nz['aim']} · {setup['agent']} · {_num(setup['flow_l_s'])} L/s{start}{tail}"


def _num(v):
    return "—" if v is None else f"{float(v):g}"


# ---------------------------------------------------------------- library runs in the Goal A schema

def run_setup(run: dict, presets: dict) -> dict:
    """A library run's setup in the Goal A schema (old runs carry spot / agent / flow / fan / discharge)."""
    s = run.get("setup") or {}
    if s.get("mode") in MODES and "timing" in s:
        out = {"start_s": None, **s, **mode_conditions(s["mode"])}
        nz = out.get("nozzle")
        if nz and nz.get("xyz") is None and nz.get("spot") in presets:   # a Goal A job from before the presets went
            out["nozzle"] = {"xyz": list(presets[nz["spot"]]["p"]), "aim": nz.get("aim") or presets[nz["spot"]]["dir"]}
        elif nz:
            out["nozzle"] = {"xyz": nz.get("xyz"), "aim": nz.get("aim")}
        return out
    hatch = s.get("hatch", "open")
    spot = s.get("spot")
    nz = s.get("nozzle") or {}
    if not spot and not nz.get("xyz"):
        mode = "none"
    elif hatch == "closed":
        mode = "hatch_closed"
    elif s.get("fan") is False:
        mode = "fan_off"
    else:
        mode = "discharge"
    timing = run.get("timing") or s.get("timing") or (
        "none" if mode == "none" else f"burst {s.get('discharge', 'standard')} (60 s start, 20 s)")
    nozzle = None
    if mode != "none":   # old preset runs become points (the preset's coordinate and default aim)
        pre = presets.get(nz.get("preset") or spot or "") or {}
        aim = nz.get("aim") if nz.get("aim") not in (None, "auto") else pre.get("dir")
        xyz = nz.get("xyz") or pre.get("p")
        nozzle = {"xyz": [float(v) for v in xyz] if xyz else None, "aim": aim}
    flow = s.get("flow_l_s", s.get("flow"))
    start = s.get("start_s")
    if start is None and mode != "none":   # the stage-1 burst started at FDS t = 60 s, 30 s after ignition
        start = 120.0 if s.get("discharge") == "late" else 30.0
    return {"nozzle": nozzle, "agent": s.get("agent") if mode != "none" else None,
            "flow_l_s": float(flow) if flow is not None and mode != "none" else None,
            "start_s": float(start) if start is not None and mode != "none" else None, "mode": mode, "fan_on": s.get("fan", True) is not False, "hatch": hatch, "timing": timing,
            "fire_kw": s.get("fire", 20)}


def goal_a_runs(lib: dict, presets: dict) -> list[dict]:
    """Library runs usable for Goal A: the extinguisher case (extinction on, 20 kW). The scenario sweep ran with
    extinction off and is left out."""
    out = []
    for r in lib.get("runs", []):
        if r.get("goal_a") is False or "extinction off" in str(r.get("stage", "")):
            continue
        s = run_setup(r, presets)
        if s.get("fire_kw", 20) != 20:
            continue
        out.append({**r, "goal_a_setup": s})
    return out


def run_alias(lib: dict, presets: dict) -> dict:
    """Neutral ids for the agent (R01, R02, ...): library ids such as ext_P2_CO2_q20 carry the old preset names."""
    return {r["id"]: f"R{i:02d}" for i, r in enumerate(goal_a_runs(lib, presets), 1)}


def differences(a: dict, b: dict) -> list[str]:
    """What differs between two Goal A setups, in words (a = asked, b = the library run)."""
    out = []
    if a["mode"] != b["mode"]:
        out.append(f"mode {a['mode']} vs {b['mode']}")
    if a["mode"] == b["mode"] == "none" and a["timing"] != b["timing"] and "none" not in (a["timing"], b["timing"]):
        out.append(f"timing {a['timing']} vs {b['timing']}")   # a baseline from an older model run is evidence only
    if a["mode"] != "none" and b["mode"] != "none":
        na, nb = a["nozzle"], b["nozzle"]
        d = nozzle_gap(na, nb)
        if d > MATCH_M:
            out.append(f"nozzle {d:.2f} m apart ({xyz_txt(na['xyz']) if na['xyz'] else '?'} vs {xyz_txt(nb['xyz']) if nb['xyz'] else '?'})")
        if na["aim"] != nb["aim"]:
            out.append(f"aim {na['aim']} vs {nb['aim']}")
        if a["agent"] != b["agent"]:
            out.append(f"agent {a['agent']} vs {b['agent']}")
        if abs((a["flow_l_s"] or 0) - (b["flow_l_s"] or 0)) > 1e-6:
            out.append(f"flow {_num(a['flow_l_s'])} vs {_num(b['flow_l_s'])} L/s")
        if a.get("start_s") is not None and b.get("start_s") is not None and abs(a["start_s"] - b["start_s"]) > 1e-6:
            out.append(f"start +{a['start_s']:g} vs +{b['start_s']:g} s")
        if a["timing"] != b["timing"]:
            out.append(f"timing {a['timing']} vs {b['timing']}")
    return out


MATCH_M = 0.35   # a finished run's nozzle this close (same aim, other inputs equal) is the same run


def nozzle_gap(na: dict, nb: dict) -> float:
    if not na or not nb or na.get("xyz") is None or nb.get("xyz") is None:
        return math.inf
    return math.dist(na["xyz"], nb["xyz"])


def _distance(a: dict, b: dict) -> float:
    d = 0.0
    for txt in differences(a, b):
        k = txt.split()[0]
        if k == "mode":   # discharge vs no discharge is the largest difference; between discharge modes, a cabin change
            d += 20 if "none" in (a["mode"], b["mode"]) else 4
        if k == "nozzle":
            g = nozzle_gap(a["nozzle"], b["nozzle"])
            d += 10 if not math.isfinite(g) else 3 + 4 * g
        d += {"aim": 2, "agent": 3, "timing": 4, "start": 1}.get(k, 0)
        if k == "flow":
            d += abs(math.log2((a["flow_l_s"] or 20) / (b["flow_l_s"] or 20)))
    if a["fan_on"] != b["fan_on"]:   # tie-break between cabin modes: hatch closed is nearer fan off than plain discharge
        d += .5
    return d


def match(setup: dict, runs: list[dict]) -> dict:
    """Library match: exact (same setup under the same timing rule), nearest (with the differences) or none."""
    if not runs:
        return {"kind": "none", "run": None, "differences": [], "note": "no Goal A runs in this library"}
    best = min(runs, key=lambda r: _distance(setup, r["goal_a_setup"]))
    diffs = differences(setup, best["goal_a_setup"])
    return {"kind": "nearest" if diffs else "exact", "run": best["id"], "differences": diffs,
            "run_setup": describe(best["goal_a_setup"]), "run_timing": best["goal_a_setup"]["timing"]}


# ---------------------------------------------------------------- KPI

def targets_of(t: dict | None) -> dict:
    """Only the targets actually given (no defaults). "knockdown_pct" is the old name of hrr_vs_baseline_pct."""
    t = dict(t or {})
    if "hrr_vs_baseline_pct" not in t and "knockdown_pct" in t:
        t["hrr_vs_baseline_pct"] = t["knockdown_pct"]
    out = {}
    for k in TARGET_KEYS:
        v = t.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0:
            out[k] = float(v)
    return out


def baseline_hrr(runs: list[dict]) -> tuple[float | None, str | None]:
    """Heat release of the no-discharge baseline (fan on, hatch open), the reference for knockdown. A Goal A run
    (current model, timing rule) wins over an older one."""
    for r in sorted(runs, key=lambda r: r["goal_a_setup"]["timing"] != TIMING):
        s = r["goal_a_setup"]
        if s["mode"] == "none" and s["fan_on"] and s["hatch"] == "open":
            m = r.get("metrics") or {}
            v = m.get("hrr_after") if m.get("hrr_after") is not None else m.get("peak_hrr")
            if v is not None:
                return float(v), r["id"]
    return None, None


def kpi(metrics: dict, base_hrr: float | None, targets: dict | None) -> dict:
    """Value per KPI, and pass true / false only when a target was given and the run has the value (else None)."""
    t = targets_of(targets)
    def judge(v, key, ok):
        return None if v is None or key not in t else ok(v, t[key])
    hrr = metrics.get("hrr_after")
    # heat release left after the discharge starts, as a share of the no-discharge baseline (87 % = only 13 % less)
    knock = round(100 * hrr / base_hrr, 1) if hrr is not None and base_hrr else None
    co2 = metrics.get("crew_co2")
    o2 = metrics.get("crew_min_o2")
    out = {
        "hrr_vs_baseline": {"value_pct": knock, "reduction_pct": None if knock is None else round(100 - knock, 1),
                      "meaning": "heat release remaining as a share of the no-discharge baseline (lower is better)",
                      "hrr_after_kw": hrr, "baseline_kw": base_hrr,
                      "target": f"<= {t['hrr_vs_baseline_pct']:g}% of baseline" if "hrr_vs_baseline_pct" in t else None,
                      "pass": judge(knock, "hrr_vs_baseline_pct", lambda v, x: v <= x)},
        "crew_co2": {"value_pct": None if co2 is None else round(100 * co2, 2),
                     "target": f"< {t['crew_co2_pct']:g}%" if "crew_co2_pct" in t else None,
                     "pass": judge(co2, "crew_co2_pct", lambda v, x: 100 * v < x)},
        "crew_min_o2": {"value_pct": None if o2 is None else round(100 * o2, 2),
                        "target": f"> {t['crew_min_o2_pct']:g}%" if "crew_min_o2_pct" in t else None,
                        "pass": judge(o2, "crew_min_o2_pct", lambda v, x: 100 * v > x)},
    }
    judged = [v["pass"] for v in out.values() if v["target"] is not None]
    out["all_pass"] = None if not judged or None in judged else all(judged)
    return out


KPI_FIELDS = ("agent_at_jet", "crew_co2", "crew_min_o2", "hrr_after", "peak_hrr", "jet_speed_at_flame_cm_s", "agent_kg", "t_out", "outcome")


def library_table(lib: dict, presets: dict, targets: dict | None) -> dict:
    runs = goal_a_runs(lib, presets)
    base, base_id = baseline_hrr(runs)
    rows = []
    for r in runs:
        m = r.get("metrics") or {}
        rows.append({"id": r["id"], "setup": describe(r["goal_a_setup"]), "timing": r["goal_a_setup"]["timing"],
                     "stage": r.get("stage"), "metrics": {k: m.get(k) for k in KPI_FIELDS}, "kpi": kpi(m, base, targets)})
    return {"targets": targets_of(targets), "baseline": {"run": base_id, "hrr_kw": base}, "runs": rows,
            "timing_rule": "Goal A: continuous discharge from the start time to the end of the run",
            "note": "Runs under another timing rule (e.g. a 20 s burst) are evidence only; they never match a Goal A setup exactly."}


# Fixed landmarks of the Kvant-1 scene (simulation frame, metres; simulation/mir/geometry/parts.json, conditions.json)
FRAME_TXT = "x along Kvant-1 from the core-module hatch (x = 0) aft toward Soyuz (+x), y to the left looking aft, z up (floor is -z)"
FIRE = [2.8, 1.0, -0.9]          # TGK candle jet origin; the flame blows -y across the aisle, about 1 m long
FLAME_END = [2.8, 0.0, -0.9]
CORE_HATCH = [0.0, 0.0, 0.0]     # the crew's hatch to the core module
SITUATION = ("Cabin (m; " + FRAME_TXT + "):\n"
             "  fire: jet from the TGK unit at (2.8, 1.0, -0.9), blowing -y across the aisle (flame about 1 m long)\n"
             "  fan inlet: x = 0, z 0.5-0.7, blowing +x (0.1 m3/s); the cabin air moves +x past the fire\n"
             "  crew: at the core hatch (0, 0, 0); the Soyuz hatch is at (5.8, 0, 0)\n"
             "  open cabin: radius ~1.9 m in the lab compartment (x 1.5-4.5), ~1.3 m inside the equipment banks; "
             "banks fill the floor (z < -1.3), ceiling (z > 1.2), left wall (y > 1.4) and right wall (y < -1.45)\n"
             "  directions: toward the hatch = -x, toward Soyuz = +x, left = +y, right = -y, up = +z, down = -z")
AIM_VEC = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0), "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1)}


def _flame_nearest(p):
    """The nearest point of the flame axis (FIRE to FLAME_END) to p."""
    a, b = FIRE, FLAME_END
    ab = [q - r for q, r in zip(b, a)]
    t = max(0.0, min(1.0, sum((pi - ai) * d for pi, ai, d in zip(p, a, ab)) / sum(d * d for d in ab)))
    return [ai + t * d for ai, d in zip(a, ab)]


def check_nozzle(args: dict, lib: dict, presets: dict, check_point=None) -> dict:
    """check_nozzle_point: the grid check (in air / snapped / wall-adjacent), where the flame is from the point,
    the distance to the core hatch and the nearest finished run within MATCH_M."""
    xyz, aim = args.get("xyz"), args.get("aim")
    if not isinstance(xyz, (list, tuple)) or len(xyz) != 3:
        raise ValueError("xyz must be [x, y, z] in m")
    if aim not in AIM_VEC:
        raise ValueError(f"aim must be one of {', '.join(AIM_VEC)}")
    asked = [round(float(v), 3) for v in xyz]
    chk = check_point(asked) if check_point else {"xyz": [round(v, 2) for v in asked], "checked": False}
    out = {"asked_xyz": asked, "aim": aim, **chk}
    p = chk.get("xyz") or asked
    if chk.get("checked") and not chk.get("in_air"):
        out["status"] = "not usable: " + (chk.get("reason") or "not in open cabin air") + "; pick another point"
    else:
        out["status"] = ("snapped to the nearest open cell" if chk.get("snapped_from") else "in open air") + \
                        (", next to a wall or panel" if chk.get("wall_adjacent") else "")
    q = _flame_nearest(p)
    v = [qi - pi for qi, pi in zip(q, p)]
    d = math.hypot(*v)
    u = [c / d for c in v] if d else [0.0, 0.0, 0.0]
    axis = max(range(3), key=lambda i: abs(u[i]))
    a = AIM_VEC[aim]
    cos = sum(x * y for x, y in zip(a, u))
    out["flame"] = {"distance_m": round(d, 2), "nearest_flame_point": [round(c, 2) for c in q],
                    "direction_to_flame": [round(c, 2) for c in u],
                    "main_axis_to_flame": ("+" if u[axis] >= 0 else "-") + "xyz"[axis],
                    "aim_vs_flame": "points at the flame" if cos > 0.7 else "partly toward the flame" if cos > 0.2 else "points away from or past the flame",
                    "aim_vs_fan": {"+x": "with the fan flow (co-flow)", "-x": "against the fan flow (opposed)"}.get(aim, "across the fan flow")}
    out["core_hatch_distance_m"] = round(math.dist(p, CORE_HATCH), 2)
    best = None
    for r in goal_a_runs(lib, presets):
        nz = r["goal_a_setup"].get("nozzle")
        g = nozzle_gap({"xyz": p}, nz) if nz else math.inf
        if g <= MATCH_M and (best is None or g < best[0]):
            best = (g, r)
    if best:
        g, r = best
        m = r.get("metrics") or {}
        out["nearest_finished_run"] = {"run": run_alias(lib, presets).get(r["id"], r["id"]), "distance_m": round(g, 2), "setup": describe(r["goal_a_setup"]),
                                       "timing": r["goal_a_setup"]["timing"], "same_aim": r["goal_a_setup"]["nozzle"]["aim"] == aim,
                                       "metrics": {k: m.get(k) for k in KPI_FIELDS}}
    else:
        out["nearest_finished_run"] = None
    out["note"] = (f"A card at this point reuses a finished run only within {MATCH_M} m, same aim and equal other inputs; "
                   "the server checks the card again.")
    return out


def _pct(v):
    return "—" if v is None else f"{v:g}%"


def _hrr(k):
    if k["value_pct"] is None:
        return "—"
    return f"{k['value_pct']:g}% of baseline" + (f" ({-k['reduction_pct']:+g}% heat release)" if k["reduction_pct"] else "")


def _pf(p):
    return "n/a" if p is None else "PASS" if p else "FAIL"


def context_text(lib: dict, presets: dict, targets: dict | None, setup: dict | None, history: list | None = None) -> str:
    """Layer 3 of the Goal A prompt (local_dev/agent_notes/goal-a-suppression/prompt_draft.md): the goals so far,
    the current setup, the cabin geometry and every finished run by nozzle xyz + aim, with the server's values."""
    tb = library_table(lib, presets, targets)
    al = run_alias(lib, presets)
    t = tb["targets"]
    stated = [f"heat release left <= {t['hrr_vs_baseline_pct']:g}% of the no-discharge baseline" if "hrr_vs_baseline_pct" in t else "",
              f"crew CO2 at the core hatch < {t['crew_co2_pct']:g}%" if "crew_co2_pct" in t else "",
              f"crew min O2 at the core hatch > {t['crew_min_o2_pct']:g}%" if "crew_min_o2_pct" in t else ""]
    stated = "; ".join(x for x in stated if x)
    lines = [("Goals sent with this request: " + stated + "." if stated else
              "Goals stated so far: none sent with this request; take them from the conversation below (pass them as numbers "
              "in propose_setup_runs 'targets'). If the engineer has stated none, ask once and report values without pass / fail."),
             f"Current setup: {describe(setup) if setup else 'not given'}.",
             SITUATION,
             f"Baseline (no discharge): {al.get(tb['baseline']['run'], 'none in the library')}"
             + (f", {tb['baseline']['hrr_kw']:g} kW." if tb["baseline"]["hrr_kw"] is not None else "."),
             "Finished runs (by nozzle coordinates; values from the server, quote them, do not recompute):",
             "id | nozzle xyz aim · agent · flow · start · mode | timing | agent at flame (vol frac) | crew CO2 | crew min O2 | HRR after (kW) | HRR vs baseline | jet speed at flame (cm/s) | agent kg | out"
             + (" | pass/fail HRR / CO2 / O2" if t else ""),
             "HRR vs baseline is the heat release LEFT as a share of the baseline: 87% means only 13% less heat release."]
    for r in tb["runs"]:
        m, k = r["metrics"], r["kpi"]
        lines.append(" | ".join(str(x) for x in (
            al.get(r["id"], r["id"]), r["setup"], r["timing"], "—" if m["agent_at_jet"] is None else m["agent_at_jet"],
            _pct(k["crew_co2"]["value_pct"]), _pct(k["crew_min_o2"]["value_pct"]), "—" if m["hrr_after"] is None else m["hrr_after"],
            _hrr(k["hrr_vs_baseline"]), "—" if m["jet_speed_at_flame_cm_s"] is None else m["jet_speed_at_flame_cm_s"],
            "—" if m["agent_kg"] is None else m["agent_kg"], m.get("outcome") or "—")
            + ((f"{_pf(k['hrr_vs_baseline']['pass'])} / {_pf(k['crew_co2']['pass'])} / {_pf(k['crew_min_o2']['pass'])}",) if t else ())))
    lines.append(tb["note"] + f" A card reuses a run only when its nozzle is within {MATCH_M} m with the same aim and every other input equal;"
                 f" a new FDS run takes about {FDS_MINUTES_PER_RUN} min (estimate).")
    turns = [h for h in (history or []) if isinstance(h, dict) and h.get("text")][-12:]
    if turns:   # goals stated earlier in the chat (the page sends the recent conversation)
        lines.append("Conversation so far (oldest first; the engineer's goals, if stated, are in here):")
        lines += [f"- {'engineer' if h.get('role') == 'user' else 'agent'}: {' '.join(str(h['text']).split())[:600]}" for h in turns]
    else:
        lines.append("Conversation so far: none (this is the first question).")
    return "\n".join(lines)


# ---------------------------------------------------------------- validation (the server call behind the cards)

def validate(edits: dict, lib: dict, presets: dict, targets: dict | None = None, check_point=None,
             name: str | None = None, C: dict | None = None) -> dict:
    """One card's edits -> {"accepted": True, setup, geometry, library, kpi, fds_minutes, apply} or {"accepted": False, reason}."""
    C = C or conditions()
    try:
        setup, geo = normalise(edits, presets, check_point, C)
    except Refused as e:
        return {"accepted": False, "reason": str(e)}
    runs = goal_a_runs(lib, presets)
    m = match(setup, runs)
    out = {"accepted": True, "setup": setup, "describe": describe(setup), "geometry": geo, "library": m,
           "card_library": "exists" if m["kind"] == "exact" else "new FDS run",
           "fds_minutes": None if m["kind"] == "exact" else FDS_MINUTES_PER_RUN,
           "apply": page_patch(setup, name)}
    nz = setup.get("nozzle")
    if nz:   # the nozzle as a point: both Mir pages place it by coordinates
        out["nozzle_xyz"] = list(nz["xyz"])
        out["nozzle_aim"] = nz["aim"]
    if m["kind"] == "exact":
        run = next(r for r in runs if r["id"] == m["run"])
        out["kpi"] = kpi(run.get("metrics") or {}, baseline_hrr(runs)[0], targets)
        out["metrics"] = {k: (run.get("metrics") or {}).get(k) for k in KPI_FIELDS}
    else:
        out["kpi"] = None
    if setup["agent"]:
        ag = C["extinguisher"]["agents"][setup["agent"]]
        out["agent_kg_per_min"] = round(agent_kg_per_s(_molar(ag), setup["flow_l_s"]) * 60, 3)
        out["agent_info"] = {"crew_toxic": ag.get("crew_toxic"), "crew_note": ag.get("crew_note"),
                             "psi_backed": bool(ag.get("psi")), "psi_note": ag.get("psi_note")}
    return out


def _molar(agent_entry: dict) -> float:
    m = agent_entry["molar_mass_g_mol"]
    return float(m["value"] if isinstance(m, dict) else m)


def agent_kg_per_s(molar_mass_g_mol: float, flow_l_s: float) -> float:
    """Ideal gas at 25 C, 101325 Pa (the same rule as simulation/mir/simulation/scenarios.py agent_mass_flow)."""
    return flow_l_s / 1000 * 101325 * molar_mass_g_mol / 1000 / (8.314462618 * 298.15)


# ---------------------------------------------------------------- one-variable sweeps

SWEEP_VARS = ("agent", "flow_l_s", "nozzle")   # the inputs a sweep may vary, one at a time
MAX_CARDS = 6
SWEEP_LABEL = {"agent": "agent", "flow_l_s": "flow", "nozzle": "nozzle"}
# differences() words -> the input they belong to (a nozzle move and an aim change are both the nozzle)
DIFF_VAR = {"nozzle": "nozzle", "aim": "nozzle", "agent": "agent", "flow": "flow_l_s", "start": "start_s",
            "mode": "mode", "timing": "timing"}


def _sweep_value_txt(vary: str, v) -> str:
    if vary == "nozzle":
        return f"{xyz_txt(v['xyz'])} {v['aim']}"
    if vary == "flow_l_s":
        return f"{_num(v)} L/s"
    return str(v)


def _check_sweep_value(vary: str, v):
    if vary == "agent" and not isinstance(v, str):
        raise Refused(f"sweep of agent: value {v!r} is not an agent key")
    if vary == "flow_l_s" and (isinstance(v, bool) or not isinstance(v, (int, float))):
        raise Refused(f"sweep of flow_l_s: value {v!r} is not a number in L/s")
    if vary == "nozzle" and not (isinstance(v, dict) and isinstance(v.get("xyz"), list) and len(v["xyz"]) == 3
                                 and all(isinstance(c, (int, float)) for c in v["xyz"]) and isinstance(v.get("aim"), str)):
        raise Refused(f"sweep of nozzle: value {v!r} is not an {{xyz: [x, y, z], aim}} point")


def expand_sweep(sw) -> list[dict]:
    """A sweep {base, vary, values, why, include_baseline} -> cards: the reference (the base), one card per value with only
    `vary` changed, then the no-discharge baseline when asked. Raises Refused with the reason."""
    if isinstance(sw, str):   # the model sometimes sends objects as JSON text
        try:
            sw = json.loads(sw)
        except ValueError:
            raise Refused("sweep is not valid JSON") from None
    if not isinstance(sw, dict):
        raise Refused("sweep must be an object {base, vary, values, why}")
    base, vary, values = sw.get("base"), sw.get("vary"), sw.get("values")
    if isinstance(base, str):
        try:
            base = json.loads(base)
        except ValueError:
            base = None
    if isinstance(values, str):
        try:
            values = json.loads(values)
        except ValueError:
            values = None
    if not isinstance(base, dict):
        raise Refused("sweep.base must be the reference setup's edits")
    if vary not in SWEEP_VARS:
        raise Refused(f"sweep.vary must be one of {', '.join(SWEEP_VARS)}")
    if not isinstance(values, list) or not values:
        raise Refused("sweep.values must list at least one value of the varied input")
    base = dict(base)
    if "flow" in base and "flow_l_s" not in base:
        base["flow_l_s"] = base.pop("flow")
    if base.get("mode") == "none":
        raise Refused("sweep.base must be a discharge setup; set include_baseline for the no-discharge run")
    if not isinstance(base.get("nozzle"), dict):
        raise Refused("sweep.base needs a nozzle {xyz, aim}")
    for v in values:
        _check_sweep_value(vary, v)
    why = str(sw.get("why") or "")
    label = SWEEP_LABEL[vary]
    ref = base.get(vary)
    ref_txt = _sweep_value_txt(vary, ref) if ref is not None else "default"
    cards = [{"name": f"Reference · {label} {ref_txt}", "why": why, "edits": base,
              "sweep": {"vary": vary, "role": "reference", "value": ref}}]
    seen = [ref]
    room = MAX_CARDS - 1 - (1 if sw.get("include_baseline") else 0)
    for v in values:
        if v in seen:
            continue
        seen.append(v)
        if len(cards) > room:
            break
        cards.append({"name": f"{label} {_sweep_value_txt(vary, v)}", "why": why, "edits": {**base, vary: v},
                      "sweep": {"vary": vary, "role": "variant", "value": v}})
    if len(cards) < 2:
        raise Refused(f"sweep.values only repeat the base's {label}; give at least one other value")
    if sw.get("include_baseline"):
        cards.append({"name": "Baseline · no discharge", "why": "The no-discharge run every card's heat release is compared with.",
                      "edits": {"mode": "none"}, "sweep": {"vary": vary, "role": "baseline", "value": None}})
    return cards


def changed_inputs(a: dict, b: dict) -> list[str]:
    """The inputs (agent, flow_l_s, nozzle, start_s, mode, timing) that differ between two normalised setups."""
    out = []
    for txt in differences(a, b):
        k = DIFF_VAR.get(txt.split()[0], txt.split()[0])
        if k not in out:
            out.append(k)
    return out


def one_variable_check(cards: list[dict]) -> None:
    """Plain cards (no sweep): refuse, in place, every accepted discharge card that changes more than one input from the
    first accepted discharge card, so no card set mixes two inputs. Baseline (mode none) cards are always kept."""
    ref = next((c for c in cards if c.get("accepted") and c["setup"]["mode"] != "none"), None)
    if ref is None:
        return
    for c in cards:
        if c is ref or not c.get("accepted") or c["setup"]["mode"] == "none":
            continue
        ch = changed_inputs(c["setup"], ref["setup"])
        if len(ch) > 1:
            c.update({"accepted": False, "reason": f"changes {' and '.join(ch)} at once from the first card '{ref['name']}': "
                                                   "change one input per card, or use sweep"})
            for k in ("apply", "kpi", "metrics", "nozzle_xyz", "nozzle_aim"):
                c.pop(k, None)


# ---------------------------------------------------------------- PSI evidence (fallback while the test DB is not local)

BASS_II = {"source": "BASS-II (Burning and Suppression of Solids II), Summary Report NASA/TM-20210011385, PMMA flames in the MSG flow duct",
           "quench_cm_s": 3, "blowoff_cm_s": 47,
           "finding": "PMMA flames quench when the opposed flow drops below about 3 cm/s and blow off near 47 cm/s; between them a weak opposed flow feeds the flame. "
                      "These are speeds AT the flame, not at a nozzle."}
CANDLE = {"source": "TGK oxygen candle (lithium perchlorate), Mir 1997 fire scene notes (simulation/mir/README.md, sources.md)",
          "o2_supply_pct_of_fuel_need": 181,
          "finding": "The candle supplies about 181% of the O2 its own fuel needs: diluting the cabin cannot starve the candle, it can only slow spread to nearby materials. "
                     "In the model the candle's O2 is a tracer (O2_JET) that does not feed the burner, so results are a best case."}


def evidence(flex_points: dict, flex_notes: dict | None = None, C: dict | None = None) -> dict:
    """FLEX limiting O2 per agent at 1 atm (from the PSI-69 experimental table in git), BASS-II flow thresholds, the
    candle O2 note, and what each flow level means at the nozzle exit."""
    groups: dict = {}
    for p in flex_points.get("points", []):
        if abs(p["p_atm"] - 1) > .13:
            continue
        g = groups.setdefault((p["agent"], p["fuel"]), {"burned": [], "died": []})
        g["died" if p["what"] == "died at once" else "burned"].append(p)
    flex = []
    for (agent, fuel), g in sorted(groups.items()):
        # the limit: the lowest O2 at which a droplet flame still lit, including flames that died at once at the limit
        # (Dext/D0 near 1); and the lowest O2 with a flame that burned on before going out
        lit = min(g["burned"] + g["died"], key=lambda p: p["o2"])
        low = min(g["burned"], key=lambda p: p["o2"]) if g["burned"] else None
        flex.append({"agent": agent, "fuel": fuel, "tests": len(g["burned"]) + len(g["died"]),
                     "limiting_o2": lit["o2"], "limit_test": lit["test"], "limit_flame": f"{lit['what']} (Dext/D0 {lit['dext_d0']})",
                     "lowest_o2_burning_on": None if not low else low["o2"], "burning_on_test": None if not low else low["test"]})
    lim = {}
    for row in flex:
        lim[row["agent"]] = min(lim.get(row["agent"], 1), row["limiting_o2"])
    C = C or conditions()
    cat = C["extinguisher"]["agents"]
    mm = {k: _molar(v) for k, v in cat.items()}
    need = {a: {"o2_limit": o2, "diluent_fraction_needed_in_air": round(1 - o2 / 0.21, 2)} for a, o2 in lim.items()}
    agents = {k: {"label": v.get("label"), "molar_mass_g_mol": mm[k], "moles_per_kg_vs_N2": round(mm["N2"] / mm[k], 2),
                  "crew_toxic": v.get("crew_toxic"), "crew_note": v.get("crew_note"),
                  "psi": "FLEX (PSI-69) limits below" if k in lim else None,
                  "psi_note": None if k in lim else (v.get("psi_note") or "no PSI test used this agent: say so; its effect is not backed by PSI data")}
              for k, v in cat.items()}
    exit_speed = {f: round(f / 1000 / NOZZLE_AREA_M2 * 100) for f in QUICK_FLOWS}   # cm/s at the 0.01 m2 outlet
    return {
        "flex": {"source": "FLEX (PSI-69), NASA PSI experimental table, data_preprocessed/psi-69_preprocess.csv, droplet flames at 1 atm",
                 "limits_by_agent_and_fuel": flex, "notes_from_conditions_json": flex_notes or {},
                 "dilution": need, "agents": agents,
                 "reading": "limiting_o2 = the lowest O2 at which a flame still lit with that agent as the balance. A lower limit means the agent "
                            "must push O2 further down before the flame dies, so the agent is weaker per mole (N2 weakest, CO2 strongest). "
                            "Per kg, He carries ~7x more moles than N2 and ~11x more than CO2. FLEX EIRD p12-13: CO2 is the ISS agent but not physiologically inert (crew)."},
        "bass_ii": BASS_II, "candle": CANDLE,
        "nozzle_exit_speed_cm_s": {"by_flow_l_s": exit_speed, "outlet_m2": NOZZLE_AREA_M2, "rule": "exit speed (cm/s) = flow (L/s) x 10",
                                   "note": "Exit speed at the nozzle, not at the flame: the jet slows and spreads over 0.5 m. Compare BASS-II with the run's jet speed at the flame (a velocity device in the new Goal A runs)."},
        "caveats": ["The candle's O2 is a tracer in the model: results are a best case.",
                    "The 0.2 m screening grid (0.1 m around the fire) supports rankings, not seconds.",
                    "FLEX are droplet flames, not a jet fire at Kvant-1 scale: context, not validation."]}


# ---------------------------------------------------------------- the agent's tools on the Mir page

def guide(C: dict | None = None) -> str:
    """Layer 2 of the Goal A prompt (prompt_draft.md v2): role, conversation order, inputs and bounds from conditions.json."""
    sch = schema(C)
    flow, start = _inp(sch, "flow_l_s"), _inp(sch, "start_s")
    ag = sch["agents"]
    agents = "; ".join(f"{k} ({v.get('label')}{', crew-toxic' if v.get('crew_toxic') else ''}{', PSI-backed' if v.get('psi') else ', NO PSI data'})"
                       for k, v in ag.items())
    return f"""

You help an engineer design a FIXED, AUTOMATIC fire-suppression system for Mir's Kvant-1 module: one or more
discharge heads mounted on the structure (panels, brackets), fed from an agent tank, that fire on their own when a
detector trips. The question behind it: could such a system have put out the 1997 oxygen-candle fire without the crew
fighting it? It is not a hand-held extinguisher. You work before any CFD is run (Goal A on the Mir 3D page). PSI data
is your main source; simulation runs only confirm what PSI suggests.

Conversation:
1. If the engineer has not said what matters (knock the fire down, crew CO2, crew O2, agent mass) or gave no limits,
   the FIRST sentence of your answer is ONE short question, e.g. "What matters most: knocking the fire down, crew CO2,
   or O2? Any limits?", and you stop there. Do not ask about anything else; never invent targets.
   Once they have said it, turn it into numbers in propose_setup_runs "targets": hrr_vs_baseline_pct (heat release LEFT
   as % of the no-discharge baseline; "halve it" = 50, "cut it by a third" = 66.7), crew_co2_pct (max), crew_min_o2_pct
   (min). The server judges pass / fail.
2. Built-in assumptions: everything else is fixed in the model. State it once, in one line, when it first matters:
   20 kW TGK candle fire on the left wall, cabin air at 1 atm and 21% O2, cabin fan 0.1 m3/s from the core hatch,
   0.2 m grid (0.1 m around the fire), and the no-discharge baseline run. The candle's O2 is a tracer (best case); read
   rankings, not seconds. Do not ask the engineer about them.
3. Every answer is grounded in PSI. Before answering anything (even the one-line goal question's follow-ups), fetch
   evidence: search_documents / query_tests / psi_evidence_goal_a. Every claim carries a [n] excerpt number or a test
   id (e.g. FLEX PSI-69 test C07M201, BASS-II). When PSI has nothing on a point, say so in one sentence; never fill the
   gap with general combustion science. The server sends an answer with no source back to you.
   Call show_answer_path once, as your last tool call before writing, in every answer that uses PSI material: the
   page draws it under your answer (question -> investigations -> key tests -> your cards -> Apply in 3D).
4. Choose nozzle points yourself. There are no preset spots and no named positions: a nozzle is an xyz point in metres
   plus an aim. Reason from PSI about flow direction (co-flow vs opposed flow: BASS / BASS-II, SLICE / CLD), the
   distance to the flame, and the crew at the core hatch. Compute points from the coordinates in the situation below
   (e.g. "20 cm toward the hatch" = x - 0.2). Check each candidate with check_nozzle_point before proposing it; move it
   if the point is in a wall or a panel. A fixed head is mounted on structure, so a point next to a panel ("wall
   adjacent") is fine, often preferable. For a position question, sweep the nozzle: 2-3 points with the same aim.
5. Propose runs as a ONE-VARIABLE SWEEP, so the engineer sees each input's own effect and never two inputs changed at
   once. Call propose_setup_runs with "sweep", writing at most one short line before the call: a base setup (prefer one
   that reuses a finished run, within {MATCH_M} m, same aim, same other inputs, so the reference costs nothing), the
   ONE input to vary ("agent", "flow_l_s" or "nozzle") and 1-4 values for it. The server builds the cards: the
   reference (the base) first, then one card per value with every other input copied from the base.
   Vary the input the question is about. If it names none, vary the one PSI says matters most for the stated goal and,
   in one line at the end of the answer, offer the next sweep (e.g. "Next: the same nozzle and agent, flow 6 / 20 /
   60 L/s"). Set include_baseline when the no-discharge baseline is not in the conversation yet.
   Plain "cards" are for one setup only (or a correction); a card that changes more than one input from the first card
   is refused. Each new run costs about {FDS_MINUTES_PER_RUN} min. The server validates each card and tells you which
   were refused and why; fix the sweep and call again.
6. After the cards are accepted, write the answer ONCE (about 200 words): what PSI says, which input the sweep varies
   and why those values, what to compare across the cards.
   The reader sees the text from every round, so never restate it. Quote the server's values; never compute KPI
   numbers yourself.
You never start a run: the engineer applies a card in 3D and runs it.

Inputs per run: nozzle xyz (m) + aim (+x -x +y -y +z -z; FDS vents face an axis), agent ({agents}; only CO2, N2 and He
have FLEX data: for another agent say its effect is not backed by PSI, and flag crew toxicity), flow
{flow["min"]:g}-{flow["max"]:g} L/s (nozzle exit speed in cm/s = flow x 10), discharge start {start["min"]:g}-{start["max"]:g} s after
ignition = the detection + actuation delay of the automatic system (default {start["default"]:g} s; then continuous to the end of the run, unlimited supply, no duration), mode (discharge,
none = the baseline, fan_off, hatch_closed = the core hatch closed, which also stops the fan).

"""


def propose_tool(C: dict | None = None) -> dict:
    """The propose_setup_runs tool, its edits schema generated from conditions.json agent_inputs."""
    sch = schema(C)
    mode, aim, agent = _inp(sch, "mode"), _inp(sch, "nozzle.aim"), _inp(sch, "agent")
    flow, start = _inp(sch, "flow_l_s"), _inp(sch, "start_s")
    xyz = _inp(sch, "nozzle.xyz")
    nozzle = {"type": "object", "additionalProperties": False, "required": ["xyz", "aim"], "properties": {
        "xyz": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3,
                "description": f"Nozzle position in {xyz.get('unit', 'm')} ({xyz.get('frame', '')})"},
        "aim": {"type": "string", "enum": list(aim["enum"])}}}
    edits = {"type": "object", "additionalProperties": False, "properties": {
        "nozzle": nozzle,
        "agent": {"type": "string", "enum": list(agent["enum"])},
        "flow_l_s": {"type": "number", "minimum": flow["min"], "maximum": flow["max"], "description": f"{flow.get('unit')}; default {flow['default']:g}"},
        "start_s": {"type": "number", "minimum": start["min"], "maximum": start["max"], "description": f"{start.get('unit')}; default {start['default']:g}"},
        "mode": {"type": "string", "enum": list(mode["enum"])}}}
    return {
        "name": "propose_setup_runs",
        "description": "Propose runs as cards the engineer can apply to the 3D view with one click. Give 'sweep' (preferred): a base "
                       "setup, the ONE input to vary and its values; the server builds the reference card and one card per value with "
                       "every other input copied from the base, so each card isolates that input's effect. 'cards' is for a single "
                       "setup; a card that changes more than one input from the first card is refused. The server validates each "
                       "card's edits (bounds, nozzle xyz against the cabin geometry, snapping within 0.5 m), matches it to the run "
                       f"library by coordinates (within {MATCH_M} m, same aim, other inputs equal: exists = reuse a finished run / "
                       "new FDS run) and returns the KPI pass / fail for library matches.",
        "input_schema": {"type": "object", "additionalProperties": False, "properties": {
            "targets": {"type": "object", "additionalProperties": False,
                        "description": "Only the goals the user stated in the conversation, as numbers; omit when none were stated",
                        "properties": {
                            "hrr_vs_baseline_pct": {"type": "number", "description": "heat release LEFT <= this % of the no-discharge baseline ('cut by half' = 50)"},
                            "crew_co2_pct": {"type": "number", "description": "crew CO2 at the core hatch below this %"},
                            "crew_min_o2_pct": {"type": "number", "description": "crew minimum O2 at the core hatch above this %"}}},
            "sweep": {"type": "object", "additionalProperties": False, "required": ["base", "vary", "values", "why"],
                      "description": "A one-variable sweep: the reference setup plus one card per value of the varied input",
                      "properties": {
                          "base": {**edits, "description": "The reference setup (a discharge setup with a nozzle); prefer one that reuses a finished run"},
                          "vary": {"type": "string", "enum": list(SWEEP_VARS), "description": "The one input that changes from card to card"},
                          "values": {"type": "array", "minItems": 1, "maxItems": MAX_CARDS - 2,
                                     "description": "Values of the varied input other than the base's: agent keys for 'agent', numbers in L/s "
                                                    "for 'flow_l_s', {xyz, aim} points for 'nozzle'",
                                     "items": {"anyOf": [{"type": "string", "enum": list(agent["enum"])},
                                                         {"type": "number", "minimum": flow["min"], "maximum": flow["max"]}, nozzle]}},
                          "include_baseline": {"type": "boolean", "description": "Also add the no-discharge baseline card"},
                          "why": {"type": "string", "description": "The PSI reason for varying this input over these values, with study and test ids"}}},
            "cards": {"type": "array", "minItems": 1, "maxItems": MAX_CARDS, "items": {"type": "object", "additionalProperties": False,
                "required": ["name", "edits", "why"], "properties": {
                    "name": {"type": "string", "description": "Short run name, e.g. 'N2 upstream, with the fan'"},
                    "edits": edits,
                    "why": {"type": "string", "description": "The PSI reason, with the study and test ids, in one or two sentences; say when an agent has no PSI backing"}}}}}}}


CHECK_TOOL = {
    "name": "check_nozzle_point",
    "description": "Check one candidate nozzle point before proposing it: whether it is in open cabin air on the FDS grid (or "
                   "snapped to the nearest open cell within 0.5 m, or next to a wall / panel), the distance and direction from it "
                   "to the flame and whether the aim points at it, with or against the fan flow, the distance to the core hatch "
                   f"(crew), and the nearest finished run within {MATCH_M} m with its values.",
    "input_schema": {"type": "object", "additionalProperties": False, "required": ["xyz", "aim"], "properties": {
        "xyz": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3, "description": "[x, y, z] in m"},
        "aim": {"type": "string", "enum": list(AIMS)}}}}

EVIDENCE_TOOL = {
    "name": "psi_evidence_goal_a",
    "description": "PSI evidence for extinguisher design from the preprocessed PSI tables in git: FLEX (PSI-69) lowest O2 still "
                   "burning per agent and fuel at 1 atm with test ids, the diluent fraction each agent needs in air, per-kg "
                   "comparison, the agent catalog (molar mass, crew toxicity, which agents have PSI backing), BASS-II quench "
                   "(~3 cm/s) and blowoff (~47 cm/s) speeds at the flame, the TGK candle O2 note, and nozzle exit speeds.",
    "input_schema": {"type": "object", "additionalProperties": False, "properties": {}}}


def tools() -> list[dict]:
    """The Goal A tools added to the chat's own (search_documents, query_tests, ...)."""
    return [propose_tool(), CHECK_TOOL, EVIDENCE_TOOL]


def run_tool(name: str, args: dict, ctx: dict):
    """-> (result text for the model, [(event, data)] for the browser). ctx: lib, presets, targets, check_point,
    flex_points, flex_notes."""
    if name == "check_nozzle_point":
        try:
            out = check_nozzle(args, ctx["lib"], ctx["presets"], ctx.get("check_point"))
        except (ValueError, TypeError) as e:
            out = {"error": str(e)}
        return json.dumps(out, ensure_ascii=False), []
    if name == "psi_evidence_goal_a":
        return json.dumps(evidence(ctx["flex_points"], ctx.get("flex_notes")), ensure_ascii=False), []
    if name == "propose_setup_runs":
        cards = []
        targets = targets_of(args.get("targets") if isinstance(args.get("targets"), dict) else ctx.get("targets")) or None
        al = run_alias(ctx["lib"], ctx["presets"])
        sweep = args.get("sweep")
        if sweep:
            try:
                raw = expand_sweep(sweep)
            except Refused as e:   # the whole sweep is unusable: tell the model why, so it calls again
                return json.dumps({"cards": [], "error": f"Sweep refused: {e}. Call propose_setup_runs again with a corrected sweep."}), []
        else:
            raw = args.get("cards") or []
        if isinstance(raw, str):   # the model sometimes sends the list as JSON text
            try:
                raw = json.loads(raw)
            except ValueError:
                raw = []
        for c in (raw if isinstance(raw, list) else [])[:MAX_CARDS]:
            if isinstance(c, str):
                try:
                    c = json.loads(c)
                except ValueError:
                    continue
            if not isinstance(c, dict):
                continue
            v = validate(c.get("edits") or {}, ctx["lib"], ctx["presets"], targets, ctx.get("check_point"),
                         str(c.get("name") or "")[:60] or None)
            cards.append({"name": str(c.get("name") or "run")[:60], "why": str(c.get("why") or "")[:500], "edits": c.get("edits"),
                          "targets": targets, **({"sweep": c["sweep"]} if c.get("sweep") else {}), **v})
        if not cards:   # nothing readable: say so, so the model calls again instead of telling the user there are cards
            return json.dumps({"cards": [], "error": "No card could be read. Call propose_setup_runs again with a 'sweep' "
                                                     "{base, vary, values, why}, or 'cards' as a JSON array of objects {name, edits, why}."}), []
        if not sweep:
            one_variable_check(cards)
        for_model = [{"name": c["name"], "accepted": c["accepted"],
                      **({"sweep_role": c["sweep"]["role"]} if c.get("sweep") else {}),
                      **({"reason": c["reason"]} if not c["accepted"] else {
            "setup": c["describe"], "library": c["card_library"], "match": {**c["library"], "run": al.get(c["library"].get("run"), c["library"].get("run"))},
            "geometry": c.get("geometry"), "kpi": c.get("kpi"), "fds_minutes": c.get("fds_minutes")})} for c in cards]
        note = ("The engineer now sees these cards with 'Apply in 3D'. Refused cards are shown with their reason; "
                "propose a corrected sweep or card if one was refused.")
        out = {"cards": for_model, "targets_used": targets, "note": note}
        if sweep:
            vary = cards[0]["sweep"]["vary"]
            out["sweep"] = {"vary": vary, "held_fixed": [k for k in ("nozzle", "agent", "flow_l_s", "start_s", "mode") if k != vary],
                            "compare": f"every card differs from the reference only in {SWEEP_LABEL[vary]}: read the card-to-card "
                                       f"change as the effect of {SWEEP_LABEL[vary]} alone"}
        if targets:   # the library judged against the user's stated goals, so the answer can quote pass / fail
            tb = library_table(ctx["lib"], ctx["presets"], targets)
            out["library_against_targets"] = [{"id": al.get(r["id"], r["id"]), "setup": r["setup"], "all_pass": r["kpi"]["all_pass"],
                                               **{k: {"value_pct": r["kpi"][k]["value_pct"], "pass": r["kpi"][k]["pass"]}
                                                  for k in ("hrr_vs_baseline", "crew_co2", "crew_min_o2")}} for r in tb["runs"]]
        else:
            out["targets_used"] = "none stated: report values only, no pass / fail"
        return json.dumps(out, ensure_ascii=False, default=str), [("setup_runs", cards)]
    raise ValueError(f"unknown tool {name}")
