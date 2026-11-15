"""Goal A (suppression) on the Mir page: the run setup schema, validation of the agent's setup cards, the library
match, KPI pass / fail, the agent context and the agent's tools. Spec: local_dev/agent_notes/goal-a-suppression/spec.md.

Every agent-editable input is declared once, in simulation/mir/simulation/conditions.json "agent_inputs" (type, unit,
bounds or enum, default, PSI ref) and the agent catalog extinguisher.agents (molar mass, crew toxicity, PSI backing).
scenarios.normalise_inputs / input_schema read it; this module, the propose_setup_runs tool schema and the Mir panel
controls are generated from it.

Setup (one run, normalised):
    {"nozzle": {"spot": "P5" | None, "xyz": [x, y, z] | None, "aim": "-x"} | None,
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
    return {"inputs": items, "agents": by["agent"].get("agents", {}), "positions": by["nozzle.spot"].get("positions", {})}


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
    elif nz and nz.get("spot") and presets and nz["spot"] not in presets:
        raise Refused(f"nozzle spot {nz['spot']} has no coordinate in the 3D scene")
    return setup, geo


def page_patch(setup: dict, presets: dict, nearest_spot=None, label: str | None = None) -> dict:
    """The patch for the Mir page's S.setup (the same set() the device panel calls)."""
    base = {"agent": setup["agent"], "flow": setup["flow_l_s"], "start_s": setup.get("start_s"), "fan": setup["fan_on"],
            "hatch": setup["hatch"], "mode": setup["mode"], "fire": 20, "discharge": "continuous"}
    nz = setup["nozzle"]
    if not nz:
        return {**base, "spot": None, "nozzle": None}
    if nz["spot"]:
        pre = presets[nz["spot"]]
        if nz["aim"] == pre["dir"]:
            return {**base, "spot": nz["spot"], "nozzle": None}
        return {**base, "spot": nz["spot"], "nozzle": {"xyz": list(pre["p"]), "aim": nz["aim"], "label": label or f"{nz['spot']} aimed {nz['aim']}",
                                                       "source": "agent card", "preset": nz["spot"]}}
    spot = nearest_spot(nz["xyz"])[0] if nearest_spot else None
    return {**base, "spot": spot, "nozzle": {"xyz": nz["xyz"], "aim": nz["aim"], "label": label or "agent xyz", "source": "agent card"}}


def describe(setup: dict) -> str:
    if setup["mode"] == "none":
        return "no discharge (baseline)"
    nz = setup["nozzle"]
    where = nz["spot"] or "xyz (" + ", ".join(f"{v:.2f}" for v in nz["xyz"]) + ")"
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
        return {"start_s": None, **s, **mode_conditions(s["mode"])}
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
    if mode != "none":
        aim = nz.get("aim") if nz.get("aim") not in (None, "auto") else (presets.get(spot) or {}).get("dir")
        if nz.get("preset"):   # a preset spot aimed another way (rag/static/mir/main.js)
            nozzle = {"spot": nz["preset"], "xyz": None, "aim": aim}
        else:
            nozzle = {"spot": spot if not nz.get("xyz") else None, "xyz": nz.get("xyz"), "aim": aim}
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


def differences(a: dict, b: dict) -> list[str]:
    """What differs between two Goal A setups, in words (a = asked, b = the library run)."""
    out = []
    if a["mode"] != b["mode"]:
        out.append(f"mode {a['mode']} vs {b['mode']}")
    if a["mode"] == b["mode"] == "none" and a["timing"] != b["timing"] and "none" not in (a["timing"], b["timing"]):
        out.append(f"timing {a['timing']} vs {b['timing']}")   # a baseline from an older model run is evidence only
    if a["mode"] != "none" and b["mode"] != "none":
        na, nb = a["nozzle"], b["nozzle"]
        if na["xyz"] is not None or nb["xyz"] is not None:
            if na["xyz"] != nb["xyz"] or na["spot"] != nb["spot"]:
                out.append(f"nozzle {na['spot'] or na['xyz']} vs {nb['spot'] or nb['xyz']}")
        elif na["spot"] != nb["spot"]:
            out.append(f"spot {na['spot']} vs {nb['spot']}")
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


