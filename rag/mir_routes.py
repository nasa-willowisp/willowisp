"""The simulation side of the app: the Mir Main page, the fly-in, the run library and the shared demo workspace.

Pages
  GET  /mir                    Main (rag/static/mir/main.html): devices, 3D view, chat; results swap into the centre
  GET  /mir/flyin              Station exterior: the fly-in to Kvant-1, then "Enter Kvant-1"
  GET  /api/mir/exterior.glb   the station exterior model (CC BY-NC 4.0, tashtego / Sketchfab, placed in the interior
                               frame) for the 3D view's context; from local_dev or the fly-in page that embeds it
  GET  /static/mir/<name>      the page assets (main.js, main.css, scene3d.js, scene.json)

Run library (precomputed FDS runs; the device panel snaps to its levels)
  GET  /api/mir/library        {runs, levels, nozzles, probes, source}
  GET  /api/mir/library/<run>/series   probe time series (data/sim/<run>/series.json), 404 until the library lands
  GET  /api/mir/library/<run>/flow     3D iso-surfaces in the viewer's .b64 format (data/sim/<run>/flow.b64.txt)

  The library is data/sim/index.json when it exists (the contract below). Until then it is built from the
  committed experiment summaries: the stage-1 extinguisher sweep (before the auto-ignition fix) and the
  5 scenario runs, so every number on screen is a real FDS result and says which stage it came from.

  data/sim/index.json: {"source": "...", "runs": [{"id": "ext_P2_CO2_q20",
     "setup": {"spot": "P2"|null, "agent": "CO2"|"N2"|"He"|null, "flow": 20|null, "fan": true, "fire": 20, "discharge": "standard"|"late"},
     "stage": "batch 1", "metrics": {"agent_at_jet", "crew_co2", "crew_min_o2", "soyuz_ok", "t_out", "hrr_after", "agent_kg",
                                     "peak_hrr", "core_hatch_vis_below_3m_s", "module_center_max_temp_c"},
     "has_series": bool, "has_flow": bool}]}

Shared demo workspace (data/sim/store.json; one workspace for everyone, so judges see the runs from any device)
  GET  /api/mir/store                 {runs, history, conversation}
  POST /api/mir/runs                  {name, kind: "run", setup} or {name, kind: "sweep", goal, rows: [setup...]}
  PATCH /api/mir/runs/<id>            {name}
  DELETE /api/mir/runs/<id>
  POST /api/mir/runs/<id>/cancel
  POST /api/mir/history               {q, inv}   a question asked on Start / Ask
  POST /api/mir/conversation          {role, text, context}
  DELETE /api/mir/conversation        New chat: empties the conversation only (runs and history stay)
  POST /api/mir/recommend             {setup} -> {goal, rows, source}   the LLM's sweep of nozzle points, or a default from the library
  A nozzle is a point {xyz, aim} (no preset spots). Old preset runs carry `point`, their preset's coordinate.
  GET  /api/mir/coordinates           every saved run's nozzle coordinate, for the simulation team
  GET  /api/mir/flex                  FLEX (PSI-69) droplet tests on the axes the simulation shares: O2 fraction vs diluent added beyond air
  POST /api/mir/validate              {edits, targets?, name?} -> Goal A card check (rag/goal_a.py): {accepted: true, setup, geometry,
                                      library: {kind: exact|nearest|none, run, differences}, kpi, fds_minutes, apply} or {accepted: false, reason}
  POST /api/mir/kpi                   {targets?} -> every Goal A library run with all KPI fields and the server's pass / fail
  POST /api/mir/reset                 team-only (this machine): back to the seeded demo workspace
"""
import functools
import json
import math
import re
import threading
import time
import uuid
from urllib.parse import quote
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from . import config

router = APIRouter()
STATIC = Path(__file__).resolve().parent / "static"
MIR = STATIC / "mir"
SIM = config.ROOT / "simulation" / "mir"
SIMDATA = config.DATA / "sim"
STORE = SIMDATA / "store.json"
STAGE1 = SIM / "experiments" / "2026-11-14_extinguisher_sweep" / "stage1_before_ait_results.json"
SCENARIOS = SIM / "experiments" / "2026-11-14_scenario_sweep" / "summary.json"
CONDITIONS = SIM / "simulation" / "conditions.json"

# set by server.py: the shared app state (Anthropic client), the live-question gate and the client-ip helper
state: dict = {}
allow_live = lambda ip: None  # noqa: E731
client_ip = lambda request: request.client.host if request.client else "?"  # noqa: E731
_lock = threading.Lock()

_ASSET = re.compile(r"(/static/(?:mir/)?[\w.-]+\.(?:js|css|json))(?=[\"'])")


