"""The simulation side of the app: the Mir Main page, the fly-in, the run library and the shared demo workspace.

Pages
  GET  /mir                    Main (rag/static/mir/main.html): devices, 3D view, chat; results swap into the centre
  GET  /mir/flyin              Station exterior: the fly-in to Kvant-1, then "Enter Kvant-1"
  GET  /static/mir/<name>      the page assets (main.js, main.css, scene3d.js, scene.json)

Run library (precomputed FDS runs; the device panel snaps to its levels)
  GET  /api/sim/library        {runs, levels, nozzles, probes, source}
  GET  /api/sim/library/<run>/series   probe time series (data/sim/<run>/series.json), 404 until the library lands
  GET  /api/sim/library/<run>/flow     3D iso-surfaces in the viewer's .b64 format (data/sim/<run>/flow.b64.txt)

  The library is data/sim/index.json when it exists (the contract below). Until then it is built from the
  committed experiment summaries: the stage-1 extinguisher sweep (before the auto-ignition fix) and the
  5 scenario runs, so every number on screen is a real FDS result and says which stage it came from.

  data/sim/index.json: {"source": "...", "runs": [{"id": "ext_P2_CO2_q20",
     "setup": {"spot": "P2"|null, "agent": "CO2"|"N2"|"He"|null, "flow": 20|null, "fan": true, "fire": 20, "discharge": "standard"|"late"},
     "stage": "batch 1", "metrics": {"agent_at_jet", "crew_co2", "crew_min_o2", "soyuz_ok", "t_out", "hrr_after", "agent_kg",
                                     "peak_hrr", "core_hatch_vis_below_3m_s", "module_center_max_temp_c"},
     "has_series": bool, "has_flow": bool}]}

Shared demo workspace (data/sim/store.json; one workspace for everyone, so judges see the runs from any device)
  GET  /api/sim/store                 {runs, history, conversation}
  POST /api/sim/runs                  {name, kind: "run", setup} or {name, kind: "sweep", goal, rows: [setup...]}
  PATCH /api/sim/runs/<id>            {name}
  DELETE /api/sim/runs/<id>
  POST /api/sim/runs/<id>/cancel
  POST /api/sim/history               {q, inv}   a question asked on Start / Ask
  POST /api/sim/conversation          {role, text, context}
  POST /api/sim/recommend             {setup} -> {goal, rows, source}   the LLM's sweep, or a default from the library
  POST /api/sim/reset                 team-only (this machine): back to the seeded demo workspace
"""
import json
import math
import re
import threading
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response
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

_ASSET = re.compile(r"(/static/mir/[\w.-]+\.(?:js|css|json))(?=[\"'])")


def _page(name: str) -> Response:
    """A page with its /static/mir/ asset URLs stamped with each file's modification time (Cloudflare caches assets)."""
    html = (MIR / name).read_text(encoding="utf-8")
    def stamp(m):
        f = MIR / m.group(1).rsplit("/", 1)[1]
        return f"{m.group(1)}?v={int(f.stat().st_mtime)}" if f.is_file() else m.group(1)
    return Response(_ASSET.sub(stamp, html), media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


@router.get("/mir")
def main_page():
    return _page("main.html")


@router.get("/mir/flyin")
def flyin_page():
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


def library() -> dict:
    idx = SIMDATA / "index.json"
    lib = json.loads(idx.read_text()) if idx.is_file() else _built_library()
    c = _conditions()
    ext = c.get("extinguisher", {})
    lib["levels"] = LEVELS
    lib["nozzles"] = ext.get("positions", {})
    lib["probes"] = {p["id"]: p for p in ext.get("probes", [])}
    lib["flex"] = {k: v.get("flex") for k, v in ext.get("agents", {}).items()}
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


@router.get("/api/sim/library")
def api_library():
    return library()


@router.get("/api/sim/library/{run}/series")
def api_series(run: str):
    p = _simfile(run, "series.json")
    return FileResponse(p, media_type="application/json", headers={"Cache-Control": "max-age=600"})


@router.get("/api/sim/library/{run}/flow")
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


class Setup(BaseModel):
    spot: str | None = None
    agent: str | None = None
    flow: int | None = None
    fan: bool = True
    fire: int = 20
    discharge: str = "standard"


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


@router.get("/api/sim/store")
def api_store():
    with _lock:
        return _load()


@router.post("/api/sim/runs")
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


@router.patch("/api/sim/runs/{rid}")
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


@router.delete("/api/sim/runs/{rid}")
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


@router.post("/api/sim/runs/{rid}/cancel")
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


@router.post("/api/sim/history")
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


@router.post("/api/sim/conversation")
def api_conversation(req: Message):
    with _lock:
        data = _load()
        data["conversation"] = data["conversation"][-299:]
        data["conversation"].append({**req.model_dump(), "at": _now()})
        _save(data)
    return {"ok": True}


@router.post("/api/sim/reset")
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


@router.post("/api/sim/recommend")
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