def _distance(a: dict, b: dict) -> float:
    d = 0.0
    for txt in differences(a, b):
        k = txt.split()[0]
        if k == "mode":   # discharge vs no discharge is the largest difference; between discharge modes, a cabin change
            d += 20 if "none" in (a["mode"], b["mode"]) else 4
        d += {"spot": 10, "nozzle": 5, "aim": 2, "agent": 3, "timing": 4, "start": 1}.get(k, 0)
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
LANDMARKS = {
    "fire": {"xyz": [2.8, 1.0, -0.9], "about": "TGK candle jet origin on the left panel, the flame blows -y across the aisle"},
    "flame_base": {"xyz": [2.45, 0.75, -0.95], "about": "the flame-base probe where the fan's air meets the fuel jet"},
    "core_hatch": {"xyz": [0.0, 0.0, 0.0], "about": "the crew's hatch to the core module; the cabin fan blows +x from here (z 0.5-0.7)"},
    "soyuz_hatch": {"xyz": [5.8, 0.0, 0.0], "about": "the hatch toward Soyuz"},
}
WORDS = {"toward the hatch": "-x (toward the core hatch)", "toward Soyuz / aft": "+x", "left": "+y", "right": "-y", "up": "+z", "down": "-z"}


def current_xyz(setup: dict | None, presets: dict) -> tuple[list | None, str | None]:
    """The page's current nozzle position (an explicit xyz, else the preset's coordinate) and its aim."""
    nz = (setup or {}).get("nozzle") or None
    if not nz:
        return None, None
    if nz.get("xyz"):
        return [float(v) for v in nz["xyz"]], nz.get("aim")
    pre = presets.get(nz.get("spot") or "")
    return (list(pre["p"]), nz.get("aim") or pre.get("dir")) if pre else (None, None)


def geometry_text(presets: dict, setup: dict | None) -> str:
    """Real coordinates for placing a nozzle: the presets, the current nozzle, the fire and the hatches."""
    cur, aim = current_xyz(setup, presets)
    lines = [f"Cabin geometry for nozzle placement ({FRAME_TXT}). Directions: " + "; ".join(f"{k} = {v}" for k, v in WORDS.items()) + ".",
             "Preset spots (xyz in m, default aim): " + "; ".join(f"{k} {n.get('label', '')} ({', '.join(f'{v:g}' for v in n['p'])}) aim {n['dir']}"
                                                                   for k, n in presets.items()) + ".",
             "Landmarks: " + "; ".join(f"{k} ({', '.join(f'{v:g}' for v in m['xyz'])}): {m['about']}" for k, m in LANDMARKS.items()) + ".",
             f"Current nozzle: ({', '.join(f'{v:g}' for v in cur)}) aim {aim}." if cur else "Current nozzle: none (no discharge)."]
    return "\n".join(lines)


def _point(ref, presets: dict, setup: dict | None):
    if isinstance(ref, (list, tuple)) and len(ref) == 3:
        return [float(v) for v in ref]
    key = str(ref or "").strip()
    if key.upper() in presets:
        return list(presets[key.upper()]["p"])
    if key.lower() == "current":
        cur, _ = current_xyz(setup, presets)
        if cur:
            return cur
        raise ValueError("there is no current nozzle (no discharge)")
    if key.lower() in LANDMARKS:
        return list(LANDMARKS[key.lower()]["xyz"])
    raise ValueError(f"unknown point {ref!r}: a preset ({', '.join(presets)}), current, {', '.join(LANDMARKS)}, or [x, y, z]")


