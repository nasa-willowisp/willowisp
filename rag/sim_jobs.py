"""FDS job runner for agent-suggested setups: the run library is a cache.

    POST /api/mir/jobs           {edits, name?, targets?}  exact library match -> a done job (reused), else queue an FDS run
    GET  /api/mir/jobs           newest first, with fds_available / fds path
    GET  /api/mir/jobs/{id}
    GET  /api/mir/jobs/{id}/progress  {status, message, t_sim, t_end, pct, wall_s, series}: series tailed from the FDS CSVs
                                 while FDS runs (library series shape: hrr [[t, kW]] + one [[t, v]] per DEVC), <= 300 points
    GET  /api/mir/jobs/{id}/run       a done job as a run of /api/sim/run (params, metrics, series; fields.series -> series.json)
    GET  /api/mir/jobs/{id}/series.json  the done job's chart document {hrr, devc: {cols, units, data}} (the workbench's grid)
    POST /api/mir/jobs/{id}/cancel

Each job lives in data/sim/jobs/<id>/: job.json (status), case.fds, the FDS outputs, run.log and, once finished,
result.json. Finished results are merged into the library by mir_routes.library() (job_runs()), so the same setup is
an exact match the next time. Without an FDS binary a job is "blocked" with the case written, ready to run elsewhere.
"""
import csv
import glob
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import config, goal_a

router = APIRouter()
JOBS = config.DATA / "sim" / "jobs"          # tests point this at a temp dir
SIMDIR = config.ROOT / "simulation" / "mir" / "simulation"
STAGE = "Goal A run (FDS)"
STATUSES = ("queued", "running", "done", "failed", "blocked", "cancelled")
ACTIVE = ("queued", "running")

_lock = threading.RLock()
_queue: "queue.Queue[str]" = queue.Queue()
_procs: dict[str, subprocess.Popen] = {}
_workers: list[threading.Thread] = []
_ctx_cache: dict = {}
_started = {"jobs_dir": None}


# ---------------------------------------------------------------- FDS discovery

def find_fds() -> str | None:
    """Like simulation/mir/simulation/run_fds.find_fds, but None instead of exiting. FDS env var first."""
    cands = []
    if os.environ.get("FDS"):
        cands.append(os.environ["FDS"])
    if shutil.which("fds"):
        cands.append(shutil.which("fds"))
    home = os.path.expanduser("~")
    cands += sorted(glob.glob(os.path.join(home, "FDS", "*", "bin", "fds")), reverse=True)
    cands += sorted(glob.glob("/Applications/FDS/*/bin/fds"), reverse=True)
    cands += sorted(glob.glob(os.path.join(home, "firemodels", "FDS*", "bin", "fds.exe")), reverse=True)
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def _run_fds_module():
    if str(SIMDIR) not in sys.path:
        sys.path.insert(0, str(SIMDIR))
    import run_fds
    return run_fds


def mpi_launcher(fds: str):
    """(env, mpiexec or None). The bundled MPI next to fds (run_fds.mpi_env_and_launcher). WILLOWISP_NO_MPI=1 skips it."""
    if os.environ.get("WILLOWISP_NO_MPI"):
        return dict(os.environ), None
    return _run_fds_module().mpi_env_and_launcher(fds)


def mpi_processes(case: Path) -> int:
    """Highest MPI_PROCESS + 1 on the &MESH lines, else one per mesh (same rule as run_fds.mpi_processes)."""
    meshes = [l for l in case.read_text().splitlines() if l.lstrip().startswith("&MESH")]
    procs = [int(m.group(1)) for m in (re.search(r"MPI_PROCESS\s*=\s*(\d+)", l) for l in meshes) if m]
    return max(procs) + 1 if procs else max(1, len(meshes))


# ---------------------------------------------------------------- job files

def _dir(jid: str) -> Path:
    return JOBS / jid


def _read(jid: str) -> dict | None:
    try:
        return json.loads((_dir(jid) / "job.json").read_text())
    except (OSError, ValueError):
        return None


def _write(job: dict):
    d = _dir(job["id"])
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "job.json.tmp"
    tmp.write_text(json.dumps(job, indent=1))
    tmp.replace(d / "job.json")


def _update(jid: str, **kw) -> dict:
    with _lock:
        job = _read(jid) or {"id": jid}
        job.update(kw)
        _write(job)
        return job


