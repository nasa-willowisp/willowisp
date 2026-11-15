"""Goal A (suppression) on the Mir page: the run setup schema, validation of the agent's setup cards, the library
match, KPI pass / fail, the agent context and the agent's tools. Spec: local_dev/agent_notes/goal-a-suppression/spec.md.

Setup (one run, normalised):
    {"nozzle": {"spot": "P5" | None, "xyz": [x, y, z] | None, "aim": "-x"} | None,
     "agent": "CO2" | "N2" | "He" | None, "flow_l_s": 2 | 6 | 20 | 60 | None,
     "mode": "discharge" | "none" | "fan_off" | "hatch_closed",
     "fan_on": bool, "hatch": "open" | "closed", "timing": "continuous"}
Discharge is continuous from ignition to the end of the run, with an unlimited supply: there is no start or duration.
For "none" the nozzle, agent and flow are empty. "fan_off" and "hatch_closed" still discharge; only the cabin
condition changes. Closing the core hatch also stops the intermodule fan (its duct runs through the hatchway).

KPI pass / fail is computed here from the run metrics and the user's targets, never by the model.
Pure functions over a library dict ({"runs": [...]} as rag.sim_routes.library() returns); the HTTP routes are in
rag/sim_routes.py, the /api/ask wiring in rag/chat.py and rag/server.py.
"""
import json
import math

AGENTS = ("CO2", "N2", "He")
FLOWS = (2, 6, 20, 60)
AIMS = ("+x", "-x", "+y", "-y", "+z", "-z")
MODES = ("discharge", "none", "fan_off", "hatch_closed")
TIMING = "continuous"          # the Goal A timing rule; library runs under any other rule never match exactly
DEFAULT_TARGETS = {"knockdown_pct": 50.0, "crew_co2_pct": 3.0, "crew_min_o2_pct": 17.0}
# ESTIMATED: wall time of one extinguisher case (fire-zone mesh, 360 s simulated) on a 10-core laptop; replace with the
# measured time once the regenerated library is run.
FDS_MINUTES_PER_RUN = 25
MOLAR_MASS = {"CO2": 44.01, "N2": 28.013, "He": 4.003}   # g/mol, standard atomic weights
NOZZLE_AREA_M2 = 0.01          # one fire-zone cell (simulation/mir/simulation/conditions.json extinguisher.nozzle_cell_m)


class Refused(ValueError):
    """A card's edits that cannot become a run; the message is the reason shown to the user and the model."""


# ---------------------------------------------------------------- setup normalisation

def _agent(v):
    if v is None:
        raise Refused("agent missing: one of CO2, N2, He")
    k = {a.lower(): a for a in AGENTS}.get(str(v).strip().replace("₂", "2").lower())
    if not k:
        raise Refused(f"unknown agent {v!r}: one of CO2, N2, He")
    return k


