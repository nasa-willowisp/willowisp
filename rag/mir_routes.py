"""The simulation side of the app: the Mir Main page, the fly-in, the run library and the shared demo workspace.

Pages
  GET  /mir                    Main (rag/static/mir/main.html): devices, 3D view, chat; results swap into the centre
  GET  /mir/flyin              Station exterior: the fly-in to Kvant-1, then "Enter Kvant-1"
  GET  /static/mir/<name>      the page assets (main.js, main.css, scene3d.js, scene.json)

Run library (precomputed FDS runs; the device panel snaps to its levels)
  GET  /api/mir/library        {runs, levels, nozzles, probes, source}
  GET  /api/mir/library/<run>/series   probe time series (data/sim/<run>/series.json), 404 until the library lands
  GET  /api/mir/library/<run>/flow     3D iso-surfaces in the viewer's .b64 format (data/sim/<run>/flow.b64.txt)

  The library is the simulation team's bundle when it exists: data/sim/index.json with schema
  "willowisp.mir.library/1" (simulation/mir/library/README.md; built by simulation/mir/library/export.py
  from the v4.1 ext360 runs, served raw by rag/sim_routes.py at /api/sim/*). Its runs are mapped to the
  shape below; its positions (P1-P7, with coordinates) replace the preset spots; its 3D flow files are read
  through /mir/viewer/flow/. A bundle marked "mock" (synthetic numbers) is ignored. Until a real bundle
  lands, the library is built from the committed experiment summaries: the stage-1 extinguisher sweep
  (before the auto-ignition fix) and the 5 scenario runs, so every number on screen is a real FDS result.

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
  POST /api/mir/recommend             {setup} -> {goal, rows, source}   the LLM's sweep, or a default from the library
  POST /api/mir/place                 {setup, question?} -> {candidates: [{id, xyz, aim, label, why, in_air, nearest_spot, ...}], note, source}
                                      explicit nozzle coordinates from the LLM, checked against the voxel grid (simulation/inputs/fds_grid.npz)
  GET  /api/mir/coordinates           every saved run's nozzle coordinate, for the simulation team
  GET  /api/mir/bass                  BASS (PSI-26) and BASS-II (PSI-25) burns on the axes the simulation shares: air speed vs O2, with the
                                      nitrogen-jet attempts and how each burn ended; library runs carry air_cm_s from the fan flow
  POST /api/mir/reset                 team-only (this machine): back to the seeded demo workspace
"""
import functools
import json
import math
import re
import threading
import time
import uuid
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
def main_page():
    return _page("main.html")


@router.get("/mir/flyin")
def flyin_page(request: Request):
    """The simulation team's fly-in page (9.6 MB three.js, found by rag/sim_routes.flyin_path: $WILLOWISP_FLYIN, the
    local_dev page, or the bundle's flyin.html) when it exists, told to come back to /mir; else this repo's own fly-in."""
    try:
        from .sim_routes import flyin_path
        real = flyin_path()
    except Exception:  # noqa: BLE001
        real = None
    if real is not None:
        q = request.query_params
        if not q.get("next"):
            nxt = "/mir" + ("?q=" + q["q"] if q.get("q") else "")
            from urllib.parse import urlencode
            return RedirectResponse("/mir/flyin?" + urlencode({"autoplay": "1", "clean": "1", "next": nxt}), status_code=307, headers={"Cache-Control": "no-cache"})
        return FileResponse(real, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})
    return _page("flyin.html")


@router.get("/static/mir/{name}")
def mir_asset(name: str):
    p = (MIR / name).resolve()
    if not p.is_relative_to(MIR) or not p.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(p, headers={"Cache-Control": "no-cache"})


# ---------------------------------------------------------------- the run library

FLOW_L_S = {"q2": 2, "q6": 6, "q20": 20, "q60": 60}
LEVELS = {"spot": ["P1", "P2", "P3", "P4", "P5", "P6"], "agent": ["CO2", "N2", "He"], "flow": [2, 6, 20, 60],
          "fan": [True, False], "fire": [20, 40], "discharge": ["standard", "late"]}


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
                         "metrics": _metrics(s), "has_series": False, "has_flow": False})
    if SCENARIOS.is_file():
        d = json.loads(SCENARIOS.read_text())
        changes = {"baseline": {}, "fan_off": {"fan": False}, "hrr_40kw": {"fire": 40}}
        for name, ch in changes.items():
            s = d["scenarios"].get(name)
            if not s or not s.get("completed"):
                continue
            setup = {"spot": None, "agent": None, "flow": None, "fan": True, "fire": 20, "discharge": "standard", **ch}
            runs.append({"id": name, "setup": setup, "stage": "scenario sweep · extinction off",
                         "metrics": _metrics(s), "has_series": False, "has_flow": False})
    for r in runs:  # files the simulation team may have copied in since
        r["has_series"] = (SIMDATA / r["id"] / "series.json").is_file()
        r["has_flow"] = (SIMDATA / r["id"] / "flow.b64.txt").is_file()
    return {"source": "committed experiment summaries: stage 1 of the extinguisher sweep (before the 200 °C auto-ignition fix) and the scenario sweep",
            "runs": runs}


