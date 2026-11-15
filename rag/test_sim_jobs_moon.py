"""Moon case of the FDS job runner (rag/sim_jobs.py): gravity validation, library reuse, case isolation, FDS input, a fake fds."""
import json
import stat
import sys
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag import mir_routes, sim_jobs

ROOT = Path(__file__).resolve().parents[1]
BASELINE_FDS = ROOT / "simulation" / "moon" / "simulation" / "inputs" / "moon_baseline.fds"
M = "?case=moon"

FAKE = '''#!{py}
import re, sys, time
text = open(sys.argv[-1]).read()
chid = re.search(r"CHID='([^']+)'", text).group(1)
t_end = float(re.search(r"T_END=([0-9.]+)", text).group(1))
ids = re.findall(r"&DEVC ID='([^']+)'", text)
with open(chid + ".out", "w") as out:
    out.write("Time Step: 10, Simulation Time: %10.2f s\\n" % t_end)
ts = [t_end * i / 20 for i in range(21)]
with open(chid + "_hrr.csv", "w") as f:
    f.write("s,kW\\nTime,HRR\\n")
    for t in ts:
        f.write("%g,%g\\n" % (t, 0.0 if t < 30 else 20.0))
with open(chid + "_devc.csv", "w") as f:
    f.write(",".join(["s"] + ["x"] * len(ids)) + "\\n")
    f.write(",".join(["Time"] + ids) + "\\n")
    for t in ts:
        f.write(",".join(["%g" % t] + ["%g" % (2.0 if "visibility" in i else 0.3 if "oxygen" in i else 30.0) for i in ids]) + "\\n")
print("STOP: FDS completed successfully")
'''


@pytest.fixture()
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(sim_jobs, "JOBS", tmp_path / "jobs")
    monkeypatch.setenv("WILLOWISP_SIM_DIR_MOON_JOBS", str(tmp_path / "moon_jobs"))
    monkeypatch.setenv("WILLOWISP_SIM_DIR_MOON", str(tmp_path / "no_bundle"))
    monkeypatch.setenv("WILLOWISP_NO_MPI", "1")
    monkeypatch.setenv("WILLOWISP_POLL_S", "0.05")
    monkeypatch.delenv("FDS", raising=False)
    monkeypatch.setattr(sim_jobs.shutil, "which", lambda *a, **k: None)
    monkeypatch.setattr(sim_jobs.glob, "glob", lambda *a, **k: [])
    monkeypatch.setattr(sim_jobs, "_started", {"jobs_dir": None, "jobs_dir_moon": None})
    app = FastAPI()
    app.include_router(mir_routes.router)
    return TestClient(app)


