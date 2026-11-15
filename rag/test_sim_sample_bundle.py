"""The committed sample bundle: a fresh clone with no WILLOWISP_SIM_DIR and no data/sim serves one real run (P5)."""
import json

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
    assert [r["id"] for r in idx["runs"]] == ["ext360_P5"]
    for rel in ("fields/meta.json", "fields/ext360_P5.bin", "fields/ext360_P5.series.json",
                "fields/ext360_P5.v.bin", "solve/ext360_P5.json", "viewer/index.html",
                "viewer/flow/index.json", "viewer/flow/flow_ext360_P5.b64.txt", "flyin.html"):
        assert (d / rel).is_file(), rel


def test_fresh_clone_falls_back_to_sample(monkeypatch, tmp_path):
    assert sim_routes.bundle_dir() is not None
    c = _client(monkeypatch, tmp_path)
    assert sim_routes.bundle_dir() == sim_routes.SAMPLE_BUNDLE
    lib = c.get("/api/sim/library").json()
    assert lib["mock"] is False and [r["id"] for r in lib["runs"]] == ["ext360_P5"]
    assert c.get("/mir/flyin").status_code == 200


def test_local_data_sim_wins_over_sample(monkeypatch, tmp_path):
    local = tmp_path / "data" / "sim"
    local.mkdir(parents=True)
    (local / "index.json").write_text("{}")
    _client(monkeypatch, tmp_path)
    assert sim_routes.bundle_dir() == local
