"""HTTP routes for the Mir Kvant-1 fire simulation library (FDS runs, viewer, fly-in page).

Mounted into the main app by rag/server.py (`mount(app, page=_page)`), or run alone:

    python -m rag.sim_routes [--host 127.0.0.1] [--port 8010]   # only these routes, no RAG stack

Data
  The bundle directory is $WILLOWISP_SIM_DIR, else <repo>/data/sim when it has an index.json (built by
  simulation/mir/library/export.py), else the committed one-run sample simulation/mir/sample_bundle (ext360_P5):
      <dir>/index.json                      run library, schema "willowisp.mir.library/1"
      <dir>/viewer/index.html               built 3-D viewer
      <dir>/viewer/flow/index.json, flow_<id>.b64.txt
      <dir>/viewer/detail/soyuz_dm.*        optional Soyuz detail mesh
      <dir>/flyin.html                      fly-in page (used only when no other fly-in is found)
  The fly-in page is $WILLOWISP_FLYIN (set but empty = no fly-in), else <checkout>/../local_dev/modeling/mir_exterior/viewer/
  mir_fire_flyin.html, else <dir>/flyin.html.
  If <dir>/index.json is missing, the mock library simulation/mir/library/mock/index.json is
  served instead and every /api/sim response carries the header `X-Sim-Mock: 1` (also set when
  the index itself says "mock": true). index.json is re-read whenever its mtime or size changes.
  Lookups (nearest, sweep) come from simulation/mir/library/library.py, loaded by file path.

Routes
  GET  /api/sim/library            the whole index.json, each run with "fields" URLs as /api/sim/run/{id} gives them
  GET  /api/sim/run/{id}           one run including "series" (404 if unknown); with "fields"
                                   {"meta","data","vel","series"} (URLs under /mir/fields/; vel, series only if the file exists) when <dir>/fields/
                                   holds meta.json and <id>.bin (the same for the run of POST /api/sim/run)
                                   ids: letters, digits, '_', '.', '+', '-', 1-128 characters
  GET  /api/sim/nearest            ?atmosphere=cabin|moon &fan_on=true|false &hrr_kw=<kW>
                                   &ext_position=none|<preset id, e.g. P1..P7>|<JSON {"u","v","w","aim"}>
                                   &ext_agent=CO2|N2|He
                                   &ext_flow_l_s=<L/s> &discharge_start_s=<s>   (all optional)
                                   -> {"run", "match": "exact"|"nearest", "distance",
                                       "differences": [{"factor","asked","got"}], "mock"}
                                   A {u, v, w} point (m from the candle face; aim auto|jet|+x..-z) is
                                   placed on its 0.2 m nozzle cell; 400 if it is outside the grid or
                                   not open air. Same cell and aim as a cached run = exact; else the
                                   difference carries "distance_m".
  POST /api/sim/run                {"ext_position": "P3", "fan_on": true, ...} (same keys and values as
                                   nearest; a key left out is free)
                                   -> {"status": "done", "match": "exact", "run", "mock"} for a done run
                                   with exactly that setting (nearest's tie rules), else
                                   {"status": "not_simulated", "match": null, "run": null, "mock"}
  POST /api/sim/sweep              {"factors": {"ext_position": ["P1", {"u":0,"v":2.6,"w":0}], ...}}
                                   -> {"rows", "missing" (first 200), "missing_count", "columns"};
                                   400 if the level counts multiply to more than 2048
  POST /api/sim/recommend          {"question"?: str, "settings"?: {devices: {fan_on, ext}} or
                                   {env, fan_on, hrr_kw, ext}}
                                   -> {"source": "claude"|"rules", "rationale",
                                       "factors" (the knobs to vary: ext_position, "none" = no
                                       extinguisher), "fixed" (every other factor, pinned),
                                       "evidence": [{"psi","text","href"}], "note"}
  GET  /mir/viewer                 307 -> /mir/viewer/ (query string kept)
  GET  /mir/viewer/                the viewer, from the first dir holding index.html:
                                   <dir>/viewer/, simulation/mir/geometry_v41/viewer/dist/ (v4.1,
                                   make_viewer.py --out), simulation/mir/viewer/dist/ (v2); else the v4.1
                                   page assembled from the committed template (404 only without it)
                                   (URL params: embed=1, scenario=<id>, q=temp|smoke|both)
  GET  /mir/viewer/flow/{name}     a flow file in that viewer's flow/; name must match
                                   ^[A-Za-z0-9_.+-]+\\.(b64\\.txt|json)$. A missing index.json
                                   answers 200 {} (no-cache) when a viewer is built
  GET  /mir/fields/{name}          a file of <dir>/fields/ (meta.json, <run id>.bin, <run id>.v.bin, <run id>.series.json:
                                   solver fields and probe series, format in agent_notes/sim-app/design/
                                   fields-contract.md); one plain file name, 404 otherwise
  GET  /mir/solve/{run id}.json    <dir>/solve/<run id>.json: the run's parsed FDS .out time-step log (written by
                                   simulation/mir/library/solve_log.py); 404 if absent. The run JSON carries
                                   "solve": "/mir/solve/<id>.json" when the file exists.
  GET  /mir/viewer/detail/{name}   soyuz_dm.json | soyuz_dm.b64.txt | soyuz_dm.bin from that
                                   viewer's detail/, else simulation/mir/geometry_v41/viewer/detail/
  GET  /mir/flyin                  the fly-in page (URL param next=<url>, its exit); with no fly-in
                                   page, 307 -> next if it is a same-site path, else /mir/main
  GET  /mir/main                   rag/static/mir_main.html if present, else 307 -> /mir/viewer/?embed=1
  GET  /mir, /mir/doe              rag/static/mir_start.html, mir_doe.html (404 if absent)
  Mir pages go through the page helper given to mount() (the main server's, which stamps
  /static/ asset URLs with ?v=<mtime>); standalone they are sent as plain files.

  Bad query values give 400 with a message saying what is allowed. HTML is sent with
  Cache-Control: no-cache, flow and detail files with max-age=3600.
"""
import argparse
import contextvars
import importlib.util
import json
import math
import os
import re
import sys
import threading
import time
import logging
from collections import defaultdict, deque
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response, StreamingResponse

log = logging.getLogger("willowisp.sim")

ROOT = Path(__file__).resolve().parent.parent
MIR = ROOT / "simulation" / "mir"
LIBRARY_PY = MIR / "library" / "library.py"
MOCK_INDEX = MIR / "library" / "mock" / "index.json"
DIST_VIEWER = MIR / "viewer" / "dist"                       # v2 viewer build
V41_DIST = MIR / "geometry_v41" / "viewer" / "dist"         # v4.1 viewer build (make_viewer.py --out)
V41_DETAIL = MIR / "geometry_v41" / "viewer" / "detail"     # committed Soyuz detail mesh
V41_BUILDER = MIR / "geometry_v41" / "make_viewer.py"       # assembles the page when nothing is built
DETAIL_MEDIA = {"soyuz_dm.json": "application/json",
                "soyuz_dm.b64.txt": "text/plain; charset=utf-8",
                "soyuz_dm.bin": "application/octet-stream"}
V41_BUILD_CMD = ("python3 simulation/mir/geometry_v41/make_viewer.py "
                 "--out simulation/mir/geometry_v41/viewer/dist")
STATIC_DIR = ROOT / "rag" / "static"
MAIN_HTML = STATIC_DIR / "mir_main.html"
PAGES = {"": "mir_start.html", "main": "mir_main.html", "doe": "mir_doe.html"}
# The fly-in page lives outside git: $WILLOWISP_FLYIN, else this built page beside the checkout.
DEFAULT_FLYIN = ROOT.parent / "local_dev" / "modeling" / "mir_exterior" / "viewer" / "mir_fire_flyin.html"

