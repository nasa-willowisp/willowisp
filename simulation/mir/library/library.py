"""Run library for the Mir Kvant-1 fire case: read index.json, find the run closest to a question,
and lay out parameter sweeps. Standard library only; import it by file path (simulation/ is not a
package):

    import importlib.util
    spec = importlib.util.spec_from_file_location("mir_library", "<repo>/simulation/mir/library/library.py")
    L = importlib.util.module_from_spec(spec); spec.loader.exec_module(L)

    idx = L.load_index()                      # or L.load_index("<dir>/index.json")
    L.get_run(idx, "ext_P1_CO2_q20")          # -> run dict (with "series") or None
    L.nearest(idx, {"ext_position": "P3", "ext_agent": "N2", "ext_flow_l_s": 6})
    L.sweep(idx, {"ext_agent": ["CO2", "N2", "He"], "ext_flow_l_s": [2, 6, 20, 60], "ext_position": ["P1"]})

index.json schema "willowisp.mir.library/1" (written by library/export.py): top-level "runs", each
with "id", "label", "group" (scenario | control | extinguisher | moon), "params" (atmosphere, o2,
p_kpa, fan_on, fan_flow_m3_s, hrr_kw, burn_s, t_end_s, ext = null or {position, agent, flow_l_s,
start_s, duration_s}), "status" (done | running | failed | pending; only done is a real result), "metrics", "series" and "flow".

Query / factor keys (all optional; a key left out is free):
    atmosphere         "cabin" | "moon"
    fan_on             bool (strings "true"/"false"/"1"/"0" are accepted)
    hrr_kw             number
    ext_position       "P1".."P6"; None or "none" = no extinguisher
    ext_agent          "CO2" | "N2" | "He" (case-insensitive)
    ext_flow_l_s       number, L/s
    discharge_start_s  number, s

nearest(index, query)
    Candidates are the runs with status "done" (if there are none, every run, and a "status"
    entry in "differences" says so). The asked atmosphere is matched first: other atmospheres are
    used only when no candidate has it. The rest is a weighted distance:
        extinguisher on/off differs 100 (then position/agent/flow/start are not weighed),
        position differs 10, agent differs 5, flow |log2(got/asked)| * 2, fan differs 4,
        |hrr difference| / 20 * 2, discharge start differs 1.
    An extinguisher counts as asked when ext_position names a position or ext_agent / ext_flow_l_s /
    discharge_start_s is given; otherwise the query asks for no extinguisher. Ties go to group
    "control" over "scenario" (ext_control is the like-for-like reference for the extinguisher
    runs); when an extinguisher is asked, plain runs beat stage-3 variants (id suffix _fan_off,
    _late, _hrr40, _moon) on ties; then index order. Runs that are not done (pending, running,
    failed) are never candidates while any run is done.
    Returns {"run": run without "series", "match": "exact" | "nearest", "distance": float,
             "differences": [{"factor", "asked", "got"}], "mock": bool}.

sweep(index, factors)
    factors = {factor: [levels]}. Rows are the runs (any status) whose value of every listed factor
    is one of its levels, in level order. "missing" lists every combination of the listed levels
    with no run. "columns" are the metric keys worth showing in a DoE table, in order.
"""
import itertools
import json
import math
import os
import re

SCHEMA = "willowisp.mir.library/1"
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
MOCK_INDEX = os.path.join(HERE, "mock", "index.json")

FACTORS = ("atmosphere", "fan_on", "hrr_kw", "ext_position", "ext_agent", "ext_flow_l_s", "discharge_start_s")
EXT_DETAIL = ("ext_agent", "ext_flow_l_s", "discharge_start_s")
SWEEP_COLUMNS = ["outcome", "knockdown_pct", "min_hrr_after_discharge_kw", "crew_co2_excess",
                 "t_out_after_discharge_s", "reignited_s", "mean_hrr_after_discharge_kw", "agent_kg",
                 "flame_base_min_o2", "flame_base_max_agent", "core_hatch_max_co2", "core_hatch_min_o2",
                 "module_center_vis_below_3m_s", "soyuz_hatch_min_vis_m", "peak_hrr_kw"]