def _bundle_index() -> dict | None:
    """The simulation team's index.json when it is a real (not mock) library of their schema."""
    idx = SIMDATA / "index.json"
    if not idx.is_file():
        return None
    try:
        d = json.loads(idx.read_text())
    except (OSError, ValueError):
        return None
    if not str(d.get("schema", "")).startswith("willowisp.mir.library") or d.get("mock"):
        return None
    return d


def _from_bundle(d: dict) -> dict:
    """Their runs in this module's shape. params.ext -> setup; metrics are the same names; outcome follows their
    classes (reached / partial / missed) with 'out in N s' when the fire went out and stayed out."""
    runs = []
    for r in d.get("runs", []):
        if r.get("status") != "done":
            continue
        pr, ext, m = r.get("params", {}), (r.get("params", {}) or {}).get("ext"), dict(r.get("metrics") or {})
        setup = {"spot": ext.get("position") if ext else None, "agent": ext.get("agent") if ext else None,
                 "flow": ext.get("flow_l_s") if ext else None, "fan": bool(pr.get("fan_on", True)), "fire": pr.get("hrr_kw", 20),
                 "discharge": "late" if ext and (ext.get("start_s") or 60) > 100 else "standard",
                 "nozzle": ({"xyz": ext["xyz"], "aim": ext.get("aim", "auto"), "label": "placed point", "source": "library"}
                            if ext and ext.get("xyz") and not isinstance(ext.get("position"), str) else None)}   # presets stay presets
        t_out, reig = m.get("t_out_after_discharge_s"), m.get("reignited_s")
        if not ext:
            outcome = "no discharge"
        elif t_out is not None and reig is None:
            outcome = f"out in {t_out:.0f} s"
        elif t_out is not None:
            outcome = "knocked down, then re-lit"
        else:
            outcome = {"reached": "agent reached the flame", "partial": "agent partly reached the flame", "missed": "agent missed the flame"}.get(m.get("outcome"), "not affected")
        m.update({"agent_at_jet": m.get("flame_base_max_agent"), "crew_co2": m.get("core_hatch_max_co2"), "crew_min_o2": m.get("core_hatch_min_o2"),
                  "soyuz_ok": m.get("soyuz_hatch_vis_below_3m_s") is None, "t_out": t_out, "hrr_after": m.get("mean_hrr_after_discharge_kw"),
                  "peak_hrr": m.get("peak_hrr_kw"), "outcome": outcome})
        runs.append({"id": r["id"], "label": r.get("label"), "setup": setup, "stage": f"library {d.get('geometry', {}).get('version', '')} · {d.get('family', '')}".strip(" ·"),
                     "metrics": m, "has_series": bool(r.get("series")), "has_flow": bool(r.get("flow")),
                     "flow_url": f"/mir/viewer/flow/flow_{r['id']}.b64.txt" if r.get("flow") else None, "series_raw": r.get("series") or None})
    nozzles = {}
    for k, v in (d.get("positions") or {}).items():
        nozzles[k] = {"label": v.get("label", k), "about": v.get("about", ""), "dir": v.get("aim") or v.get("dir") or "auto",
                      "p": v.get("xyz_m") or v.get("xyz"), "xyz": v.get("xyz")}
    fac = d.get("factors") or {}
    levels = dict(LEVELS)
    if fac.get("ext_position"):
        levels["spot"] = [x for x in fac["ext_position"] if x]
    if fac.get("ext_agent"):
        levels["agent"] = list(fac["ext_agent"])
    if fac.get("ext_flow_l_s"):
        levels["flow"] = [int(x) for x in fac["ext_flow_l_s"]]
    return {"source": f"simulation team's run library · {d.get('family', '')} · geometry {d.get('geometry', {}).get('version', '?')} · generated {d.get('generated', '')}",
            "runs": runs, "nozzles": nozzles, "levels": levels, "caveat": d.get("caveat"), "control": d.get("control"), "bundle": True}