def _flow(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise Refused(f"flow must be one of {', '.join(map(str, FLOWS))} L/s; got {v!r}") from None
    if f not in FLOWS:
        raise Refused(f"flow must be one of {', '.join(map(str, FLOWS))} L/s; got {v!r}")
    return int(f)


def mode_conditions(mode: str) -> dict:
    return {"discharge": {"fan_on": True, "hatch": "open"}, "none": {"fan_on": True, "hatch": "open"},
            "fan_off": {"fan_on": False, "hatch": "open"}, "hatch_closed": {"fan_on": False, "hatch": "closed"}}[mode]


def normalise(edits: dict, presets: dict, check_point=None) -> tuple[dict, dict | None]:
    """Card edits -> (normalised setup, geometry check or None). Raises Refused with the reason.

    presets: {"P1": {"p": [x, y, z], "dir": "-y", ...}} (rag/static/mir/scene.json nozzles).
    check_point(xyz) -> {"xyz", "checked", "in_air", "snapped_from"?, "wall_adjacent"?, "reason"?} (rag.sim_routes)."""
    if not isinstance(edits, dict):
        raise Refused("edits must be an object")
    mode = str(edits.get("mode") or "discharge").strip().lower().replace(" ", "_").replace("-", "_")
    mode = {"no_discharge": "none", "baseline": "none", "fanoff": "fan_off", "hatch": "hatch_closed"}.get(mode, mode)
    if mode not in MODES:
        raise Refused(f"unknown mode {edits.get('mode')!r}: one of {', '.join(MODES)}")
    unknown = set(edits) - {"nozzle", "agent", "flow_l_s", "mode", "flow"}
    if unknown & {"start_s", "duration_s", "discharge"}:
        raise Refused("discharge timing is fixed for Goal A (continuous from ignition to the end of the run): drop start_s / duration_s")
    setup = {"nozzle": None, "agent": None, "flow_l_s": None, "mode": mode, **mode_conditions(mode), "timing": TIMING}
    if mode == "none":
        return setup, None
    nz = edits.get("nozzle")
    if not isinstance(nz, dict):
        raise Refused("a discharge run needs a nozzle: {\"spot\": \"P1..\"} or {\"xyz\": [x, y, z]}, with an aim")
    aim = nz.get("aim")
    if aim is not None and aim not in AIMS:
        raise Refused(f"aim must be one of {' '.join(AIMS)} (FDS vents face an axis); got {aim!r}")
    geo = None
    if nz.get("xyz") is not None:
        try:
            xyz = [float(v) for v in nz["xyz"]]
        except (TypeError, ValueError):
            xyz = []
        if len(xyz) != 3 or not all(math.isfinite(v) for v in xyz):
            raise Refused("xyz must be three numbers in metres")
        if aim is None:
            raise Refused("an explicit xyz needs an aim (one of +x -x +y -y +z -z)")
        geo = check_point(xyz) if check_point else {"xyz": [round(v, 2) for v in xyz], "checked": False}
        if geo.get("checked") and not geo.get("in_air"):
            raise Refused(f"nozzle at {geo['xyz']}: {geo.get('reason') or 'not in open cabin air'}")
        nozzle = {"spot": None, "xyz": geo["xyz"], "aim": aim}
    else:
        spot = str(nz.get("spot") or "").strip().upper()
        if spot not in presets:
            raise Refused(f"unknown nozzle spot {nz.get('spot')!r}: this library has {', '.join(sorted(presets))}, or give an explicit xyz")
        nozzle = {"spot": spot, "xyz": None, "aim": aim or presets[spot]["dir"]}
    setup.update(nozzle=nozzle, agent=_agent(edits.get("agent")), flow_l_s=_flow(edits.get("flow_l_s", edits.get("flow"))))
    return setup, geo


def page_patch(setup: dict, presets: dict, nearest_spot=None, label: str | None = None) -> dict:
    """The patch for the Mir page's S.setup (the same set() the device panel calls)."""
    base = {"agent": setup["agent"], "flow": setup["flow_l_s"], "fan": setup["fan_on"], "hatch": setup["hatch"],
            "mode": setup["mode"], "fire": 20, "discharge": "continuous"}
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
    return f"{where} {nz['aim']} · {setup['agent']} · {setup['flow_l_s']} L/s{tail}"


# ---------------------------------------------------------------- library runs in the Goal A schema

def run_setup(run: dict, presets: dict) -> dict:
    """A library run's setup in the Goal A schema (old runs carry spot / agent / flow / fan / discharge)."""
    s = run.get("setup") or {}
    if s.get("mode") in MODES and "timing" in s:
        return {**s, **mode_conditions(s["mode"])}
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
    return {"nozzle": nozzle, "agent": s.get("agent") if mode != "none" else None, "flow_l_s": s.get("flow") if mode != "none" else None,
            "mode": mode, "fan_on": s.get("fan", True) is not False, "hatch": hatch, "timing": timing,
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
        if a["flow_l_s"] != b["flow_l_s"]:
            out.append(f"flow {a['flow_l_s']} vs {b['flow_l_s']} L/s")
        if a["timing"] != b["timing"]:
            out.append(f"timing {a['timing']} vs {b['timing']}")
    return out


def _distance(a: dict, b: dict) -> float:
    d = 0.0
    for txt in differences(a, b):
        k = txt.split()[0]
        if k == "mode":   # discharge vs no discharge is the largest difference; between discharge modes, a cabin change
            d += 20 if "none" in (a["mode"], b["mode"]) else 4
        d += {"spot": 10, "nozzle": 5, "aim": 2, "agent": 3, "timing": 4}.get(k, 0)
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
    out = dict(DEFAULT_TARGETS)
    for k in DEFAULT_TARGETS:
        v = (t or {}).get(k)
        if isinstance(v, (int, float)) and math.isfinite(v) and v >= 0:
            out[k] = float(v)
    return out


def baseline_hrr(runs: list[dict]) -> tuple[float | None, str | None]:
    """Heat release of the no-discharge baseline (fan on, hatch open), the reference for knockdown."""
    for r in runs:
        s = r["goal_a_setup"]
        if s["mode"] == "none" and s["fan_on"] and s["hatch"] == "open":
            m = r.get("metrics") or {}
            v = m.get("hrr_after") if m.get("hrr_after") is not None else m.get("peak_hrr")
            if v is not None:
                return float(v), r["id"]
    return None, None


def kpi(metrics: dict, base_hrr: float | None, targets: dict) -> dict:
    """Pass / fail per KPI: pass true / false, or None when the run has no value for it."""
    t = targets_of(targets)
    hrr = metrics.get("hrr_after")
    knock = round(100 * hrr / base_hrr, 1) if hrr is not None and base_hrr else None
    co2 = metrics.get("crew_co2")
    o2 = metrics.get("crew_min_o2")
    out = {
        "knockdown": {"value_pct": knock, "hrr_after_kw": hrr, "baseline_kw": base_hrr, "target": f"<= {t['knockdown_pct']:g}% of baseline",
                      "pass": None if knock is None else knock <= t["knockdown_pct"]},
        "crew_co2": {"value_pct": None if co2 is None else round(100 * co2, 2), "target": f"< {t['crew_co2_pct']:g}%",
                     "pass": None if co2 is None else 100 * co2 < t["crew_co2_pct"]},
        "crew_min_o2": {"value_pct": None if o2 is None else round(100 * o2, 2), "target": f"> {t['crew_min_o2_pct']:g}%",
                        "pass": None if o2 is None else 100 * o2 > t["crew_min_o2_pct"]},
    }
    vals = [v["pass"] for v in out.values()]
    out["all_pass"] = None if None in vals else all(vals)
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
            "timing_rule": "Goal A: continuous discharge from ignition to the end of the run",
            "note": "Runs under another timing rule (e.g. a 20 s burst) are evidence only; they never match a Goal A setup exactly."}


def _pct(v):
    return "—" if v is None else f"{v:g}%"


def _pf(p):
    return "n/a" if p is None else "PASS" if p else "FAIL"


def context_text(lib: dict, presets: dict, targets: dict | None, setup: dict | None) -> str:
    """What the agent sees on every Goal A question: the targets, the current setup, every library run with every
    KPI field and the server's pass / fail."""
    tb = library_table(lib, presets, targets)
    t = tb["targets"]
    lines = [f"Goal A (suppression). KPI targets set by the user: heat release after discharge <= {t['knockdown_pct']:g}% of the "
             f"no-discharge baseline; crew CO2 at the core hatch < {t['crew_co2_pct']:g}%; crew min O2 at the core hatch > {t['crew_min_o2_pct']:g}%.",
             f"Current setup on the page: {describe(setup) if setup else 'not given'}.",
             f"No-discharge baseline: {tb['baseline']['run'] or 'none in the library'}"
             + (f", {tb['baseline']['hrr_kw']:g} kW." if tb["baseline"]["hrr_kw"] is not None else "."),
             "Run library (pass/fail computed by the server; quote it, do not recompute):",
             "id | setup | timing | agent at flame (vol frac) | crew CO2 | crew min O2 | HRR after (kW) | knockdown | jet speed at flame (cm/s) | agent kg | out | KPI knockdown / CO2 / O2"]
    for r in tb["runs"]:
        m, k = r["metrics"], r["kpi"]
        lines.append(" | ".join(str(x) for x in (
            r["id"], r["setup"], r["timing"], "—" if m["agent_at_jet"] is None else m["agent_at_jet"],
            _pct(k["crew_co2"]["value_pct"]), _pct(k["crew_min_o2"]["value_pct"]), "—" if m["hrr_after"] is None else m["hrr_after"],
            _pct(k["knockdown"]["value_pct"]), "—" if m["jet_speed_at_flame_cm_s"] is None else m["jet_speed_at_flame_cm_s"],
            "—" if m["agent_kg"] is None else m["agent_kg"], m.get("outcome") or "—",
            f"{_pf(k['knockdown']['pass'])} / {_pf(k['crew_co2']['pass'])} / {_pf(k['crew_min_o2']['pass'])}")))
    lines.append(tb["note"] + f" A new FDS run takes about {FDS_MINUTES_PER_RUN} min (estimate).")
    return "\n".join(lines)


# ---------------------------------------------------------------- validation (the server call behind the cards)

def validate(edits: dict, lib: dict, presets: dict, targets: dict | None = None, check_point=None, nearest_spot=None,
             name: str | None = None) -> dict:
    """One card's edits -> {"accepted": True, setup, geometry, library, kpi, fds_minutes, apply} or {"accepted": False, reason}."""
    try:
        setup, geo = normalise(edits, presets, check_point)
    except Refused as e:
        return {"accepted": False, "reason": str(e)}
    runs = goal_a_runs(lib, presets)
    m = match(setup, runs)
    out = {"accepted": True, "setup": setup, "describe": describe(setup), "geometry": geo, "library": m,
           "card_library": "exists" if m["kind"] == "exact" else "new FDS run",
           "fds_minutes": None if m["kind"] == "exact" else FDS_MINUTES_PER_RUN,
           "apply": page_patch(setup, presets, nearest_spot, name)}
    if geo and nearest_spot:
        out["geometry"] = {**geo, "nearest_spot": nearest_spot(geo["xyz"])}
    if m["kind"] == "exact":
        run = next(r for r in runs if r["id"] == m["run"])
        out["kpi"] = kpi(run.get("metrics") or {}, baseline_hrr(runs)[0], targets)
        out["metrics"] = {k: (run.get("metrics") or {}).get(k) for k in KPI_FIELDS}
    else:
        out["kpi"] = None
    if setup["agent"]:
        out["agent_kg_per_min"] = round(agent_kg_per_s(setup["agent"], setup["flow_l_s"]) * 60, 3)
    return out


def agent_kg_per_s(agent: str, flow_l_s: float) -> float:
    """Ideal gas at 25 C, 101325 Pa (the same rule as simulation/mir/simulation/scenarios.py agent_mass_flow)."""
    return flow_l_s / 1000 * 101325 * MOLAR_MASS[agent] / 1000 / (8.314462618 * 298.15)


# ---------------------------------------------------------------- PSI evidence (fallback while the test DB is not local)

BASS_II = {"source": "BASS-II (Burning and Suppression of Solids II), Summary Report NASA/TM-20210011385, PMMA flames in the MSG flow duct",
           "quench_cm_s": 3, "blowoff_cm_s": 47,
           "finding": "PMMA flames quench when the opposed flow drops below about 3 cm/s and blow off near 47 cm/s; between them a weak opposed flow feeds the flame. "
                      "These are speeds AT the flame, not at a nozzle."}
CANDLE = {"source": "TGK oxygen candle (lithium perchlorate), Mir 1997 fire scene notes (simulation/mir/README.md, sources.md)",
          "o2_supply_pct_of_fuel_need": 181,
          "finding": "The candle supplies about 181% of the O2 its own fuel needs: diluting the cabin cannot starve the candle, it can only slow spread to nearby materials. "
                     "In the model the candle's O2 is a tracer (O2_JET) that does not feed the burner, so results are a best case."}


def evidence(flex_points: dict, flex_notes: dict | None = None) -> dict:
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
    need = {a: {"o2_limit": o2, "diluent_fraction_needed_in_air": round(1 - o2 / 0.21, 2),
                "per_kg_vs_N2": round(MOLAR_MASS["N2"] / MOLAR_MASS[a], 2)} for a, o2 in lim.items()}
    exit_speed = {f: round(f / 1000 / NOZZLE_AREA_M2 * 100) for f in FLOWS}   # cm/s at the 0.01 m2 outlet
    return {
        "flex": {"source": "FLEX (PSI-69), NASA PSI experimental table, data_preprocessed/psi-69_preprocess.csv, droplet flames at 1 atm",
                 "limits_by_agent_and_fuel": flex, "notes_from_conditions_json": flex_notes or {},
                 "dilution": need,
                 "reading": "limiting_o2 = the lowest O2 at which a flame still lit with that agent as the balance. A lower limit means the agent "
                            "must push O2 further down before the flame dies, so the agent is weaker per mole (N2 weakest, CO2 strongest). "
                            "Per kg, He carries ~7x more moles than N2 and ~11x more than CO2. FLEX EIRD p12-13: CO2 is the ISS agent but not physiologically inert (crew)."},
        "bass_ii": BASS_II, "candle": CANDLE,
        "nozzle_exit_speed_cm_s": {"by_flow_l_s": exit_speed, "outlet_m2": NOZZLE_AREA_M2,
                                   "note": "Exit speed at the nozzle, not at the flame: the jet slows and spreads over 0.5 m. Compare BASS-II with the run's jet speed at the flame (a velocity device in the new Goal A runs)."},
        "caveats": ["The candle's O2 is a tracer in the model: results are a best case.",
                    "The 0.2 m screening grid (0.1 m around the fire) supports rankings, not seconds.",
                    "FLEX are droplet flames, not a jet fire at Kvant-1 scale: context, not validation."]}


# ---------------------------------------------------------------- the agent's tools on the Mir page

GUIDE = """

You are also the experiment-setup agent on the Mir Kvant-1 3D page (Goal A: knock the fire down without harming the crew).
The engineer sets the KPI targets; the server computes pass / fail for every run and gives it to you below. Quote those
results; never compute a KPI yourself. Use PSI numbers (call psi_evidence_goal_a when the excerpts or the test database do
not give them), cite the study and test ids (e.g. FLEX PSI-69 test C07M201, BASS-II), and say plainly when PSI or the
library has no number for something.
Design features you may change: nozzle position (a preset spot, or an explicit xyz in metres when an idea falls between
spots, e.g. between P5 and P4), nozzle aim (one of +x -x +y -y +z -z), agent (CO2, N2, He), flow (2, 6, 20 or 60 L/s), and
the response mode: discharge, none (the no-discharge baseline), fan_off, hatch_closed (closing the core hatch also stops
the fan). Discharge is continuous from ignition to the end of the run with unlimited supply: there is no start or duration.
Before proposing new runs, check the library table: prefer runs that exist; every new FDS run costs time.
Name the trade-off between runs when no single run passes every KPI. Keep stating the physics caveats once per answer:
the candle's O2 is a tracer (best case) and the grid supports rankings, not seconds.
Order of work: first gather what you need (psi_evidence_goal_a, other tools), writing no answer text yet. Then call
propose_setup_runs with 2 to 4 cards, still writing at most one short line before the call. The server validates each card
(geometry for xyz, levels, library match) and tells you which were refused and why; fix a refused card and call again.
Only after the cards are accepted, write the answer ONCE (about 200 words): the reader sees the text from every round, so
never restate an answer you already wrote. You never start a run: the engineer applies a card in 3D and runs it.

"""

PROPOSE_TOOL = {
    "name": "propose_setup_runs",
    "description": "Propose 2-4 runs as cards the engineer can apply to the 3D view with one click. The server validates each "
                   "card's edits (levels, nozzle xyz against the cabin geometry, snapping within 0.5 m), matches it to the run "
                   "library (exists / new FDS run, filled by the server) and returns the KPI pass / fail for library matches.",
    "input_schema": {"type": "object", "additionalProperties": False, "required": ["cards"], "properties": {
        "cards": {"type": "array", "minItems": 1, "maxItems": 4, "items": {"type": "object", "additionalProperties": False,
            "required": ["name", "edits", "why"], "properties": {
                "name": {"type": "string", "description": "Short run name, e.g. 'N2 at P5'"},
                "edits": {"type": "object", "additionalProperties": False, "properties": {
                    "nozzle": {"type": "object", "additionalProperties": False, "properties": {
                        "spot": {"type": "string", "description": "Preset spot P1..P6"},
                        "xyz": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3,
                                "description": "Explicit position in metres (x along Kvant-1 from the core hatch toward Soyuz, y left looking aft, z up)"},
                        "aim": {"type": "string", "enum": list(AIMS)}}},
                    "agent": {"type": "string", "enum": list(AGENTS)},
                    "flow_l_s": {"type": "number", "enum": list(FLOWS)},
                    "mode": {"type": "string", "enum": list(MODES)}}},
                "why": {"type": "string", "description": "The PSI reason, with the study and test ids, in one or two sentences"}}}}}}}