W_EXT, W_POS, W_AGENT, W_FLOW, W_FAN, W_HRR, W_START = 100.0, 10.0, 5.0, 2.0, 4.0, 2.0, 1.0
_GROUP_RANK = {"control": 0, "scenario": 1}
_VARIANT = re.compile(r"ext_P\d_[A-Za-z0-9]+_q\d+_.+")   # fan_off / late / hrr40 / moon suffix
_NONE = {"none", "null", "no", "off", "false"}


def default_index_path():
    """$WILLOWISP_SIM_DIR/index.json, else <repo>/data/sim/index.json, else the committed mock."""
    d = os.environ.get("WILLOWISP_SIM_DIR") or os.path.join(REPO, "data", "sim")
    p = os.path.join(d, "index.json")
    return p if os.path.exists(p) else MOCK_INDEX


def load_index(path=None):
    """Read an index.json (a directory holding one also works). path None -> default_index_path()."""
    path = path or default_index_path()
    if os.path.isdir(path):
        path = os.path.join(path, "index.json")
    with open(path, encoding="utf-8") as f:
        idx = json.load(f)
    if idx.get("schema") != SCHEMA:
        raise ValueError(f"{path}: schema {idx.get('schema')!r}, expected {SCHEMA!r}")
    return idx


def get_run(index, run_id):
    for r in index.get("runs", []):
        if r.get("id") == run_id:
            return r
    return None