def locate_point(args: dict, presets: dict, setup: dict | None, check_point=None, nearest_spot=None) -> dict:
    """A nozzle position computed from real coordinates: a point, a fraction of the way toward another point (0.5 =
    midpoint), a distance toward it, or an offset; then checked against the cabin grid (snapped within 0.5 m)."""
    a = _point(args.get("from", "current"), presets, setup)
    xyz = list(a)
    how = f"from {args.get('from', 'current')} {tuple(round(v, 3) for v in a)}"
    if args.get("toward") is not None:
        b = _point(args["toward"], presets, setup)
        d = math.dist(a, b)
        if args.get("distance_m") is not None:
            f = float(args["distance_m"]) / d if d else 0.0
            how += f", {float(args['distance_m']):g} m toward {args['toward']}"
        else:
            f = float(args.get("fraction", 0.5))
            how += f", {f:g} of the way to {args['toward']} {tuple(round(v, 3) for v in b)}"
        xyz = [p + f * (q - p) for p, q in zip(a, b)]
    if args.get("offset") is not None:
        off = [float(v) for v in args["offset"]][:3]
        xyz = [p + o for p, o in zip(xyz, off)]
        how += f", offset {off}"
    asked = [round(v, 3) for v in xyz]
    out = {"asked_xyz": asked, "how": how}
    chk = check_point(asked) if check_point else {"xyz": [round(v, 2) for v in asked], "checked": False}
    out.update(chk)
    if nearest_spot and chk.get("xyz"):
        out["nearest_spot"] = nearest_spot(chk["xyz"])
    out["distance_to_fire_m"] = round(math.dist(chk.get("xyz") or asked, LANDMARKS["fire"]["xyz"]), 2)
    out["note"] = ("Use 'xyz' (snapped to an open cell when needed) in the card's nozzle with an aim; "
                   if chk.get("in_air") or not chk.get("checked") else "Not usable: pick another point. ") + "The server checks the card again."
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
    """What the agent sees on every Goal A question: the targets, the current setup, every library run with every
    KPI field and the server's pass / fail."""
    tb = library_table(lib, presets, targets)
    t = tb["targets"]
    stated = [f"heat release left <= {t['hrr_vs_baseline_pct']:g}% of the no-discharge baseline" if "hrr_vs_baseline_pct" in t else "",
              f"crew CO2 at the core hatch < {t['crew_co2_pct']:g}%" if "crew_co2_pct" in t else "",
              f"crew min O2 at the core hatch > {t['crew_min_o2_pct']:g}%" if "crew_min_o2_pct" in t else ""]
    stated = "; ".join(x for x in stated if x)
    lines = [("Goal A (suppression). Targets given with this request: " + stated + "." if stated else
              "Goal A (suppression). No targets were sent with this request: take the user's goals from the conversation below and "
              "pass them as numbers in propose_setup_runs 'targets'; if they have stated none, ask once, briefly, and report "
              "values without pass / fail."),
             f"Current setup on the page: {describe(setup) if setup else 'not given'}.",
             geometry_text(presets, setup),
             f"No-discharge baseline: {tb['baseline']['run'] or 'none in the library'}"
             + (f", {tb['baseline']['hrr_kw']:g} kW." if tb["baseline"]["hrr_kw"] is not None else "."),
             "Run library (values computed by the server; quote them, do not recompute):",
             "id | setup | timing | agent at flame (vol frac) | crew CO2 | crew min O2 | HRR after (kW) | HRR vs baseline (remaining share, reduction) | jet speed at flame (cm/s) | agent kg | out"
             + (" | pass/fail HRR vs baseline / CO2 / O2" if t else ""),
             "HRR vs baseline is the heat release LEFT as a share of the baseline: 87% means only 13% less heat release."]
    for r in tb["runs"]:
        m, k = r["metrics"], r["kpi"]
        lines.append(" | ".join(str(x) for x in (
            r["id"], r["setup"], r["timing"], "—" if m["agent_at_jet"] is None else m["agent_at_jet"],
            _pct(k["crew_co2"]["value_pct"]), _pct(k["crew_min_o2"]["value_pct"]), "—" if m["hrr_after"] is None else m["hrr_after"],
            _hrr(k["hrr_vs_baseline"]), "—" if m["jet_speed_at_flame_cm_s"] is None else m["jet_speed_at_flame_cm_s"],
            "—" if m["agent_kg"] is None else m["agent_kg"], m.get("outcome") or "—")
            + ((f"{_pf(k['hrr_vs_baseline']['pass'])} / {_pf(k['crew_co2']['pass'])} / {_pf(k['crew_min_o2']['pass'])}",) if t else ())))
    lines.append(tb["note"] + f" A new FDS run takes about {FDS_MINUTES_PER_RUN} min (estimate).")
    turns = [h for h in (history or []) if isinstance(h, dict) and h.get("text")][-12:]
    if turns:   # goals stated earlier in the chat (the page sends the recent conversation)
        lines.append("Conversation so far (oldest first; the engineer's goals, if stated, are in here):")
        lines += [f"- {'engineer' if h.get('role') == 'user' else 'agent'}: {' '.join(str(h['text']).split())[:600]}" for h in turns]
    else:
        lines.append("Conversation so far: none (this is the first question).")
    return "\n".join(lines)


