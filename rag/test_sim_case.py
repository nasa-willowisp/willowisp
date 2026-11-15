"""Tests for the per-request simulation case (mir | moon) of rag/sim_routes.py.

    .venv/bin/python -m pytest rag/test_sim_case.py -q

The moon bundle is a temporary one written here (WILLOWISP_SIM_DIR_MOON), shaped like contract section 3.
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from rag import sim_routes  # noqa: E402

MOON_RUN = {
    "id": "moon_baseline", "label": "Moon baseline", "group": "scenario", "status": "done",
    "params": {"gravity_m_s2": 1.62, "atmosphere": "moon", "o2": 0.30, "p_kpa": 70.3, "fan_on": True,
               "fan_flow_m3_s": 0.1, "hrr_kw": 20, "burn_s": 300, "t_end_s": 600, "ext": None},
    "metrics": {"completed": True, "peak_hrr_kw": 20.0}, "series": {"hrr": [[0, 0.0], [10, 20.0]]},
    "flow": {"file": "flow/flow_moon_baseline.b64.txt", "frames": 1, "bytes": 4},
}
MOON_INDEX = {
    "schema": "willowisp.mir.library/1", "mock": False, "generated": "2026-01-01", "case": "moon_habitat",
    "family": "moon", "control": "moon_baseline", "caveat": "", "geometry": None, "positions": {},
    "atmospheres": {"moon": {"o2": 0.30, "p_kpa": 70.3, "label": "Moon base"}},
    "factors": {"gravity_m_s2": [1.62, 0, 9.81], "atmosphere": ["moon"], "fan_on": [True], "hrr_kw": [20]},
    "runs": [MOON_RUN],
}


@pytest.fixture
def moon_dir(tmp_path, monkeypatch):
    b = tmp_path / "moonbundle"
    (b / "fields").mkdir(parents=True)
    (b / "solve").mkdir()
    (b / "viewer" / "flow").mkdir(parents=True)
    (b / "index.json").write_text(json.dumps(MOON_INDEX))
    (b / "fields" / "meta.json").write_text("{}")
    (b / "fields" / "moon_baseline.bin").write_bytes(b"\0\0")
    (b / "solve" / "moon_baseline.json").write_text("{}")
    (b / "viewer" / "index.html").write_text("<html>MOONVIEWER</html>")
    (b / "viewer" / "flow" / "index.json").write_text('{"moon_baseline": {"frames": 1}}')
    monkeypatch.setenv("WILLOWISP_SIM_DIR_MOON", str(b))
    return b


@pytest.fixture
def client():
    app = FastAPI()
    sim_routes.mount(app)
    return TestClient(app)


def test_case_var_default_and_sync_threadpool():
    app = FastAPI()
    sim_routes.mount(app)
    seen = {}

    @app.get("/probe")
    def probe():   # sync handler: runs in a threadpool
        return {"case": sim_routes.current_case()}

    @app.get("/aprobe")
    async def aprobe():
        return {"case": sim_routes.current_case()}

    c = TestClient(app)
    for path in ("/probe", "/aprobe"):
        assert c.get(path).json() == {"case": "mir"}
        assert c.get(path + "?case=moon").json() == {"case": "moon"}
        assert c.get(path + "?case=mars").json() == {"case": "mir"}
        assert c.get(path + "?env=moon").json() == {"case": "mir"}   # env=moon is the Mir page's Moon-atmosphere mode
        assert c.get(path + "?case=mir&env=moon").json() == {"case": "mir"}
    assert sim_routes.current_case() == "mir"   # reset after the request
    assert not seen


def test_bundle_dir_per_case(moon_dir, monkeypatch):
    tok = sim_routes.CASE.set("moon")
    try:
        assert sim_routes.bundle_dir() == moon_dir
        monkeypatch.delenv("WILLOWISP_SIM_DIR_MOON")
        assert sim_routes.bundle_dir() == sim_routes.ROOT / "simulation" / "moon" / "bundle"
    finally:
        sim_routes.CASE.reset(tok)
    assert sim_routes.bundle_dir() != moon_dir


def test_moon_library_and_run(moon_dir, client):
    lib = client.get("/api/sim/library?case=moon").json()
    assert [r["id"] for r in lib["runs"]] == ["moon_baseline"]
    assert lib["runs"][0]["fields"]["data"] == "/mir/fields/moon_baseline.bin"
    run = client.get("/api/sim/run/moon_baseline?case=moon").json()
    assert run["solve"] == "/mir/solve/moon_baseline.json"
    assert client.get("/api/sim/run/moon_baseline").status_code == 404   # not a Mir run
    assert client.get("/api/sim/run/moon_baseline?case=moon").status_code == 200


def test_moon_exact_and_not_simulated(moon_dir, client):
    r = client.post("/api/sim/run?case=moon", json={"gravity_m_s2": 1.62, "atmosphere": "moon",
                                                    "fan_on": True, "hrr_kw": 20})
    j = r.json()
    assert r.status_code == 200 and j["status"] == "done" and j["match"] == "exact"
    assert j["run"]["id"] == "moon_baseline" and not j["mock"]
    # extinguisher keys are ignored
    j = client.post("/api/sim/run?case=moon", json={"gravity_m_s2": 1.62, "ext_position": "P3"}).json()
    assert j["status"] == "done"
    for g in (0, 9.81):
        j = client.post("/api/sim/run?case=moon", json={"gravity_m_s2": g}).json()
        assert j["status"] == "not_simulated" and j["run"] is None
    assert client.post("/api/sim/run?case=moon", json={"gravity_m_s2": -1}).status_code == 400
    assert client.post("/api/sim/run?case=moon", json={"gravity_m_s2": "x"}).status_code == 400
    assert client.post("/api/sim/run?case=moon", json={"dm_hatch": "open"}).status_code == 400


def test_moon_nearest_and_sweep(moon_dir, client):
    j = client.get("/api/sim/nearest?case=moon&gravity_m_s2=1.62").json()
    assert j["match"] == "exact" and j["run"]["id"] == "moon_baseline"
    j = client.get("/api/sim/nearest?case=moon&gravity_m_s2=9.81&ext_agent=CO2").json()
    assert j["match"] == "nearest" and j["run"]["id"] == "moon_baseline"
    assert [d["factor"] for d in j["differences"]] == ["gravity_m_s2"]
    assert client.get("/api/sim/nearest?case=moon&bogus=1").status_code == 400
    sw = client.post("/api/sim/sweep?case=moon", json={"factors": {"gravity_m_s2": [1.62, 0, 9.81]}}).json()
    assert [r["id"] for r in sw["rows"]] == ["moon_baseline"] and sw["missing_count"] == 2
    # Mir keeps rejecting the moon factor
    assert client.get("/api/sim/nearest?gravity_m_s2=1.62").status_code == 400
    assert client.post("/api/sim/run", json={"gravity_m_s2": 1.62}).status_code == 400


def test_moon_missing_bundle_never_falls_back_to_mir(tmp_path, monkeypatch, client):
    monkeypatch.setenv("WILLOWISP_SIM_DIR_MOON", str(tmp_path / "nothing"))
    r = client.get("/api/sim/library?case=moon")
    assert r.status_code == 200 and r.json()["runs"] == [] and "x-sim-mock" not in r.headers
    assert client.get("/api/sim/run/ext360_P5?case=moon").status_code == 404
    assert client.post("/api/sim/run?case=moon", json={"gravity_m_s2": 1.62}).json()["status"] == "not_simulated"
    assert client.get("/mir/viewer/?case=moon").status_code == 404
    assert client.get("/mir/viewer/flow/index.json?case=moon").status_code == 404
    assert client.get("/mir/fields/meta.json?case=moon").status_code == 404
    assert client.get("/mir/solve/moon_baseline.json?case=moon").status_code == 404
    assert client.get("/api/sim/viewer?case=moon").json() == {"built": False, "scenarios": []}


def test_moon_files_and_viewer(moon_dir, client):
    assert client.get("/mir/fields/meta.json?case=moon").status_code == 200
    assert client.get("/mir/fields/moon_baseline.bin?case=moon").content == b"\0\0"
    assert client.get("/mir/fields/meta.json").status_code in (200, 404)   # Mir bundle, never the moon one
    assert client.get("/mir/solve/moon_baseline.json?case=moon").status_code == 200
    assert client.get("/mir/solve/moon_baseline.json").status_code == 404
    v = client.get("/mir/viewer/?case=moon")
    assert v.status_code == 200 and "MOONVIEWER" in v.text
    assert client.get("/mir/viewer/flow/index.json?case=moon").json() == {"moon_baseline": {"frames": 1}}
    assert client.get("/api/sim/viewer?case=moon").json() == {"built": True, "scenarios": ["moon_baseline"]}
    assert client.get("/mir/viewer/detail/soyuz_dm.json?case=moon").status_code == 404
    r = client.get("/mir/viewer?case=moon&embed=1", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mir/viewer/?case=moon&embed=1"


def test_moon_only_routes_say_not_available(moon_dir, client):
    r = client.post("/api/sim/recommend?case=moon", json={"fast": True})
    assert r.status_code == 404 and r.json()["detail"] == sim_routes.MOON_NA
    r = client.get("/mir/flyin.glb?case=moon")
    assert r.status_code == 404 and r.json()["detail"] == sim_routes.MOON_NA
    # the moon fly-in is its viewer page in fly-in mode (when the bundle has a viewer), else straight on to next
    r = client.get("/mir/flyin?case=moon&next=/mir/main%3Fcase%3Dmoon", follow_redirects=False)
    loc = r.headers["location"]
    assert r.status_code == 307
    if (moon_dir / "viewer" / "index.html").is_file():
        assert loc.startswith("/mir/viewer/?case=moon&") and "flyin=1" in loc and "next=%2Fmir%2Fmain%3Fcase%3Dmoon" in loc
    else:
        assert loc == "/mir/main?case=moon"


def test_main_page_same_for_both_cases(client):
    if not sim_routes.MAIN_HTML.is_file():
        pytest.skip("no mir_main.html")
    a = client.get("/mir/main", follow_redirects=False)
    b = client.get("/mir/main?case=moon", follow_redirects=False)
    assert a.status_code == b.status_code == 200 and a.content == b.content


def test_caches_do_not_mix(moon_dir, client):
    mir = client.get("/api/sim/library").json()
    moon = client.get("/api/sim/library?case=moon").json()
    again = client.get("/api/sim/library").json()
    assert [r["id"] for r in moon["runs"]] == ["moon_baseline"]
    assert "moon_baseline" not in [r["id"] for r in mir["runs"]]
    assert mir == again


def test_standalone_app_has_middleware(moon_dir):
    c = TestClient(sim_routes.make_app())
    assert [r["id"] for r in c.get("/api/sim/library?case=moon").json()["runs"]] == ["moon_baseline"]