def library() -> dict:
    b = _bundle_index()
    lib = _from_bundle(b) if b else _built_library()
    c = _conditions()
    ext = c.get("extinguisher", {})
    lib.setdefault("levels", LEVELS)
    if not lib.get("nozzles"):
        pre = _presets()
        lib["nozzles"] = {k: {**v, "p": pre.get(k, {}).get("p")} for k, v in ext.get("positions", {}).items()}
    lib["probes"] = {p["id"]: p for p in ext.get("probes", [])}
    lib["discharge"] = {"start_s": 60, "late_start_s": 150, "duration_s": 20}
    return lib


def distance(a: dict, b: dict) -> float:
    """How far a library run's setup is from the asked one. 0 = the exact combination."""
    d = 0.0
    if (a.get("spot") or None) != (b.get("spot") or None):
        d += 10
    if a.get("spot") and b.get("spot"):
        if a.get("agent") != b.get("agent"):
            d += 3
        fa, fb = a.get("flow") or 20, b.get("flow") or 20
        d += abs(math.log2(fa / fb))
        if a.get("discharge", "standard") != b.get("discharge", "standard"):
            d += 1
    if bool(a.get("fan", True)) != bool(b.get("fan", True)):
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
    return _with_air(library())


@router.get("/api/mir/library/{run}/series")
def api_series(run: str):
    lr = next((r for r in library()["runs"] if r["id"] == run), None)
    if lr and lr.get("series_raw"):
        return {"raw": lr["series_raw"], "ignition_s": 30, "discharge_s": 150 if lr["setup"].get("discharge") == "late" else 60}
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
    add("EXP1", {"spot": "P1", "agent": "CO2", "flow": 20, **base})
    add("EXP2", {"spot": "P5", "agent": "CO2", "flow": 20, **base})
    sw = {"id": "s_" + uuid.uuid4().hex[:8], "name": "pos-sweep", "kind": "sweep", "status": "done", "progress": 1,
          "created": _now() - 1800, "goal": "Which nozzle spot puts the most agent on the Kvant-1 jet fire for the least CO₂ at the crew: control plus P1–P6, CO₂ at 20 L/s.",
          "children": [], "seed": True}
    for spot in [None, "P1", "P2", "P3", "P4", "P5", "P6"]:
        child = add(f"pos-sweep · {spot or 'control'}", {"spot": spot, "agent": "CO2" if spot else None, "flow": 20 if spot else None, **base}, sweep=sw["id"])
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


class Setup(BaseModel):
    spot: str | None = None          # the library preset the run is matched to (P1–P6), or None for no discharge
    agent: str | None = None
    flow: int | None = None
    fan: bool = True
    fire: int = 20
    discharge: str = "standard"
    nozzle: Nozzle | None = None     # the exact coordinate asked for, when one was placed; the library match uses `spot`


class NewRun(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    kind: str = "run"
    setup: Setup | None = None
    goal: str | None = Field(None, max_length=600)
    rows: list[Setup] | None = None


def _check(s: Setup):
    if s.spot is not None and s.spot not in LEVELS["spot"]:
        raise HTTPException(400, f"unknown spot {s.spot}")
    if s.spot is not None and s.agent not in LEVELS["agent"]:
        raise HTTPException(400, f"unknown agent {s.agent}")
    if s.spot is not None and s.flow not in LEVELS["flow"]:
        raise HTTPException(400, f"flow must be one of {LEVELS['flow']} L/s")
    if s.fire not in LEVELS["fire"] or s.discharge not in LEVELS["discharge"]:
        raise HTTPException(400, "fire must be 20 or 40 kW; discharge standard or late")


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
                   "progress": 1, "created": _now(), "library_run": r["id"] if r else None, "exact": d == 0, "sweep": None}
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