# ---------------------------------------------------------------- validation (the server call behind the cards)

def validate(edits: dict, lib: dict, presets: dict, targets: dict | None = None, check_point=None, nearest_spot=None,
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
           "apply": page_patch(setup, presets, nearest_spot, name)}
    nz = setup.get("nozzle")
    if nz:   # the nozzle as a point, so a page with another preset table (/mir/main) can place it by coordinates
        out["nozzle_xyz"] = list(nz["xyz"]) if nz.get("xyz") else list(presets[nz["spot"]]["p"])
        out["nozzle_aim"] = nz["aim"]
    if geo and nearest_spot:
        out["geometry"] = {**geo, "nearest_spot": nearest_spot(geo["xyz"])}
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
    """The setup guide for the model, with the inputs and their bounds from conditions.json."""
    sch = schema(C)
    flow, start = _inp(sch, "flow_l_s"), _inp(sch, "start_s")
    ag = sch["agents"]
    agents = "; ".join(f"{k} ({v.get('label')}{', crew-toxic' if v.get('crew_toxic') else ''}{', PSI-backed' if v.get('psi') else ', NO PSI data'})"
                       for k, v in ag.items())
    return f"""

You are also the experiment-setup agent on the Mir Kvant-1 3D page (Goal A: knock the fire down without harming the crew).
Goals. There are no KPI fields on the page: the engineer says what they are aiming for in chat (the conversation so far is
below). If they have not said it yet, the FIRST sentence of your answer is one brief question, e.g. "What matters most:
knocking the fire down, crew CO2, or O2? Any limits?"; then answer what you can and report the measured values (HRR % of baseline, crew CO2, crew min O2, agent kg,
jet speed at the flame) without pass / fail; never invent targets. Once they have said it, turn it into numbers and pass them
as "targets" in propose_setup_runs: hrr_vs_baseline_pct (heat release left as % of the no-discharge baseline; "cut it by a
third" = 66.7, "halve it" = 50), crew_co2_pct (max), crew_min_o2_pct (min). The server then judges pass / fail; never compute
a KPI value yourself.
Built-in assumptions, fixed for every run: the 20 kW TGK oxygen-candle fire, cabin air at 1 atm, the cabin fan (100 L/s, on
unless the mode turns it off), the FDS mesh (0.2 m, 0.1 m around the fire) and the no-discharge baseline run. State them in
one short line when they matter to the answer; do not ask the engineer about them. Use PSI numbers (call psi_evidence_goal_a when the excerpts or the test database do
not give them), cite the study and test ids (e.g. FLEX PSI-69 test C07M201, BASS-II), and say plainly when PSI or the
library has no number for something.
Inputs you may set per run (from the simulation's conditions file):
- nozzle: a preset spot ({", ".join(sch["positions"])}) or an explicit xyz in metres; aim one of +x -x +y -y +z -z (FDS
  vents face an axis). The engineer moves the nozzle by talking to you ("move it 20 cm toward the hatch", "put it between P5
  and P4"): answer with a card whose nozzle is that xyz + aim. Compute positions from the real coordinates in the geometry
  section below, with locate_nozzle_point (midpoint = from P5 toward P4, fraction 0.5; "20 cm toward the hatch" = from
  current, offset [-0.2, 0, 0] along the module axis; "toward" a point goes in a straight line to it); never guess coordinates. For a position question, offer 1-2 explicit xyz candidates
  next to the preset spots, not presets only.
- agent: {agents}. Only CO2, N2 and He have PSI (FLEX) data: when you propose another agent, say in the answer that its
  effect is not backed by PSI and why you still suggest it; mention crew toxicity.
- flow_l_s: any number from {flow["min"]:g} to {flow["max"]:g} L/s (the cabin fan is 100 L/s; nozzle exit speed in cm/s = flow x 10).
- start_s: discharge start, {start["min"]:g}-{start["max"]:g} s after ignition (default {start["default"]:g} s, once the flame is steady);
  discharge then runs continuously to the end of the run with unlimited supply (there is no duration).
- mode: discharge, none (the no-discharge baseline), fan_off, hatch_closed (closing the core hatch also stops the fan).
The run library is a cache: a card that matches a finished run exactly reuses it; any other card becomes a real FDS run
(about {FDS_MINUTES_PER_RUN} min each), so prefer runs that exist and propose few new ones.
Name the trade-off between runs when no single run passes every KPI. Keep stating the physics caveats once per answer:
the candle's O2 is a tracer (best case) and the grid supports rankings, not seconds.
Order of work: first gather what you need (psi_evidence_goal_a, other tools), writing no answer text yet. Then call
propose_setup_runs with 2 to 4 cards, still writing at most one short line before the call. The server validates each card
(geometry for xyz, bounds, library match) and tells you which were refused and why; fix a refused card and call again.
Only after the cards are accepted, write the answer ONCE (about 200 words): the reader sees the text from every round, so
never restate an answer you already wrote. You never start a run: the engineer applies a card in 3D and runs it.

"""