def all_jobs() -> list[dict]:
    out = []
    for p in JOBS.glob("*/job.json") if JOBS.is_dir() else []:
        try:
            out.append(json.loads(p.read_text()))
        except (OSError, ValueError):
            pass
    return sorted(out, key=lambda j: j.get("created", 0), reverse=True)


# ---------------------------------------------------------------- submit

def _context():
    """(C0, V, P) of make_inputs.load_context(), loaded once."""
    if "ctx" not in _ctx_cache:
        _run_fds_module()  # puts SIMDIR on sys.path
        import make_inputs
        _ctx_cache["ctx"] = make_inputs.load_context()
        _ctx_cache["mod"] = make_inputs
    return _ctx_cache["mod"], _ctx_cache["ctx"]


def _write_case(job: dict) -> Path:
    mod, (C0, V, P) = _context()
    path = _dir(job["id"]) / "case.fds"
    mod.write_goal_a(str(path), "case", job["setup"], C0, V, P)
    return path


def _resolve_aim(edits: dict, c: dict) -> dict:
    """nozzle.aim "auto" (the page's default) -> the main axis toward the flame, the rule of /api/mir/check_nozzle."""
    nz = edits.get("nozzle") if isinstance(edits, dict) else None
    if not isinstance(nz, dict) or nz.get("aim") != "auto" or not isinstance(nz.get("xyz"), (list, tuple)):
        return edits
    try:
        chk = goal_a.check_nozzle({"xyz": nz["xyz"], "aim": "+x"}, c["lib"], c["presets"], c["check_point"])
        return {**edits, "nozzle": {**nz, "aim": chk["flame"]["main_axis_to_flame"]}}
    except (ValueError, KeyError, TypeError):
        return edits


def submit(edits: dict, name: str | None = None, targets: dict | None = None) -> dict:
    """Validate, then reuse an exact library run or queue an FDS run. Raises HTTPException(400) if refused."""
    from . import mir_routes
    c = mir_routes.goal_a_ctx(targets)
    edits = _resolve_aim(edits, c)
    v = goal_a.validate(edits, c["lib"], c["presets"], targets, c["check_point"], name)
    if not v.get("accepted"):
        raise HTTPException(400, v.get("reason") or "setup refused")
    setup, m = v["setup"], v["library"]
    jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    job = {"id": jid, "name": name or v.get("describe") or jid, "setup": setup, "created": time.time(),
           "started": None, "finished": None, "progress": 0.0, "message": "", "reused": False,
           "library_run": None, "fds_minutes": v.get("fds_minutes") or goal_a.FDS_MINUTES_PER_RUN,
           "describe": v.get("describe")}
    with _lock:
        if m["kind"] == "exact":
            job.update(status="done", reused=True, library_run=m["run"], progress=1.0, fds_minutes=0,
                       started=job["created"], finished=job["created"],
                       message=f"already in the library as {m['run']}: no FDS run needed")
            _write(job)
            return job
        for j in all_jobs():  # the same setup already waiting or running
            if j["status"] in ACTIVE and j["setup"] == setup:
                return j
        job.update(status="queued", message="queued")
        _write(job)
    try:
        _write_case(job)
    except Exception as e:  # the case could not be built
        return _update(jid, status="failed", finished=time.time(), message=f"could not write the FDS case: {e}")
    _ensure_workers()
    _queue.put(jid)
    return _read(jid)


# ---------------------------------------------------------------- worker

def _n_workers() -> int:
    try:
        return max(1, int(os.environ.get("WILLOWISP_FDS_JOBS", "1")))
    except ValueError:
        return 1


def _ensure_workers():
    """Start the workers (once per JOBS dir); on first start requeue jobs a restart left queued, fail running ones."""
    with _lock:
        if _started["jobs_dir"] != str(JOBS):
            _started["jobs_dir"] = str(JOBS)
            for j in all_jobs():
                if j["status"] == "running":
                    _update(j["id"], status="failed", finished=time.time(), message="interrupted by a server restart")
                elif j["status"] == "queued" and (_dir(j["id"]) / "case.fds").is_file():
                    _queue.put(j["id"])
        _workers[:] = [t for t in _workers if t.is_alive()]
        while len(_workers) < _n_workers():
            t = threading.Thread(target=_work, daemon=True, name="fds-worker")
            t.start()
            _workers.append(t)


def _work():
    while True:
        jid = _queue.get()
        try:
            _run(jid)
        except Exception as e:  # never kill the worker
            _update(jid, status="failed", finished=time.time(), message=f"runner error: {e}")
        finally:
            _procs.pop(jid, None)