def fake_fds(monkeypatch, tmp_path):
    p = tmp_path / "fds"
    p.write_text(FAKE.format(py=sys.executable))
    p.chmod(p.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("FDS", str(p))


def wait(client, jid, states, timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"/api/mir/jobs/{jid}{M}").json()
        if j["status"] in states:
            return j
        time.sleep(0.05)
    raise AssertionError(f"job stuck: {j}")


def moon_bundle(tmp_path, monkeypatch):
    b = tmp_path / "bundle"
    b.mkdir()
    (b / "index.json").write_text(json.dumps({"schema": "willowisp.mir.library/1", "runs": [
        {"id": "moon_baseline", "status": "done", "params": {"gravity_m_s2": 1.62, "ext": None}, "metrics": {}}]}))
    monkeypatch.setenv("WILLOWISP_SIM_DIR_MOON", str(b))


# ---------------------------------------------------------------- validation

@pytest.mark.parametrize("body,g", [
    ({"devices": {"gravity_m_s2": 0}}, 0.0),
    ({"settings": {"devices": {"gravity_m_s2": 9.81}}}, 9.81),
    ({"gravity_m_s2": 0.0}, 0.0),
    ({"edits": {"devices": {"gravity_m_s2": 9.8101}}}, 9.81),
    ({}, 1.62),
])
def test_gravity_accepted(body, g):
    assert sim_jobs.moon_gravity(body.get("edits"), body) == g


@pytest.mark.parametrize("bad", [3.0, -1.62, 1.7, "heavy", True])
def test_gravity_refused(env, bad):
    r = env.post("/api/mir/jobs" + M, json={"devices": {"gravity_m_s2": bad}})
    assert r.status_code == 400 and "gravity" in r.json()["detail"]
    assert env.get("/api/mir/jobs" + M).json()["jobs"] == []


def test_mir_still_requires_edits(env):
    assert env.post("/api/mir/jobs", json={"name": "x"}).status_code == 422


# ---------------------------------------------------------------- library reuse, blocked

def test_library_hit_is_a_reused_done_job(env, monkeypatch, tmp_path):
    moon_bundle(tmp_path, monkeypatch)
    j = env.post("/api/mir/jobs" + M, json={"edits": {}, "name": "base", "devices": {"gravity_m_s2": 1.62}}).json()
    assert j["status"] == "done" and j["reused"] and j["library_run"] == "moon_baseline" and j["progress"] == 1.0
    assert not (tmp_path / "moon_jobs" / j["id"] / "case.fds").exists()


def test_no_fds_is_blocked_and_writes_the_case(env):
    j = env.post("/api/mir/jobs" + M, json={"devices": {"gravity_m_s2": 0}}).json()
    assert j["status"] == "queued"
    j = wait(env, j["id"], ("blocked",))
    assert (Path(sim_jobs.jobs_root("moon")) / j["id"] / "case.fds").is_file()
    assert "FDS is not installed" in j["message"]


# ---------------------------------------------------------------- isolation

def test_cases_do_not_see_each_others_jobs(env, tmp_path):
    jm = env.post("/api/mir/jobs" + M, json={"devices": {"gravity_m_s2": 9.81}}).json()
    sim_jobs._write({"id": "mirjob", "name": "m", "status": "done", "created": time.time(), "setup": {}})
    assert [j["id"] for j in env.get("/api/mir/jobs" + M).json()["jobs"]] == [jm["id"]]
    assert [j["id"] for j in env.get("/api/mir/jobs").json()["jobs"]] == ["mirjob"]
    assert env.get(f"/api/mir/jobs/{jm['id']}").status_code == 404
    assert env.get(f"/api/mir/jobs/mirjob{M}").status_code == 404
    assert env.get(f"/api/mir/jobs/{jm['id']}/progress").status_code == 404
    assert env.post(f"/api/mir/jobs/{jm['id']}/cancel").status_code == 404
    assert (tmp_path / "moon_jobs" / jm["id"] / "job.json").is_file()
    assert not (tmp_path / "jobs" / jm["id"]).exists()


# ---------------------------------------------------------------- FDS input

def _fds(tmp_path, g, t_end=None):
    mod = sim_jobs._moon_make_inputs()
    out = tmp_path / f"g{g}.fds"
    mod.write_job(str(out), "moon_job", g, t_end)
    return out.read_text().splitlines()


@pytest.mark.parametrize("g,gvec", [(0, "GVEC=0,0,0,"), (9.81, "GVEC=0,0,-9.81,"), (1.62, "GVEC=0,0,-1.62,")])
def test_job_input_gravity(tmp_path, g, gvec):
    lines = _fds(tmp_path, g)
    assert any(l.startswith("&MISC") and gvec in l for l in lines)
    assert lines[0].startswith("&HEAD CHID='moon_job'")
    assert "&TIME T_END=600 /" in lines
    assert not any("import cadquery" in l for l in lines)


def test_job_input_t_end(tmp_path):
    assert "&TIME T_END=20.0 /" in _fds(tmp_path, 0, 20)


def test_default_cli_output_unchanged(tmp_path):
    mod = sim_jobs._moon_make_inputs()
    C0 = mod.load()
    V = mod.load_grid(str(mod.INPUTS + "/fds_grid.npz"), C0["mesh"]["dx_m"])
    raw = json.load(open(mod.MOON + "/geometry/parts.json"))
    P = {k: v["value"] for k, v in raw["parameters"].items()}
    out = tmp_path / "b.fds"
    mod.write_fds(str(out), "baseline", mod.apply_scenario(C0, "baseline"), V, P)
    assert out.read_text().splitlines()[1:] == BASELINE_FDS.read_text().splitlines()[1:]
    assert out.read_text().splitlines()[0] == BASELINE_FDS.read_text().splitlines()[0]
    # a job for the baseline gravity differs only in the HEAD line
    assert _fds(tmp_path, 1.62)[1:] == BASELINE_FDS.read_text().splitlines()[1:]


def test_moon_modules_do_not_replace_the_mir_scenarios_module():
    before = sys.modules.get("scenarios")
    sim_jobs._moon_make_inputs()
    assert sys.modules.get("scenarios") is before


# ---------------------------------------------------------------- a fake fds end to end

def test_fake_fds_run_to_result(env, monkeypatch, tmp_path):
    fake_fds(monkeypatch, tmp_path)
    j = env.post("/api/mir/jobs" + M, json={"settings": {"devices": {"gravity_m_s2": 0}}}).json()
    assert j["status"] == "queued" and j["setup"] == {"gravity_m_s2": 0.0}
    j = wait(env, j["id"], ("done", "failed"))
    assert j["status"] == "done", j
    d = tmp_path / "moon_jobs" / j["id"]
    assert (d / "result.json").is_file() and (d / "series.json").is_file()
    p = env.get(f"/api/mir/jobs/{j['id']}/progress{M}").json()
    assert p["status"] == "done" and p["pct"] == 100.0 and p["run"] == f"job_{j['id']}"
    run = env.get(f"/api/mir/jobs/{j['id']}/run{M}").json()
    m = run["metrics"]
    assert run["params"]["gravity_m_s2"] == 0.0 and run["params"]["ext"] is None
    assert m["peak_hrr_kw"] == 20.0 and m["upper_crew_max_temp_c"] == 30.0 and m["upper_crew_min_o2"] == 0.3
    assert m["above_fire_min_vis_m"] == 2.0 and m["above_fire_vis_below_3m_s"] is not None
    assert env.get(f"/api/mir/jobs/{j['id']}/series.json{M}").json()["devc"]["cols"][0] == "Time"
    assert env.get(f"/api/mir/jobs/{j['id']}/run").status_code == 404   # a Mir request does not see it


def test_metrics_with_missing_columns_are_null():
    m = sim_jobs.compute_metrics_moon(([], []), (["Time"], []), 600)
    assert m["peak_hrr_kw"] is None and m["upper_crew_max_temp_c"] is None and m["completed"] is False