# ---------------------------------------------------------------- values
def _bool(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    s = str(v).strip().lower()
    if s in ("true", "1", "yes", "on"):
        return True
    if s in ("false", "0", "no", "off"):
        return False
    raise ValueError(f"not a boolean: {v!r}")


def _num(v):
    f = float(v)
    return int(f) if f.is_integer() else f


def _canon_agent(v):
    s = str(v).strip()
    for a in ("CO2", "N2", "He"):
        if s.lower() == a.lower():
            return a
    return s


def normalize(factor, v):
    """Canonical value of one query / factor level. Raises ValueError on an unknown factor."""
    if factor not in FACTORS:
        raise ValueError(f"unknown factor {factor!r}; known: {', '.join(FACTORS)}")
    if v is None or (isinstance(v, str) and v.strip().lower() in _NONE and factor in ("ext_position", "ext_agent")):
        return None
    if factor == "atmosphere":
        return str(v).strip().lower()
    if factor == "fan_on":
        return _bool(v)
    if factor in ("hrr_kw", "ext_flow_l_s", "discharge_start_s"):
        return _num(v)
    if factor == "ext_position":
        return str(v).strip().upper()
    return _canon_agent(v)


def run_value(run, factor):
    """The run's level of one factor (None for extinguisher factors of a run with no discharge)."""
    p = run.get("params", {})
    ext = p.get("ext") or {}
    return {"atmosphere": p.get("atmosphere"), "fan_on": p.get("fan_on"), "hrr_kw": p.get("hrr_kw"),
            "ext_position": ext.get("position"), "ext_agent": ext.get("agent"),
            "ext_flow_l_s": ext.get("flow_l_s"), "discharge_start_s": ext.get("start_s")}[factor]


def _same(a, b):
    if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None:
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
    return a == b


def _query(query):
    """Drop empty values ('' = unspecified, as an HTML form sends it) and normalise the rest."""
    q = {}
    for k, v in (query or {}).items():
        if isinstance(v, str) and v.strip() == "":
            continue
        q[k] = normalize(k, v)
    return q


# ---------------------------------------------------------------- nearest
def _score(q, want_ext, run):
    """(distance, differences) of one run against a normalised query."""
    d, diffs = 0.0, []
    got = {f: run_value(run, f) for f in FACTORS}
    has_ext = got["ext_position"] is not None

    def diff(f):
        diffs.append({"factor": f, "asked": q.get(f), "got": got[f]})

    if want_ext != has_ext:
        d += W_EXT
        if "ext_position" not in q or _same(q["ext_position"], got["ext_position"]):
            diffs.append({"factor": "ext_position", "asked": q.get("ext_position"), "got": got["ext_position"]})
    for f in ("ext_position", "ext_agent", "ext_flow_l_s", "discharge_start_s"):
        if f in q and not _same(q[f], got[f]):
            diff(f)
            if want_ext and has_ext and q[f] is not None and got[f] is not None:
                if f == "ext_position":
                    d += W_POS
                elif f == "ext_agent":
                    d += W_AGENT
                elif f == "ext_flow_l_s":
                    a, g = float(q[f]), float(got[f])
                    d += W_FLOW * (abs(math.log2(g / a)) if a > 0 and g > 0 else abs(g - a))
                else:
                    d += W_START
    if "fan_on" in q and not _same(q["fan_on"], got["fan_on"]):
        diff("fan_on")
        d += W_FAN
    if "hrr_kw" in q and not _same(q["hrr_kw"], got["hrr_kw"]):
        diff("hrr_kw")
        d += W_HRR * abs(float(q["hrr_kw"]) - float(got["hrr_kw"] or 0)) / 20.0
    return round(d, 6), diffs


def _strip(run):
    return {k: v for k, v in run.items() if k != "series"}


def nearest(index, query):
    """Closest run to query; see the module docstring for the rules."""
    q = _query(query)
    runs = list(index.get("runs", []))
    mock = bool(index.get("mock"))
    if not runs:
        return {"run": None, "match": "nearest", "distance": 0.0,
                "differences": [{"factor": "runs", "asked": "any", "got": None}], "mock": mock}
    pre = []
    done = [r for r in runs if r.get("status") == "done"]
    if not done:
        done = runs
        pre.append({"factor": "status", "asked": "done", "got": "no run is done; using runs of any status"})
    cands = done
    if "atmosphere" in q:
        same = [r for r in done if run_value(r, "atmosphere") == q["atmosphere"]]
        if same:
            cands = same
    want_ext = q.get("ext_position") is not None or any(q.get(f) is not None for f in EXT_DETAIL)
    scored = []
    for i, r in enumerate(cands):
        d, diffs = _score(q, want_ext, r)
        if "atmosphere" in q and run_value(r, "atmosphere") != q["atmosphere"]:
            diffs.insert(0, {"factor": "atmosphere", "asked": q["atmosphere"], "got": run_value(r, "atmosphere")})
        # ties: control before scenario for plain queries; plain extinguisher runs before stage-3 variants
        rank = (1 if _VARIANT.match(str(r.get("id"))) else 0) if want_ext else _GROUP_RANK.get(r.get("group"), 2)
        scored.append((d, rank, i, r, diffs))
    d, _, _, run, diffs = min(scored, key=lambda s: s[:3])
    if pre:
        diffs = pre + [{"factor": "status", "asked": "done", "got": run.get("status")}] + diffs
    return {"run": _strip(run), "match": "exact" if not diffs and d == 0 else "nearest",
            "distance": float(d), "differences": diffs, "mock": mock}


# ---------------------------------------------------------------- sweep
def sweep(index, factors):
    """DoE view of the runs over factors = {factor: [levels]}; see the module docstring."""
    levels = {}
    for f, lv in (factors or {}).items():
        if not isinstance(lv, (list, tuple)):
            lv = [lv]
        levels[f] = [normalize(f, v) for v in lv]
    names = list(levels)
    runs = index.get("runs", [])
    rows, missing = [], []
    seen = set()
    for combo in itertools.product(*(levels[f] for f in names)):
        hit = [r for r in runs
               if all(_same(run_value(r, f), v) for f, v in zip(names, combo)) and r.get("id") not in seen]
        if not hit and not any(all(_same(run_value(r, f), v) for f, v in zip(names, combo)) for r in runs):
            missing.append(dict(zip(names, combo)))
        for r in hit:
            seen.add(r.get("id"))
            rows.append({"id": r.get("id"), "label": r.get("label"), "params": r.get("params"),
                         "metrics": r.get("metrics", {}), "status": r.get("status")})
    return {"rows": rows, "missing": missing, "columns": list(SWEEP_COLUMNS)}
