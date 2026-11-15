"""FDS job runner for agent-suggested setups: the run library is a cache.

    POST /api/mir/jobs           {edits, name?, targets?}  exact library match -> a done job (reused), else queue an FDS run
    GET  /api/mir/jobs           newest first, with fds_available / fds path
    GET  /api/mir/jobs/{id}
    GET  /api/mir/jobs/{id}/progress  {status, message, t_sim, t_end, pct, wall_s, series}: series tailed from the FDS CSVs
                                 while FDS runs (library series shape: hrr [[t, kW]] + one [[t, v]] per DEVC), <= 300 points
    GET  /api/mir/jobs/{id}/run       a done job as a run of /api/sim/run (params, metrics, series; fields.series -> series.json)
    GET  /api/mir/jobs/{id}/series.json  the done job's chart document {hrr, devc: {cols, units, data}} (the workbench's grid)
    POST /api/mir/jobs/{id}/cancel

The same routes serve the moon case when the request carries case=moon (jobs in data/sim_moon/jobs/<id>/, body with the
gravity at devices.gravity_m_s2, settings.devices.gravity_m_s2 or gravity_m_s2: 1.62, 0 or 9.81; no Mir validation).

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

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from . import config, goal_a

router = APIRouter()
JOBS = config.DATA / "sim" / "jobs"          # tests point this at a temp dir
JOBS_MOON = config.DATA / "sim_moon" / "jobs"   # the moon case; $WILLOWISP_SIM_DIR_MOON_JOBS overrides it
MOON_SIMDIR = config.ROOT / "simulation" / "moon" / "simulation"
MOON_LIBRARY = config.ROOT / "simulation" / "moon" / "library"
GRAVITIES = (1.62, 0.0, 9.81)               # the moon case's one experiment property: Moon, orbit, Earth
GRAVITY_TOL = 0.005
SIMDIR = config.ROOT / "simulation" / "mir" / "simulation"
STAGE = "Goal A run (FDS)"
STATUSES = ("queued", "running", "done", "failed", "blocked", "cancelled")
ACTIVE = ("queued", "running")

_lock = threading.RLock()
_queue: "queue.Queue[str]" = queue.Queue()
_procs: dict[str, subprocess.Popen] = {}
_workers: list[threading.Thread] = []
_ctx_cache: dict = {}
_started = {"jobs_dir": None, "jobs_dir_moon": None}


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

def _is_moon(case) -> bool:
    return case == "moon"


def jobs_root(case: str = "mir") -> Path:
    """The jobs directory of a case. Mir: JOBS. Moon: $WILLOWISP_SIM_DIR_MOON_JOBS, else JOBS_MOON."""
    if _is_moon(case):
        env = os.environ.get("WILLOWISP_SIM_DIR_MOON_JOBS")
        return Path(env).expanduser() if env else JOBS_MOON
    return JOBS


def _dir(jid: str, case: str = "mir") -> Path:
    return jobs_root(case) / jid


def _read(jid: str, case: str = "mir") -> dict | None:
    try:
        return json.loads((_dir(jid, case) / "job.json").read_text())
    except (OSError, ValueError):
        return None


def _write(job: dict):
    d = _dir(job["id"], job.get("case", "mir"))
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "job.json.tmp"
    tmp.write_text(json.dumps(job, indent=1))
    tmp.replace(d / "job.json")


def _update(jid: str, _case: str = "mir", **kw) -> dict:
    with _lock:
        job = _read(jid, _case) or {"id": jid}
        job.update(kw)
        if _is_moon(_case):
            job["case"] = "moon"
        _write(job)
        return job


def all_jobs(case: str = "mir") -> list[dict]:
    out = []
    root = jobs_root(case)
    for p in root.glob("*/job.json") if root.is_dir() else []:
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


def submit(edits: dict, name: str | None = None, targets: dict | None = None, case: str = "mir",
           body: dict | None = None) -> dict:
    """Validate, then reuse an exact library run or queue an FDS run. Raises HTTPException(400) if refused.
    case "moon": the gravity is read from `body` / `edits` and there is no Mir validation (submit_moon)."""
    if _is_moon(case):
        return submit_moon(edits, name, body)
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
    _queue.put(("mir", jid))
    return _read(jid)


# ---------------------------------------------------------------- worker

def _n_workers() -> int:
    try:
        return max(1, int(os.environ.get("WILLOWISP_FDS_JOBS", "1")))
    except ValueError:
        return 1


def _ensure_workers(case: str = "mir"):
    """Start the workers (once per jobs dir and case; one FDS worker serves both cases); on first start requeue jobs
    a restart left queued, fail running ones."""
    with _lock:
        key = "jobs_dir_moon" if _is_moon(case) else "jobs_dir"
        if _started.get(key) != str(jobs_root(case)):
            _started[key] = str(jobs_root(case))
            for j in all_jobs(case):
                if j["status"] == "running":
                    _update(j["id"], case, status="failed", finished=time.time(), message="interrupted by a server restart")
                elif j["status"] == "queued" and (_dir(j["id"], case) / "case.fds").is_file():
                    _queue.put((case, j["id"]))
        _workers[:] = [t for t in _workers if t.is_alive()]
        while len(_workers) < _n_workers():
            t = threading.Thread(target=_work, daemon=True, name="fds-worker")
            t.start()
            _workers.append(t)


def _work():
    while True:
        item = _queue.get()
        case, jid = item if isinstance(item, tuple) else ("mir", item)
        try:
            _run(jid, case)
        except Exception as e:  # never kill the worker
            _update(jid, case, status="failed", finished=time.time(), message=f"runner error: {e}")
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


def _run(jid: str, case: str = "mir"):
    job = _read(jid, case)
    if not job or job["status"] != "queued":  # cancelled while waiting
        return
    d = _dir(jid, case)
    casef = d / "case.fds"
    fds = find_fds()
    if not fds:
        _update(jid, case, status="blocked", finished=time.time(),
                message=f"FDS is not installed on this server: install FDS 6.x or set FDS=/path/to/fds; the case is written at {casef}")
        return
    text = casef.read_text()
    t_end, chid = _t_end(text), _chid(text)
    n = mpi_processes(casef)
    env, mpi = mpi_launcher(fds)
    cmd = [fds, casef.name]
    note = ""
    if mpi and n > 1:
        extra = ["--oversubscribe"] if ("openmpi" in mpi or "mpirun" in mpi) else []
        cmd = [mpi] + extra + ["-n", str(n)] + cmd
    elif n > 1:
        note = f" (no mpiexec found next to FDS: running {n} meshes in a single process)"
    with _lock:
        if (_read(jid, case) or {}).get("status") != "queued":
            return
        _update(jid, case, status="running", started=time.time(), fds=fds, mpi=mpi, nprocs=n, t_end_s=t_end, chid=chid,
                progress=0.0, message="starting FDS" + note)
        log = open(d / "run.log", "w")
        proc = subprocess.Popen(cmd, cwd=d, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        _procs[jid] = proc
    while proc.poll() is None:
        t = max((x for x in (_sim_time(d / f"{chid}.out"), _sim_time(d / "run.log")) if x is not None), default=None)
        if t is not None and t_end > 0:
            _update(jid, case, progress=round(min(t / t_end, 0.99), 4), sim_time_s=t,
                    message=f"simulated {t:.0f} of {t_end:.0f} s{note}")
        time.sleep(float(os.environ.get("WILLOWISP_POLL_S", "2")))
    log.close()
    cur = _read(jid, case) or {}
    if cur.get("status") == "cancelled":
        return
    if proc.returncode != 0:
        tail = (d / "run.log").read_text(errors="replace").strip().splitlines()[-3:]
        _update(jid, case, status="failed", finished=time.time(), message=f"FDS exited with code {proc.returncode}: " + " | ".join(tail))
        return
    try:
        res = compute_result_moon(jid, job["setup"], d, chid) if _is_moon(case) else compute_result(jid, job["setup"], d, chid)
    except Exception as e:
        _update(jid, case, status="failed", finished=time.time(), message=f"FDS finished but the results could not be read: {e}")
        return
    (d / "result.json").write_text(json.dumps(res, indent=1))
    try:
        (d / "series.json").write_text(json.dumps(series_doc(d, chid)))
    except Exception:  # the charts are optional; the KPIs are in result.json
        pass
    if _is_moon(case):
        _moon_export_fields(jid, job, d)
    _update(jid, case, status="done", progress=1.0, finished=time.time(), metrics=res["metrics"], message="done")


def cancel(jid: str, case: str = "mir") -> dict:
    with _lock:
        job = _read(jid, case)
        if not job:
            raise HTTPException(404, "no such job")
        if job["status"] not in ACTIVE:
            return job
        job = _update(jid, case, status="cancelled", finished=time.time(), message="cancelled")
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


def progress(jid: str, case: str = "mir") -> dict:
    job = _read(jid, case)
    if not job:
        raise HTTPException(404, "no such job")
    d = _dir(jid, case)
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


def job_run(jid: str, case: str = "mir") -> dict:
    """A done job as a run in the /api/sim/run shape, for the /mir/main result view (run card, charts, no fields)."""
    if _is_moon(case):
        return moon_job_run(jid)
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
    """Finished job results as library runs (mir_routes.library() appends them). Mir jobs only."""
    out = []
    for p in sorted(JOBS.glob("*/result.json")) if JOBS.is_dir() else []:
        try:
            r = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        out.append({"id": r["id"], "setup": r["setup"], "timing": r.get("timing", goal_a.TIMING),
                    "stage": r.get("stage", STAGE), "metrics": r["metrics"], "has_series": False, "has_flow": False})
    return out


# ---------------------------------------------------------------- moon case

_moon_cache: dict = {}


def _load_by_path(name: str, path: Path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _moon_make_inputs():
    """simulation/moon/simulation/make_inputs.py by file path. It does `from scenarios import ...`, and the Mir
    runner has a module of that name too, so the moon one is swapped into sys.modules while it is imported."""
    if "mod" not in _moon_cache:
        d = str(MOON_SIMDIR)
        saved = {k: sys.modules.pop(k, None) for k in ("scenarios", "make_inputs")}
        sys.path.insert(0, d)
        try:
            mod = _load_by_path("willowisp_moon_make_inputs", MOON_SIMDIR / "make_inputs.py")
        finally:
            sys.path.remove(d)
            for k, v in saved.items():
                if v is not None:
                    sys.modules[k] = v
                else:
                    sys.modules.pop(k, None)
        _moon_cache["mod"] = mod
    return _moon_cache["mod"]


def _get(d, *path):
    for k in path:
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d


def moon_gravity(edits, body=None) -> float:
    """The requested gravity in m/s2 from devices.gravity_m_s2 / settings.devices.gravity_m_s2 / gravity_m_s2, looked up in
    the body and in `edits`. Default 1.62. Only 1.62, 0 and 9.81 (within GRAVITY_TOL) are allowed, else HTTPException(400)."""
    raw = None
    for src in (body, edits):
        for path in (("devices", "gravity_m_s2"), ("settings", "devices", "gravity_m_s2"), ("gravity_m_s2",)):
            raw = _get(src, *path)
            if raw is not None:
                break
        if raw is not None:
            break
    if raw is None:
        return 1.62
    if isinstance(raw, bool):
        raise HTTPException(400, f"gravity_m_s2 must be a number, got {raw!r}")
    try:
        g = float(raw)
    except (TypeError, ValueError):
        raise HTTPException(400, f"gravity_m_s2 must be a number, got {raw!r}")
    for level in GRAVITIES:
        if abs(g - level) <= GRAVITY_TOL:
            return level
    raise HTTPException(400, f"gravity_m_s2 must be one of 1.62 (Moon), 0 (orbit) or 9.81 (Earth), got {g:g}")


def _moon_index() -> dict:
    """The moon run library (index.json of the moon bundle); {} when it is missing."""
    try:
        from . import sim_routes as SR
    except Exception:
        SR = None
    var = getattr(SR, "CASE", None)
    if var is not None and hasattr(SR, "load_index"):
        tok = var.set("moon")
        try:
            return SR.load_index()[0] or {}
        except Exception:
            pass
        finally:
            var.reset(tok)
    env = os.environ.get("WILLOWISP_SIM_DIR_MOON")
    path = (Path(env).expanduser() if env else config.ROOT / "simulation" / "moon" / "bundle") / "index.json"
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def moon_library_hit(g: float) -> str | None:
    """Id of a done run of the moon library with exactly this gravity (and no extinguisher), else None."""
    for r in _moon_index().get("runs") or []:
        p = r.get("params") or {}
        try:
            same = abs(float(p.get("gravity_m_s2")) - g) < 1e-9
        except (TypeError, ValueError):
            continue
        if same and r.get("status", "done") == "done" and not p.get("ext") and r.get("id"):
            return r["id"]
    return None


def _write_moon_case(job: dict) -> Path:
    path = _dir(job["id"], "moon") / "case.fds"
    _moon_make_inputs().write_job(str(path), "moon_job", job["setup"]["gravity_m_s2"])
    return path


def submit_moon(edits: dict | None, name: str | None = None, body: dict | None = None) -> dict:
    g = moon_gravity(edits, body)
    setup = {"gravity_m_s2": g}
    jid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
    label = {1.62: "Moon gravity", 0.0: "orbit (no gravity)", 9.81: "Earth gravity"}[g]
    job = {"id": jid, "case": "moon", "name": name or label, "setup": setup, "created": time.time(), "started": None,
           "finished": None, "progress": 0.0, "message": "", "reused": False, "library_run": None,
           "fds_minutes": 10, "describe": f"lunar habitat rack fire, {label} ({g:g} m/s2)"}
    hit = moon_library_hit(g)
    with _lock:
        if hit:
            job.update(status="done", reused=True, library_run=hit, progress=1.0, fds_minutes=0,
                       started=job["created"], finished=job["created"],
                       message=f"already in the library as {hit}: no FDS run needed")
            _write(job)
            return job
        for j in all_jobs("moon"):  # the same setup already waiting or running
            if j["status"] in ACTIVE and j.get("setup") == setup:
                return j
        job.update(status="queued", message="queued")
        _write(job)
    try:
        _write_moon_case(job)
    except Exception as e:  # the case could not be built
        return _update(jid, "moon", status="failed", finished=time.time(), message=f"could not write the FDS case: {e}")
    _ensure_workers("moon")
    _queue.put(("moon", jid))
    return _read(jid, "moon")


def _series_of(dh, dd, name):
    return [r[dh.index(name)] for r in dd] if name in dh else []


MOON_PROBES = ("above_fire", "stair_top", "upper_ceiling", "upper_crew", "airlock_hatch", "lower_center")
MOON_CREW = ("upper_crew", "airlock_hatch")


def compute_metrics_moon(hrr: tuple, devc: tuple, t_end: float = 0.0) -> dict:
    """KPIs of a moon run from <chid>_hrr.csv / <chid>_devc.csv (read_csv shapes). Missing values are None."""
    hh, hd = hrr
    dh, dd = devc
    t_h = [r[0] for r in hd]
    q = [r[hh.index("HRR")] for r in hd] if "HRR" in hh else []
    t_d = [r[0] for r in dd]
    m = {"completed": bool(t_d) and (not t_end or t_d[-1] >= t_end - 2.5), "t_last_s": round(t_d[-1], 1) if t_d else None,
         "peak_hrr_kw": round(max(q), 1) if q else None}
    for pr in MOON_PROBES:
        temp, vis = _series_of(dh, dd, f"{pr}_temperature"), _series_of(dh, dd, f"{pr}_visibility")
        co, o2 = _series_of(dh, dd, f"{pr}_carbon_monoxide"), _series_of(dh, dd, f"{pr}_oxygen")
        below = next((round(t, 1) for t, v in zip(t_d, vis) if v < 3.0), None) if vis else None   # first time, as the library runs
        m[f"{pr}_vis_below_3m_s"] = below
        m[f"{pr}_min_vis_m"] = round(min(vis), 2) if vis else None
        m[f"{pr}_max_temp_c"] = round(max(temp), 1) if temp else None
        m[f"{pr}_max_co_ppm"] = round(1e6 * max(co), 1) if co else None
        m[f"{pr}_min_o2"] = round(min(o2), 4) if o2 else None
    crew = [m[f"{c}_max_temp_c"] for c in MOON_CREW if m[f"{c}_max_temp_c"] is not None]
    m["crew_max_temp_c"] = max(crew) if crew else None
    vis = [m[f"{c}_min_vis_m"] for c in MOON_CREW if m[f"{c}_min_vis_m"] is not None]
    m["crew_min_vis_m"] = min(vis) if vis else None
    return m


def compute_result_moon(jid: str, setup: dict, d: Path, chid: str) -> dict:
    hrr_f, devc_f = d / f"{chid}_hrr.csv", d / f"{chid}_devc.csv"
    if not hrr_f.is_file() or not devc_f.is_file():
        raise FileNotFoundError(f"{hrr_f.name} / {devc_f.name} missing")
    m = compute_metrics_moon(read_csv(hrr_f), read_csv(devc_f), _t_end((d / "case.fds").read_text()))
    return {"id": f"job_{jid}", "setup": setup, "timing": "none", "stage": "Moon habitat run (FDS)", "metrics": m}


def _moon_export_fields(jid: str, job: dict, d: Path):
    """2-D field files and solve log of a finished moon job via simulation/moon/library/export.py export_run(), when
    that module exists; otherwise (or on any error) the job simply has no fields."""
    path = MOON_LIBRARY / "export.py"
    if not path.is_file():
        return
    try:
        mod = _load_by_path("willowisp_moon_export", path)
        params = moon_job_params(job, d)
        out = d / "fields"
        out.mkdir(exist_ok=True)
        mod.export_run(str(d), f"job_{jid}", params, str(out))
        _update(jid, "moon", fields_dir="fields")
    except Exception as e:
        _update(jid, "moon", fields_note=f"no fields: {type(e).__name__}: {e}")


def moon_job_params(job: dict, d: Path) -> dict:
    text = (d / "case.fds").read_text() if (d / "case.fds").is_file() else ""
    t_end = job.get("t_end_s") or _t_end(text) or 600.0
    return {"gravity_m_s2": job["setup"]["gravity_m_s2"], "atmosphere": "moon", "o2": 0.30, "p_kpa": 70.3,
            "fan_on": True, "fan_flow_m3_s": 0.1, "hrr_kw": 20, "burn_s": 300, "t_end_s": t_end, "ext": None}


def moon_job_run(jid: str) -> dict:
    """A done moon job as a run in the /api/sim/run shape."""
    job, d = _read(jid, "moon"), _dir(jid, "moon")
    if not job or not (d / "result.json").is_file():
        raise HTTPException(404, "this job has no result yet")
    res = json.loads((d / "result.json").read_text())
    chid = job.get("chid") or "moon_job"
    live = live_series(d, chid)
    series = {"hrr": live.get("hrr", [])}
    for c in MOON_CREW:
        for q in ("visibility", "oxygen", "temperature"):
            if live.get(f"{c}_{q}"):
                series[f"{c}_{q}"] = live[f"{c}_{q}"]
    fields = None
    if (d / "series.json").is_file():
        fields = {"series": f"/api/mir/jobs/{jid}/series.json?case=moon"}
    fd = d / "fields" / "fields"   # written by _moon_export_fields (simulation/moon/library/export.py export_run)
    if (fd / "meta.json").is_file() and (fd / f"{res['id']}.bin").is_file():
        base = f"/api/mir/jobs/{jid}/fields"
        fields = {**(fields or {}), "meta": f"{base}/meta.json?case=moon", "data": f"{base}/{res['id']}.bin?case=moon"}
        if (fd / f"{res['id']}.v.bin").is_file():
            fields["vel"] = f"{base}/{res['id']}.v.bin?case=moon"
    return {"id": res["id"], "label": job.get("name") or res["id"], "group": "job", "status": "done", "job": jid,
            "params": moon_job_params(job, d), "metrics": dict(res.get("metrics") or {}), "series": series,
            "fields": fields}


# ---------------------------------------------------------------- routes

class JobReq(BaseModel):
    model_config = ConfigDict(extra="allow")   # the moon case sends gravity at the top level or under devices / settings
    edits: dict | None = None
    name: str | None = Field(None, max_length=60)
    targets: dict | None = None


def request_case(request: Request) -> str:
    """"moon" or "mir": sim_routes.current_case() when it exists, else the `case` (or `env`) query parameter."""
    try:
        from . import sim_routes as SR
        case = getattr(SR, "current_case", lambda: "mir")()
    except Exception:
        case = "mir"
    if case != "moon":
        q = request.query_params.get("case") or request.query_params.get("env")
        case = "moon" if q == "moon" else "mir"
    return case


@router.post("/api/mir/jobs")
def api_submit(req: JobReq, request: Request):
    case = request_case(request)
    if _is_moon(case):
        body = {**(req.model_extra or {}), "edits": req.edits}
        return submit(req.edits or {}, req.name, req.targets, "moon", body)
    if req.edits is None:
        raise HTTPException(422, "edits is required")
    return submit(req.edits, req.name, req.targets)


@router.get("/api/mir/jobs")
def api_list(request: Request):
    case = request_case(request)
    fds = find_fds()
    return {"fds_available": bool(fds), "fds": fds,
            "fds_hint": None if fds else "FDS is not installed on this server: install FDS 6.x or set FDS=/path/to/fds",
            "jobs": all_jobs(case)}


@router.get("/api/mir/jobs/{jid}")
def api_get(jid: str, request: Request):
    job = _read(jid, request_case(request)) if re.fullmatch(r"[\w-]+", jid) else None
    if not job:
        raise HTTPException(404, "no such job")
    return job


def _jid(jid: str) -> str:
    if not re.fullmatch(r"[\w-]+", jid):
        raise HTTPException(404, "no such job")
    return jid


@router.get("/api/mir/jobs/{jid}/progress")
def api_progress(jid: str, request: Request):
    return progress(_jid(jid), request_case(request))


@router.get("/api/mir/jobs/{jid}/run")
def api_job_run(jid: str, request: Request):
    return job_run(_jid(jid), request_case(request))


@router.get("/api/mir/jobs/{jid}/series.json")
def api_job_series(jid: str, request: Request):
    p = _dir(_jid(jid), request_case(request)) / "series.json"
    if not p.is_file():
        raise HTTPException(404, "no series for this job yet")
    return FileResponse(p, media_type="application/json")


@router.get("/api/mir/jobs/{jid}/fields/{name}")
def api_job_field_file(jid: str, name: str, request: Request):
    """A 2-D field file of a finished moon job (meta.json, <run>.bin, <run>.v.bin), as /mir/fields/ serves the bundle's."""
    if not re.fullmatch(r"[A-Za-z0-9_.+-]{1,160}\.(json|bin)", name):
        raise HTTPException(404)
    p = _dir(_jid(jid), request_case(request)) / "fields" / "fields" / name
    if not p.is_file():
        raise HTTPException(404, "no field file of that name for this job")
    return FileResponse(p, media_type="application/json" if name.endswith(".json") else "application/octet-stream")


@router.post("/api/mir/jobs/{jid}/cancel")
def api_cancel(jid: str, request: Request):
    if not re.fullmatch(r"[\w-]+", jid):
        raise HTTPException(404, "no such job")
    return cancel(jid, request_case(request))
