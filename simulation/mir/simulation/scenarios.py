"""conditions.json with its sweeps expanded into scenarios. Standard library only.

    from scenarios import load, apply_scenario
    C = load()                    # C["scenarios"] has the hand-written scenarios plus the ext_* sweep
    Cs = apply_scenario(C, "ext_P1_CO2_q20")

Sweep names: ext_control, then ext_<position>_<agent>_<flow> (stages 1 and 2, duplicates dropped),
then ext_<position>_<agent>_<flow>_<variant> (stage 3).
"""
import copy
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def _ext(base, stage, position=None, agent=None, flow=None, extra=None):
    ch = dict(base)
    if position:
        ch.update({"extinguisher.position": position, "extinguisher.agent": agent, "extinguisher.flow": flow})
    ch.update(extra or {})
    return {"stage": stage, "changes": ch}


def expand(C):
    """Return a copy of C whose 'scenarios' also hold every run of C['sweeps']."""
    C = copy.deepcopy(C)
    sw = C.get("sweeps")
    if not sw:
        return C
    base = sw.get("base_changes", {})
    out = C["scenarios"]
    out[sw["stage0"]["name"]] = _ext(base, 0)
    for stage in ("stage1", "stage2"):
        s = sw[stage]
        for p in s["positions"]:
            for a in s["agents"]:
                for q in s["flows"]:
                    out.setdefault(f"ext_{p}_{a}_{q}", _ext(base, int(stage[-1]), p, a, q))
    b = sw["stage3"]["base"]
    for var, extra in sw["stage3"]["variants"].items():
        out[f"ext_{b['position']}_{b['agent']}_{b['flow']}_{var}"] = _ext(
            base, 3, b["position"], b["agent"], b["flow"], extra)
    return C


def load(path=None):
    with open(path or os.path.join(HERE, "conditions.json"), encoding="utf-8") as f:
        return expand(json.load(f))


def value(d):
    return d["value"] if isinstance(d, dict) and "value" in d else d


def get(C, dotted):
    node = C
    for part in dotted.split("."):
        node = node[part]
    return node


def apply_scenario(C, name):
    C = copy.deepcopy(C)
    for dotted, val in C["scenarios"][name]["changes"].items():
        keys = dotted.split(".")
        node = C
        for k in keys[:-1]:
            node = node[k]
        if isinstance(node[keys[-1]], dict) and "value" in node[keys[-1]]:
            node[keys[-1]]["value"] = val
        else:
            node[keys[-1]] = val
    return C


def agent_mass_flow(C):
    """kg/s of agent: extinguisher.flow_l_s (L/s) when set, else the named flow level (ideal gas at the
    discharge temperature, P_INF)."""
    E = C["extinguisher"]
    fl = E.get("flow_l_s")
    if isinstance(fl, (int, float)) and not isinstance(fl, bool):
        q = fl / 1000.0
    else:
        q = value(E["flows"][E["flow"]])
    M = value(E["agents"][E["agent"]]["molar_mass_g_mol"]) / 1000
    p = value(C["initial_conditions"]["pressure_pa"])
    T = value(E["discharge"]["temperature_c"]) + 273.15
    return q * p * M / (8.314462618 * T)


# ---- Goal A inputs (conditions.json "agent_inputs") ----

MODES = ("discharge", "none", "fan_off", "hatch_closed")
_EDIT_KEYS = ("nozzle", "agent", "flow_l_s", "start_s", "mode")


def _spec(C, key):
    return next(i for i in C["agent_inputs"]["inputs"] if i["key"] == key)


def input_schema(C):
    """The agent_inputs list resolved for consumers (JSON-serialisable): enum_from expanded to the real
    keys, agent and position catalogues attached, defaults filled."""
    E = C["extinguisher"]
    out = []
    for item in C["agent_inputs"]["inputs"]:
        it = copy.deepcopy(item)
        src = it.pop("enum_from", None)
        if src == "extinguisher.positions":
            it["enum"] = list(E["positions"])
            it["positions"] = {k: {"label": v["label"], "dir": v["dir"]} for k, v in E["positions"].items()}
        elif src == "extinguisher.agents":
            it["enum"] = list(E["agents"])
            it["agents"] = {k: {"label": v.get("label", k),
                                "molar_mass_g_mol": value(v["molar_mass_g_mol"]),
                                "crew_toxic": bool(v.get("crew_toxic")),
                                "crew_note": v.get("crew_note", ""),
                                "psi": (v.get("psi") or {}).get("flex"),
                                "psi_note": v.get("psi_note", "")} for k, v in E["agents"].items()}
        out.append(it)
    return out