EVIDENCE_TOOL = {
    "name": "psi_evidence_goal_a",
    "description": "PSI evidence for extinguisher design from the preprocessed PSI tables in git: FLEX (PSI-69) lowest O2 still "
                   "burning per agent and fuel at 1 atm with test ids, the diluent fraction each agent needs in air, per-kg "
                   "comparison, BASS-II quench (~3 cm/s) and blowoff (~47 cm/s) speeds at the flame, the TGK candle O2 note, "
                   "and the nozzle exit speed of each flow level.",
    "input_schema": {"type": "object", "additionalProperties": False, "properties": {}}}


def run_tool(name: str, args: dict, ctx: dict):
    """-> (result text for the model, [(event, data)] for the browser). ctx: lib, presets, targets, check_point,
    nearest_spot, flex_points, flex_notes."""
    if name == "psi_evidence_goal_a":
        return json.dumps(evidence(ctx["flex_points"], ctx.get("flex_notes")), ensure_ascii=False), []
    if name == "propose_setup_runs":
        cards = []
        for c in (args.get("cards") or [])[:4]:
            if not isinstance(c, dict):
                continue
            v = validate(c.get("edits") or {}, ctx["lib"], ctx["presets"], ctx.get("targets"), ctx.get("check_point"),
                         ctx.get("nearest_spot"), str(c.get("name") or "")[:60] or None)
            cards.append({"name": str(c.get("name") or "run")[:60], "why": str(c.get("why") or "")[:500], "edits": c.get("edits"), **v})
        for_model = [{"name": c["name"], "accepted": c["accepted"], **({"reason": c["reason"]} if not c["accepted"] else {
            "setup": c["describe"], "library": c["card_library"], "match": c["library"], "geometry": c.get("geometry"),
            "kpi": c.get("kpi"), "fds_minutes": c.get("fds_minutes")})} for c in cards]
        note = ("The engineer now sees these cards with 'Apply in 3D'. Refused cards are shown with their reason; "
                "propose a corrected card if one was refused.")
        return json.dumps({"cards": for_model, "note": note}, ensure_ascii=False, default=str), [("setup_runs", cards)]
    raise ValueError(f"unknown tool {name}")