def _page(name: str) -> Response:
    """A page with its /static/ asset URLs stamped with each file's modification time (Cloudflare caches assets)."""
    html = (MIR / name).read_text(encoding="utf-8")
    def stamp(m):
        f = STATIC / m.group(1)[len("/static/"):]
        return f"{m.group(1)}?v={int(f.stat().st_mtime)}" if f.is_file() else m.group(1)
    return Response(_ASSET.sub(stamp, html), media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


@router.get("/mir")
def main_page(request: Request):
    """/mir goes to the simulation team's Main (/mir/main); the query (a question as q=) comes along."""
    qs = request.url.query
    return RedirectResponse("/mir/main" + (f"?{qs}" if qs else ""), status_code=307, headers={"Cache-Control": "no-cache"})


@router.get("/mir/flyin")
def flyin_page(request: Request):
    """The simulation team's fly-in page (found by rag/sim_routes.flyin_path: $WILLOWISP_FLYIN, the local_dev page, or
    the bundle's flyin.html) when it exists, told to come back to /mir (this Main, with the Goal A agent); else this
    repo's own fly-in. The moon case (?case=moon) has its own: the moon viewer in fly-in mode (rag/sim_routes.mir_flyin)."""
    try:
        from . import sim_routes as SR
        if SR.current_case() == "moon":
            return SR.mir_flyin(request)
    except Exception:  # noqa: BLE001
        pass
    try:
        from .sim_routes import flyin_path
        real = flyin_path()
    except Exception:  # noqa: BLE001
        real = None
    if real is not None:
        q = request.query_params
        if not q.get("next"):
            from urllib.parse import urlencode
            nxt = "/mir/main" + ("?q=" + quote(q["q"], safe="") if q.get("q") else "")
            return RedirectResponse("/mir/flyin?" + urlencode({"autoplay": "1", "clean": "1", "next": nxt}), status_code=307,
                                    headers={"Cache-Control": "no-cache"})
        from .sim_routes import flyin_response
        return flyin_response(request, real)
    return _page("flyin.html")


_GLB_TAG = re.compile(rb'<script id="glb" type="application/octet-stream">\s*([A-Za-z0-9+/=\s]+?)\s*</script>')


def _exterior_source() -> Path | None:
    """The placed exterior GLB beside the checkout (local_dev), else the fly-in page that embeds it (rag/sim_routes.flyin_path)."""
    local = Path(__file__).resolve().parents[1].parent / "local_dev" / "modeling" / "mir_exterior" / "scene" / "mir_1997-02-24.glb"
    if local.is_file():
        return local
    try:
        from .sim_routes import flyin_path
        return flyin_path()
    except Exception:  # noqa: BLE001
        return None


@functools.lru_cache(maxsize=2)
def _exterior_bytes(path: str, mtime: float) -> bytes | None:
    raw = Path(path).read_bytes()
    if raw[:4] == b"glTF":
        return raw
    m = _GLB_TAG.search(raw)
    if not m:
        return None
    import base64
    data = base64.b64decode(b"".join(m.group(1).split()))
    return data if data[:4] == b"glTF" else None


@router.get("/api/mir/exterior.glb")
def exterior_glb():
    """The Mir station around Kvant-1 for the 3D view (display only; never part of the FDS model). 404 when no copy is
    found. Credit, required by its CC BY-NC 4.0 license, is shown by the viewer under the 3D view."""
    src = _exterior_source()
    data = _exterior_bytes(str(src), src.stat().st_mtime) if src is not None and src.is_file() else None
    if not data:
        raise HTTPException(404, "no station exterior model")
    return Response(data, media_type="model/gltf-binary", headers={"Cache-Control": "public, max-age=86400"})


@router.get("/static/mir/{name}")
def mir_asset(name: str):
    p = (MIR / name).resolve()
    if not p.is_relative_to(MIR) or not p.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(p, headers={"Cache-Control": "no-cache"})


# ---------------------------------------------------------------- the run library

FLOW_L_S = {"q2": 2, "q6": 6, "q20": 20, "q60": 60}
PRESET_IDS = ("P1", "P2", "P3", "P4", "P5", "P6")   # only to read old runs; never shown
MATCH_M = 0.35   # a run's nozzle this close (same aim, other inputs equal) is the same run
LEVELS = {"agent": ["CO2", "N2", "He"], "flow": [2, 6, 20, 60],
          "fan": [True, False], "fire": [20, 40], "discharge": ["standard", "late", "continuous"]}


def _conditions() -> dict:
    return json.loads(CONDITIONS.read_text()) if CONDITIONS.is_file() else {}


def _metrics(s: dict) -> dict:
    e = s.get("extinguisher") or {}
    t_out = e.get("t_out_after_discharge_s")
    hrr_after = e.get("mean_hrr_after_discharge_kw")
    if e.get("position") is None:
        outcome = "no discharge"
    elif t_out is not None:
        outcome = f"out in {t_out:.0f} s"
    elif hrr_after is not None and hrr_after < 10:
        outcome = "weakened"
    else:
        outcome = "not out"
    return {
        "agent_at_jet": e.get("flame_base_max_agent"),
        "flame_base_min_o2": e.get("flame_base_min_o2"),
        "crew_co2": e.get("core_hatch_max_co2"),
        "crew_min_o2": e.get("core_hatch_min_o2"),
        "soyuz_ok": s.get("soyuz_hatch_vis_below_3m_s") is None,
        "soyuz_min_vis_m": s.get("soyuz_hatch_min_vis_m"),
        "t_out": t_out, "hrr_after": hrr_after, "agent_kg": e.get("agent_kg"),
        "peak_hrr": s.get("peak_hrr_kw"), "outcome": outcome,
        "core_hatch_vis_below_3m_s": s.get("core_hatch_vis_below_3m_s"),
        "core_hatch_min_vis_m": s.get("core_hatch_min_vis_m"),
        "module_center_max_temp_c": s.get("module_center_max_temp_c"),
        "module_center_min_o2": e.get("module_center_min_o2"),
    }


def _built_library() -> dict:
    """The library from the committed experiment summaries (until data/sim/index.json exists)."""
    runs = []
    if STAGE1.is_file():
        d = json.loads(STAGE1.read_text())
        for name, s in d["scenarios"].items():
            if not s.get("completed"):
                continue
            e = s.get("extinguisher") or {}
            setup = {"spot": e.get("position"), "agent": e.get("agent"), "flow": FLOW_L_S.get(e.get("flow")),
                     "fan": True, "fire": 20, "discharge": "standard"}
            runs.append({"id": name, "setup": setup, "stage": "stage 1 · before the auto-ignition fix",
                         # the stage-1 burst (60 s start, 20 s): never an exact match under the Goal A timing rule
                         "timing": "stage 1 (before the AIT fix)" if not setup["spot"] else "burst 60 s start, 20 s",
                         "metrics": _metrics(s), "has_series": False, "has_flow": False})
    if SCENARIOS.is_file():
        d = json.loads(SCENARIOS.read_text())
        changes = {"baseline": {}, "fan_off": {"fan": False}, "hrr_40kw": {"fire": 40}}
        for name, ch in changes.items():
            s = d["scenarios"].get(name)
            if not s or not s.get("completed"):
                continue
            setup = {"spot": None, "agent": None, "flow": None, "fan": True, "fire": 20, "discharge": "standard", **ch}
            runs.append({"id": name, "setup": setup, "stage": "scenario sweep · extinction off", "goal_a": False,
                         "metrics": _metrics(s), "has_series": False, "has_flow": False})
    for r in runs:  # files the simulation team may have copied in since
        r["has_series"] = (SIMDATA / r["id"] / "series.json").is_file()
        r["has_flow"] = (SIMDATA / r["id"] / "flow.b64.txt").is_file()
    return {"source": "committed experiment summaries: stage 1 of the extinguisher sweep (before the 200 °C auto-ignition fix) and the scenario sweep",
            "runs": runs}


def library() -> dict:
    idx = SIMDATA / "index.json"
    lib = json.loads(idx.read_text()) if idx.is_file() else _built_library()
    from . import sim_jobs   # finished FDS jobs are library runs too (rag/sim_jobs.py)
    lib = {**lib, "runs": list(lib.get("runs", [])) + sim_jobs.job_runs()}
    c = _conditions()
    ext = c.get("extinguisher", {})
    lib["levels"] = LEVELS
    for r in lib["runs"]:
        r["point"] = point_of(r.get("setup") or {})
    lib["probes"] = {p["id"]: p for p in ext.get("probes", [])}
    lib["flex"] = {k: v.get("flex") for k, v in ext.get("agents", {}).items()}
    lib["discharge"] = {"start_s": 60, "late_start_s": 150, "duration_s": 20}
    return lib


def point_of(setup: dict) -> dict | None:
    """The nozzle of a setup as a point {xyz, aim}: the explicit nozzle, else an old run's preset coordinate; None = no discharge."""
    nz = setup.get("nozzle") or {}
    pre = _presets().get(nz.get("preset") or setup.get("spot") or "") or {}
    xyz = nz.get("xyz") or pre.get("p")
    if not xyz:
        return None
    aim = nz.get("aim") if nz.get("aim") not in (None, "auto") else pre.get("dir")
    return {"xyz": [float(v) for v in xyz], "aim": aim}


def distance(a: dict, b: dict) -> float:
    """How far a library run's setup is from the asked one. 0 = the same run (nozzle within MATCH_M, same aim)."""
    d = 0.0
    pa, pb = point_of(a), point_of(b)
    if (pa is None) != (pb is None):
        d += 10
    if pa and pb:
        g = math.dist(pa["xyz"], pb["xyz"])
        if g > MATCH_M:
            d += 3 + 4 * g
        if pa["aim"] != pb["aim"]:
            d += 2
        if a.get("agent") != b.get("agent"):
            d += 3
        fa, fb = a.get("flow") or 20, b.get("flow") or 20
        d += abs(math.log2(fa / fb))
        if a.get("discharge", "standard") != b.get("discharge", "standard"):
            d += 1
    if bool(a.get("fan", True)) != bool(b.get("fan", True)):
        d += 2
    if (a.get("hatch") or "open") != (b.get("hatch") or "open"):
        d += 2
    if (a.get("fire") or 20) != (b.get("fire") or 20):
        d += 1
    return d


def nearest(setup: dict, runs: list[dict]) -> tuple[dict | None, float]:
    best, bd = None, math.inf
    for r in runs:
        d = distance(setup, r["setup"])
        if d < bd:
            best, bd = r, d
    return best, bd


@router.get("/api/mir/library")
def api_library():
    return library()


@router.get("/api/mir/library/{run}/series")
def api_series(run: str):
    p = _simfile(run, "series.json")
    return FileResponse(p, media_type="application/json", headers={"Cache-Control": "max-age=600"})


@router.get("/api/mir/library/{run}/flow")
def api_flow(run: str):
    p = _simfile(run, "flow.b64.txt")
    return FileResponse(p, media_type="text/plain", headers={"Cache-Control": "max-age=3600"})


def _simfile(run: str, name: str) -> Path:
    if not re.fullmatch(r"[\w.-]{1,80}", run):
        raise HTTPException(404, "not found")
    p = SIMDATA / run / name
    if not p.is_file():
        raise HTTPException(404, f"{name} for {run} is not on this server yet")
    return p


# ---------------------------------------------------------------- the shared workspace

def _now() -> float:
    return time.time()


def _seed() -> dict:
    """The team's demo runs: two single runs and the position sweep, all from the library."""
    lib = library()
    runs = []
    def add(name, setup, kind="run", sweep=None):
        r, d = nearest(setup, lib["runs"])
        runs.append({"id": "r_" + uuid.uuid4().hex[:8], "name": name, "kind": kind, "setup": setup, "status": "done",
                     "progress": 1, "created": _now() - 3600 * len(runs), "library_run": r["id"] if r else None,
                     "exact": d == 0, "sweep": sweep, "seed": True})
        return runs[-1]
    base = {"fan": True, "fire": 20, "discharge": "standard"}
    pre = _presets()
    def pt(k):   # the stage-1 sweep's positions, as points
        return {"xyz": list(pre[k]["p"]), "aim": pre[k]["dir"], "label": f"({', '.join(f'{v:.2f}' for v in pre[k]['p'])}) {pre[k]['dir']}"} if k in pre else None
    add("EXP1", {"nozzle": pt("P1"), "agent": "CO2", "flow": 20, **base})
    add("EXP2", {"nozzle": pt("P5"), "agent": "CO2", "flow": 20, **base})
    sw = {"id": "s_" + uuid.uuid4().hex[:8], "name": "pos-sweep", "kind": "sweep", "status": "done", "progress": 1,
          "created": _now() - 1800, "goal": "Which nozzle point puts the most agent on the Kvant-1 jet fire for the least CO₂ at the crew: control plus six points, CO₂ at 20 L/s.",
          "children": [], "seed": True}
    for spot in [None, *PRESET_IDS]:
        nz = pt(spot) if spot else None
        child = add(f"pos-sweep · {nz['label'] if nz else 'control'}", {"nozzle": nz, "agent": "CO2" if nz else None, "flow": 20 if nz else None, **base}, sweep=sw["id"])
        sw["children"].append(child["id"])
    runs.append(sw)
    return {"runs": runs, "history": [], "conversation": [], "seeded": _now()}


def _load() -> dict:
    if STORE.is_file():
        try:
            return json.loads(STORE.read_text())
        except json.JSONDecodeError:
            pass
    data = _seed()
    _save(data)
    return data


def _save(data: dict):
    SIMDATA.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    tmp.replace(STORE)


def _unique(name: str, runs: list[dict]) -> str:
    taken = {r["name"] for r in runs}
    if name not in taken:
        return name
    n = 2
    while f"{name} ({n})" in taken:
        n += 1
    return f"{name} ({n})"


class Nozzle(BaseModel):
    """An explicit nozzle position in the simulation frame: metres, x along the module from the core hatch toward Soyuz, z up."""
    xyz: list[float] = Field(min_length=3, max_length=3)
    aim: str = Field("auto", pattern=r"^(auto|[+-][xyz])$")
    label: str | None = Field(None, max_length=80)
    source: str | None = Field(None, max_length=80)
    preset: str | None = Field(None, max_length=4)   # old stored runs only: a preset spot aimed another way


class Setup(BaseModel):
    spot: str | None = None          # old stored runs only (a preset id); new runs send `nozzle`
    agent: str | None = None
    flow: float | None = None        # L/s, any value within conditions.json agent_inputs bounds
    start_s: float | None = None     # Goal A discharge start, s after ignition
    fan: bool = True
    fire: int = 20
    discharge: str = "standard"      # "continuous" for Goal A runs (from ignition to the end)
    hatch: str = Field("open", pattern="^(open|closed)$")   # the core-module hatch (Goal A response mode "hatch_closed")
    mode: str | None = Field(None, pattern="^(discharge|none|fan_off|hatch_closed)$")
    nozzle: Nozzle | None = None     # the nozzle point; None (and no spot) = no discharge. The library match uses its coordinates


class NewRun(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    kind: str = "run"
    setup: Setup | None = None
    goal: str | None = Field(None, max_length=600)
    rows: list[Setup] | None = None
    job: str | None = Field(None, max_length=40)   # the FDS job (rag/sim_jobs.py) that computes this run, when it is new


def _check(s: Setup):
    if s.spot is not None and s.spot not in PRESET_IDS:
        raise HTTPException(400, f"unknown spot {s.spot}")
    from . import goal_a
    sch = goal_a.schema()
    flow = next(i for i in sch["inputs"] if i["key"] == "flow_l_s")
    has = s.nozzle is not None or s.spot is not None
    if has and s.agent not in sch["agents"]:
        raise HTTPException(400, f"unknown agent {s.agent}: one of {', '.join(sch['agents'])}")
    if has and (s.flow is None or not flow["min"] <= s.flow <= flow["max"]):
        raise HTTPException(400, f"flow must be {flow['min']:g}-{flow['max']:g} L/s")
    if s.fire not in LEVELS["fire"] or s.discharge not in LEVELS["discharge"]:
        raise HTTPException(400, "fire must be 20 or 40 kW; discharge standard, late or continuous")


@router.get("/api/mir/store")
def api_store():
    with _lock:
        return _load()


@router.post("/api/mir/runs")
def api_new_run(req: NewRun):
    name = " ".join(req.name.split())
    if not name:
        raise HTTPException(400, "Name the run first")
    lib = library()
    with _lock:
        data = _load()
        name = _unique(name, data["runs"])
        made = []
        if req.kind == "sweep":
            rows = req.rows or []
            if not rows:
                raise HTTPException(400, "a sweep needs at least one ticked run")
            sw = {"id": "s_" + uuid.uuid4().hex[:8], "name": name, "kind": "sweep", "status": "done", "progress": 1,
                  "created": _now(), "goal": req.goal or "", "children": []}
            for i, s in enumerate(rows, 1):
                _check(s)
                r, d = nearest(s.model_dump(), lib["runs"])
                child = {"id": "r_" + uuid.uuid4().hex[:8], "name": f"{name} · R{i}", "kind": "run", "setup": s.model_dump(),
                         "status": "done", "progress": 1, "created": _now(), "library_run": r["id"] if r else None,
                         "exact": d == 0, "sweep": sw["id"]}
                sw["children"].append(child["id"])
                data["runs"].append(child); made.append(child)
            data["runs"].append(sw); made.append(sw)
        else:
            if not req.setup:
                raise HTTPException(400, "a run needs a setup")
            _check(req.setup)
            setup = req.setup.model_dump()
            r, d = nearest(setup, lib["runs"])
            run = {"id": "r_" + uuid.uuid4().hex[:8], "name": name, "kind": "run", "setup": setup, "status": "done",
                   "progress": 1, "created": _now(), "library_run": r["id"] if r else None, "exact": d == 0, "sweep": None,
                   "job": req.job}
            # the precomputed library answers at once: the bar on the page only covers loading the result files
            data["runs"].append(run); made.append(run)
        _save(data)
    return {"made": made, "name": name}


class Rename(BaseModel):
    name: str = Field(min_length=1, max_length=60)


@router.patch("/api/mir/runs/{rid}")
def api_rename(rid: str, req: Rename):
    with _lock:
        data = _load()
        run = next((r for r in data["runs"] if r["id"] == rid), None)
        if not run:
            raise HTTPException(404, "no such run")
        new = " ".join(req.name.split())
        if new != run["name"]:
            new = _unique(new, data["runs"])
        old = run["name"]; run["name"] = new
        if run["kind"] == "sweep":
            for c in data["runs"]:
                if c.get("sweep") == rid and c["name"].startswith(old + " · "):
                    c["name"] = new + c["name"][len(old):]
        _save(data)
    return {"name": new}


@router.delete("/api/mir/runs/{rid}")
def api_delete(rid: str):
    with _lock:
        data = _load()
        ids = {rid} | {r["id"] for r in data["runs"] if r.get("sweep") == rid}
        before = len(data["runs"])
        data["runs"] = [r for r in data["runs"] if r["id"] not in ids]
        if len(data["runs"]) == before:
            raise HTTPException(404, "no such run")
        _save(data)
    return {"deleted": sorted(ids)}


@router.post("/api/mir/runs/{rid}/cancel")
def api_cancel(rid: str):
    with _lock:
        data = _load()
        hit = False
        for r in data["runs"]:
            if (r["id"] == rid or r.get("sweep") == rid) and r["status"] in ("queued", "running"):
                r["status"] = "cancelled"; hit = True
        if not hit:
            raise HTTPException(409, "that run is not going")
        _save(data)
    return {"ok": True}


class Question(BaseModel):
    q: str = Field(min_length=1, max_length=2000)
    inv: str | None = None


@router.post("/api/mir/history")
def api_history(req: Question):
    with _lock:
        data = _load()
        data["history"] = [h for h in data["history"] if h["q"] != req.q][-199:]
        data["history"].append({"id": "q_" + uuid.uuid4().hex[:8], "q": req.q, "inv": req.inv or "", "at": _now()})
        _save(data)
    return {"ok": True}


class Message(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    text: str = Field(min_length=1, max_length=20000)
    context: str | None = Field(None, max_length=600)
    run: str | None = None
    cards: list[dict] | None = Field(None, max_length=4)   # the Goal A setup cards proposed with this answer


@router.post("/api/mir/conversation")
def api_conversation(req: Message):
    with _lock:
        data = _load()
        data["conversation"] = data["conversation"][-299:]
        data["conversation"].append({**req.model_dump(), "at": _now()})
        _save(data)
    return {"ok": True}


@router.delete("/api/mir/conversation")
def api_clear_conversation():
    """New chat: empty the shared conversation only; runs and question history stay."""
    with _lock:
        data = _load()
        n = len(data.get("conversation") or [])
        data["conversation"] = []
        _save(data)
    return {"cleared": n}


@router.post("/api/mir/reset")
def api_reset(request: Request):
    local = not request.headers.get("x-forwarded-for") and request.client and \
        request.client.host in ("127.0.0.1", "::1", state.get("host"))
    if not local:
        raise HTTPException(403, "the reset is for the team, from this machine")
    with _lock:
        _save(_seed())
    return {"ok": True}


# ---------------------------------------------------------------- recommended sweep

class RecommendReq(BaseModel):
    setup: Setup
    question: str | None = Field(None, max_length=600)


def _default_sweep(setup: dict, lib: dict) -> dict:
    """Agent x flow at the two nozzle points that put the most agent on the jet so far (stage 1), fan and fire as set."""
    best = []
    for r in sorted([r for r in lib["runs"] if r.get("point") and r["metrics"].get("agent_at_jet") is not None],
                    key=lambda r: -r["metrics"]["agent_at_jet"]):
        if r["point"] not in best:
            best.append(r["point"])
        if len(best) == 2:
            break
    if not best:
        best = [p for p in (point_of({"spot": "P2"}), point_of({"spot": "P5"})) if p]
    flow = setup.get("flow") or 20
    lab = lambda p: f"({', '.join(f'{v:.2f}' for v in p['xyz'])}) {p['aim']}"
    rows = [{"nozzle": {**p, "label": lab(p)}, "agent": a, "flow": flow, "fan": setup.get("fan", True), "fire": setup.get("fire", 20), "discharge": "standard"}
            for p in best for a in LEVELS["agent"]]
    return {"goal": "Find the agent that works best at the two strongest nozzle points so far, " + " and ".join(lab(p) for p in best) + f", at {flow} L/s.",
            "rows": rows, "source": "default sweep from the library (the LLM was not asked)"}


def _first_json(text: str) -> dict:
    """The first balanced {...} object in the model's reply (it may wrap it in prose or a code fence)."""
    start = text.find("{")
    while start >= 0:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc: esc = False
                elif ch == "\\": esc = True
                elif ch == '"': in_str = False
            elif ch == '"': in_str = True
            elif ch == "{": depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    return {}


RECOMMEND_PROMPT = """You design a small CFD sweep for an inert-gas extinguisher in NASA FDS, in the Mir Kvant-1 1997 fire scene.
Coordinates: metres, x along Kvant-1 from the core hatch (x = 0) toward Soyuz, y left looking aft, z up. The fire is a jet from the
TGK unit at (2.8, 1.0, -0.9) blowing -y; the cabin fan blows +x from the core hatch, where the crew is.
A nozzle is a point {{"xyz": [x, y, z], "aim": "+x"}} (aim one of +x -x +y -y +z -z). Only runs that already exist can be shown, so use the
nozzle points of the finished runs below (a point within 0.35 m with the same aim is the same run):
{runs}
Other levels: agent CO2, N2, He; flow (L/s) 2, 6, 20, 60; fan true/false; fire (kW) 20, 40; discharge "standard" (30 s after ignition) or "late" (120 s after).
The user's current setup: {setup}. {question}
Propose 4 to 8 runs that answer one clear question, varying as few knobs as possible. Keep the goal to one short sentence. Reply with JSON only, no code fence:
{{"goal": "<one sentence, what the sweep is for>", "rows": [{{"xyz": [2.1, 0.95, -0.95], "aim": "+x", "agent": "CO2", "flow": 20, "fan": true, "fire": 20, "discharge": "standard"}}, ...]}}"""


def _run_points(lib: dict) -> str:
    seen, out = set(), []
    for r in lib["runs"]:
        p, m = r.get("point"), r.get("metrics") or {}
        if not p or m.get("agent_at_jet") is None:
            continue
        key = (tuple(p["xyz"]), p["aim"])
        if key in seen:
            continue
        seen.add(key)
        out.append(f"- ({', '.join(f'{v:g}' for v in p['xyz'])}) aim {p['aim']}: {r['setup'].get('agent')} {r['setup'].get('flow')} L/s gave "
                   f"{m['agent_at_jet']} agent at the jet, {m.get('crew_co2')} CO2 at the crew")
    return "\n".join(out[:24]) or "- none"


@router.post("/api/mir/recommend")
def api_recommend(req: RecommendReq, request: Request):
    lib = library()
    setup = req.setup.model_dump()
    client = state.get("client")
    local = not request.headers.get("x-forwarded-for") and request.client and \
        request.client.host in ("127.0.0.1", "::1", state.get("host"))
    if client and (local or allow_live(client_ip(request)) is None):
        try:
            msg = client.messages.create(
                model=config.LLM_MODEL, max_tokens=4000,
                messages=[{"role": "user", "content": RECOMMEND_PROMPT.format(
                    runs=_run_points(lib), setup=json.dumps(setup), question=f"They asked: {req.question}" if req.question else "")}])
            text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
            out = _first_json(text)
            rows = []
            for r in out.get("rows", [])[:12]:
                xyz, aim = r.get("xyz"), str(r.get("aim") or "")
                nz = Nozzle(xyz=[float(v) for v in xyz][:3], aim=aim, label=f"({', '.join(f'{float(v):.2f}' for v in xyz)}) {aim}",
                            source="recommended sweep") if isinstance(xyz, list) and len(xyz) == 3 and re.fullmatch(r"[+-][xyz]", aim) else None
                s = Setup(nozzle=nz, agent=r.get("agent") if nz else None, flow=int(r.get("flow") or 20) if nz else None, fan=bool(r.get("fan", True)),
                          fire=int(r.get("fire") or 20), discharge=str(r.get("discharge") or "standard"))
                _check(s)
                rows.append(s.model_dump())
            if rows and out.get("goal"):
                return {"goal": str(out["goal"])[:300], "rows": rows, "source": "proposed by Claude from the library levels"}
            fallback = _default_sweep(setup, lib)
            fallback["source"] += " · the LLM's reply could not be read as a sweep"
            return fallback
        except Exception as e:  # noqa: BLE001 - the default sweep is the fallback the plan asks for
            fallback = _default_sweep(setup, lib)
            fallback["source"] += f" · the LLM call failed: {str(e)[:120]}"
            return fallback
    return _default_sweep(setup, lib)


# ---------------------------------------------------------------- explicit nozzle coordinates from the LLM

GRID = SIM / "simulation" / "inputs" / "fds_grid.npz"
FRAME = "metres; x along Kvant-1 from the core-module hatch (x = 0) aft toward Soyuz (+x), y to the left looking aft, z up (floor is -z)"


def _grid():
    try:
        import numpy as np
        z = np.load(GRID)
        return {"fluid": z["fluid"], "origin": z["origin"], "dx": float(z["dx"])}
    except Exception:  # noqa: BLE001 - no numpy or no grid: coordinates are returned unchecked, and say so
        return None


def _cell(g, xyz):
    import numpy as np
    i = np.floor((np.asarray(xyz, float) - g["origin"]) / g["dx"]).astype(int)   # (ix, iy, iz)
    nz, ny, nx = g["fluid"].shape
    if not (0 <= i[0] < nx and 0 <= i[1] < ny and 0 <= i[2] < nz):
        return None
    return int(i[0]), int(i[1]), int(i[2])


def check_point(xyz: list[float]) -> dict:
    """Is the point in open cabin air? If not, the nearest open cell centre within 0.5 m. Also whether a wall is next to it."""
    g = _grid()
    out = {"xyz": [round(float(v), 2) for v in xyz], "checked": g is not None}
    if g is None:
        return out
    import numpy as np
    f, o, dx = g["fluid"], g["origin"], g["dx"]
    c = _cell(g, xyz)
    in_air = bool(c and f[c[2], c[1], c[0]])
    out["in_air"] = in_air
    if not in_air:
        zz, yy, xx = np.nonzero(f)
        centres = np.stack([o[0] + (xx + .5) * dx, o[1] + (yy + .5) * dx, o[2] + (zz + .5) * dx], 1)
        d = np.linalg.norm(centres - np.asarray(xyz, float), axis=1)
        k = int(d.argmin())
        if d[k] <= 0.5:
            out["snapped_from"] = out["xyz"]; out["xyz"] = [round(float(v), 2) for v in centres[k]]; out["in_air"] = True
            c = _cell(g, out["xyz"])
        else:
            out["reason"] = "inside a solid part or outside the cabin, nothing open within 0.5 m"
            return out
    nz, ny, nx = f.shape
    ix, iy, iz = c
    near_wall = any(not (0 <= ix + a < nx and 0 <= iy + b < ny and 0 <= iz + e < nz) or not f[iz + e, iy + b, ix + a]
                    for a, b, e in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)))
    out["wall_adjacent"] = bool(near_wall)
    return out


def _presets() -> dict:
    """The six old preset spots with their coordinates (rag/static/mir/scene.json): only to read old runs as points."""
    try:
        return json.loads((MIR / "scene.json").read_text())["nozzles"]
    except Exception:  # noqa: BLE001
        return {}


@router.get("/api/mir/coordinates")
def api_coordinates():
    """Every saved run with its nozzle point (old preset runs: the preset's coordinate)."""
    with _lock:
        data = _load()
    rows = []
    for r in data["runs"]:
        p = point_of(r["setup"]) if r["kind"] == "run" else None
        if not p:
            continue
        s = r["setup"]; nz = s.get("nozzle") or {}
        rows.append({"run": r["name"], "id": r["id"], "created": r["created"], "agent": s.get("agent"), "flow_l_s": s.get("flow"), "fan": s.get("fan", True),
                     "fire_kw": s.get("fire", 20), "discharge": s.get("discharge", "standard"), "library_run": r.get("library_run"),
                     "xyz": p["xyz"], "aim": p["aim"], "label": nz.get("label")})
    return {"frame": FRAME, "runs": rows}


# ---------------------------------------------------------------- model next to measurement: FLEX (PSI-69) on the simulation's axes

FLEX_CSV = config.ROOT / "data_preprocessed" / "psi-69_preprocess.csv"


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


@functools.lru_cache(maxsize=1)
def flex_points() -> dict:
    """Each FLEX table test as (O2 fraction, diluent added beyond air) with what the flame did.
    Added diluent = the test's CO2 or He fraction, or for N2-only tests the N2 beyond what air at that O2 would carry
    (N2 - 0.79 * O2 / 0.21): the same meaning as the simulation's AGENT fraction at the flame base."""
    import csv
    pts = []
    if not FLEX_CSV.is_file():
        return {"points": pts, "source": "data_preprocessed/psi-69_preprocess.csv is missing"}
    for r in csv.DictReader(open(FLEX_CSV, encoding="utf-8-sig")):
        if r.get("in_table") != "yes":
            continue
        o2 = _num(r.get("X_O2_mixture")) or _num(r.get("O initial ambient composition; mole fraction"))
        n2 = _num(r.get("X_N2_mixture")) or _num(r.get("N initial ambient composition; mole fraction")) or 0
        co2 = _num(r.get("X_CO2_mixture")) or _num(r.get("CO initial ambient composition; mole fraction")) or 0
        he = _num(r.get("X_He_mixture")) or _num(r.get("He initial ambient composition; mole fraction")) or 0
        p_atm = _num(r.get("p_atm"))
        if o2 is None or p_atm is None:
            continue
        agent = "CO2" if co2 > 0.005 else "He" if he > 0.005 else "N2"
        added = co2 if agent == "CO2" else he if agent == "He" else max(0.0, n2 - 0.79 * o2 / 0.21)
        d0, de = _num(r.get("Droplet initial diameter; mm")), _num(r.get("Visible flame extinction diameter; mm"))
        ratio = de / d0 if d0 and de else None
        end = (r.get("end_mode") or "").lower()
        if "completion" in end:
            what = "burned out"                     # the droplet burned to completion
        elif ratio is not None and ratio >= 0.8:
            what = "died at once"                   # extinguished almost at ignition: at or past the limit
        elif ratio is not None:
            what = "burned, then went out"          # radiative / diffusive extinction after a burn
        else:
            what = "burned out" if "disrupt" in end else "unknown"
        if what == "unknown":
            continue
        pts.append({"test": r.get("FLEX Identifier") or r.get("test_id"), "fuel": r.get("fuel") or "", "p_atm": round(p_atm, 2), "o2": round(o2, 3),
                    "agent": agent, "added": round(added, 3), "dext_d0": round(ratio, 2) if ratio is not None else None, "what": what})
    return {"points": pts, "source": "FLEX (PSI-69) experimental table, data_preprocessed/psi-69_preprocess.csv · droplet flames in microgravity, 0.5-3 atm",
            "axes": {"x": "diluent added beyond air (mole fraction)", "y": "O2 mole fraction"},
            "note": "FLEX measured droplet flames, not a jet fire at Kvant-1 scale: context, not validation."}


@router.get("/api/mir/flex")
def api_flex():
    return flex_points()


# ---------------------------------------------------------------- Goal A: the agent's setup cards (rag/goal_a.py)

def sim_team_runs() -> list[dict]:
    """The simulation team's finished v4.1 runs (rag/sim_routes.py index) as Goal A evidence runs, by their nozzle xyz.
    Their discharge is a burst and their fan flow differs, so they never match a Goal A setup exactly."""
    try:
        from . import sim_routes
        idx, mock = sim_routes.load_index()
    except Exception:  # noqa: BLE001 - no sim bundle: our library only
        return []
    if mock:
        return []
    out = []
    for r in idx.get("runs", []):
        if r.get("status") != "done" or not isinstance(r.get("metrics"), dict):
            continue
        p, m = r.get("params") or {}, r["metrics"]
        if p.get("atmosphere", "cabin") != "cabin" or (p.get("hrr_kw") or 20) != 20:
            continue
        e = p.get("ext") or {}
        pos = (idx.get("positions") or {}).get(e.get("position") or "") or {}
        xyz = e.get("xyz") or pos.get("xyz_m")
        nz = {"xyz": [float(v) for v in xyz], "aim": e.get("aim") or pos.get("aim")} if e and xyz else None
        setup = {"nozzle": nz, "agent": e.get("agent") if nz else None, "flow": e.get("flow_l_s") if nz else None,
                 "start_s": e.get("start_s"), "fan": p.get("fan_on", True) is not False, "fire": 20}
        dur = e.get("duration_s")
        out.append({"id": "v41_" + str(r.get("id")), "sim_team": True, "setup": setup, "stage": "simulation team v4.1 library",
                    "timing": "v4.1 model: " + (f"burst at {e.get('start_s')} s for {dur} s" if nz and dur else "continuous" if nz else "none"),
                    "metrics": _metrics({**m, "extinguisher": {**m, "position": "v41" if nz else None,
                                                               "t_out_after_discharge_s": m.get("t_out_after_discharge_s"),
                                                               "mean_hrr_after_discharge_kw": m.get("mean_hrr_after_discharge_kw")}})})
    return out


def goal_a_ctx(targets: dict | None = None, lib: dict | None = None) -> dict:
    """Everything rag.goal_a needs from the simulation side: library, presets, the geometry check, FLEX points."""
    ext = _conditions().get("extinguisher", {})
    lib = lib or library()
    if lib is not None and not any(r.get("sim_team") for r in lib.get("runs", [])):
        lib = {**lib, "runs": list(lib.get("runs", [])) + sim_team_runs()}
    return {"lib": lib, "presets": _presets(), "targets": targets, "check_point": check_point,
            "flex_points": flex_points(),
            "flex_notes": {k: v.get("flex") for k, v in ext.get("agents", {}).items()}}


class ValidateReq(BaseModel):
    edits: dict
    targets: dict | None = None
    name: str | None = Field(None, max_length=60)


@router.post("/api/mir/validate")
def api_validate(req: ValidateReq):
    from . import goal_a
    c = goal_a_ctx(req.targets)
    return goal_a.validate(req.edits, c["lib"], c["presets"], req.targets, c["check_point"], req.name)


class CheckNozzleReq(BaseModel):
    xyz: list[float] = Field(min_length=3, max_length=3)
    aim: str = Field("auto", pattern=r"^(auto|[+-][xyz])$")


@router.post("/api/mir/check_nozzle")
def api_check_nozzle(req: CheckNozzleReq):
    """A hand-placed nozzle point (the 3D view on /mir/main): the chat agent's check_nozzle_point tool on it, so a
    click gets the same grid check (in air / snapped / not usable) and flame distance as the agent's cards.
    aim "auto" is resolved to the main axis toward the flame first."""
    from . import goal_a
    c = goal_a_ctx()
    aim = req.aim
    if aim == "auto":
        aim = goal_a.check_nozzle({"xyz": req.xyz, "aim": "+x"}, c["lib"], c["presets"], c["check_point"])["flame"]["main_axis_to_flame"]
    try:
        return goal_a.check_nozzle({"xyz": req.xyz, "aim": aim}, c["lib"], c["presets"], c["check_point"])
    except ValueError as e:
        raise HTTPException(422, str(e))


class KpiReq(BaseModel):
    targets: dict | None = None


@router.post("/api/mir/kpi")
def api_kpi(req: KpiReq):
    from . import goal_a
    c = goal_a_ctx(req.targets)
    return goal_a.library_table(c["lib"], c["presets"], req.targets)


# FDS jobs for agent-suggested setups (rag/sim_jobs.py)
from . import sim_jobs  # noqa: E402
router.include_router(sim_jobs.router)


@router.get("/api/mir/inputs")
def api_inputs():
    """The agent-editable run inputs from conditions.json (agent_inputs + the agent catalog): the Mir panel builds its
    controls from this, as the server validation and the agent's tool schema do."""
    from . import goal_a
    sch = goal_a.schema()
    return {**sch, "quick_flows": list(goal_a.QUICK_FLOWS), "fds_minutes_per_run": goal_a.FDS_MINUTES_PER_RUN}
