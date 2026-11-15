"""conditions.json with its sweeps expanded into scenarios. Standard library only.

Kept identical to simulation/mir/simulation/scenarios.py. The moon conditions.json has no `sweeps` and
no `extinguisher` block yet, so expand() returns it unchanged and agent_mass_flow() is unused here.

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
    """kg/s of agent for the scenario's flow level (ideal gas at the discharge temperature, P_INF)."""
    E = C["extinguisher"]
    q = value(E["flows"][E["flow"]])
    M = value(E["agents"][E["agent"]]["molar_mass_g_mol"]) / 1000
    p = value(C["initial_conditions"]["pressure_pa"])
    T = value(E["discharge"]["temperature_c"]) + 273.15
    return q * p * M / (8.314462618 * T)
