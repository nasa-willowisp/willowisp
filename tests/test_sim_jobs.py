"""FDS job runner (rag/sim_jobs.py): reuse from the library, blocked without FDS, a fake fds end to end, cancel, refusal."""
import json
import re
import stat
import sys
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag import sim_jobs, mir_routes

BASE = {"id": "baseline", "stage": "extinguisher case", "timing": "none",
        "setup": {"spot": None, "agent": None, "flow": None, "fan": True, "fire": 20},
        "metrics": {"hrr_after": 20.0, "crew_co2": 0.006, "crew_min_o2": 0.194}}
GA = {"id": "ga_P5_CO2_q20", "stage": "extinguisher case", "timing": "continuous",
      "setup": {"spot": "P5", "agent": "CO2", "flow": 20, "fan": True, "fire": 20},
      "metrics": {"hrr_after": 9.0, "crew_co2": 0.019, "crew_min_o2": 0.18}}
LIB = {"source": "fixture", "runs": [BASE, GA], "levels": {}, "nozzles": {}}

NEW = {"nozzle": {"xyz": [2.9, -0.3, -0.95], "aim": "+y"}, "agent": "CO2", "flow_l_s": 20}   # not in the fixture library
FAKE = '''#!{py}
import os, re, sys, time
case = sys.argv[-1]
text = open(case).read()
chid = re.search(r"CHID='([^']+)'", text).group(1)
t_end = float(re.search(r"T_END=([0-9.]+)", text).group(1))
ids = re.findall(r"&DEVC ID='([^']+)'", text)
delay = float(os.environ.get("FAKE_FDS_SLEEP", "0.4"))
steps = 10
with open(chid + ".out", "w") as out:
    for i in range(1, steps + 1):
        out.write("Time Step: %6d, Simulation Time: %10.2f s\\n" % (i * 10, t_end * i / steps))
        out.flush()
        time.sleep(delay / steps)
ts = [t_end * i / 36 for i in range(37)]
with open(chid + "_hrr.csv", "w") as f:
    f.write("s,kW\\nTime,HRR\\n")
    for t in ts:
        f.write("%g,%g\\n" % (t, 0.0 if t < 30 else 20.0 if t < 60 else 1.0))
with open(chid + "_devc.csv", "w") as f:
    f.write(",".join(["s"] + ["x"] * len(ids)) + "\\n")
    f.write(",".join(["Time"] + ids) + "\\n")
    for t in ts:
        f.write(",".join(["%g" % t] + ["%g" % (0.2 if "oxygen" in i else 0.5 if "velocity" in i else 0.01) for i in ids]) + "\\n")
print("STOP: FDS completed successfully")
'''


@pytest.fixture()
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(sim_jobs, "JOBS", tmp_path / "jobs")
    monkeypatch.setattr(mir_routes, "SIMDATA", tmp_path / "simdata")   # no data/sim/index.json: the built library
    monkeypatch.setattr(mir_routes, "_built_library", lambda: {"source": "fixture", "runs": [BASE, GA]})
    monkeypatch.setenv("WILLOWISP_NO_MPI", "1")
    monkeypatch.setenv("WILLOWISP_POLL_S", "0.05")
    monkeypatch.delenv("FDS", raising=False)
    monkeypatch.setattr(sim_jobs.shutil, "which", lambda *a, **k: None)
    monkeypatch.setattr(sim_jobs.glob, "glob", lambda *a, **k: [])
    monkeypatch.setattr(sim_jobs, "_started", {"jobs_dir": None})
    app = FastAPI()
    app.include_router(mir_routes.router)
    return TestClient(app)