def _num(x, name, unit, lo, hi):
    try:
        if isinstance(x, bool):
            raise TypeError
        v = float(x.strip().replace(",", ".")) if isinstance(x, str) else float(x)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number in {unit}, got {x!r}") from None
    if v != v or not lo <= v <= hi:
        raise ValueError(f"{name} {x!r} is outside the allowed range {lo:g} to {hi:g} {unit}")
    return v


def _canon_agent(C, a):
    keys = list(C["extinguisher"]["agents"])
    if isinstance(a, str):
        norm = a.strip().translate(str.maketrans("₀₁₂₃₄₅₆₇₈₉", "0123456789")).lower()
        for k in keys:
            if k.lower() == norm:
                return k
    raise ValueError(f"unknown agent {a!r}; allowed: {', '.join(keys)}")


def normalise_inputs(C, edits):
    """Validate card edits and return the normalised Goal A setup dict.

    edits: {"nozzle": {"spot"|"xyz", "aim"}, "agent", "flow_l_s", "start_s", "mode"}; omitted fields take the
    schema defaults. Raises ValueError with a human reason. No geometry (open-air) check here."""
    edits = dict(edits or {})
    unknown = [k for k in edits if k not in _EDIT_KEYS]
    if unknown:
        hint = ""
        if any(k in ("duration_s", "duration", "stop_s", "end_s") for k in unknown):
            hint = ": discharge is continuous from start_s to the end of the run; there is no duration"
        raise ValueError(f"unknown input(s) {', '.join(map(str, unknown))}{hint}. Allowed: {', '.join(_EDIT_KEYS)}")
    E = C["extinguisher"]
    mode = edits.get("mode", _spec(C, "mode")["default"])
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; allowed: {', '.join(MODES)}")
    setup = {"nozzle": None, "agent": None, "flow_l_s": None, "start_s": None, "mode": mode,
             "fan_on": mode in ("none", "discharge"), "hatch": "closed" if mode == "hatch_closed" else "open",
             "timing": "continuous"}
    if mode == "none":
        return setup
    # nozzle
    nz = edits.get("nozzle")
    if not isinstance(nz, dict) or not nz:
        raise ValueError("a discharge mode needs a nozzle: give nozzle.spot (%s) or nozzle.xyz with nozzle.aim"
                         % ", ".join(E["positions"]))
    extra = [k for k in nz if k not in ("spot", "xyz", "aim")]
    if extra:
        raise ValueError(f"unknown nozzle field(s) {', '.join(map(str, extra))}; allowed: spot, xyz, aim")
    spot, xyz, aim = nz.get("spot"), nz.get("xyz"), nz.get("aim")
    if spot is not None and xyz is not None:
        raise ValueError("give either nozzle.spot or nozzle.xyz, not both")
    if spot is None and xyz is None:
        raise ValueError("nozzle needs spot (%s) or xyz" % ", ".join(E["positions"]))
    aims = _spec(C, "nozzle.aim")["enum"]
    if aim is not None and aim not in aims:
        raise ValueError(f"invalid aim {aim!r}; allowed: {', '.join(aims)}")
    if spot is not None:
        s = str(spot).strip().upper()
        if s not in E["positions"]:
            raise ValueError(f"unknown nozzle spot {spot!r}; allowed: {', '.join(E['positions'])}")
        spot, xyz = s, None
        aim = aim or E["positions"][s]["dir"]
    else:
        sp = _spec(C, "nozzle.xyz")
        if not isinstance(xyz, (list, tuple)) or len(xyz) != 3:
            raise ValueError(f"nozzle.xyz must be 3 numbers [x, y, z] in m, got {xyz!r}")
        xyz = [_num(c, "nozzle.xyz[%s]" % n, "m", sp["min"][i], sp["max"][i]) for i, (c, n) in enumerate(zip(xyz, "xyz"))]
        if aim is None:
            raise ValueError("nozzle.xyz needs nozzle.aim (one of %s)" % ", ".join(aims))
    setup["nozzle"] = {"spot": spot, "xyz": xyz, "aim": aim}
    # agent, flow, start
    setup["agent"] = _canon_agent(C, edits.get("agent", _spec(C, "agent")["default"]))
    f, st = _spec(C, "flow_l_s"), _spec(C, "start_s")
    setup["flow_l_s"] = _num(edits.get("flow_l_s", f["default"]), "flow_l_s", "L/s", f["min"], f["max"])
    setup["start_s"] = _num(edits.get("start_s", st["default"]), "start_s", "s after ignition", st["min"], st["max"])
    return setup