def propose_tool(C: dict | None = None) -> dict:
    """The propose_setup_runs tool, its edits schema generated from conditions.json agent_inputs."""
    sch = schema(C)
    mode, aim, agent = _inp(sch, "mode"), _inp(sch, "nozzle.aim"), _inp(sch, "agent")
    spot, flow, start = _inp(sch, "nozzle.spot"), _inp(sch, "flow_l_s"), _inp(sch, "start_s")
    xyz = _inp(sch, "nozzle.xyz")
    return {
        "name": "propose_setup_runs",
        "description": "Propose 2-4 runs as cards the engineer can apply to the 3D view with one click. The server validates each "
                       "card's edits (bounds, nozzle xyz against the cabin geometry, snapping within 0.5 m), matches it to the run "
                       "library (exists = reuse a finished run / new FDS run, filled by the server) and returns the KPI pass / fail "
                       "for library matches.",
        "input_schema": {"type": "object", "additionalProperties": False, "required": ["cards"], "properties": {
            "targets": {"type": "object", "additionalProperties": False,
                        "description": "Only the goals the user stated in the conversation, as numbers; omit when none were stated",
                        "properties": {
                            "hrr_vs_baseline_pct": {"type": "number", "description": "heat release LEFT <= this % of the no-discharge baseline ('cut by half' = 50)"},
                            "crew_co2_pct": {"type": "number", "description": "crew CO2 at the core hatch below this %"},
                            "crew_min_o2_pct": {"type": "number", "description": "crew minimum O2 at the core hatch above this %"}}},
            "cards": {"type": "array", "minItems": 1, "maxItems": 4, "items": {"type": "object", "additionalProperties": False,
                "required": ["name", "edits", "why"], "properties": {
                    "name": {"type": "string", "description": "Short run name, e.g. 'N2 at P5'"},
                    "edits": {"type": "object", "additionalProperties": False, "properties": {
                        "nozzle": {"type": "object", "additionalProperties": False, "properties": {
                            "spot": {"type": "string", "enum": list(spot["enum"]), "description": "Preset spot"},
                            "xyz": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3,
                                    "description": f"Explicit position in {xyz.get('unit', 'm')} ({xyz.get('frame', '')})"},
                            "aim": {"type": "string", "enum": list(aim["enum"])}}},
                        "agent": {"type": "string", "enum": list(agent["enum"])},
                        "flow_l_s": {"type": "number", "minimum": flow["min"], "maximum": flow["max"], "description": f"{flow.get('unit')}; default {flow['default']:g}"},
                        "start_s": {"type": "number", "minimum": start["min"], "maximum": start["max"], "description": f"{start.get('unit')}; default {start['default']:g}"},
                        "mode": {"type": "string", "enum": list(mode["enum"])}}},
                    "why": {"type": "string", "description": "The PSI reason, with the study and test ids, in one or two sentences; say when an agent has no PSI backing"}}}}}}}


