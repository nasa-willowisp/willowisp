"""Run library for the Mir Kvant-1 fire case: read index.json, find the run closest to a question,
and lay out parameter sweeps. Standard library only; import it by file path (simulation/ is not a
package):

    import importlib.util
    spec = importlib.util.spec_from_file_location("mir_library", "<repo>/simulation/mir/library/library.py")
    L = importlib.util.module_from_spec(spec); spec.loader.exec_module(L)

    idx = L.load_index()                      # or L.load_index("<dir>/index.json")
    L.get_run(idx, "ext360_P1")               # -> run dict (with "series") or None
    L.nearest(idx, {"ext_position": "P3"})
    L.nearest(idx, {"ext_position": {"u": -0.6, "v": 0.8, "w": 0.2, "aim": "auto"}})
    L.sweep(idx, {"ext_position": ["P1", "P2", "P3", "P4", "P5", "P6", "P7"]})
    L.resolve_position(idx, {"u": 0.0, "v": 2.6, "w": 0.0, "aim": "+y"})   # -> {"xyz", "aim", "cell"}

index.json schema "willowisp.mir.library/1" (written by library/export.py): top-level "runs", each
with "id", "label", "group" (scenario | control | extinguisher | moon), "params" (atmosphere, o2,
p_kpa, fan_on, fan_flow_m3_s, hrr_kw, burn_s, t_end_s, ext = null or {position, agent, flow_l_s,
start_s, duration_s, xyz, aim}), "status" (done | running | failed | pending; only done is a real result),
"metrics", "series" and "flow". The v4.1 index also has "geometry" (grid origin, dx, shape, candle
face centre, jet axis), "family" and "control" (the control run id); see README.md.

Query / factor keys (all optional; a key left out is free):
    atmosphere         "cabin" | "moon"
    gravity_m_s2       number >= 0 (moon case only; Mir runs have none)
    fan_on             bool (strings "true"/"false"/"1"/"0" are accepted)
    hrr_kw             number
    ext_position       a preset id of index["positions"] ("P1".."P7"), or a point
                       {"u", "v", "w", "aim"} (m from the candle face centre; aim auto | jet | +x..-z;
                       a JSON string of it is accepted); None or "none" = no extinguisher
    ext_agent          "CO2" | "N2" | "He" (case-insensitive)
    ext_flow_l_s       number, L/s
    discharge_start_s  number, s
    burn_s             number, s the fuel burns (a run without one: 300)
    dm_hatch           "open" | "closed", the Soyuz descent-module hatch (a run without one: "open")

nearest(index, query)
    Candidates are the runs with status "done" (if there are none, every run, and a "status"
    entry in "differences" says so). The asked atmosphere is matched first: other atmospheres are
    used only when no candidate has it. The rest is a weighted distance:
        extinguisher on/off differs 100 (then position/agent/flow/start are not weighed),
        position: with index geometry, 10 per metre between the nozzle cells plus 2 if the aim
        differs (a preset and a point in the same 0.2 m cell with the same aim are the same
        position; the difference entry carries "distance_m"); without geometry 10 if the ids differ;
        agent differs 5, flow |log2(got/asked)| * 2, fan differs 4,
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
import base64
import itertools
import json
import math
import os
import re

SCHEMA = "willowisp.mir.library/1"
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
MOCK_INDEX = os.path.join(HERE, "mock", "index.json")

FACTORS = ("atmosphere", "fan_on", "hrr_kw", "ext_position", "ext_agent", "ext_flow_l_s", "discharge_start_s",
           "burn_s", "dm_hatch", "gravity_m_s2")
HATCHES = ("open", "closed")
DEFAULT_BURN_S, DEFAULT_HATCH = 300, "open"   # the cached ext360 family; a run that does not say has these
EXT_DETAIL = ("ext_agent", "ext_flow_l_s", "discharge_start_s")
SWEEP_COLUMNS = ["outcome", "knockdown_pct", "min_hrr_after_discharge_kw", "crew_co2_excess",
                 "t_out_after_discharge_s", "reignited_s", "mean_hrr_after_discharge_kw", "agent_kg",
                 "flame_base_min_o2", "flame_base_max_agent", "core_hatch_max_co2", "core_hatch_min_o2",
                 "module_center_vis_below_3m_s", "soyuz_hatch_min_vis_m", "peak_hrr_kw"]
W_EXT, W_POS, W_AGENT, W_FLOW, W_FAN, W_HRR, W_START = 100.0, 10.0, 5.0, 2.0, 4.0, 2.0, 1.0
W_BURN, W_HATCH = 2.0, 4.0
W_GRAVITY = 2.0   # per m/s2 of gravity difference (moon case; Mir runs carry no gravity)
_GROUP_RANK = {"control": 0, "scenario": 1}
_VARIANT = re.compile(r"ext_P\d_[A-Za-z0-9]+_q\d+_.+")   # fan_off / late / hrr40 / moon suffix
_NONE = {"none", "null", "no", "off", "false"}
W_POS_M, W_AIM = 10.0, 2.0
AIMS = ("+x", "-x", "+y", "-y", "+z", "-z")
AIM_SPECS = ("auto", "jet") + AIMS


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
    if factor == "dm_hatch":
        h = str(v).strip().lower()
        if h not in HATCHES:
            raise ValueError(f"dm_hatch must be one of {', '.join(HATCHES)}; got {v!r}")
        return h
    if factor in ("hrr_kw", "ext_flow_l_s", "discharge_start_s", "burn_s", "gravity_m_s2"):
        return _num(v)
    if factor == "ext_position":
        return _canon_position(v)
    return _canon_agent(v)


def _canon_position(v):
    """Preset id (upper case) or {"u", "v", "w", "aim"} with floats rounded to 0.1 mm."""
    if isinstance(v, str) and v.strip().startswith("{"):
        try:
            v = json.loads(v)
        except ValueError as e:
            raise ValueError(f"ext_position is not valid JSON: {e}") from None
    if isinstance(v, dict):
        out = {}
        for k in ("u", "v", "w"):
            if k not in v:
                raise ValueError(f"ext_position point needs u, v and w (m); {k} is missing")
            try:
                x = float(v[k])
            except (TypeError, ValueError):
                raise ValueError(f"ext_position {k} must be a number, got {v[k]!r}") from None
            if isinstance(v[k], bool) or not math.isfinite(x):
                raise ValueError(f"ext_position {k} must be a finite number, got {v[k]!r}")
            out[k] = round(x, 4) + 0.0
        aim = str(v.get("aim") or "auto").strip().lower()
        if aim not in AIM_SPECS:
            raise ValueError(f"ext_position aim must be one of {', '.join(AIM_SPECS)}; got {v.get('aim')!r}")
        out["aim"] = aim
        return out
    return str(v).strip().upper()


# ---------------------------------------------------------------- positions (v4.1 geometry)
def _cell(g, xyz):
    o, dx = g["origin"], g["dx"]
    try:
        return tuple(int((xyz[a] - o[a]) // dx) for a in range(3))
    except OverflowError:   # a coordinate like 1e308 floors to infinity
        raise ValueError(f"ext_position {list(xyz)} is outside the computational grid") from None


def _centre(g, cell):
    return [round(g["origin"][a] + (cell[a] + 0.5) * g["dx"], 4) + 0.0 for a in range(3)]


def resolve_position(index, pos):
    """{"xyz": nozzle cell centre (world, m), "aim": axis, "cell": (i, j, k)} of a preset id or a
    {u, v, w, aim} point, using index["geometry"]. Raises ValueError for an unknown preset, a point
    outside the grid or an index without geometry. Open-air validity is not checked here."""
    pos = _canon_position(pos) if pos is not None else None
    if pos is None:
        raise ValueError("no extinguisher position")
    g = index.get("geometry")
    if isinstance(pos, str):
        p = (index.get("positions") or {}).get(pos)
        if p is None:
            raise ValueError(f"unknown position {pos!r}; known: {', '.join(index.get('positions') or {})}")
        if not g or not p.get("xyz"):
            raise ValueError("this index has no geometry for its positions")
        cell = _cell(g, p["xyz"])
        return {"xyz": _centre(g, cell), "aim": p.get("aim") or p.get("dir"), "cell": cell}
    if not g:
        raise ValueError("this index has no geometry, so a {u, v, w} position cannot be placed")
    c = g["candle_xyz"]
    js = 1 if g["jet_axis"] == "+y" else -1          # v runs along the flame jet (a y axis in v4.1)
    world = [c[0] + pos["u"], c[1] + js * pos["v"], c[2] + pos["w"]]
    cell = _cell(g, world)
    if not all(0 <= cell[a] < g["shape"][a] for a in range(3)):
        raise ValueError(f"ext_position {pos} is outside the computational grid")
    aim = pos["aim"]
    if aim == "jet":
        aim = g["jet_axis"]
    elif aim == "auto":
        dv = [c[a] - world[a] for a in range(3)]
        k = max(range(3), key=lambda a: (abs(dv[a]), -a))
        aim = ("+" if dv[k] > 0 else "-") + "xyz"[k]
    _check_open(g, cell, aim)
    return {"xyz": _centre(g, cell), "aim": aim, "cell": cell}


_FLUID = {}


def _fluid(g):
    """Open-air test of a cell from geometry["fluid_b64"] (bits in (k, j, i) order), or None."""
    b64 = g.get("fluid_b64")
    if not b64:
        return None
    if b64 not in _FLUID:
        _FLUID.clear()
        _FLUID[b64] = base64.b64decode(b64)
    bits, (nx, ny, nz) = _FLUID[b64], g["shape"]

    def is_open(cell):
        i, j, k = cell
        if not (0 <= i < nx and 0 <= j < ny and 0 <= k < nz):
            return False
        n = (k * ny + j) * nx + i
        return bool(bits[n >> 3] >> (7 - (n & 7)) & 1)
    return is_open


def _check_open(g, cell, aim):
    """build.py ext_cells rules: nozzle cell and the cell it blows into are open air, not the candle cell."""
    is_open = _fluid(g)
    if is_open is None:
        return
    if not is_open(cell):
        raise ValueError("ext_position: the nozzle cell is not open air (wall, equipment or outside)")
    front = list(cell)
    front["xyz".index(aim[1])] += 1 if aim[0] == "+" else -1
    if not is_open(tuple(front)):
        raise ValueError("ext_position: the cell the nozzle blows into is not open air")
    if g.get("candle_cell") and list(cell) == list(g["candle_cell"]):
        raise ValueError("ext_position: the nozzle cell is the candle's own cell")


def _pos_key(index, run_or_pos, is_run=False):
    """(cell, aim) of a run's or a query's position, or ("id", value) when it cannot be placed."""
    if is_run:
        ext = run_or_pos.get("params", {}).get("ext") or {}
        pos = ext.get("position")
        if pos is None:
            return None
        if index.get("geometry") and ext.get("xyz") and ext.get("aim"):
            return _cell(index["geometry"], ext["xyz"]), ext["aim"]
    else:
        pos = run_or_pos
        if pos is None:
            return None
    try:
        r = resolve_position(index, pos)
        return r["cell"], r["aim"]
    except ValueError:
        return ("id", json.dumps(pos, sort_keys=True) if isinstance(pos, dict) else pos)


def _pos_distance(index, a, b):
    """(metres between nozzle cells, aim differs) for two placed keys, or None."""
    if a is None or b is None or a[0] == "id" or b[0] == "id":
        return None
    dx = index["geometry"]["dx"]
    return round(math.dist(a[0], b[0]) * dx, 4), a[1] != b[1]


def run_value(run, factor):
    """The run's level of one factor (None for extinguisher factors of a run with no discharge)."""
    p = run.get("params", {})
    ext = p.get("ext") or {}
    return {"atmosphere": p.get("atmosphere"), "fan_on": p.get("fan_on"), "hrr_kw": p.get("hrr_kw"),
            "ext_position": ext.get("position"), "ext_agent": ext.get("agent"),
            "ext_flow_l_s": ext.get("flow_l_s"), "discharge_start_s": ext.get("start_s"),
            "burn_s": p.get("burn_s", DEFAULT_BURN_S), "dm_hatch": p.get("dm_hatch", DEFAULT_HATCH),
            "gravity_m_s2": p.get("gravity_m_s2")}[factor]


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
def _score(index, q, want_ext, run, qkey):
    """(distance, differences) of one run against a normalised query (qkey: placed query position)."""
    d, diffs = 0.0, []
    got = {f: run_value(run, f) for f in FACTORS}
    has_ext = got["ext_position"] is not None
    rkey = _pos_key(index, run, is_run=True) if has_ext else None
    pos_same = "ext_position" in q and qkey == rkey

    def diff(f):
        diffs.append({"factor": f, "asked": q.get(f), "got": got[f]})

    if want_ext != has_ext:
        d += W_EXT
        if "ext_position" not in q or pos_same:
            diffs.append({"factor": "ext_position", "asked": q.get("ext_position"), "got": got["ext_position"]})
    for f in ("ext_position", "ext_agent", "ext_flow_l_s", "discharge_start_s"):
        if f == "ext_position":
            if f in q and not pos_same:
                dist = _pos_distance(index, qkey, rkey)
                diff(f)
                if dist is not None:
                    diffs[-1]["distance_m"] = dist[0]
                if want_ext and has_ext and q[f] is not None:
                    d += W_POS if dist is None else W_POS_M * dist[0] + (W_AIM if dist[1] else 0.0)
            continue
        if f in q and not _same(q[f], got[f]):
            diff(f)
            if want_ext and has_ext and q[f] is not None and got[f] is not None:
                if f == "ext_agent":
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
    if "burn_s" in q and not _same(q["burn_s"], got["burn_s"]):
        diff("burn_s")
        d += W_BURN * abs(math.log2(float(q["burn_s"]) / float(got["burn_s"]))) if q["burn_s"] and got["burn_s"] else W_BURN
    if "gravity_m_s2" in q and not _same(q["gravity_m_s2"], got["gravity_m_s2"]):
        diff("gravity_m_s2")
        d += W_GRAVITY * abs(float(q["gravity_m_s2"]) - float(got["gravity_m_s2"] or 0))
    if "dm_hatch" in q and q["dm_hatch"] != got["dm_hatch"]:
        diff("dm_hatch")
        d += W_HATCH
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
    qkey = _pos_key(index, q["ext_position"]) if "ext_position" in q else None
    scored = []
    for i, r in enumerate(cands):
        d, diffs = _score(index, q, want_ext, r, qkey)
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
    keys = {id(r): _pos_key(index, r, is_run=True) for r in runs} if "ext_position" in levels else {}

    def match(r, f, v):
        if f == "ext_position":
            return keys[id(r)] == (_pos_key(index, v) if v is not None else None)
        return _same(run_value(r, f), v)

    for combo in itertools.product(*(levels[f] for f in names)):
        hit = [r for r in runs
               if all(match(r, f, v) for f, v in zip(names, combo)) and r.get("id") not in seen]
        if not hit and not any(all(match(r, f, v) for f, v in zip(names, combo)) for r in runs):
            missing.append(dict(zip(names, combo)))
        for r in hit:
            seen.add(r.get("id"))
            rows.append({"id": r.get("id"), "label": r.get("label"), "params": r.get("params"),
                         "metrics": r.get("metrics", {}), "status": r.get("status")})
    return {"rows": rows, "missing": missing, "columns": list(SWEEP_COLUMNS)}