FIELD_NAME = re.compile(r"^[A-Za-z0-9_.+-]{1,160}$")
FIELD_MEDIA = {".json": "application/json", ".bin": "application/octet-stream"}
FLOW_NAME = re.compile(r"^[A-Za-z0-9_.+-]+\.(b64\.txt|json)$")
RUN_ID = re.compile(r"^[A-Za-z0-9_.+-]{1,128}$")
AGENTS = ("CO2", "N2", "He")
ATMOSPHERES = ("cabin", "moon")
QUERY_KEYS = ("atmosphere", "fan_on", "hrr_kw", "ext_position", "ext_agent",
              "ext_flow_l_s", "discharge_start_s", "burn_s", "dm_hatch")
MAX_LEVELS = 32
MAX_SWEEP_COMBOS = 2048     # product of level counts accepted by /api/sim/sweep
MAX_MISSING = 200           # entries of "missing" returned (the full count is "missing_count")
MAX_RECOMMEND_RUNS = 24     # runs a recommended sweep may ask for
RECOMMEND_MODEL = "claude-sonnet-5-5"
RECOMMEND_TIMEOUT_S = 25
RECOMMEND_PER_HOUR = int(os.environ.get("WILLOWISP_RECOMMEND_PER_HOUR", "20"))
NONE_WORDS = ("", "none", "null", "off")
# Moon case: factors the moon library takes (levels come from the index's "factors"); no extinguisher.
MOON_KEYS = ("atmosphere", "gravity_m_s2", "fan_on", "hrr_kw", "burn_s")
EXT_KEYS = ("ext_position", "ext_agent", "ext_flow_l_s", "discharge_start_s")   # ignored for the moon case
CASE_PARAMS = ("case", "env")       # request selectors, not factors
MOON_NA = "not available for the moon case yet"
NO_CACHE = {"Cache-Control": "no-cache"}
FLOW_CACHE = {"Cache-Control": "public, max-age=3600"}

class SimJSON(JSONResponse):
    """JSONResponse that turns NaN/inf (json.loads accepts them) into null instead of failing."""

    def render(self, content) -> bytes:
        try:
            return json.dumps(content, ensure_ascii=False, allow_nan=False,
                              separators=(",", ":")).encode("utf-8")
        except ValueError:
            return json.dumps(_finite(content), ensure_ascii=False,
                              separators=(",", ":")).encode("utf-8")