def fake_fds(monkeypatch, tmp_path, sleep="0.4"):
    p = tmp_path / "fds"
    p.write_text(FAKE.format(py=sys.executable))
    p.chmod(p.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("FDS", str(p))
    monkeypatch.setenv("FAKE_FDS_SLEEP", sleep)


def wait(client, jid, states, timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"/api/mir/jobs/{jid}").json()
        if j["status"] in states:
            return j
        time.sleep(0.05)
    raise AssertionError(f"job stuck: {j}")


def test_exact_match_is_reused_without_fds(env):
    r = env.post("/api/mir/jobs", json={"edits": {"nozzle": {"xyz": [3.3, 0.95, -0.95], "aim": "-x"}, "agent": "CO2", "flow_l_s": 20}})
    assert r.status_code == 200
    j = r.json()
    assert (j["status"], j["reused"], j["library_run"], j["progress"]) == ("done", True, "ga_P5_CO2_q20", 1.0)
    assert not (sim_jobs.JOBS / j["id"] / "case.fds").exists()
    assert env.get(f"/api/mir/jobs/{j['id']}").json()["reused"] is True


def test_no_fds_blocks_and_writes_the_case(env):
    j = env.post("/api/mir/jobs", json={"edits": NEW}).json()
    j = wait(env, j["id"], ("blocked",))
    assert j["message"].startswith("FDS is not installed on this server: install FDS 6.x or set FDS=/path/to/fds; the case is written at ")
    case = sim_jobs.JOBS / j["id"] / "case.fds"
    assert j["message"].endswith(str(case))
    assert "&MESH" in case.read_text()
    lst = env.get("/api/mir/jobs").json()
    assert lst["fds_available"] is False and lst["fds"] is None and lst["jobs"][0]["id"] == j["id"]


def test_fake_fds_end_to_end(env, monkeypatch, tmp_path):
    fake_fds(monkeypatch, tmp_path)
    assert env.get("/api/mir/jobs").json()["fds_available"] is True
    j = env.post("/api/mir/jobs", json={"edits": NEW, "name": "mid-air"}).json()
    assert j["status"] in ("queued", "running") and j["name"] == "mid-air"
    again = env.post("/api/mir/jobs", json={"edits": NEW}).json()   # same setup while active: the same job
    assert again["id"] == j["id"]
    seen = set()
    t0 = time.time()
    while time.time() - t0 < 30:
        cur = env.get(f"/api/mir/jobs/{j['id']}").json()
        seen.add(cur["status"])
        if cur["status"] in ("done", "failed"):
            break
        time.sleep(0.02)
    assert cur["status"] == "done", cur["message"]
    assert "running" in seen and cur["progress"] == 1.0
    m = cur["metrics"]
    assert m["peak_hrr"] == 20.0 and m["crew_co2"] == 0.01 and m["crew_min_o2"] == 0.2
    assert m["agent_at_jet"] == 0.01 and m["jet_speed_at_flame_cm_s"] == 50.0
    assert m["t_out"] is not None and m["outcome"].startswith("out in")
    assert m["hrr_after"] < 10 and m["agent_kg"] > 0
    res = json.loads((sim_jobs.JOBS / j["id"] / "result.json").read_text())
    assert res["id"] == f"job_{j['id']}" and res["timing"] == "continuous" and res["stage"] == "Goal A run (FDS)"
    runs = {r["id"]: r for r in env.get("/api/mir/library").json()["runs"]}
    assert res["id"] in runs and runs[res["id"]]["metrics"]["peak_hrr"] == 20.0
    j2 = env.post("/api/mir/jobs", json={"edits": NEW}).json()
    assert j2["reused"] is True and j2["library_run"] == res["id"] and j2["status"] == "done"


def test_cancel_running_and_queued(env, monkeypatch, tmp_path):
    fake_fds(monkeypatch, tmp_path, sleep="60")
    a = env.post("/api/mir/jobs", json={"edits": NEW}).json()
    b = env.post("/api/mir/jobs", json={"edits": {**NEW, "agent": "N2"}}).json()   # waits behind a (one worker)
    wait(env, a["id"], ("running",))
    assert env.get(f"/api/mir/jobs/{b['id']}").json()["status"] == "queued"
    assert env.post(f"/api/mir/jobs/{b['id']}/cancel").json()["status"] == "cancelled"
    assert env.post(f"/api/mir/jobs/{a['id']}/cancel").json()["status"] == "cancelled"
    time.sleep(0.5)
    assert env.get(f"/api/mir/jobs/{a['id']}").json()["status"] == "cancelled"
    assert env.get(f"/api/mir/jobs/{b['id']}").json()["status"] == "cancelled"
    assert env.post("/api/mir/jobs/nope/cancel").status_code == 404


def test_refused_edits_are_400(env):
    r = env.post("/api/mir/jobs", json={"edits": {"nozzle": {"xyz": [50, 50, 50]}, "agent": "CO2", "flow_l_s": 20}})
    assert r.status_code == 400 and r.json()["detail"]
    r = env.post("/api/mir/jobs", json={"edits": {"nozzle": {"spot": "P5"}, "agent": "water", "flow_l_s": 20}})
    assert r.status_code == 400


def _running_job(jid, chid="kvant1_case", t_end=360.0, sim_time=None):
    d = sim_jobs.JOBS / jid
    d.mkdir(parents=True)
    sim_jobs._write({"id": jid, "name": "live", "status": "running", "created": time.time(), "started": time.time() - 12,
                     "finished": None, "chid": chid, "t_end_s": t_end, "sim_time_s": sim_time, "message": "", "setup": {}})
    return d


def test_progress_tails_partial_csvs(env):
    d = _running_job("20261115-000000-abcdef", sim_time=110.0)
    rows = "".join("%g,%g\n" % (t, 0.0 if t < 30 else 20.0) for t in range(0, 112, 1))
    (d / "kvant1_case_hrr.csv").write_text("s,kW\nTime,HRR\n" + rows + "112,1")     # half-written last row
    devc = "".join("%g,%g,%g\n" % (t, 0.2, 0.001 * t) for t in range(0, 112, 1))
    (d / "kvant1_case_devc.csv").write_text("s,mol/mol,mol/mol\nTime,core_hatch_oxygen,core_hatch_carbon_dioxide\n" + devc + "112,0.2,")
    p = env.get("/api/mir/jobs/20261115-000000-abcdef/progress").json()
    assert p["status"] == "running" and p["t_end"] == 360.0
    assert p["t_sim"] == 111.0 and p["pct"] == round(100 * 111 / 360, 1)
    assert p["wall_s"] >= 12
    s = p["series"]
    assert s["hrr"][0] == [0.0, 0.0] and s["hrr"][-1] == [111.0, 20.0] and len(s["hrr"]) == 112
    assert s["core_hatch_oxygen"][-1] == [111.0, 0.2] and s["core_hatch_carbon_dioxide"][-1] == [111.0, 0.111]


def test_progress_decimates_and_handles_missing_files(env):
    d = _running_job("20261115-000000-bbbbbb")
    p = env.get("/api/mir/jobs/20261115-000000-bbbbbb/progress").json()   # FDS has not written a CSV yet
    assert p["series"] == {} and p["t_sim"] == 0 and p["pct"] == 0
    (d / "kvant1_case_hrr.csv").write_text("s,kW\nTime,HRR\n")          # header only
    assert env.get("/api/mir/jobs/20261115-000000-bbbbbb/progress").json()["series"] == {}
    (d / "kvant1_case_hrr.csv").write_text("s,kW\nTime,HRR\n" + "".join("%g,%g\n" % (i * 0.1, i) for i in range(3000)))
    s = env.get("/api/mir/jobs/20261115-000000-bbbbbb/progress").json()["series"]["hrr"]
    assert len(s) == sim_jobs.MAX_POINTS and s[0] == [0.0, 0.0] and s[-1] == [299.9, 2999.0]
    assert env.get("/api/mir/jobs/nope/progress").status_code == 404


def test_done_job_opens_as_a_run_with_series(env, monkeypatch, tmp_path):
    fake_fds(monkeypatch, tmp_path, sleep="0.1")
    j = env.post("/api/mir/jobs", json={"edits": {**NEW, "nozzle": {"xyz": NEW["nozzle"]["xyz"], "aim": "auto"}}}).json()
    assert j["setup"]["nozzle"]["aim"] in ("+x", "-x", "+y", "-y", "+z", "-z")   # "auto" -> the main axis toward the flame
    wait(env, j["id"], ("done",))
    p = env.get(f"/api/mir/jobs/{j['id']}/progress").json()
    assert p["status"] == "done" and p["pct"] == 100.0 and p["run"] == f"job_{j['id']}" and len(p["series"]["hrr"]) == 37
    run = env.get(f"/api/mir/jobs/{j['id']}/run").json()
    assert run["id"] == f"job_{j['id']}" and run["status"] == "done"
    assert run["params"]["ext"]["agent"] == "CO2" and run["params"]["ext"]["start_t_s"] == 60.0
    assert run["params"]["ext"]["start_s"] == j["setup"]["start_s"]   # as set in the Setup panel (after ignition)
    assert run["series"]["hrr"][-1][0] == run["params"]["t_end_s"] and run["metrics"]["peak_hrr"] == 20.0
    doc = env.get(run["fields"]["series"]).json()
    assert doc["hrr"]["cols"] == ["Time", "HRR"] and doc["devc"]["cols"][0] == "Time" and len(doc["devc"]["data"]) == 37
    assert env.get("/api/mir/jobs/nope/run").status_code == 404


def test_blocked_job_progress_has_the_message(env):
    j = env.post("/api/mir/jobs", json={"edits": NEW}).json()
    wait(env, j["id"], ("blocked",))
    p = env.get(f"/api/mir/jobs/{j['id']}/progress").json()
    assert p["status"] == "blocked" and p["message"].startswith("FDS is not installed") and p["series"] == {}