LOCATE_TOOL = {
    "name": "locate_nozzle_point",
    "description": "Compute a nozzle position from real cabin coordinates and check it against the FDS grid: start at a preset "
                   "spot, the current nozzle, a landmark (fire, flame_base, core_hatch, soyuz_hatch) or [x, y, z]; optionally go a "
                   "fraction of the way (0.5 = midpoint) or a distance in metres toward another point, and/or add an offset. "
                   "Returns the xyz to use (snapped to the nearest open cell within 0.5 m), whether it is in open air, the nearest "
                   "preset and the distance to the fire.",
    "input_schema": {"type": "object", "additionalProperties": False, "required": ["from"], "properties": {
        "from": {"description": "P1..P6, 'current', a landmark name, or [x, y, z]", "anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "number"}}]},
        "toward": {"description": "optional second point, same forms", "anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "number"}}]},
        "fraction": {"type": "number", "description": "0..1 of the way toward 'toward' (default 0.5)"},
        "distance_m": {"type": "number", "description": "go this many metres toward 'toward' instead of a fraction"},
        "offset": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3, "description": "add [dx, dy, dz] in metres"}}}}

EVIDENCE_TOOL = {
    "name": "psi_evidence_goal_a",
    "description": "PSI evidence for extinguisher design from the preprocessed PSI tables in git: FLEX (PSI-69) lowest O2 still "
                   "burning per agent and fuel at 1 atm with test ids, the diluent fraction each agent needs in air, per-kg "
                   "comparison, the agent catalog (molar mass, crew toxicity, which agents have PSI backing), BASS-II quench "
                   "(~3 cm/s) and blowoff (~47 cm/s) speeds at the flame, the TGK candle O2 note, and nozzle exit speeds.",
    "input_schema": {"type": "object", "additionalProperties": False, "properties": {}}}


def run_tool(name: str, args: dict, ctx: dict):
    """-> (result text for the model, [(event, data)] for the browser). ctx: lib, presets, targets, check_point,
    nearest_spot, flex_points, flex_notes."""
    if name == "locate_nozzle_point":
        try:
            out = locate_point(args, ctx["presets"], ctx.get("page_setup"), ctx.get("check_point"), ctx.get("nearest_spot"))
        except (ValueError, TypeError) as e:
            out = {"error": str(e)}
        return json.dumps(out, ensure_ascii=False), []
    if name == "psi_evidence_goal_a":
        return json.dumps(evidence(ctx["flex_points"], ctx.get("flex_notes")), ensure_ascii=False), []
    if name == "propose_setup_runs":
        cards = []
        targets = targets_of(args.get("targets") if isinstance(args.get("targets"), dict) else ctx.get("targets")) or None
        for c in (args.get("cards") or [])[:4]:
            if not isinstance(c, dict):
                continue
            v = validate(c.get("edits") or {}, ctx["lib"], ctx["presets"], targets, ctx.get("check_point"),
                         ctx.get("nearest_spot"), str(c.get("name") or "")[:60] or None)
            cards.append({"name": str(c.get("name") or "run")[:60], "why": str(c.get("why") or "")[:500], "edits": c.get("edits"),
                          "targets": targets, **v})
        for_model = [{"name": c["name"], "accepted": c["accepted"], **({"reason": c["reason"]} if not c["accepted"] else {
            "setup": c["describe"], "library": c["card_library"], "match": c["library"], "geometry": c.get("geometry"),
            "kpi": c.get("kpi"), "fds_minutes": c.get("fds_minutes")})} for c in cards]
        note = ("The engineer now sees these cards with 'Apply in 3D'. Refused cards are shown with their reason; "
                "propose a corrected card if one was refused.")
        out = {"cards": for_model, "targets_used": targets, "note": note}
        if targets:   # the library judged against the user's stated goals, so the answer can quote pass / fail
            tb = library_table(ctx["lib"], ctx["presets"], targets)
            out["library_against_targets"] = [{"id": r["id"], "setup": r["setup"], "all_pass": r["kpi"]["all_pass"],
                                               **{k: {"value_pct": r["kpi"][k]["value_pct"], "pass": r["kpi"][k]["pass"]}
                                                  for k in ("hrr_vs_baseline", "crew_co2", "crew_min_o2")}} for r in tb["runs"]]
        else:
            out["targets_used"] = "none stated: report values only, no pass / fail"
        return json.dumps(out, ensure_ascii=False, default=str), [("setup_runs", cards)]
    raise ValueError(f"unknown tool {name}")