def _finite(x):
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {k: _finite(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_finite(v) for v in x]
    return x


router = APIRouter()
_lock = threading.Lock()
_index_cache: dict = {}   # index.json path (differs per case) -> (mtime_ns, size, data)
_lib_cache: dict = {}     # library.py path -> (mtime_ns, module)

# ---------------------------------------------------------------- case selection
# The simulation case of the current request: "mir" (default) or "moon". Set per request by CaseMiddleware
# from the `case` query parameter. Sync route handlers run in
# a threadpool, which copies the context, so they see the value too.
CASE = contextvars.ContextVar("sim_case", default="mir")


def current_case() -> str:
    return CASE.get()


def _is_moon() -> bool:
    return CASE.get() == "moon"


def _case_from_query(query_string: bytes) -> str:
    q = parse_qs(query_string.decode("latin-1"))
    val = (q.get("case") or [None])[0]   # only `case`: ?env=moon is the Mir page's Moon-atmosphere mode, not this case
    return "moon" if (val or "").strip().lower() == "moon" else "mir"


class CaseMiddleware:
    """Pure ASGI middleware: sets CASE for the request and resets it after the response."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        token = CASE.set(_case_from_query(scope.get("query_string", b"")))
        try:
            await self.app(scope, receive, send)
        finally:
            CASE.reset(token)


def _moon_na():
    """Body of the Mir-only routes when asked for the moon case."""
    return SimJSON({"detail": MOON_NA}, status_code=404, headers=NO_CACHE)


def _empty_moon_index() -> dict:
    return {"schema": "willowisp.mir.library/1", "case": "moon_habitat", "family": "moon",
            "runs": [], "factors": {}, "positions": {}, "atmospheres": {}}


# ---------------------------------------------------------------- data access

def _rel(p: Path) -> str:
    """Repo-relative path for messages; never an absolute server path."""
    try:
        return str(p.relative_to(ROOT))
    except ValueError:
        return f"<sim bundle>/{p.name}"


SAMPLE_BUNDLE = MIR / "sample_bundle"    # committed one-run bundle (ext360_P5), so a fresh clone shows a real result


def bundle_dir() -> Path:
    """$WILLOWISP_SIM_DIR, else <repo>/data/sim when it holds an index.json, else the committed sample bundle.
    Moon case: $WILLOWISP_SIM_DIR_MOON, else <repo>/simulation/moon/bundle."""
    if _is_moon():
        env = os.environ.get("WILLOWISP_SIM_DIR_MOON")
        return Path(env).expanduser() if env else ROOT / "simulation" / "moon" / "bundle"
    env = os.environ.get("WILLOWISP_SIM_DIR")
    if env:
        return Path(env).expanduser()
    local = ROOT / "data" / "sim"
    if (local / "index.json").is_file() or not (SAMPLE_BUNDLE / "index.json").is_file():
        return local
    return SAMPLE_BUNDLE


def _index_path() -> tuple[Path, bool]:
    """(path of the index.json to serve, served-from-mock)."""
    p = bundle_dir() / "index.json"
    if p.is_file() or _is_moon():   # the moon case never falls back to the Mir mock
        return p, False
    return MOCK_INDEX, True


def _library():
    """simulation/mir/library/library.py as a module (re-imported if the file changes), or None."""
    try:
        mtime = LIBRARY_PY.stat().st_mtime_ns
    except OSError:
        return None
    with _lock:
        hit = _lib_cache.get(str(LIBRARY_PY))
        if hit and hit[0] == mtime:
            return hit[1]
        name = "willowisp_mir_library"
        spec = importlib.util.spec_from_file_location(name, LIBRARY_PY)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        _lib_cache[str(LIBRARY_PY)] = (mtime, mod)
        return mod


def _require_library():
    try:
        lib = _library()
    except Exception as e:  # a half-written library.py should not take the app down
        log.error("simulation library failed to import: %s: %s", type(e).__name__, e)
        raise HTTPException(503, f"simulation library failed to import ({type(e).__name__}); see the server log")
    if lib is None:
        raise HTTPException(503, f"simulation library not found at {_rel(LIBRARY_PY)}")
    return lib


def load_index() -> tuple[dict, bool]:
    """(index dict, mock flag). Cached until the file's mtime or size changes."""
    path, mock = _index_path()
    try:
        st = path.stat()
    except OSError:
        if _is_moon():   # no moon bundle yet: an empty library, never the Mir data
            return _empty_moon_index(), False
        log.error("no simulation library: neither %s nor %s exists", bundle_dir() / "index.json", MOCK_INDEX)
        raise HTTPException(503, "no simulation library: no index.json in the sim bundle "
                                 f"and no mock at {_rel(MOCK_INDEX)}")
    key = str(path)
    with _lock:
        hit = _index_cache.get(key)
        if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
            data = hit[2]
        else:
            data = None
    if data is None:
        try:
            lib = _library()
        except Exception:
            lib = None
        try:
            data = lib.load_index(path) if lib is not None and hasattr(lib, "load_index") \
                else json.loads(path.read_text())
        except (OSError, ValueError) as e:
            log.error("simulation index %s unreadable: %s", path, e)
            raise HTTPException(503, "simulation index unreadable; see the server log")
        with _lock:
            _index_cache[key] = (st.st_mtime_ns, st.st_size, data)
    return data, mock or bool(data.get("mock"))


def _mock_headers(mock: bool) -> dict:
    return {"X-Sim-Mock": "1"} if mock else {}


# ---------------------------------------------------------------- validation

def _bad(msg: str):
    raise HTTPException(400, msg)


def _parse_bool(factor: str, v):
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s in ("true", "1", "yes", "on"):
        return True
    if s in ("false", "0", "no", "off"):
        return False
    _bad(f"{factor} must be true or false, got {v!r}")


def _parse_number(factor: str, v, minimum: float, strict: bool):
    if isinstance(v, bool):
        _bad(f"{factor} must be a number, got {v!r}")
    try:
        x = float(v)
    except (TypeError, ValueError):
        _bad(f"{factor} must be a number, got {v!r}")
    if not math.isfinite(x) or x < minimum or (strict and x == minimum):
        _bad(f"{factor} must be {'>' if strict else '>='} {minimum:g}, got {v!r}")
    return int(x) if x.is_integer() else x


def _query_keys(index: dict) -> tuple:
    """Factor keys the query / body may carry: the Mir set, or for the moon case the moon set plus any
    other non-extinguisher factor the moon index lists."""
    if not _is_moon():
        return QUERY_KEYS
    extra = [f for f in (index.get("factors") or {})
             if f in QUERY_KEYS and f not in EXT_KEYS and f not in MOON_KEYS]
    return MOON_KEYS + tuple(extra)


def _parse_level(factor: str, v, index: dict):
    """One query/sweep level, checked and canonicalised. Raises 400 on a bad value."""
    if factor == "gravity_m_s2":
        return _parse_number(factor, v, 0, strict=False)
    if factor == "atmosphere":
        base = ("moon",) if _is_moon() else ATMOSPHERES
        allowed = sorted(set(base) | set(index.get("atmospheres", {})))
        s = str(v).strip().lower() if v is not None else ""
        if s not in allowed:
            _bad(f"atmosphere must be one of {', '.join(allowed)}; got {v!r}")
        return s
    if factor == "fan_on":
        return _parse_bool(factor, v)
    if factor == "hrr_kw":
        return _parse_number(factor, v, 0, strict=True)
    if factor == "ext_flow_l_s":
        return _parse_number(factor, v, 0, strict=True)
    if factor == "discharge_start_s":
        return _parse_number(factor, v, 0, strict=False)
    if factor == "burn_s":
        return _parse_number(factor, v, 0, strict=True)
    if factor == "dm_hatch":
        s = str(v).strip().lower()
        if s not in ("open", "closed"):
            _bad(f"dm_hatch must be open or closed; got {v!r}")
        return s
    if factor == "ext_position":
        if v is None or (not isinstance(v, dict) and str(v).strip().lower() in NONE_WORDS):
            return None
        if isinstance(v, dict) or str(v).strip().startswith("{"):
            return _parse_point(v, index)
        positions = sorted(index.get("positions", {})) or [f"P{i}" for i in range(1, 7)]
        s = str(v).strip().upper()
        if s not in positions:
            _bad(f"ext_position must be none or one of {', '.join(positions)}; got {v!r}")
        return s
    if factor == "ext_agent":
        if v is None or str(v).strip().lower() in NONE_WORDS:
            return None
        allowed = list(AGENTS) + [a for a in index.get("factors", {}).get("ext_agent", [])
                                  if isinstance(a, str) and a not in AGENTS]
        by_lower = {a.lower(): a for a in allowed}
        s = str(v).strip().lower() if v is not None else ""
        if s not in by_lower:
            _bad(f"ext_agent must be none or one of {', '.join(allowed)}; got {v!r}")
        return by_lower[s]
    _bad(f"unknown factor {factor!r}; allowed: {', '.join(_query_keys(index))}")


def _parse_point(v, index: dict) -> dict:
    """An {u, v, w, aim} nozzle point (dict or its JSON text), canonical and placed on the grid."""
    lib = _require_library()
    if not hasattr(lib, "resolve_position"):
        _bad("this simulation library does not take {u, v, w} positions")
    try:
        p = lib.normalize("ext_position", v)
        if not isinstance(p, dict):
            _bad(f"ext_position must be a preset id or a {{u, v, w, aim}} object; got {v!r}")
        lib.resolve_position(index, p)
    except ValueError as e:
        _bad(str(e) if str(e).startswith("ext_position") else f"ext_position: {e}")
    return p


# ---------------------------------------------------------------- API routes

def _with_fields(run):
    """A copy of the run with "fields" URLs when its solver-field files are in <bundle>/fields/ (else as is)."""
    if not isinstance(run, dict) or not RUN_ID.match(str(run.get("id", ""))):
        return run
    rid = run["id"]
    d = bundle_dir() / "fields"
    if _inside(d, "meta.json") is None or _inside(d, f"{rid}.bin") is None:
        return run
    fields = {"meta": "/mir/fields/meta.json", "data": f"/mir/fields/{rid}.bin"}
    if _inside(d, f"{rid}.series.json") is not None:
        fields["series"] = f"/mir/fields/{rid}.series.json"
    if _inside(d, f"{rid}.v.bin") is not None:
        fields["vel"] = f"/mir/fields/{rid}.v.bin"
    return {**run, "fields": fields}


def _with_solve(run):
    """A copy of the run with "solve" (/mir/solve/<id>.json) when <bundle>/solve/<id>.json exists (else as is)."""
    if not isinstance(run, dict) or not RUN_ID.match(str(run.get("id", ""))):
        return run
    if _inside(bundle_dir() / "solve", f"{run['id']}.json") is None:
        return run
    return {**run, "solve": f"/mir/solve/{run['id']}.json"}


def _decorated(run):
    """The run as the API serves it: fields and solve-log URLs added where the bundle has the files."""
    return _with_solve(_with_fields(run))


@router.get("/mir/solve/{name}")
def mir_solve(name: str):
    """<bundle>/solve/<run id>.json: the parsed FDS time-step log of a run (simulation/mir/library/solve_log.py)."""
    if not name.endswith(".json") or not RUN_ID.match(name[:-5]):
        return _not_found("not a solve log name")
    path = _inside(bundle_dir() / "solve", name)
    if path is None:
        return _not_found(f"no solve log {name}")
    return FileResponse(path, media_type="application/json", headers=NO_CACHE)


@router.get("/mir/fields/{name}")
def mir_fields(name: str):
    ext = os.path.splitext(name)[1]
    if not FIELD_NAME.match(name) or ext not in FIELD_MEDIA:
        return _not_found("not a fields file name")
    path = _inside(bundle_dir() / "fields", name)
    if path is None:
        return _not_found(f"no fields file {name}")
    return FileResponse(path, media_type=FIELD_MEDIA[ext], headers=NO_CACHE)


@router.get("/api/sim/library")
def sim_library():
    index, mock = load_index()
    if not mock and isinstance(index.get("runs"), list):   # same per-run additions as /api/sim/run/{id}
        index = {**index, "runs": [_with_fields(r) for r in index["runs"]]}
    return SimJSON(index, headers=_mock_headers(mock))


@router.get("/api/sim/run/{run_id}")
def sim_run(run_id: str):
    if not RUN_ID.match(run_id):
        _bad("run id may only contain letters, digits, '_', '.', '+' and '-' (1-128 characters)")
    index, mock = load_index()
    lib = _library_or_none()
    if lib is not None and hasattr(lib, "get_run"):
        run = lib.get_run(index, run_id)
    else:
        run = next((r for r in index.get("runs", []) if r.get("id") == run_id), None)
    if run is None:
        raise HTTPException(404, f"unknown run id {run_id!r}")
    return SimJSON(run if mock else _decorated(run), headers=_mock_headers(mock))


def _library_or_none():
    try:
        return _library()
    except Exception:
        return None


@router.get("/api/sim/nearest")
def sim_nearest(request: Request):
    params = request.query_params
    index, mock = load_index()
    keys = _query_keys(index)
    ignored = EXT_KEYS if _is_moon() else ()
    unknown = sorted(set(params) - set(keys) - set(ignored) - set(CASE_PARAMS))
    if unknown:
        _bad(f"unknown parameter(s) {', '.join(unknown)}; allowed: {', '.join(keys)}")
    query = {}
    for key in keys:
        values = [v for v in params.getlist(key) if v.strip() != ""]   # empty value = unspecified
        if not values:
            continue
        if len(values) > 1:
            _bad(f"{key} given more than once")
        query[key] = _parse_level(key, values[0], index)
    lib = _require_library()
    try:
        result = lib.nearest(index, query)
    except (ValueError, KeyError, TypeError) as e:
        _bad(f"query rejected by the library: {e}")
    return SimJSON(result, headers=_mock_headers(mock))


@router.post("/api/sim/run")
def sim_exact_run(body=Body(...)):
    """The done run whose setting equals the query on every factor given, else not_simulated.
    Never returns a different run (Run on Main never falls back to the nearest one)."""
    if not isinstance(body, dict):
        _bad("body must be a JSON object of factors, e.g. {\"ext_position\": \"P3\"}")
    index, mock = load_index()
    keys = _query_keys(index)
    ignored = EXT_KEYS if _is_moon() else ()
    unknown = sorted(set(body) - set(keys) - set(ignored))
    if unknown:
        _bad(f"unknown factor(s) {', '.join(unknown)}; allowed: {', '.join(keys)}")
    query = {k: _parse_level(k, v, index) for k, v in body.items()
             if k not in ignored and not (isinstance(v, str) and v.strip() == "")}   # empty value = unspecified
    lib = _require_library()
    try:
        found = lib.nearest(index, query)
    except (ValueError, KeyError, TypeError) as e:
        _bad(f"query rejected by the library: {e}")
    run = found.get("run")
    if found.get("match") == "exact" and run and run.get("status") == "done":
        result = {"status": "done", "match": "exact", "run": run if mock else _decorated(run), "mock": mock}
    else:
        result = {"status": "not_simulated", "match": None, "run": None, "mock": mock}
    return SimJSON(result, headers=_mock_headers(mock))


EXT_ONLY = ("ext_agent", "ext_flow_l_s", "discharge_start_s")


def _sweep_with_none(lib, index: dict, factors: dict) -> dict:
    """lib.sweep, except that the no-extinguisher level of ext_position ignores the agent, flow and
    discharge factors (a run with no extinguisher has none of them). Without that, pinning the
    agent would drop the control run from a nozzle sweep that includes "none". Within each
    combination of the other factors, that level is the control run (group "control") when that
    combination has one, else the plain fire runs of that combination."""
    pos = factors.get("ext_position") or []
    if None not in pos or not any(f in factors for f in EXT_ONLY):
        return lib.sweep(index, factors)
    no_ext = {f: v for f, v in factors.items() if f not in EXT_ONLY}
    no_ext["ext_position"] = [None]
    none_part = lib.sweep(index, no_ext)
    controls = {r.get("id") for r in index.get("runs", []) if r.get("group") == "control"}
    others = [f for f in no_ext if f != "ext_position"]
    groups = {}   # combination of the other factors -> its no-extinguisher rows
    for r in none_part.get("rows") or []:
        key = json.dumps([lib.run_value(r, f) for f in others])
        groups.setdefault(key, []).append(r)
    keep = set()
    for rs in groups.values():
        ctl = [r for r in rs if r.get("id") in controls]
        keep.update(id(r) for r in (ctl or rs))
    none_part = dict(none_part, rows=[r for r in none_part.get("rows") or [] if id(r) in keep])
    parts = [none_part]
    with_ext = [p for p in pos if p is not None]
    if with_ext:
        part = lib.sweep(index, dict(factors, ext_position=with_ext))
        parts = parts + [part] if pos[0] is None else [part] + parts
    rows, seen, missing = [], set(), []
    for part in parts:
        for r in part.get("rows") or []:
            if r.get("id") not in seen:
                seen.add(r.get("id"))
                rows.append(r)
        missing += part.get("missing") or []
    return dict(parts[0], rows=rows, missing=missing)


@router.post("/api/sim/sweep")
def sim_sweep(body=Body(...)):
    if not isinstance(body, dict) or not isinstance(body.get("factors"), dict):
        _bad('body must be {"factors": {factor: [levels], ...}}')
    extra = sorted(set(body) - {"factors"})
    if extra:
        _bad(f"unknown body key(s) {', '.join(extra)}; only \"factors\" is accepted")
    index, mock = load_index()
    factors = {}
    keys = _query_keys(index)
    for key, levels in body["factors"].items():
        if _is_moon() and key in EXT_KEYS:
            continue   # no extinguisher in the moon case
        if key not in keys:
            _bad(f"unknown factor {key!r}; allowed: {', '.join(keys)}")
        if not isinstance(levels, list) or not levels:
            _bad(f"factor {key} must be a non-empty list of levels")
        if len(levels) > MAX_LEVELS:
            _bad(f"factor {key} has {len(levels)} levels; at most {MAX_LEVELS}")
        parsed = []
        for lv in levels:
            p = _parse_level(key, lv, index)
            if p not in parsed:
                parsed.append(p)
        factors[key] = parsed
    combos = math.prod(len(v) for v in factors.values())
    if combos > MAX_SWEEP_COMBOS:
        _bad(f"sweep has {combos} level combinations; at most {MAX_SWEEP_COMBOS}")
    lib = _require_library()
    try:
        result = _sweep_with_none(lib, index, factors)
    except (ValueError, KeyError, TypeError) as e:
        _bad(f"sweep rejected by the library: {e}")
    missing = result.get("missing") or []
    result = dict(result, missing_count=len(missing), missing=missing[:MAX_MISSING])
    return SimJSON(result, headers=_mock_headers(mock))


# ---------------------------------------------------------------- recommended sweep

SWEEP_FACTORS = ("atmosphere", "fan_on", "hrr_kw", "ext_position", "ext_agent",
                 "ext_flow_l_s", "discharge_start_s")
# SA-4: only the nozzle position is a knob for now. Every other factor is pinned to the current
# setting, with these values when the setting does not give one. Adding a knob later = moving a
# factor from FIXED_DEFAULTS to RECOMMEND_KNOBS (its levels come from the index).
RECOMMEND_KNOBS = ("ext_position",)
FIXED_DEFAULTS = {"atmosphere": "cabin", "fan_on": True, "hrr_kw": 20, "ext_agent": "CO2",
                  "ext_flow_l_s": 20, "discharge_start_s": 60}
_rec_lock = threading.Lock()
_rec_hits: dict[str, deque] = defaultdict(deque)
_NO = object()

EV_FLEX = {"psi": "PSI-69", "href": "/lab?d=psi-69",
           "text": "FLEX tests: nitrogen is the most robust diluent per mole needed, "
           "CO2 is the strongest per mole, helium the strongest per kg."}
EV_BASS = {"psi": "PSI-26", "href": "/lab?d=psi-26",
           "text": "BASS tests with an N2 jet: 18 burns, 2 put out, 6 partly blown off and 10 not put out, "
           "so a gas jet alone rarely ends the fire."}


def _client_ip(request: Request) -> str:
    cf = request.headers.get("cf-connecting-ip", "").strip()
    if cf:
        return cf
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "?"


def _allow_claude(ip: str) -> bool:
    """Per-IP limit on Claude calls (RECOMMEND_PER_HOUR per hour); counts the call when allowed."""
    now = time.time()
    with _rec_lock:
        dq = _rec_hits[ip]
        while dq and now - dq[0] > 3600:
            dq.popleft()
        if len(dq) >= RECOMMEND_PER_HOUR:
            return False
        dq.append(now)
        if len(_rec_hits) > 5000:   # drop idle visitors
            for k in [k for k, v in _rec_hits.items() if not v]:
                del _rec_hits[k]
        return True


def _factor_levels(index: dict) -> dict:
    """Levels of each knob from the index; the no-extinguisher level of ext_position is "none"."""
    out = {}
    for f in RECOMMEND_KNOBS:
        lv = list(index.get("factors", {}).get(f) or [])
        if f == "ext_position":
            if not lv:
                lv = [None] + sorted(index.get("positions", {}))
            lv = ["none" if v is None else v for v in lv if v is None or isinstance(v, str)]
            lv.sort(key=lambda v: v != "none")
        if lv:
            out[f] = lv
    return out


def _canon_settings(settings) -> dict:
    """{env, fan_on, hrr_kw, ext} from either the Main page's {devices: {fan_on, ext}} state or
    the older flat shape."""
    s = settings if isinstance(settings, dict) else {}
    if isinstance(s.get("devices"), dict):
        s = dict(s, **s["devices"])
    ext = s.get("ext") if isinstance(s.get("ext"), dict) else None
    hrr = s.get("hrr_kw")
    return {"env": "moon" if s.get("env") == "moon" else "mir",
            "fan_on": s.get("fan_on") is not False,
            "hrr_kw": hrr if _is_num(hrr) else FIXED_DEFAULTS["hrr_kw"],
            "ext": ext}


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0


def _fixed(settings: dict) -> dict:
    """Every factor that is not a knob, pinned to the current setting (SA-4 defaults otherwise)."""
    ext = settings["ext"] or {}
    agent = ext.get("agent")
    cur = {"atmosphere": "moon" if settings["env"] == "moon" else "cabin",
           "fan_on": settings["fan_on"], "hrr_kw": settings["hrr_kw"],
           "ext_agent": agent if isinstance(agent, str) and agent.strip() else None,
           "ext_flow_l_s": ext.get("flow_l_s") if _is_num(ext.get("flow_l_s")) else None,
           "discharge_start_s": ext.get("start_s") if _is_num(ext.get("start_s")) else None}
    return {f: (cur[f] if cur[f] is not None else d) for f, d in FIXED_DEFAULTS.items()
            if f not in RECOMMEND_KNOBS}


def _level_match(levels: list, v):
    """The index level equal to v (ignoring int/float and case), or _NO."""
    for lv in levels:
        if isinstance(lv, bool) or isinstance(v, bool):
            if lv is v:
                return lv
        elif isinstance(lv, (int, float)) and isinstance(v, (int, float)):
            if math.isclose(lv, v, rel_tol=1e-9, abs_tol=1e-9):
                return lv
        elif isinstance(lv, str) and isinstance(v, str) and lv.lower() == v.strip().lower():
            return lv
    return _NO


def _fit_budget(factors: dict) -> dict:
    """Drop trailing levels of the largest factor until the run count is within the limit."""
    factors = {f: list(v) for f, v in factors.items()}
    while math.prod(len(v) for v in factors.values()) > MAX_RECOMMEND_RUNS and factors:
        big = max(factors, key=lambda f: len(factors[f]))
        if len(factors[big]) <= 1:
            break
        factors[big] = factors[big][:-1]
    return factors


def _rules_sweep(question: str, settings: dict, levels: dict) -> tuple[dict, str, list]:
    """Deterministic fallback: (factors, rationale, evidence). With the nozzle as the only knob,
    every question gets the position sweep."""
    factors = {"ext_position": levels.get("ext_position", [])}
    why = ("Try the nozzle at every position, and once with no extinguisher, with the same gas, "
           "flow and fire. Where the jet meets the flame decides how much agent reaches it.")
    return _fit_budget({f: v for f, v in factors.items() if v}), why, [EV_BASS, EV_FLEX]


@lru_cache(maxsize=1)
def _lab_keys() -> frozenset:
    """The dataset keys the Lab page knows (graph/datasets.js); an unknown ?d= silently shows PSI-159."""
    try:
        text = (ROOT / "graph" / "datasets.js").read_text(encoding="utf-8")
    except OSError:
        return frozenset({"psi-26", "psi-69", "saffire"})
    return frozenset(re.findall(r'(?:^\s*"|D\[")(psi-\d+|saffire)"', text, re.M))


def _evidence_href(psi: str) -> str:
    """Lab link for a PSI label, or "" when the Lab has no dataset for that study."""
    m = re.fullmatch(r"PSI-(\d{1,3})", psi.strip(), re.I)
    if not m:
        return ""
    key = "saffire" if m.group(1) in ("98", "99", "100") else f"psi-{m.group(1)}"
    return f"/lab?d={key}" if key in _lab_keys() else ""


def _validate_claude(out, levels: dict) -> tuple[dict, str, list]:
    """Check the propose_sweep tool input against the index; ValueError if unusable."""
    if not isinstance(out, dict) or not isinstance(out.get("factors"), dict) or not out["factors"]:
        raise ValueError("no factors")
    factors = {}
    for f, vals in out["factors"].items():
        if f not in levels:
            raise ValueError(f"unknown factor {f}")
        if not isinstance(vals, list) or not vals:
            raise ValueError(f"empty levels for {f}")
        got = []
        for v in vals:
            m = _level_match(levels[f], v)
            if m is _NO:
                raise ValueError(f"level {v!r} is not in the library for {f}")
            if m not in got:
                got.append(m)
        factors[f] = got
    if math.prod(len(v) for v in factors.values()) > MAX_RECOMMEND_RUNS:
        raise ValueError("too many runs")
    rationale = out.get("rationale")
    if not isinstance(rationale, str) or not rationale.strip():
        raise ValueError("no rationale")
    rationale = " ".join(rationale.split())[:400]
    evidence = []
    evs = out.get("evidence")
    for e in (evs if isinstance(evs, list) else [])[:3]:
        if isinstance(e, dict) and isinstance(e.get("psi"), str) and isinstance(e.get("text"), str):
            psi = e["psi"].strip()[:40]
            evidence.append({"psi": psi, "href": _evidence_href(psi),
                             "text": " ".join(e["text"].split())[:300]})
    return factors, rationale, evidence


def _claude_system(index: dict, levels: dict, fixed: dict) -> str:
    pos = "\n".join(f"  {k}: {v.get('label', k)} - {v.get('about', '')}"
                    for k, v in sorted(index.get("positions", {}).items()))
    done = [r.get("id") for r in index.get("runs", []) if r.get("status") == "done"][:60]
    lv = "\n".join(f"  {f}: {json.dumps(v)}" for f, v in levels.items())
    pinned = ", ".join(f"{f}={json.dumps(v)}" for f, v in fixed.items())
    return (
        "You plan a small design-of-experiments sweep for a fire simulation of the 1997 Mir Kvant-1 "
        "oxygen-candle fire. Call propose_sweep with the levels worth running. "
        f"Use at most {MAX_RECOMMEND_RUNS} runs in total (product of level counts). "
        "Only the factors below can vary; \"none\" means no extinguisher (the control). "
        f"Every other factor is pinned: {pinned}. Use only the levels below.\n\n"
        f"Factors and levels:\n{lv}\n\nExtinguisher positions:\n{pos}\n\n"
        f"Runs already computed (the rest are not computed yet): {', '.join(map(str, done)) or 'none'}\n\n"
        "Findings so far:\n"
        "- The oxygen candle's hot jet re-lights a flame that a short CO2 burst knocks down.\n"
        "- FLEX (PSI-69) diluent limits: N2 is the most robust per mole needed, CO2 the strongest per mole, "
        "helium the strongest per kg.\n"
        "- BASS (PSI-26) N2-jet tests: 18 burns, 2 put out, 6 partly blown off, 10 not put out.\n\n"
        "Write a rationale of at most 50 words in plain words, and 1 to 3 evidence items, each with a PSI "
        "label (for example PSI-69) and one short sentence."
    )


def _claude_tool(levels: dict) -> dict:
    props = {f: {"type": "array", "minItems": 1, "items": {"enum": v}} for f, v in levels.items()}
    return {
        "name": "propose_sweep",
        "description": "Propose the factors and levels of a sweep of simulation runs.",
        "input_schema": {
            "type": "object",
            "properties": {
                "rationale": {"type": "string", "description": "At most 50 words, plain language."},
                "factors": {"type": "object", "properties": props, "additionalProperties": False},
                "evidence": {"type": "array", "maxItems": 3, "items": {
                    "type": "object",
                    "properties": {"psi": {"type": "string"}, "text": {"type": "string"}},
                    "required": ["psi", "text"]}},
            },
            "required": ["rationale", "factors", "evidence"],
        },
    }


def _ask_claude(question: str, settings: dict, index: dict, levels: dict, fixed: dict):
    """Raw tool input from Claude. anthropic is imported here so the module import stays light."""
    import anthropic   # noqa: PLC0415
    client = anthropic.Anthropic(timeout=RECOMMEND_TIMEOUT_S, max_retries=0)
    ext = settings["ext"]
    cur = f"extinguisher at {ext.get('position')}" if ext and ext.get("position") else "no extinguisher"
    # forced tool choice ("tool" / "any") is a 400 on Claude Sonnet 5.5: ask with "auto" and say so in the prompt
    msg = client.messages.create(
        model=RECOMMEND_MODEL, max_tokens=1024, system=_claude_system(index, levels, fixed),
        tools=[_claude_tool(levels)], tool_choice={"type": "auto", "disable_parallel_tool_use": True},
        messages=[{"role": "user", "content": f"Question: {question or '(none)'}\nCurrent setting: {cur}\n\nReply by calling propose_sweep exactly once."}])
    for block in msg.content:
        if getattr(block, "type", None) == "tool_use" and getattr(block, "name", "") == "propose_sweep":
            return block.input
    raise ValueError("no tool call in the reply")


@router.post("/api/sim/recommend")
def sim_recommend(request: Request, body=Body(...)):
    if _is_moon():
        return _moon_na()
    if not isinstance(body, dict):
        _bad('body must be {"question": str, "settings": {...}}')
    question = body.get("question", "")
    if question is None:
        question = ""
    if not isinstance(question, str) or len(question.strip()) > 2000:
        _bad("question must be a string of at most 2000 characters")
    question = question.strip()
    if body.get("settings") is not None and not isinstance(body["settings"], dict):
        _bad("settings must be an object")
    settings = _canon_settings(body.get("settings"))
    fixed = _fixed(settings)
    index, mock = load_index()
    levels = _factor_levels(index)
    if not levels:
        raise HTTPException(503, "the simulation library lists no factors")

    if body.get("fast") is True:   # the sweep popup on /mir/main: the built-in rules at once, no model call
        note = ""
    elif not os.environ.get("ANTHROPIC_API_KEY"):
        note = "Suggested by built-in rules (no Claude key on this server)."
    elif not _allow_claude(_client_ip(request)):
        note = f"Suggested by built-in rules (limit of {RECOMMEND_PER_HOUR} Claude suggestions per hour reached)."
    else:
        try:
            factors, rationale, evidence = _validate_claude(
                _ask_claude(question, settings, index, levels, fixed), levels)
            return SimJSON({"source": "claude", "rationale": rationale, "factors": factors,
                            "fixed": fixed, "evidence": evidence or [EV_BASS], "note": ""},
                           headers=_mock_headers(mock))
        except Exception as e:   # no package, timeout, API error or an unusable answer: use the rules
            log.warning("recommend: Claude unavailable, using rules: %s: %s", type(e).__name__, e)
            note = "Suggested by built-in rules (Claude could not be used just now)."
    factors, rationale, evidence = _rules_sweep(question, settings, levels)
    return SimJSON({"source": "rules", "rationale": rationale, "factors": factors, "fixed": fixed,
                    "evidence": evidence, "note": note}, headers=_mock_headers(mock))


# ---------------------------------------------------------------- pages and files

def _viewer_dir() -> Path | None:
    """Directory holding the viewer index.html to serve: bundle, then v4.1 build, then v2 build."""
    if _is_moon():   # the moon viewer is its bundle's only: no geometry_v41 fallback
        d = bundle_dir() / "viewer"
        return d if (d / "index.html").is_file() else None
    for d in (bundle_dir() / "viewer", V41_DIST, DIST_VIEWER):
        if (d / "index.html").is_file():
            return d
    return None


_page_cache: dict = {}    # "page" -> (key, bytes)


def _assembled_page() -> bytes | None:
    """The v4.1 viewer assembled from the committed template and inputs (no build needed), cached
    until the builder or the template changes; None when they are missing or assembly fails."""
    g = V41_BUILDER.parent
    inputs = ("3_assembly/scene.json", "1_parts/parameters.json", "4_conditions/conditions.json",
              "3_assembly/report.json", "4_conditions/results.json", "4_conditions/fds_grid.npz")
    try:
        key = (str(V41_BUILDER), V41_BUILDER.stat().st_mtime_ns, (g / "viewer_template.html").stat().st_mtime_ns,
               *((g / f).stat().st_mtime_ns if (g / f).exists() else 0 for f in inputs))
    except OSError:
        return None
    with _lock:
        hit = _page_cache.get("page")
        if hit and hit[0] == key:
            return hit[1]
        try:
            spec = importlib.util.spec_from_file_location("willowisp_mir_make_viewer", V41_BUILDER)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            body = mod.page(mod.assemble()).encode("utf-8")
        except Exception:  # noqa: BLE001  a broken build input must not take the server down
            log.exception("could not assemble the v4.1 viewer")
            return None
        _page_cache["page"] = (key, body)
        return body


def _viewer_available() -> bool:
    if _is_moon():
        return _viewer_dir() is not None
    return _viewer_dir() is not None or _assembled_page() is not None


def _not_found(msg: str):
    return PlainTextResponse(msg, status_code=404, headers=NO_CACHE)


def _html(path: Path):
    return FileResponse(path, media_type="text/html; charset=utf-8", headers=NO_CACHE)


@router.get("/mir/viewer", include_in_schema=False)
def mir_viewer_redirect(request: Request):
    qs = request.url.query
    return RedirectResponse("/mir/viewer/" + (f"?{qs}" if qs else ""), status_code=307)


@router.get("/mir/viewer/")
def mir_viewer():
    d = _viewer_dir()
    if d is not None:
        return _html(d / "index.html")
    body = None if _is_moon() else _assembled_page()
    if body is None:
        if _is_moon():
            return _not_found("The moon viewer is not built: <moon bundle>/viewer/index.html is missing.")
        return _not_found(
            "The Mir viewer is not available. Build it from the repo root with "
            f"`{V41_BUILD_CMD}` or export a bundle with simulation/mir/library/export.py into the sim bundle "
            "directory (WILLOWISP_SIM_DIR, default data/sim).")
    return Response(body, media_type="text/html; charset=utf-8", headers=NO_CACHE)


@router.get("/mir/viewer/flow/{name}")
def mir_viewer_flow(name: str):
    if not FLOW_NAME.match(name):
        return _not_found("not a flow file name")
    d = _viewer_dir()
    if d is None:
        if name == "index.json" and _viewer_available():
            return JSONResponse({}, headers=NO_CACHE)  # assembled viewer: no 3-D results
        return _not_found(f"no flow file {name}")
    path = _inside(d / "flow", name)
    if path is None:
        if name == "index.json" and not (d / "flow" / name).exists():
            return JSONResponse({}, headers=NO_CACHE)  # built without 3-D results: empty index
        return _not_found(f"no flow file {name}")
    media = "application/json" if name.endswith(".json") else "text/plain; charset=utf-8"
    # the index changes whenever runs are added to the bundle: revalidate it, so a browser that cached an older list
    # still finds the new runs' 3-D results (the flow files themselves keep FLOW_CACHE)
    return FileResponse(path, media_type=media, headers=NO_CACHE if name == "index.json" else FLOW_CACHE)


def _inside(folder: Path, name: str) -> Path | None:
    """folder/name if it is a file whose resolved path sits directly in the resolved folder."""
    base = folder.resolve()
    path = (base / name).resolve()
    return path if path.parent == base and path.is_file() else None


@router.get("/mir/viewer/detail/{name}")
def mir_viewer_detail(name: str):
    if name not in DETAIL_MEDIA:
        return _not_found("not a detail file name")
    d = _viewer_dir()
    if _is_moon():   # no Soyuz detail mesh for the moon habitat
        return _not_found(f"no detail file {name}")
    for folder in ((d / "detail", V41_DETAIL) if d is not None else (V41_DETAIL,)):
        path = _inside(folder, name)
        if path is not None:
            return FileResponse(path, media_type=DETAIL_MEDIA[name], headers=FLOW_CACHE)
    return _not_found(f"no detail file {name}")


@router.get("/api/sim/viewer")
def sim_viewer():
    d = _viewer_dir()
    scenarios = []
    if d is not None:
        try:
            idx = json.loads((d / "flow" / "index.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            idx = None
        if isinstance(idx, dict):
            scenarios = sorted(k for k, v in idx.items() if v and RUN_ID.match(k))
    return SimJSON({"built": _viewer_available(), "scenarios": scenarios}, headers=NO_CACHE)


def flyin_path() -> Path | None:
    """The fly-in page to serve: $WILLOWISP_FLYIN when set (only that), else DEFAULT_FLYIN, else the
    bundle's flyin.html (copied there by export.py). None when none of them exists."""
    if _is_moon():   # no fly-in for the moon case
        return None
    env = os.environ.get("WILLOWISP_FLYIN")
    paths = [Path(env).expanduser()] if env else [DEFAULT_FLYIN, bundle_dir() / "flyin.html"]
    if env == "":
        return None   # set but empty: the fly-in is off
    return next((p for p in paths if p.is_file()), None)


def _local_next(n: str | None) -> str:
    """next=<url> as a same-site path, else /mir/main (no scheme, no //host, no backslash or controls)."""
    if not n or not n.startswith("/") or n.startswith("//") or re.search(r"[\x00-\x1f\\]", n):
        return "/mir/main"
    return n


def _next_with_q(nxt: str | None, q: str | None) -> str | None:
    """next=<url> with a separate q=<question> folded into it, unless next already carries a q.
    The Start tile sends the question inside next; this carries one given beside it."""
    q = (q or "").strip()
    if not q or not nxt or "q" in parse_qs(urlsplit(nxt).query):
        return nxt
    return nxt + ("&" if "?" in nxt else "?") + "q=" + quote(q, safe="")


# A fly-in page that carries <meta name="flyin-glb" content="external"> can fetch its station model instead of
# reading it inline: it is served without the ~9 MB base64 GLB (which then comes from /mir/flyin.glb?v=<version>, cached
# for a year), with a preload for it. Pages without the marker are served as they are.
_FLYIN_MARK = b'<meta name="flyin-glb" content="external">'
_FLYIN_GLB = re.compile(rb'<script id="glb" type="application/octet-stream">(.*?)</script>', re.S)


@lru_cache(maxsize=2)
def _flyin_parts(path: str, mtime: float, size: int) -> tuple[bytes, bytes | None, str]:
    """(page bytes to serve, the GLB it fetches or None, version) for one version of a fly-in page file."""
    import base64
    import hashlib
    raw = Path(path).read_bytes()
    ver = hashlib.sha1(raw).hexdigest()[:16]
    m = _FLYIN_GLB.search(raw) if _FLYIN_MARK in raw else None
    if not m:
        return raw, None, ver
    glb = base64.b64decode(b"".join(m.group(1).split()))
    if glb[:4] != b"glTF":
        return raw, None, ver
    url = f"/mir/flyin.glb?v={ver}".encode()
    page = (raw[:m.start()] + b'<script id="glb" type="application/octet-stream" data-src="' + url + b'"></script>'
            + raw[m.end():])
    page = page.replace(_FLYIN_MARK, _FLYIN_MARK + b'\n<link rel="preload" href="' + url + b'" as="fetch" crossorigin>', 1)
    return page, glb, ver


def _flyin_current(path: Path) -> tuple[bytes, bytes | None, str]:
    st = path.stat()
    return _flyin_parts(str(path), st.st_mtime, st.st_size)


def flyin_response(request: Request, path: Path) -> Response:
    """The fly-in page with an ETag (a repeat visit gets 304 Not Modified instead of the page again)."""
    page, _, ver = _flyin_current(path)
    etag = f'"flyin-{ver}"'
    headers = {**NO_CACHE, "ETag": etag}
    if etag in (request.headers.get("if-none-match") or ""):
        return Response(status_code=304, headers=headers)
    return Response(page, media_type="text/html; charset=utf-8", headers=headers)


@router.get("/mir/flyin.glb")
def mir_flyin_glb(request: Request):
    """The station model the fly-in page fetches. With the current ?v= it never changes, so browsers keep it."""
    if _is_moon():
        return _moon_na()
    p = flyin_path()
    glb, ver = (None, "") if p is None else _flyin_current(p)[1:]
    if not glb:
        return _not_found("no fly-in model")
    etag = f'"flyin-glb-{ver}"'
    cache = "public, max-age=31536000, immutable" if request.query_params.get("v") == ver else "no-cache"
    headers = {"Cache-Control": cache, "ETag": etag}
    if etag in (request.headers.get("if-none-match") or ""):
        return Response(status_code=304, headers=headers)
    return Response(glb, media_type="model/gltf-binary", headers=headers)


@router.get("/mir/flyin")
def mir_flyin(request: Request):
    nxt = request.query_params.get("next") or "/mir/main"
    merged = _next_with_q(nxt, request.query_params.get("q"))
    if _is_moon():
        # the moon case flies in inside its own viewer page (simulation/moon/viewer, ?flyin=1), then goes on to next
        dest = _local_next(merged)
        if "case=moon" not in dest:
            dest += ("&" if "?" in dest else "?") + "case=moon"
        if not (bundle_dir() / "viewer" / "index.html").is_file():
            return RedirectResponse(dest, status_code=307, headers=NO_CACHE)
        qs = urlencode([("case", "moon"), ("embed", "1"), ("bg", "000000"), ("flyin", "1"), ("next", dest)], quote_via=quote)
        return RedirectResponse("/mir/viewer/?" + qs, status_code=307, headers=NO_CACHE)
    p = flyin_path()
    if p is None:
        return RedirectResponse(_local_next(merged), status_code=307, headers=NO_CACHE)
    if merged != nxt and _local_next(merged) == merged:
        # the fly-in page only reads next: put q inside it, drop the loose q
        pairs = [(k, merged if k == "next" else v) for k, v in request.query_params.multi_items() if k != "q"]
        if not any(k == "next" for k, _ in pairs):
            pairs.append(("next", merged))
        return RedirectResponse("/mir/flyin?" + urlencode(pairs, quote_via=quote), status_code=307, headers=NO_CACHE)
    return flyin_response(request, p)


def _serve_page(request: Request, path: Path):
    """A Mir page: through the main server's page helper (asset URLs stamped with ?v=) when mount()
    gave one and the page lives in rag/static, else the plain file."""
    page = getattr(request.app.state, "sim_page", None)
    if page is not None and path.parent == STATIC_DIR:
        return page(path.name)
    return _html(path)


@router.get("/mir/main")
def mir_main(request: Request):
    if MAIN_HTML.is_file():
        return _serve_page(request, MAIN_HTML)
    return RedirectResponse("/mir/viewer/?embed=1", status_code=307)


@router.get("/mir")
def mir_start(request: Request):
    return _page_or_404(request, PAGES[""])


@router.get("/mir/doe")
def mir_doe(request: Request):
    return _page_or_404(request, PAGES["doe"])


@router.get("/favicon.ico", include_in_schema=False)
def favicon():
    """Browsers ask for it on every page; the Mir pages carry their own icon, so answer with nothing instead of a 404."""
    return Response(status_code=204)


@router.get("/mir/dashboard")
def mir_dashboard(request: Request):
    """Sim + Dashboard: the sweep's best runs beside the PSI tests behind them (same URL params as DoE)."""
    return _page_or_404(request, "mir_dashboard.html")


def _page_or_404(request: Request, name):
    path = STATIC_DIR / name
    if path.is_file():
        return _serve_page(request, path)
    raise HTTPException(404, f"rag/static/{name} is not built yet")


def mount(app, page=None):
    """Add these routes to app. page(name) -> Response serves rag/static/<name>; the main server passes
    its page helper so Mir pages get the same cache-busting asset stamps as the other pages."""
    app.state.sim_page = page
    app.add_middleware(CaseMiddleware)   # sets CASE from ?case=moon for every request
    app.include_router(router)
    from . import sim_candidates   # noqa: PLC0415  the chat answer's candidates (/api/sim/candidates); it imports this module
    app.include_router(sim_candidates.router)
    from . import sim_result   # noqa: PLC0415  the Result window (/mir/result, /api/sim/result)
    app.include_router(sim_result.router)
    from . import sim_report   # noqa: PLC0415  the Final report (/mir/report, /api/sim/report/{id}; POST is in rag/server.py)
    app.include_router(sim_report.router)


# ---------------------------------------------------------------- standalone

_ASSET = re.compile(r"(/static/[\w.-]+\.(?:js|css))(?=[\"'])")
_GRAPH_ASSET = re.compile(r"/graph/([\w./-]+\.(?:js|css|json))(?=[\"'])")
NEEDS_SERVER = ("Answers, papers, gaps and the explorer need the full Willowisp server "
                "(the PDF index and test database are not on this machine).")


def _standalone_page(name: str) -> Response:
    """The standalone twin of rag/server.py's _page: an HTML page from rag/static with each /static/ asset
    URL stamped with that file's modification time."""
    html = (STATIC_DIR / name).read_text(encoding="utf-8")
    def stamp(m):
        f = STATIC_DIR / m.group(1).rsplit("/", 1)[1]
        return f"{m.group(1)}?v={int(f.stat().st_mtime)}" if f.is_file() else m.group(1)
    return Response(_ASSET.sub(stamp, html), media_type="text/html; charset=utf-8", headers=NO_CACHE)


def _needs_server_page(title: str, status: int = 200) -> Response:
    body = (f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{title} · Willowisp</title><link rel="icon" href="data:,"></head>'
            f'<body style="font-family:system-ui,sans-serif;max-width:34rem;margin:15vh auto;padding:0 1.5rem;line-height:1.5">'
            f'<h1 style="font-size:1.3rem">{title} needs the full server</h1><p>{NEEDS_SERVER}</p>'
            f'<p><a href="/">Back to the start screen</a></p></body></html>')
    return Response(body, status_code=status, media_type="text/html; charset=utf-8", headers=NO_CACHE)


def make_app():
    from fastapi import FastAPI
    app = FastAPI(title="Willowisp Mir simulation library")
    mount(app)
    try:   # the FDS job routes (the full server mounts them through mir_routes); lets Run start a new FDS job here too
        from . import sim_jobs
        app.include_router(sim_jobs.router)
    except Exception:   # noqa: BLE001  a missing optional import must not stop the standalone app
        pass

    # Standalone only (the main app already has these): the shared static files and a stub for the
    # corpus stats that ww.js shows in the top bar.
    @app.get("/static/{name}", include_in_schema=False)
    def static_file(name: str):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+\.(js|css|html|svg|png)", name):
            raise HTTPException(404)
        path = (STATIC_DIR / name).resolve()
        if not path.is_relative_to(STATIC_DIR.resolve()) or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, headers=NO_CACHE)

    @app.get("/api/investigations", include_in_schema=False)
    def investigations_stub():
        return {"investigations": [], "corpus": {"investigations": 0, "documents": 0, "pages": 0, "all_tests": 0},
                "models": [{"id": "claude-sonnet-5-5", "label": "Sonnet 5.5"}], "default_model": "claude-sonnet-5-5"}

    @app.get("/api/answer-eval", include_in_schema=False)
    def answer_eval_stub():
        return {}   # the start screen's quality strip stays hidden

    # The start screen, through the same page helper as the Mir pages.
    @app.get("/", include_in_schema=False)
    def start_screen():
        return _standalone_page("start.html")   # as on the full server: the start screen at /, the question page at /ask

    @app.get("/ask", include_in_schema=False)
    def ask_screen():
        return _standalone_page("index.html")

    @app.get("/static/start/{name}", include_in_schema=False)
    def start_image(name: str):
        p = (STATIC_DIR / "start" / name).resolve()
        if not p.is_relative_to((STATIC_DIR / "start").resolve()) or not p.is_file():
            raise HTTPException(404)
        return FileResponse(p, headers={"Cache-Control": "public, max-age=3600"})

    # Questions need the RAG stack: answer the Ask page and Main's Q&A with one clean error frame.
    @app.post("/api/ask", include_in_schema=False)
    def ask_unavailable():
        def frames():
            yield f"event: error\ndata: {json.dumps(NEEDS_SERVER)}\n\n".encode()
            yield b"event: done\ndata: {}\n\n"
        return StreamingResponse(frames(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # Pages that need the PDF index or test database.
    @app.get("/investigations", include_in_schema=False)
    def investigations_page():
        return _needs_server_page("Paper")

    @app.get("/gaps", include_in_schema=False)
    def gaps_page():
        return _needs_server_page("Knowledge gaps")

    @app.get("/explore", include_in_schema=False)
    def explore_page():
        return _needs_server_page("Explore")

    # Read-only copies of rag/server.py's Lab files, Lab page and Tower pages, so the Dashboard's evidence
    # (/graph/data/*.json) and its Lab and Tower links work without the RAG stack.
    graph = ROOT / "graph"

    def graph_stamped(html: str) -> Response:
        def stamp(m):
            f = graph / m.group(1)
            return f"{m.group(0)}?v={int(f.stat().st_mtime)}" if f.is_file() else m.group(0)
        html = _ASSET.sub(lambda m: f"{m.group(1)}?v={int((STATIC_DIR / m.group(1).rsplit('/', 1)[1]).stat().st_mtime)}", html)
        return Response(_GRAPH_ASSET.sub(stamp, html), media_type="text/html; charset=utf-8", headers=NO_CACHE)

    @app.get("/lab", include_in_schema=False)
    @app.get("/graph", include_in_schema=False)
    def lab_page():
        return graph_stamped((graph / "index.html").read_text(encoding="utf-8"))

    @app.get("/play", include_in_schema=False)
    def play_page():
        """One test's animated diagram by itself; loads the scripts the Lab page loads."""
        srcs = [s for s in re.findall(r'<script src="(/graph/[\w./-]+\.js)"', (graph / "index.html").read_text(encoding="utf-8"))
                if not s.endswith("/graph.js")]
        tags = "\n".join(f'<script src="{s}"></script>' for s in srcs)
        return graph_stamped((STATIC_DIR / "play.html").read_text(encoding="utf-8").replace("<!--GRAPH-SCRIPTS-->", tags))

    @app.get("/graph/{path:path}", include_in_schema=False)
    def graph_file(path: str):
        p = (graph / path).resolve()
        if not p.is_relative_to(graph.resolve()) or not p.is_file():
            raise HTTPException(404, "not found")
        return FileResponse(p, headers=NO_CACHE)

    @app.get("/tower/{acc}", include_in_schema=False)
    def tower_teardown(acc: str):
        from . import tower
        p = tower.teardown_file(acc)
        if not p:
            return _needs_server_page("This study's teardown", 404)
        return FileResponse(p, media_type="text/html; charset=utf-8")

    return app


def main():
    ap = argparse.ArgumentParser(description="Serve only the Mir simulation routes.")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8010)
    args = ap.parse_args()
    import uvicorn
    uvicorn.run(make_app(), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