@router.post("/api/mir/conversation")
def api_conversation(req: Message):
    with _lock:
        data = _load()
        data["conversation"] = data["conversation"][-299:]
        data["conversation"].append({**req.model_dump(), "at": _now()})
        _save(data)
    return {"ok": True}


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
    """Agent x flow at the two spots that put the most agent on the jet so far (stage 1), fan and fire as set."""
    spots = sorted([r for r in lib["runs"] if r["setup"].get("spot") and r["metrics"].get("agent_at_jet") is not None],
                   key=lambda r: -r["metrics"]["agent_at_jet"])
    best = []
    for r in spots:
        if r["setup"]["spot"] not in best:
            best.append(r["setup"]["spot"])
        if len(best) == 2:
            break
    best = best or ["P2", "P5"]
    flow = setup.get("flow") or 20
    rows = [{"spot": s, "agent": a, "flow": flow, "fan": setup.get("fan", True), "fire": setup.get("fire", 20), "discharge": "standard"}
            for s in best for a in LEVELS["agent"]]
    return {"goal": f"Find the agent that works best at the two strongest spots so far, {best[0]} and {best[1]}, at {flow} L/s.",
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
Only these levels exist in the precomputed run library (nothing else can run):
- spot (nozzle position): P1 co-flow ring, P2 upstream bracket (with the fan), P3 floor, P4 opposed panel, P5 downstream bracket (against the fan), P6 fan duct (floods the cabin)
- agent: CO2, N2, He   - flow (L/s): 2, 6, 20, 60   - fan: true/false   - fire (kW): 20, 40   - discharge: "standard" (30 s after ignition) or "late" (120 s after)
Stage-1 finding (CO2 at 20 L/s): agent fraction reaching the fuel jet was P2 0.40, P5 0.36, P1 0.24, P3 0.06, P4 0.00, P6 0.00; crew-side CO2 at the core hatch
was lowest for P2 (0.033) and worst for P6 (0.141). No run showed extinction yet.
The user's current setup: {setup}. {question}
Propose 4 to 8 runs that answer one clear question, varying as few knobs as possible. Keep the goal to one short sentence. Reply with JSON only, no code fence:
{{"goal": "<one sentence, what the sweep is for>", "rows": [{{"spot": "P2", "agent": "CO2", "flow": 20, "fan": true, "fire": 20, "discharge": "standard"}}, ...]}}"""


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
                    setup=json.dumps(setup), question=f"They asked: {req.question}" if req.question else "")}])
            text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
            out = _first_json(text)
            rows = []
            for r in out.get("rows", [])[:12]:
                s = Setup(spot=r.get("spot"), agent=r.get("agent"), flow=int(r.get("flow") or 20), fan=bool(r.get("fan", True)),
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
    """The six preset spots with their coordinates (rag/static/mir/scene.json, the same data the 3D view draws)."""
    try:
        return json.loads((MIR / "scene.json").read_text())["nozzles"]
    except Exception:  # noqa: BLE001
        return {}


def nearest_spot(xyz) -> tuple[str | None, float]:
    best, bd = None, math.inf
    b = _bundle_index()
    spots = {k: {"p": v.get("xyz_m") or v.get("xyz")} for k, v in (b.get("positions") or {}).items()} if b else _presets()
    for k, n in spots.items():
        if not n.get("p"):
            continue
        d = math.dist(xyz, n["p"])
        if d < bd:
            best, bd = k, d
    return best, round(bd, 2)


PLACE_PROMPT = """You place a fire-extinguisher nozzle in a CFD model (NASA FDS) of Mir's Kvant-1 module during the 1997 oxygen-candle fire.
Coordinate frame: {frame}.
Scene (bounding boxes of every part, metres): {scene}
The fire: a jet from the TGK unit's room-facing end at about (2.8, 1.0, -0.9), blowing toward -y (across the aisle). The cabin fan supplies 0.1 m3/s at x = 0, z 0.5-0.7, blowing +x.
The free cabin is a body of revolution about the x axis: in the lab compartment (x about 1.5 to 4.5) the inner radius is about 1.9 m before the equipment banks, about 1.3 m inside them; the equipment banks fill the floor (z below about -1.3), the ceiling (z above about 1.2), the left wall (y above about 1.4) and the right wall (y below about -1.45).
Preset spots already in the run library, with what stage 1 measured (CO2 at 20 L/s; agent fraction reaching the fuel jet / CO2 at the core hatch where the crew was):
{presets}
The user's current setup: {setup}. {question}
Propose 3 candidate nozzle coordinates in open cabin air, each a different idea (for example: upstream of the jet with the fan, a co-flow position, or a crew-protecting position). Each needs the exact xyz in metres (two decimals), the direction it blows (one of +x -x +y -y +z -z; FDS vents face an axis), a short label and one sentence why, using the stage-1 numbers where they apply. Prefer points 0.3-0.8 m from the jet; stay out of the equipment banks.
Reply with JSON only, no code fence:
{{"candidates": [{{"id": "C1", "xyz": [2.1, 0.95, -0.95], "aim": "+x", "label": "upstream bracket, lower", "why": "..."}}, ...], "note": "one sentence on the trade-off"}}"""


class PlaceReq(BaseModel):
    setup: Setup
    question: str | None = Field(None, max_length=600)


def _default_candidates(setup: dict) -> list[dict]:
    pre = _presets()
    picks = [("P2", "+x"), ("P5", "-x"), ("P1", "-y")]
    return [{"id": f"C{i}", "xyz": list(pre[k]["p"]), "aim": aim, "label": pre[k]["label"], "why": pre[k]["about"]}
            for i, (k, aim) in enumerate(picks, 1) if k in pre]


@router.post("/api/mir/place")
def api_place(req: PlaceReq, request: Request):
    from . import geometry
    setup = req.setup.model_dump()
    client = state.get("client")
    local = not request.headers.get("x-forwarded-for") and request.client and \
        request.client.host in ("127.0.0.1", "::1", state.get("host"))
    pre = _presets()
    stage = {r["setup"].get("spot"): r["metrics"] for r in library()["runs"] if r["setup"].get("spot")}
    presets = "\n".join(f"- {k} {n['label']}: xyz {n['p']}, blows {n['dir']}; {n['about']}"
                        + (f"; stage 1: {stage[k]['agent_at_jet']} at the jet, {stage[k]['crew_co2']} CO2 at the crew" if k in stage and stage[k].get("agent_at_jet") is not None else "")
                        for k, n in pre.items())
    scene = {}
    try:
        sc = geometry.scene(); scene = {p["name"]: {"x": p["x"], "y": p["y"], "z": p["z"], "role": p["role"]} for p in sc["parts_bounding_boxes"] if p["role"] != "gas"}
    except Exception:  # noqa: BLE001
        pass
    cands, note, source = [], "", ""
    if client and (local or allow_live(client_ip(request)) is None):
        try:
            msg = client.messages.create(
                model=config.LLM_MODEL, max_tokens=4000,
                messages=[{"role": "user", "content": PLACE_PROMPT.format(
                    frame=FRAME, scene=json.dumps(scene, separators=(",", ":")), presets=presets, setup=json.dumps(setup),
                    question=f"They asked: {req.question}" if req.question else "")}])
            text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
            out = _first_json(text)
            for i, c in enumerate(out.get("candidates", [])[:5], 1):
                xyz = [float(v) for v in c.get("xyz", [])][:3]
                if len(xyz) != 3:
                    continue
                aim = str(c.get("aim") or "auto")
                cands.append({"id": str(c.get("id") or f"C{i}")[:4], "xyz": xyz, "aim": aim if re.fullmatch(r"[+-][xyz]|auto", aim) else "auto",
                              "label": str(c.get("label") or f"candidate {i}")[:80], "why": str(c.get("why") or "")[:400]})
            note = str(out.get("note") or "")[:300]
            source = "proposed by Claude" if cands else "the LLM's reply could not be read as coordinates · showing the three preset spots"
        except Exception as e:  # noqa: BLE001
            source = f"the LLM call failed ({str(e)[:100]}) · showing the three preset spots"
    else:
        source = "the LLM was not asked · showing the three preset spots"
    if not cands:
        cands = _default_candidates(setup)
    for c in cands:
        chk = check_point(c["xyz"])
        c.update(chk)
        c["nearest_spot"], c["nearest_spot_m"] = nearest_spot(c["xyz"])
        c["frame"] = FRAME
    return {"candidates": cands, "note": note, "source": source, "frame": FRAME}


@router.get("/api/mir/coordinates")
def api_coordinates():
    """Every saved run with its nozzle: the explicit coordinate when one was placed, else the preset's coordinate."""
    pre = _presets()
    with _lock:
        data = _load()
    rows = []
    for r in data["runs"]:
        if r["kind"] != "run" or not r["setup"].get("spot"):
            continue
        s = r["setup"]; nz = s.get("nozzle"); p = pre.get(s["spot"], {})
        rows.append({"run": r["name"], "id": r["id"], "created": r["created"], "agent": s.get("agent"), "flow_l_s": s.get("flow"), "fan": s.get("fan", True),
                     "fire_kw": s.get("fire", 20), "discharge": s.get("discharge", "standard"), "library_run": r.get("library_run"),
                     "xyz": (nz or {}).get("xyz") or p.get("p"), "aim": (nz or {}).get("aim") or p.get("dir"), "preset": s["spot"],
                     "explicit": bool(nz), "label": (nz or {}).get("label") or p.get("label")})
    return {"frame": FRAME, "runs": rows}


# ---------------------------------------------------------------- model next to measurement: BASS and BASS-II on the simulation's axes
# Both experiments burned solid samples in a small wind tunnel on the ISS while the crew changed the air speed, lowered the
# oxygen, and (BASS, 2012) fired a nitrogen jet at the flame. Their axes, air speed and oxygen, are ones a simulation run also has:
# the fan sets the cabin air speed at the fire, and the run reports the oxygen near the fire.

BASS_JSON = config.ROOT / "graph" / "data" / "psi-26.json"
FAN_M3_S = 0.1          # simulation/conditions.json boundaries.cabin_fan.volume_flow_m3_s
FIRE_X_M = 2.8


@functools.lru_cache(maxsize=1)
def cabin_air_cm_s() -> float | None:
    """Mean cabin air speed at the fire with the fan on: fan flow over the free cross-section of the module there (voxel grid)."""
    g = _grid()
    if g is None:
        return None
    ix = int((FIRE_X_M - g["origin"][0]) / g["dx"])
    area = float(g["fluid"][:, :, ix].sum()) * g["dx"] ** 2
    return round(FAN_M3_S / area * 100, 1) if area > 0 else None


def _with_air(lib: dict) -> dict:
    v = cabin_air_cm_s()
    for r in lib["runs"]:
        r["metrics"]["air_cm_s"] = 0.0 if not r["setup"].get("fan", True) else v
    return lib


@functools.lru_cache(maxsize=1)
def bass_points() -> dict:
    from . import testdb
    pts = []
    if BASS_JSON.is_file():   # BASS (PSI-26): the Lab's per-burn records, read from the as-run log, with the nitrogen-jet attempts
        for t in json.loads(BASS_JSON.read_text())["tests"]:
            o2, air = t.get("o2"), t.get("air")
            if o2 is None or air is None:
                continue
            out, end, n2 = t.get("out"), (t.get("endMode") or ""), (t.get("n2") or "")
            if out == "none":
                what = "no flame"
            elif end == "n2":
                what = "went out: nitrogen jet"
            elif end in ("low flow", "flow off"):
                what = "went out: air slowed or stopped"
            elif end == "self extinguished":
                what = "went out by itself"
            elif end.startswith("burnout"):
                what = "burned out"
            else:
                what = "kept burning"
            jet = None
            if n2:
                jet = "out" if n2.startswith("extinguished") else "partial" if n2.startswith("partial") else "survived"
            pts.append({"src": "BASS", "test": t.get("id"), "sample": t.get("geometry") or t.get("material") or "", "o2": round(float(o2), 2),
                        "air": round(float(air), 1), "what": what, "jet": jet, "jet_note": n2[:120] if n2 else None, "note": (t.get("comment") or "")[:160]})
    rows = []
    try:   # BASS-II (PSI-25): the hand-verified per-test records in the database
        con = testdb.connect()
        try:
            rows = testdb.query_all_tests(con, "PSI-25")
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        rows = []
    for r in rows:
        o2, air, oc = r.get("o2_pct"), r.get("flow_cm_s"), str(r.get("outcome") or "").lower()
        if o2 is None or air is None:
            continue
        air = float(air)
        m = re.search(r"extinguished at (\d+(?:\.\d+)?)", oc)
        if m:
            what, air = "went out: air slowed or stopped", float(m.group(1))
        elif oc.startswith("extinguished") or oc == "flow off":
            what = "went out: air slowed or stopped"
        elif "blowoff" in oc:
            what = "blew off: air too fast"
        elif oc == "burned out":
            what = "burned out"
        elif oc == "no flame":
            what = "no flame"
        else:
            what = "kept burning"
        pts.append({"src": "BASS-II", "test": r.get("test_id"), "sample": r.get("sample") or "", "o2": round(float(o2), 2), "air": round(air, 1),
                    "what": what, "jet": None, "jet_note": None, "note": str(r.get("notes") or "")[:160]})
    return {"points": pts, "cabin_air_cm_s": cabin_air_cm_s(),
            "source": "BASS (PSI-26, ISS 2012) from the as-run log and BASS-II (PSI-25, ISS 2014) from the verified test records",
            "axes": {"x": "air speed past the sample (cm/s); for a simulation run, the fan's mean cabin air speed at the fire", "y": "O2 (%); for a simulation run, the minimum near the fire"},
            "note": "BASS burned acrylic spheres, rods, films and candles, not a jet fire: context, not validation."}


@router.get("/api/mir/bass")
def api_bass():
    return bass_points()
