"""The committed sample bundle: a fresh clone with no WILLOWISP_SIM_DIR and no data/sim serves real runs: P5 and the
demo answer's candidate runs (C1-C4 and C1 modified, runs/demo_cache, added by export.py --extra)."""
import json

RUNS = ["ext360_P5", "ext360_C2_CO2q3", "ext360_C3_N2q4", "ext360_C4_Heq3", "ext360_C1mod_N2q15", "ext360_C1_CO2q5",
        "ext360_FS_CO2q20", "ext360_FS_CO2q40", "ext360_FS_CO2q80", "ext360_FS_CO2q160"]

from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag import sim_routes


def _client(monkeypatch, tmp_path):
    monkeypatch.delenv("WILLOWISP_SIM_DIR", raising=False)
    monkeypatch.delenv("WILLOWISP_FLYIN", raising=False)
    monkeypatch.setattr(sim_routes, "ROOT", tmp_path)                       # no data/sim here
    monkeypatch.setattr(sim_routes, "DEFAULT_FLYIN", tmp_path / "none.html")
    app = FastAPI()
    app.include_router(sim_routes.router)
    return TestClient(app)


def test_sample_bundle_is_complete():
    d = sim_routes.SAMPLE_BUNDLE
    idx = json.loads((d / "index.json").read_text())
    assert [r["id"] for r in idx["runs"]] == RUNS and all(r["status"] == "done" for r in idx["runs"])
    for rel in ("fields/meta.json", "viewer/index.html", "viewer/flow/index.json", "viewer/flow/flow_ext360_P5.b64.txt", "flyin.html"):
        assert (d / rel).is_file(), rel
    meta = json.loads((d / "fields" / "meta.json").read_text())
    for rid in RUNS:
        for rel in (f"fields/{rid}.bin", f"fields/{rid}.series.json", f"fields/{rid}.v.bin", f"solve/{rid}.json"):
            assert (d / rel).is_file(), rel
        assert rid in meta["runs"] and rid in meta["geo"] and (d / "fields" / f"{rid}.bin").stat().st_size == meta["layout"]["bytes_per_run"]


def test_demo_runs_are_free_points_that_are_not_seeded():
    idx = json.loads((sim_routes.SAMPLE_BUNDLE / "index.json").read_text())
    by = {r["id"]: r for r in idx["runs"]}
    assert "seed" not in by["ext360_P5"] and by["ext360_P5"]["params"]["ext"]["position"] == "P5"
    want = {"ext360_C1_CO2q5": ("CO2", 5, [2.7, -1.5, -0.1], "+y"), "ext360_C1mod_N2q15": ("N2", 15, [2.7, -1.5, -0.1], "+y"),
            "ext360_C2_CO2q3": ("CO2", 3, [2.7, 0.5, 0.9], "-z"), "ext360_C3_N2q4": ("N2", 4, [3.9, 0.3, -0.7], "+z"),
            "ext360_C4_Heq3": ("He", 3, [1.3, -1.3, 0.1], "+y")}
    for rid, (agent, flow, xyz, aim) in want.items():
        r = by[rid]
        x = r["params"]["ext"]
        assert r["seed"] is False and x["position"] == "pt" and (x["agent"], x["flow_l_s"], x["xyz"], x["aim"]) == (agent, flow, xyz, aim)
        assert x["start_s"] == 60 and x["duration_s"] == 300 and r["metrics"]["completed"] is True


def test_fresh_clone_falls_back_to_sample(monkeypatch, tmp_path):
    assert sim_routes.bundle_dir() is not None
    c = _client(monkeypatch, tmp_path)
    assert sim_routes.bundle_dir() == sim_routes.SAMPLE_BUNDLE
    lib = c.get("/api/sim/library").json()
    assert lib["mock"] is False and [r["id"] for r in lib["runs"]] == RUNS
    assert c.get("/mir/flyin").status_code == 200


def test_local_data_sim_wins_over_sample(monkeypatch, tmp_path):
    local = tmp_path / "data" / "sim"
    local.mkdir(parents=True)
    (local / "index.json").write_text("{}")
    _client(monkeypatch, tmp_path)
    assert sim_routes.bundle_dir() == local