def _t_end(case_text: str) -> float:
    m = re.search(r"T_END\s*=\s*([0-9.eE+-]+)", case_text)
    return float(m.group(1)) if m else 0.0


def _chid(case_text: str) -> str:
    m = re.search(r"CHID\s*=\s*'([^']+)'", case_text)
    return m.group(1) if m else "case"


# stdout (run.log) prints "Simulation Time: 56.6 s"; FDS 6.11's <CHID>.out prints "Total Time:   56.61288 s"
_STEP = re.compile(r"(?:Simulation|Total) Time:\s*([0-9.eE+-]+)\s*s")


def _sim_time(out: Path) -> float | None:
    try:
        with open(out, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 8192))
            hits = _STEP.findall(f.read().decode(errors="replace"))
        return float(hits[-1]) if hits else None
    except OSError:
        return None


def _run(jid: str):
    job = _read(jid)
    if not job or job["status"] != "queued":  # cancelled while waiting
        return
    d = _dir(jid)
    case = d / "case.fds"
    fds = find_fds()
    if not fds:
        _update(jid, status="blocked", finished=time.time(),
                message=f"FDS is not installed on this server: install FDS 6.x or set FDS=/path/to/fds; the case is written at {case}")
        return
    text = case.read_text()
    t_end, chid = _t_end(text), _chid(text)
    n = mpi_processes(case)
    env, mpi = mpi_launcher(fds)
    cmd = [fds, case.name]
    note = ""
    if mpi and n > 1:
        extra = ["--oversubscribe"] if ("openmpi" in mpi or "mpirun" in mpi) else []
        cmd = [mpi] + extra + ["-n", str(n)] + cmd
    elif n > 1:
        note = f" (no mpiexec found next to FDS: running {n} meshes in a single process)"
    with _lock:
        if (_read(jid) or {}).get("status") != "queued":
            return
        _update(jid, status="running", started=time.time(), fds=fds, mpi=mpi, nprocs=n, t_end_s=t_end, chid=chid,
                progress=0.0, message="starting FDS" + note)
        log = open(d / "run.log", "w")
        proc = subprocess.Popen(cmd, cwd=d, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        _procs[jid] = proc
    while proc.poll() is None:
        t = max((x for x in (_sim_time(d / f"{chid}.out"), _sim_time(d / "run.log")) if x is not None), default=None)
        if t is not None and t_end > 0:
            _update(jid, progress=round(min(t / t_end, 0.99), 4), sim_time_s=t,
                    message=f"simulated {t:.0f} of {t_end:.0f} s{note}")
        time.sleep(float(os.environ.get("WILLOWISP_POLL_S", "2")))
    log.close()
    cur = _read(jid) or {}
    if cur.get("status") == "cancelled":
        return
    if proc.returncode != 0:
        tail = (d / "run.log").read_text(errors="replace").strip().splitlines()[-3:]
        _update(jid, status="failed", finished=time.time(), message=f"FDS exited with code {proc.returncode}: " + " | ".join(tail))
        return
    try:
        res = compute_result(jid, job["setup"], d, chid)
    except Exception as e:
        _update(jid, status="failed", finished=time.time(), message=f"FDS finished but the results could not be read: {e}")
        return
    (d / "result.json").write_text(json.dumps(res, indent=1))
    try:
        (d / "series.json").write_text(json.dumps(series_doc(d, chid)))
    except Exception:  # the charts are optional; the KPIs are in result.json
        pass
    _update(jid, status="done", progress=1.0, finished=time.time(), metrics=res["metrics"], message="done")


def cancel(jid: str) -> dict:
    with _lock:
        job = _read(jid)
        if not job:
            raise HTTPException(404, "no such job")
        if job["status"] not in ACTIVE:
            return job
        job = _update(jid, status="cancelled", finished=time.time(), message="cancelled")
        p = _procs.get(jid)
    if p and p.poll() is None:
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except (OSError, ProcessLookupError):
            p.terminate()
    return job


# ---------------------------------------------------------------- results

def read_csv(path) -> tuple[list[str], list[list[float]]]:
    """An FDS CSV: units row, names row, then numbers."""
    rows = list(csv.reader(open(path)))
    head = [h.strip() for h in rows[1]]
    data = []
    for r in rows[2:]:
        try:
            data.append([float(x) for x in r])
        except ValueError:
            continue
    return head, data


def _ramp(text: str, rid: str) -> list[tuple[float, float]]:
    pts = []
    for l in text.splitlines():
        if re.search(rf"&RAMP\s+ID='{rid}'", l):
            t, f = re.search(r"\bT=([0-9.eE+-]+)", l), re.search(r"\bF=([0-9.eE+-]+)", l)
            if t and f:
                pts.append((float(t.group(1)), float(f.group(1))))
    return pts


def agent_kg_total(setup: dict, t0: float, t1: float) -> float | None:
    """Ideal gas at 25 C, 101325 Pa (the rule of scenarios.agent_mass_flow); molar mass from conditions.json."""
    if not setup.get("agent") or not setup.get("flow_l_s") or setup.get("mode") == "none":
        return None
    try:
        M = float(_context()[1][0]["extinguisher"]["agents"][setup["agent"]]["molar_mass_g_mol"]["value"])
    except Exception:
        M = {"CO2": 44.01, "N2": 28.013, "He": 4.003}[setup["agent"]]
    kg_s = setup["flow_l_s"] / 1000 * 101325 * M / 1000 / (8.314462618 * 298.15)
    return round(kg_s * max(0.0, t1 - t0), 3)


def compute_metrics(setup: dict, case_text: str, hrr: tuple, devc: tuple, design_hrr_kw: float = 20.0) -> dict:
    """KPI numbers (goal_a.KPI_FIELDS names) from an FDS run's <CHID>_hrr.csv and <CHID>_devc.csv."""
    hh, hd = hrr
    dh, dd = devc
    t_h = [r[0] for r in hd]
    q = [r[hh.index("HRR")] for r in hd]
    t_d = [r[0] for r in dd]
    t_end = _t_end(case_text) or (t_h[-1] if t_h else 0)
    agent_ramp = _ramp(case_text, "AGENT")
    fire = _ramp(case_text, "FIRE")
    t_fire_end = max((t for t, f in fire if f > 0), default=t_end)
    if agent_ramp and setup.get("mode") != "none":
        rise = next((i for i, (_, f) in enumerate(agent_ramp) if f > 0), None)
        t0 = agent_ramp[rise - 1][0] if rise else agent_ramp[0][0]   # the last zero before the agent flows
        t1 = max(t for t, f in agent_ramp if f > 0)
    else:                                                          # no discharge: the default start, ignition + 30 s
        t0 = (fire[0][0] if fire else 30.0) + 30.0
        t1 = t_end

    def col(name):
        return [r[dh.index(name)] for r in dd] if name in dh else None

    def agg(name, f, since=None):
        s = col(name)
        if not s:
            return None
        s = [v for t, v in zip(t_d, s) if since is None or t >= since]
        return round(f(s), 5) if s else None

    after = [h for a, h in zip(t_h, q) if t0 <= a < t_fire_end]
    hrr_after = round(sum(after) / len(after), 2) if after else None
    t_out = next((round(a - t0, 1) for a, h in zip(t_h, q) if t0 <= a < t_fire_end and h < 0.1 * design_hrr_kw), None)
    vel = col("flame_base_velocity")
    vel = [v for t, v in zip(t_d, vel or []) if t >= t0]
    if setup.get("mode") == "none":
        outcome = "no discharge"
    elif t_out is not None:
        outcome = f"out in {t_out:.0f} s"
    elif hrr_after is not None and hrr_after < 10:
        outcome = "weakened"
    else:
        outcome = "not out"
    return {"hrr_after": hrr_after, "peak_hrr": round(max(q), 1) if q else None,
            "crew_co2": agg("core_hatch_carbon_dioxide", max), "crew_min_o2": agg("core_hatch_oxygen", min),
            "agent_at_jet": agg("flame_base_agent", max),
            "jet_speed_at_flame_cm_s": round(100 * sum(vel) / len(vel), 1) if vel else None,
            "agent_kg": agent_kg_total(setup, t0, t1), "t_out": t_out, "outcome": outcome,
            "flame_base_min_o2": agg("flame_base_oxygen", min, t0)}


# ---------------------------------------------------------------- live series (tailed while FDS runs)

MAX_POINTS = 300


def tail_csv(path) -> tuple[list[str], list[str], list[list[float]]]:
    """(names, units, rows) of an FDS CSV that FDS may be writing: a last row without its newline (still being
    written) and any short or unparsable row are dropped."""
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return [], [], []
    lines = text.splitlines()
    if lines and not text.endswith("\n"):
        lines = lines[:-1]
    rows = list(csv.reader(lines))
    if len(rows) < 2:
        return [], [], []
    units, head = [u.strip() for u in rows[0]], [h.strip() for h in rows[1]]
    data = []
    for r in rows[2:]:
        if len(r) != len(head):
            continue
        try:
            data.append([float(x) for x in r])
        except ValueError:
            continue
    return head, units, data


def decimate(rows: list, n: int = MAX_POINTS) -> list:
    """At most n rows, evenly spaced, always keeping the first and the last."""
    if len(rows) <= n:
        return rows
    step = (len(rows) - 1) / (n - 1)
    return [rows[round(i * step)] for i in range(n)]


def _r(v: float) -> float:
    return float(f"{v:.5g}")


def live_series(d: Path, chid: str) -> dict:
    """{hrr: [[t, kW]], <devc id>: [[t, v]], ...} from <chid>_hrr.csv / _devc.csv (whatever FDS has written so far)."""
    out = {}
    hh, _, hd = tail_csv(d / f"{chid}_hrr.csv")
    if "HRR" in hh and hd:
        j = hh.index("HRR")
        out["hrr"] = [[_r(r[0]), _r(r[j])] for r in decimate(hd)]
    dh, _, dd = tail_csv(d / f"{chid}_devc.csv")
    dd = decimate(dd)
    for j, name in enumerate(dh[1:] if dd else [], start=1):
        if name:
            out[name] = [[_r(r[0]), _r(r[j])] for r in dd]
    return out


def series_doc(d: Path, chid: str) -> dict:
    """The run workbench's chart document (as the bundle's fields/<run>.series.json): {hrr, devc: {cols, units, data}}."""
    out = {}
    for key, suffix in (("hrr", "_hrr.csv"), ("devc", "_devc.csv")):
        head, units, data = tail_csv(d / f"{chid}{suffix}")
        if head and data:
            out[key] = {"cols": head, "units": units, "data": [[_r(v) for v in r] for r in decimate(data)]}
    return out


def progress(jid: str) -> dict:
    job = _read(jid)
    if not job:
        raise HTTPException(404, "no such job")
    d = _dir(jid)
    chid, t_end = job.get("chid"), job.get("t_end_s")
    if (not chid or not t_end) and (d / "case.fds").is_file():
        text = (d / "case.fds").read_text()
        chid, t_end = chid or _chid(text), t_end or _t_end(text)
    series = live_series(d, chid) if chid and job["status"] != "queued" else {}
    t_csv = series["hrr"][-1][0] if series.get("hrr") else None
    t_sim = max((t for t in (job.get("sim_time_s"), t_csv) if t is not None), default=0.0)
    if job["status"] == "done":
        t_sim = t_end or t_sim
    pct = 100.0 if job["status"] == "done" else round(min(99.0, 100 * t_sim / t_end), 1) if t_end else 0.0
    t0 = job.get("started")
    wall = round((job.get("finished") or time.time()) - t0, 1) if t0 else None
    return {"id": jid, "status": job["status"], "message": job.get("message", ""), "t_sim": round(t_sim, 2),
            "t_end": t_end or None, "pct": pct, "wall_s": wall, "reused": job.get("reused", False),
            "library_run": job.get("library_run"), "run": f"job_{jid}" if (d / "result.json").is_file() else None,
            "series": series}


def job_run(jid: str) -> dict:
    """A done job as a run in the /api/sim/run shape, for the /mir/main result view (run card, charts, no fields)."""
    job = _read(jid)
    d = _dir(jid)
    if not job or not (d / "result.json").is_file():
        raise HTTPException(404, "this job has no result yet")
    res = json.loads((d / "result.json").read_text())
    setup, chid = res["setup"], job.get("chid") or "kvant1_case"
    text = (d / "case.fds").read_text() if (d / "case.fds").is_file() else ""
    t_end = job.get("t_end_s") or _t_end(text) or 360.0
    m = dict(res.get("metrics") or {})
    dh, _, dd = tail_csv(d / f"{chid}_devc.csv")
    col = lambda n: [r[dh.index(n)] for r in dd] if n in dh else []   # noqa: E731
    for probe in ("module_center", "core_hatch", "soyuz_hatch"):
        if col(f"{probe}_temperature"):
            m.setdefault(f"{probe}_max_temp_c", round(max(col(f"{probe}_temperature")), 1))
        if col(f"{probe}_visibility"):
            m.setdefault(f"{probe}_min_vis_m", round(min(col(f"{probe}_visibility")), 2))
    ext = None
    fire = _ramp(text, "FIRE")
    t_ign = fire[0][0] if fire else 30.0
    if setup.get("nozzle") and setup.get("mode") != "none":
        start = t_ign + float(setup.get("start_s") or 0)   # simulation time of the discharge
        # start_s as the Setup panel and the library runs give it (the value the user set); the simulation time beside it
        ext = {"position": "pt", "agent": setup.get("agent"), "flow_l_s": setup.get("flow_l_s"), "start_s": setup.get("start_s"),
               "start_t_s": start, "duration_s": round(t_end - start, 1), "xyz": list(setup["nozzle"]["xyz"]), "aim": setup["nozzle"]["aim"]}
    live = live_series(d, chid)
    series = {"hrr": live.get("hrr", [])}
    for k, src in (("core_hatch_co2", "core_hatch_carbon_dioxide"), ("core_hatch_o2", "core_hatch_oxygen"),
                   ("soyuz_hatch_visibility", "soyuz_hatch_visibility")):
        if live.get(src):
            series[k] = live[src]
    return {"id": res["id"], "label": job.get("name") or res["id"], "group": "job", "status": "done", "job": jid,
            "params": {"atmosphere": "cabin", "o2": 0.21, "p_kpa": 101.325, "fan_on": setup.get("fan_on", True),
                       "hrr_kw": 20, "burn_s": 300, "t_end_s": t_end, "core_hatch": setup.get("hatch", "open"), "ext": ext},
            "metrics": m, "series": series,
            "fields": {"series": f"/api/mir/jobs/{jid}/series.json"} if (d / "series.json").is_file() else None}


def compute_result(jid: str, setup: dict, d: Path, chid: str) -> dict:
    hrr_f, devc_f = d / f"{chid}_hrr.csv", d / f"{chid}_devc.csv"
    if not hrr_f.is_file() or not devc_f.is_file():
        raise FileNotFoundError(f"{hrr_f.name} / {devc_f.name} missing")
    try:
        design = float(_context()[1][0]["fire_source"]["flame"]["hrr_kw"]["value"])
    except Exception:
        design = 20.0
    m = compute_metrics(setup, (d / "case.fds").read_text(), read_csv(hrr_f), read_csv(devc_f), design)
    return {"id": f"job_{jid}", "setup": setup, "timing": goal_a.TIMING, "stage": STAGE, "metrics": m}


def job_runs() -> list[dict]:
    """Finished job results as library runs (mir_routes.library() appends them)."""
    out = []
    for p in sorted(JOBS.glob("*/result.json")) if JOBS.is_dir() else []:
        try:
            r = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        out.append({"id": r["id"], "setup": r["setup"], "timing": r.get("timing", goal_a.TIMING),
                    "stage": r.get("stage", STAGE), "metrics": r["metrics"], "has_series": False, "has_flow": False})
    return out


# ---------------------------------------------------------------- routes

class JobReq(BaseModel):
    edits: dict
    name: str | None = Field(None, max_length=60)
    targets: dict | None = None


@router.post("/api/mir/jobs")
def api_submit(req: JobReq):
    return submit(req.edits, req.name, req.targets)


@router.get("/api/mir/jobs")
def api_list():
    fds = find_fds()
    return {"fds_available": bool(fds), "fds": fds,
            "fds_hint": None if fds else "FDS is not installed on this server: install FDS 6.x or set FDS=/path/to/fds",
            "jobs": all_jobs()}


@router.get("/api/mir/jobs/{jid}")
def api_get(jid: str):
    job = _read(jid) if re.fullmatch(r"[\w-]+", jid) else None
    if not job:
        raise HTTPException(404, "no such job")
    return job


def _jid(jid: str) -> str:
    if not re.fullmatch(r"[\w-]+", jid):
        raise HTTPException(404, "no such job")
    return jid


@router.get("/api/mir/jobs/{jid}/progress")
def api_progress(jid: str):
    return progress(_jid(jid))


@router.get("/api/mir/jobs/{jid}/run")
def api_job_run(jid: str):
    return job_run(_jid(jid))


@router.get("/api/mir/jobs/{jid}/series.json")
def api_job_series(jid: str):
    p = _dir(_jid(jid)) / "series.json"
    if not p.is_file():
        raise HTTPException(404, "no series for this job yet")
    return FileResponse(p, media_type="application/json")


@router.post("/api/mir/jobs/{jid}/cancel")
def api_cancel(jid: str):
    if not re.fullmatch(r"[\w-]+", jid):
        raise HTTPException(404, "no such job")
    return cancel(jid)
