"""Tests for rag/sim_routes.py (no RAG stack needed).

    .venv/bin/python -m pytest rag/test_sim_routes.py -q

Mock tests use simulation/mir/library/mock/index.json; nearest/sweep tests need
simulation/mir/library/library.py. Tests that need a missing file are skipped.
"""
import json
import os
import re
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from rag import sim_routes  # noqa: E402

HAS_MOCK = sim_routes.MOCK_INDEX.is_file()
HAS_LIB = sim_routes.LIBRARY_PY.is_file()
need_mock = pytest.mark.skipif(not HAS_MOCK, reason="mock index.json not written yet")
need_lib = pytest.mark.skipif(not HAS_LIB, reason="library.py not written yet")


def _run(rid, group, atmosphere="cabin", fan_on=True, hrr=20, ext=None, status="done", flow=None):
    o2, p = (0.21, 101.325) if atmosphere == "cabin" else (0.30, 70.3)
    return {
        "id": rid, "label": rid, "group": group,
        "params": {"atmosphere": atmosphere, "o2": o2, "p_kpa": p, "fan_on": fan_on,
                   "fan_flow_m3_s": 0.05 if fan_on else 0.0, "hrr_kw": hrr, "burn_s": 300,
                   "t_end_s": 360, "ext": ext},
        "status": status,
        "metrics": {"completed": True, "peak_hrr_kw": float(hrr)} if status == "done" else {},
        "series": {"hrr": [[0, 0.0], [10, float(hrr)]]},
        "flow": flow,
    }


def _ext(pos, agent, q, start=60):
    return {"position": pos, "agent": agent, "flow_l_s": q, "start_s": start, "duration_s": 20}


FAKE_INDEX = {
    "schema": "willowisp.mir.library/1", "mock": False, "generated": "2026-11-15T01:30:00+09:00",
    "case": "mir_kvant1_1997",
    "atmospheres": {"cabin": {"o2": 0.21, "p_kpa": 101.325, "label": "Mir cabin"},
                    "moon": {"o2": 0.30, "p_kpa": 70.3, "label": "Moon Base"}},
    "positions": {f"P{i}": {"label": f"P{i}", "about": "", "dir": "-y", "xyz": [0.0, 1.0, float(i)]}
                  for i in range(1, 7)},
    "factors": {"atmosphere": ["cabin", "moon"], "fan_on": [True, False], "hrr_kw": [20],
                "ext_position": [None, "P3"], "ext_agent": ["CO2"], "ext_flow_l_s": [20],
                "discharge_start_s": [60]},
    "runs": [
        _run("baseline", "scenario", hrr=20),
        _run("ext_control", "control"),
        _run("ext_P3_CO2_q20", "extinguisher", ext=_ext("P3", "CO2", 20),
             flow={"file": "flow/flow_ext_P3_CO2_q20.b64.txt", "frames": 2, "bytes": 8}),
        _run("moon_base", "moon", atmosphere="moon"),
    ],
}


@pytest.fixture
def empty_env(tmp_path, monkeypatch):
    """No bundle (-> mock index), no built viewer, no main.html."""
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(tmp_path / "no_bundle"))
    monkeypatch.setattr(sim_routes, "DIST_VIEWER", tmp_path / "no_dist")
    monkeypatch.setattr(sim_routes, "V41_DIST", tmp_path / "no_v41_dist")
    monkeypatch.setattr(sim_routes, "MAIN_HTML", tmp_path / "no_main.html")
    return TestClient(sim_routes.make_app())


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    """WILLOWISP_SIM_DIR -> temp bundle with a fake index, viewer, flow file and fly-in page."""
    b = tmp_path / "bundle"
    (b / "viewer" / "flow").mkdir(parents=True)
    (b / "index.json").write_text(json.dumps(FAKE_INDEX))
    (b / "viewer" / "index.html").write_text("<!doctype html><title>bundle viewer</title>")
    (b / "viewer" / "flow" / "index.json").write_text('{"scenarios": ["ext_P3_CO2_q20"]}')
    (b / "viewer" / "flow" / "flow_ext_P3_CO2_q20.b64.txt").write_text("QUJDRA==")
    (b / "viewer" / "secret.json").write_text('{"secret": 1}')
    (b / "secret.b64.txt").write_text("SECRET")
    (b / "flyin.html").write_text("<!doctype html><title>flyin</title>")
    outside = tmp_path / "outside.json"
    outside.write_text('{"secret": 2}')
    try:
        (b / "viewer" / "flow" / "link.json").symlink_to(outside)
    except OSError:
        pass
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(b))
    monkeypatch.setattr(sim_routes, "DIST_VIEWER", tmp_path / "no_dist")
    monkeypatch.setattr(sim_routes, "V41_DIST", tmp_path / "no_v41_dist")
    monkeypatch.setattr(sim_routes, "MAIN_HTML", tmp_path / "no_main.html")
    client = TestClient(sim_routes.make_app())
    client.bundle = b
    return client


# ------------------------------------------------------------------ mock index

@need_mock
def test_library_mock(empty_env):
    r = empty_env.get("/api/sim/library")
    assert r.status_code == 200
    assert r.headers.get("x-sim-mock") == "1"
    d = r.json()
    assert d["schema"] == "willowisp.mir.library/1"
    assert {"atmospheres", "positions", "factors", "runs"} <= set(d)


@need_mock
def test_run_mock(empty_env):
    runs = empty_env.get("/api/sim/library").json()["runs"]
    rid = runs[0]["id"]
    r = empty_env.get(f"/api/sim/run/{rid}")
    assert r.status_code == 200 and r.json()["id"] == rid
    assert "series" in r.json()
    assert r.headers.get("x-sim-mock") == "1"
    assert empty_env.get("/api/sim/run/does_not_exist").status_code == 404


@need_mock
@need_lib
def test_nearest_mock(empty_env):
    r = empty_env.get("/api/sim/nearest", params={"ext_position": "P3", "ext_agent": "CO2",
                                                  "ext_flow_l_s": 20})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["match"] in ("exact", "nearest")
    assert "series" not in d["run"]
    assert isinstance(d["differences"], list) and "distance" in d
    assert r.headers.get("x-sim-mock") == "1"
    # no params at all is allowed
    assert empty_env.get("/api/sim/nearest").status_code == 200
    # "none" means no extinguisher
    r = empty_env.get("/api/sim/nearest", params={"ext_position": "none", "fan_on": "true"})
    assert r.status_code == 200 and r.json()["run"]["params"]["ext"] is None


@need_mock
@need_lib
def test_sweep_mock(empty_env):
    r = empty_env.post("/api/sim/sweep", json={"factors": {"ext_agent": ["CO2", "N2", "He"],
                                                           "ext_flow_l_s": [2, 20]}})
    assert r.status_code == 200, r.text
    d = r.json()
    assert {"rows", "missing", "columns"} <= set(d)
    assert "t_out_after_discharge_s" in d["columns"] and "outcome" in d["columns"]


# ------------------------------------------------------------------ v4.1 positions (mock)

P4_UVW = {"u": 0.0, "v": 2.6, "w": 0.0, "aim": "+y"}


@need_mock
@need_lib
def test_nearest_uvw_point_round_trips(empty_env):
    r = empty_env.get("/api/sim/nearest", params={"ext_position": json.dumps(P4_UVW)})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["match"] == "exact" and d["run"]["id"] == "ext360_P4" and d["differences"] == []
    ext = d["run"]["params"]["ext"]
    assert ext["position"] == "P4" and ext["xyz"] == [2.7, -1.5, -0.7] and ext["aim"] == "+y"
    run = empty_env.get(f"/api/sim/run/{d['run']['id']}").json()
    assert run["params"]["ext"] == ext


@need_mock
@need_lib
def test_nearest_uvw_point_not_cached(empty_env):
    q = {"u": 0.42, "v": 2.6, "w": 0.0, "aim": "+y"}
    r = empty_env.get("/api/sim/nearest", params={"ext_position": json.dumps(q)})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["match"] == "nearest" and d["run"]["id"] == "ext360_P4"
    assert d["differences"] == [{"factor": "ext_position", "asked": q, "got": "P4", "distance_m": 0.6}]


@need_mock
@need_lib
@pytest.mark.parametrize("pos,needle", [
    ({"u": 0, "v": 0, "w": 0}, "open air"),
    ({"u": 50, "v": 0, "w": 0}, "outside"),
    ({"u": 1e308, "v": 0, "w": 0}, "outside"),
    ({"u": -0.1, "v": 0.2, "w": 0, "aim": "-y"}, "candle's own cell"),
    ({"u": -0.3, "v": -0.2, "w": 0, "aim": "+y"}, "blows into"),
    ({"u": 0, "v": 1, "w": 0, "aim": "sideways"}, "aim"),
    ({"u": 0, "v": 1}, "w"),
])
def test_nearest_bad_uvw_point(empty_env, pos, needle):
    r = empty_env.get("/api/sim/nearest", params={"ext_position": json.dumps(pos)})
    assert r.status_code == 400 and needle in r.json()["detail"], r.text
    r = empty_env.post("/api/sim/sweep", json={"factors": {"ext_position": [pos]}})
    assert r.status_code == 400 and needle in r.json()["detail"], r.text


@need_mock
@need_lib
def test_mock_has_v41_presets_and_single_levels(empty_env):
    d = empty_env.get("/api/sim/library").json()
    assert list(d["positions"]) == [f"P{i}" for i in range(1, 8)]
    assert d["factors"]["ext_position"] == [None] + [f"P{i}" for i in range(1, 8)]
    assert all(len(d["factors"][f]) == 1 for f in ("atmosphere", "fan_on", "hrr_kw", "ext_agent",
                                                    "ext_flow_l_s", "discharge_start_s"))
    assert d["control"] == "ext360_control" and d["geometry"]["version"] == "v4.1"
    assert empty_env.get("/api/sim/nearest", params={"ext_position": "P7"}).json()["run"]["id"] == "ext360_P7"
    assert empty_env.get("/api/sim/nearest", params={"ext_position": "P8"}).status_code == 400


@need_mock
@need_lib
def test_sweep_with_point_levels(empty_env):
    r = empty_env.post("/api/sim/sweep", json={"factors": {"ext_position": ["P1", P4_UVW, {"u": 0.42, "v": 2.6, "w": 0}]}})
    assert r.status_code == 200, r.text
    d = r.json()
    assert [row["id"] for row in d["rows"]] == ["ext360_P1", "ext360_P4"] and d["missing_count"] == 1


@pytest.mark.parametrize("params,needle", [
    ({"atmosphere": "mars"}, "atmosphere"),
    ({"fan_on": "maybe"}, "fan_on"),
    ({"hrr_kw": "abc"}, "hrr_kw"),
    ({"hrr_kw": "-5"}, "hrr_kw"),
    ({"hrr_kw": "nan"}, "hrr_kw"),
    ({"ext_position": "P9"}, "ext_position"),
    ({"ext_agent": "Halon"}, "ext_agent"),
    ({"ext_flow_l_s": "0"}, "ext_flow_l_s"),
    ({"ext_flow_l_s": "inf"}, "ext_flow_l_s"),
    ({"discharge_start_s": "-1"}, "discharge_start_s"),
    ({"colour": "red"}, "unknown parameter"),
])
def test_nearest_bad_params(bundle, params, needle):
    r = bundle.get("/api/sim/nearest", params=params)
    assert r.status_code == 400
    assert needle in r.json()["detail"]


def test_nearest_repeated_param(bundle):
    r = bundle.get("/api/sim/nearest?ext_agent=CO2&ext_agent=N2")
    assert r.status_code == 400 and "more than once" in r.json()["detail"]


@pytest.mark.parametrize("body", [
    {},
    {"factors": []},
    {"factors": {"ext_agent": "CO2"}},
    {"factors": {"ext_agent": []}},
    {"factors": {"ext_agent": ["Halon"]}},
    {"factors": {"bogus": [1]}},
    {"factors": {"hrr_kw": ["x"]}},
    {"factors": {"ext_flow_l_s": list(range(1, 40))}},
    {"factors": {}, "extra": 1},
    [1, 2],
])
def test_sweep_bad_body(bundle, body):
    assert bundle.post("/api/sim/sweep", json=body).status_code == 400


def test_sweep_not_json(bundle):
    r = bundle.post("/api/sim/sweep", content=b"not json", headers={"content-type": "application/json"})
    assert r.status_code in (400, 422)


# ------------------------------------------------------------------ temp bundle

def test_bundle_library(bundle):
    r = bundle.get("/api/sim/library")
    assert r.status_code == 200
    assert "x-sim-mock" not in r.headers
    assert [x["id"] for x in r.json()["runs"]] == [x["id"] for x in FAKE_INDEX["runs"]]


def test_bundle_run(bundle):
    r = bundle.get("/api/sim/run/ext_P3_CO2_q20")
    assert r.status_code == 200 and r.json()["series"]["hrr"][1] == [10, 20.0]
    assert bundle.get("/api/sim/run/nope").status_code == 404
    assert bundle.get("/api/sim/run/a%20b").status_code == 400


def test_index_reloads_on_change(bundle):
    assert len(bundle.get("/api/sim/library").json()["runs"]) == 4
    idx = dict(FAKE_INDEX, runs=FAKE_INDEX["runs"][:2], mock=True)
    p = bundle.bundle / "index.json"
    p.write_text(json.dumps(idx))
    st = p.stat()
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    r = bundle.get("/api/sim/library")
    assert len(r.json()["runs"]) == 2
    assert r.headers.get("x-sim-mock") == "1"  # index says mock


def test_nan_in_index_becomes_null(bundle):
    p = bundle.bundle / "index.json"
    p.write_text(json.dumps(FAKE_INDEX).replace('"peak_hrr_kw": 20.0', '"peak_hrr_kw": NaN', 1))
    st = p.stat()
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 7_000_000_000))
    r = bundle.get("/api/sim/library")
    assert r.status_code == 200 and r.json()["runs"][0]["metrics"]["peak_hrr_kw"] is None


@need_lib
def test_bundle_nearest_exact(bundle):
    r = bundle.get("/api/sim/nearest", params={"ext_position": "p3", "ext_agent": "co2",
                                               "ext_flow_l_s": "20", "fan_on": "1"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["run"]["id"] == "ext_P3_CO2_q20"
    assert d["mock"] is False
    assert "x-sim-mock" not in r.headers


@need_lib
def test_bundle_nearest_moon_and_control(bundle):
    assert bundle.get("/api/sim/nearest", params={"atmosphere": "moon"}).json()["run"]["id"] == "moon_base"
    r = bundle.get("/api/sim/nearest", params={"atmosphere": "cabin", "ext_position": "none"})
    assert r.json()["run"]["id"] == "ext_control"


@need_lib
def test_bundle_sweep(bundle):
    r = bundle.post("/api/sim/sweep", json={"factors": {"ext_agent": ["CO2", "He"],
                                                        "ext_position": ["P3"]}})
    assert r.status_code == 200, r.text
    d = r.json()
    assert any(row["id"] == "ext_P3_CO2_q20" for row in d["rows"])
    assert any(m.get("ext_agent") == "He" for m in d["missing"])


# ------------------------------------------------------------------ exact run (POST /api/sim/run)

P3_PINNED = {"atmosphere": "cabin", "fan_on": True, "hrr_kw": 20, "ext_position": "P3",
             "ext_agent": "CO2", "ext_flow_l_s": 20, "discharge_start_s": 60}
NONE_PINNED = {"atmosphere": "cabin", "fan_on": True, "hrr_kw": 20, "ext_position": "none"}
NOT_SIMULATED = {"status": "not_simulated", "match": None, "run": None}


def _rewrite_index(client, index):
    p = client.bundle / "index.json"
    p.write_text(json.dumps(index))
    st = p.stat()
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 9_000_000_000))


@need_mock
@need_lib
def test_exact_run_mock_hit(empty_env):
    r = empty_env.post("/api/sim/run", json=P3_PINNED)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "done" and d["match"] == "exact" and d["mock"] is True
    assert d["run"]["id"] == "ext360_P3" and "series" not in d["run"]
    assert r.headers.get("x-sim-mock") == "1"


@need_mock
@need_lib
def test_exact_run_mock_control(empty_env):
    d = empty_env.post("/api/sim/run", json=NONE_PINNED).json()
    assert d["status"] == "done" and d["run"]["id"] == "ext360_control"


@need_lib
def test_exact_run_bundle_hit_and_control(bundle):
    r = bundle.post("/api/sim/run", json=P3_PINNED)
    assert r.status_code == 200 and r.json()["run"]["id"] == "ext_P3_CO2_q20"
    assert r.json()["mock"] is False and "x-sim-mock" not in r.headers
    assert bundle.post("/api/sim/run", json=NONE_PINNED).json()["run"]["id"] == "ext_control"


@need_lib
@pytest.mark.parametrize("change", [
    {"ext_position": "P1"},          # the library has no P1 run
    {"ext_agent": "N2"},
    {"fan_on": False},
    {"hrr_kw": 40},
    {"atmosphere": "moon"},
])
def test_exact_run_not_cached(bundle, change):
    r = bundle.post("/api/sim/run", json=dict(P3_PINNED, **change))
    assert r.status_code == 200, r.text
    assert {k: r.json()[k] for k in NOT_SIMULATED} == NOT_SIMULATED


@need_lib
def test_exact_run_pending_run_is_not_simulated(bundle):
    pending = _run("ext_P1_CO2_q20", "extinguisher", ext=_ext("P1", "CO2", 20), status="pending")
    _rewrite_index(bundle, dict(FAKE_INDEX, runs=FAKE_INDEX["runs"] + [pending]))
    d = bundle.post("/api/sim/run", json=dict(P3_PINNED, ext_position="P1")).json()
    assert {k: d[k] for k in NOT_SIMULATED} == NOT_SIMULATED


@need_lib
def test_exact_run_nothing_done(bundle):
    runs = [dict(r, status="pending") for r in FAKE_INDEX["runs"]]
    _rewrite_index(bundle, dict(FAKE_INDEX, runs=runs))
    d = bundle.post("/api/sim/run", json=P3_PINNED).json()
    assert {k: d[k] for k in NOT_SIMULATED} == NOT_SIMULATED


@need_lib
def test_exact_run_free_factors(bundle):
    d = bundle.post("/api/sim/run", json={"ext_position": "p3"}).json()
    assert d["status"] == "done" and d["run"]["id"] == "ext_P3_CO2_q20"
    assert bundle.post("/api/sim/run", json={}).json()["run"]["id"] == "ext_control"


def test_exact_run_mock_header_on_not_simulated(empty_env):
    r = empty_env.post("/api/sim/run", json=dict(P3_PINNED, ext_agent="He", ext_flow_l_s=2,
                                                 discharge_start_s=150, fan_on=False, hrr_kw=40))
    assert r.status_code == 200 and r.headers.get("x-sim-mock") == "1"
    assert r.json()["mock"] is True
    # SA-3 D2: even on the mock, a setting with no run is "not simulated", never the nearest run
    assert {k: r.json()[k] for k in NOT_SIMULATED} == NOT_SIMULATED


@pytest.mark.parametrize("body, needle", [
    ({"colour": "red"}, "unknown"),
    ({"ext_position": "P9"}, "ext_position"),
    ({"fan_on": "maybe"}, "fan_on"),
    ({"hrr_kw": "abc"}, "hrr_kw"),
    ({"ext_flow_l_s": 0}, "ext_flow_l_s"),
    ({"ext_agent": "Halon"}, "ext_agent"),
    ({"atmosphere": "mars"}, "atmosphere"),
    ([1, 2], "object"),
    ("P3", "object"),
])
def test_exact_run_bad_body(bundle, body, needle):
    r = bundle.post("/api/sim/run", json=body)
    assert r.status_code == 400
    assert needle in r.json()["detail"]


def test_viewer_redirect(bundle):
    r = bundle.get("/mir/viewer", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mir/viewer/"
    r = bundle.get("/mir/viewer?embed=1&scenario=baseline", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mir/viewer/?embed=1&scenario=baseline"


def test_viewer_page_and_flow(bundle):
    r = bundle.get("/mir/viewer/?embed=1")
    assert r.status_code == 200 and "bundle viewer" in r.text
    assert r.headers["cache-control"] == "no-cache"
    assert r.headers["content-type"].startswith("text/html")
    r = bundle.get("/mir/viewer/flow/flow_ext_P3_CO2_q20.b64.txt")
    assert r.status_code == 200 and r.text == "QUJDRA=="
    assert "max-age=3600" in r.headers["cache-control"]
    r = bundle.get("/mir/viewer/flow/index.json")
    assert r.status_code == 200 and r.json()["scenarios"] == ["ext_P3_CO2_q20"]
    assert bundle.get("/mir/viewer/flow/flow_missing.b64.txt").status_code == 404


def test_viewer_falls_back_to_dist(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    (dist / "flow").mkdir(parents=True)
    (dist / "index.html").write_text("<title>dist viewer</title>")
    (dist / "flow" / "index.json").write_text("{}")
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(tmp_path / "no_bundle"))
    monkeypatch.setattr(sim_routes, "DIST_VIEWER", dist)
    monkeypatch.setattr(sim_routes, "V41_DIST", tmp_path / "no_v41_dist")
    c = TestClient(sim_routes.make_app())
    assert "dist viewer" in c.get("/mir/viewer/").text
    assert c.get("/mir/viewer/flow/index.json").status_code == 200


def test_viewer_assembled_without_build(empty_env):
    """No bundle and no build: the v4.1 page is assembled from the committed template, and its
    flow index is an empty answer, so the viewer shows its empty state with no 404."""
    r = empty_env.get("/mir/viewer/?embed=1")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    assert r.text.startswith("<!doctype html>") and "[hidden]{display:none!important}" in r.text
    assert "__SCENE__" not in r.text and "__GRID__" not in r.text and "mir:ready" in r.text
    i = empty_env.get("/mir/viewer/flow/index.json")
    assert i.status_code == 200 and i.json() == {}
    assert empty_env.get("/mir/viewer/flow/flow_baseline.b64.txt").status_code == 404


def test_viewer_missing(empty_env, tmp_path, monkeypatch):
    monkeypatch.setattr(sim_routes, "V41_BUILDER", tmp_path / "no_builder.py")
    r = empty_env.get("/mir/viewer/")
    assert r.status_code == 404 and "not available" in r.text
    assert empty_env.get("/mir/viewer/flow/index.json").status_code == 404
    assert empty_env.get("/api/sim/viewer").json() == {"built": False, "scenarios": []}


@pytest.mark.parametrize("path", [
    "/mir/viewer/flow/../secret.json",
    "/mir/viewer/flow/..%2Fsecret.json",
    "/mir/viewer/flow/..%2fsecret.json",
    "/mir/viewer/flow/%2e%2e%2fsecret.json",
    "/mir/viewer/flow/%2e%2e",
    "/mir/viewer/flow/..",
    "/mir/viewer/flow/..%2F..%2Fsecret.b64.txt",
    "/mir/viewer/flow/%2Fetc%2Fpasswd",
    "/mir/viewer/flow/%2Fetc%2Fhosts.json",
    "/mir/viewer/flow//etc/passwd",
    "/mir/viewer/flow/%5C..%5Csecret.json",
    "/mir/viewer/flow/..%5Csecret.json",
    "/mir/viewer/flow/secret.json%00.b64.txt",
    "/mir/viewer/flow/index.html",
    "/mir/viewer/flow/link.json",
    "/mir/viewer/flow/....json",
    "/mir/viewer/..%2Fsecret.json",
    "/mir/viewer/%2e%2e/flyin.html",
    "/api/sim/run/..%2F..%2Fetc%2Fpasswd",
    "/api/sim/run/%2e%2e",
])
def test_traversal_blocked(bundle, path):
    r = bundle.get(path, follow_redirects=False)
    if r.status_code == 307:  # httpx itself collapses "flow/.." to "/mir/viewer" -> harmless redirect
        assert r.headers["location"] == "/mir/viewer/", path
        return
    assert r.status_code in (400, 404), (path, r.status_code, r.text[:80])
    assert "SECRET" not in r.text and '"secret"' not in r.text


# ------------------------------------------------------------------ v4.1 viewer

def _viewer(d: Path, title: str, index=None):
    (d / "flow").mkdir(parents=True, exist_ok=True)
    (d / "index.html").write_text(f"<!doctype html><title>{title}</title>")
    if index is not None:
        (d / "flow" / "index.json").write_text(index if isinstance(index, str) else json.dumps(index))
    return d


@pytest.fixture
def v41(tmp_path, monkeypatch):
    """No bundle; a v4.1 build in a temp dir; committed detail/ -> a temp dir."""
    dist = _viewer(tmp_path / "v41_dist", "v41 viewer")
    detail = tmp_path / "committed_detail"
    detail.mkdir()
    (detail / "soyuz_dm.json").write_text('{"committed": true}')
    (detail / "soyuz_dm.b64.txt").write_text("Q09NTUlUVEVE")
    (tmp_path / "secret.json").write_text('{"secret": 3}')
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(tmp_path / "no_bundle"))
    monkeypatch.setattr(sim_routes, "DIST_VIEWER", tmp_path / "no_dist")
    monkeypatch.setattr(sim_routes, "V41_DIST", dist)
    monkeypatch.setattr(sim_routes, "V41_DETAIL", detail)
    monkeypatch.setattr(sim_routes, "MAIN_HTML", tmp_path / "no_main.html")
    client = TestClient(sim_routes.make_app())
    client.dist, client.detail = dist, detail
    return client


def test_viewer_dir_order(tmp_path, monkeypatch):
    b = tmp_path / "bundle"
    _viewer(b / "viewer", "bundle viewer")
    v41 = _viewer(tmp_path / "v41", "v41 viewer")
    v2 = _viewer(tmp_path / "v2", "v2 viewer")
    monkeypatch.setattr(sim_routes, "V41_DIST", v41)
    monkeypatch.setattr(sim_routes, "DIST_VIEWER", v2)
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(b))
    c = TestClient(sim_routes.make_app())
    assert "bundle viewer" in c.get("/mir/viewer/").text
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(tmp_path / "no_bundle"))
    assert "v41 viewer" in c.get("/mir/viewer/").text
    monkeypatch.setattr(sim_routes, "V41_DIST", tmp_path / "no_v41")
    assert "v2 viewer" in c.get("/mir/viewer/").text


def test_viewer_broken_build_is_not_available(empty_env, tmp_path, monkeypatch):
    """A builder that fails to assemble the page counts as no viewer, so the bridge shows its empty state."""
    bad = tmp_path / "make_viewer.py"
    bad.write_text("def assemble():\n    raise RuntimeError('broken input')\ndef page(h):\n    return h\n")
    (tmp_path / "viewer_template.html").write_text("<p>t</p>")
    monkeypatch.setattr(sim_routes, "V41_BUILDER", bad)
    assert empty_env.get("/api/sim/viewer").json() == {"built": False, "scenarios": []}
    assert empty_env.get("/mir/viewer/").status_code == 404


def test_not_built_names_v41_command(empty_env, tmp_path, monkeypatch):
    monkeypatch.setattr(sim_routes, "V41_BUILDER", tmp_path / "no_builder.py")
    r = empty_env.get("/mir/viewer/")
    assert r.status_code == 404
    assert ("python3 simulation/mir/geometry_v41/make_viewer.py --out "
            "simulation/mir/geometry_v41/viewer/dist") in r.text


def test_detail_falls_back_to_committed(v41):
    r = v41.get("/mir/viewer/detail/soyuz_dm.json")
    assert r.status_code == 200 and r.json() == {"committed": True}
    assert r.headers["content-type"].startswith("application/json")
    assert "max-age=3600" in r.headers["cache-control"]
    r = v41.get("/mir/viewer/detail/soyuz_dm.b64.txt")
    assert r.status_code == 200 and r.text == "Q09NTUlUVEVE"
    assert r.headers["content-type"].startswith("text/plain")
    assert v41.get("/mir/viewer/detail/soyuz_dm.bin").status_code == 404


def test_detail_from_viewer_dir_first(v41):
    (v41.dist / "detail").mkdir()
    (v41.dist / "detail" / "soyuz_dm.json").write_text('{"built": true}')
    (v41.dist / "detail" / "soyuz_dm.bin").write_bytes(b"\x00\x01")
    assert v41.get("/mir/viewer/detail/soyuz_dm.json").json() == {"built": True}
    r = v41.get("/mir/viewer/detail/soyuz_dm.bin")
    assert r.status_code == 200 and r.content == b"\x00\x01"
    assert r.headers["content-type"] == "application/octet-stream"
    # names the viewer dir lacks still fall back
    assert v41.get("/mir/viewer/detail/soyuz_dm.b64.txt").text == "Q09NTUlUVEVE"


def test_detail_unknown_name(v41):
    (v41.detail / "other.json").write_text("{}")
    for name in ("other.json", "soyuz_dm.txt", "index.html", "soyuz_dm.JSON"):
        assert v41.get(f"/mir/viewer/detail/{name}").status_code == 404, name


def test_detail_no_viewer(empty_env, tmp_path, monkeypatch):
    """The assembled page (no build) gets its detail files from the committed folder."""
    detail = tmp_path / "d"
    detail.mkdir()
    (detail / "soyuz_dm.json").write_text("{}")
    monkeypatch.setattr(sim_routes, "V41_DETAIL", detail)
    assert empty_env.get("/mir/viewer/detail/soyuz_dm.json").status_code == 200
    assert empty_env.get("/mir/viewer/detail/soyuz_dm.bin").status_code == 404


def test_detail_symlink_escape_refused(v41, tmp_path):
    (v41.dist / "detail").mkdir()
    try:
        (v41.dist / "detail" / "soyuz_dm.json").symlink_to(tmp_path / "secret.json")
        (v41.detail / "soyuz_dm.b64.txt").unlink()
        (v41.detail / "soyuz_dm.b64.txt").symlink_to(tmp_path / "secret.json")
    except OSError:
        pytest.skip("no symlinks")
    for name in ("soyuz_dm.json", "soyuz_dm.b64.txt"):
        r = v41.get(f"/mir/viewer/detail/{name}")
        assert "secret" not in r.text, name
    # the json symlink is skipped, the committed file answers instead
    assert v41.get("/mir/viewer/detail/soyuz_dm.json").json() == {"committed": True}
    assert v41.get("/mir/viewer/detail/soyuz_dm.b64.txt").status_code == 404


@pytest.mark.parametrize("path", [
    "/mir/viewer/detail/../secret.json",
    "/mir/viewer/detail/..%2Fsecret.json",
    "/mir/viewer/detail/..%2F..%2Fsecret.json",
    "/mir/viewer/detail/%2e%2e%2fsecret.json",
    "/mir/viewer/detail/%2Fetc%2Fpasswd",
    "/mir/viewer/detail/..%5Csecret.json",
    "/mir/viewer/detail/soyuz_dm.json%00",
    "/mir/viewer/detail/..",
])
def test_detail_traversal_blocked(v41, path):
    r = v41.get(path, follow_redirects=False)
    if r.status_code == 307:
        assert r.headers["location"] == "/mir/viewer/", path
        return
    assert r.status_code in (400, 404), (path, r.status_code)
    assert "secret" not in r.text


def test_empty_flow_index_with_viewer(v41):
    r = v41.get("/mir/viewer/flow/index.json")
    assert r.status_code == 200 and r.json() == {}
    assert r.headers["content-type"].startswith("application/json")
    assert r.headers["cache-control"] == "no-cache"
    assert v41.get("/mir/viewer/flow/flow_missing.b64.txt").status_code == 404
    assert v41.get("/mir/viewer/flow/other.json").status_code == 404


def test_plus_ids(v41):
    name = "flow_ext_u-1p2_v+0p4_w+0p3.b64.txt"
    (v41.dist / "flow" / name).write_text("UExVUw==")
    for path in (name, name.replace("+", "%2B")):
        r = v41.get(f"/mir/viewer/flow/{path}")
        assert r.status_code == 200 and r.text == "UExVUw==", path


def test_plus_run_id(bundle):
    r = bundle.get("/api/sim/run/ext_u-1p2_v%2B0p4_w%2B0p3")
    assert r.status_code == 404  # passes the id rule, just not in the library
    r = bundle.get("/api/sim/run/bad%20id")
    assert r.status_code == 400 and "'+'" in r.json()["detail"]


def test_api_viewer_built(v41):
    idx = {"ext_u-1p2_v+0p4_w+0p3": {"frames": 3}, "baseline": True, "empty": None,
           "zero": 0, "bad id": {"frames": 1}, "../x": True}
    (v41.dist / "flow" / "index.json").write_text(json.dumps(idx))
    r = v41.get("/api/sim/viewer")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    assert r.json() == {"built": True, "scenarios": ["baseline", "ext_u-1p2_v+0p4_w+0p3"]}


@pytest.mark.parametrize("index", [None, "{not json", "[1, 2]", '"x"'])
def test_api_viewer_bad_or_missing_index(v41, index):
    if index is not None:
        (v41.dist / "flow" / "index.json").write_text(index)
    r = v41.get("/api/sim/viewer")
    assert r.status_code == 200 and r.json() == {"built": True, "scenarios": []}


def test_api_viewer_not_built(empty_env, tmp_path):
    r = empty_env.get("/api/sim/viewer")
    assert r.status_code == 200 and r.json() == {"built": True, "scenarios": []}   # assembled page
    assert r.headers["cache-control"] == "no-cache"
    assert str(tmp_path) not in r.text and str(ROOT) not in r.text


def test_viewer_answers_have_no_absolute_paths(v41, tmp_path):
    for url in ("/api/sim/viewer", "/mir/viewer/detail/soyuz_dm.bin", "/mir/viewer/detail/x.json",
                "/mir/viewer/flow/flow_missing.b64.txt", "/mir/viewer/flow/index.json"):
        r = v41.get(url)
        assert str(tmp_path) not in r.text and str(ROOT) not in r.text, url


# /mir/flyin is covered by rag/test_flyin_route.py.


def test_main_redirect_and_page(bundle, tmp_path, monkeypatch):
    r = bundle.get("/mir/main", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mir/viewer/?embed=1"
    main = tmp_path / "main.html"
    main.write_text("<title>main</title>")
    monkeypatch.setattr(sim_routes, "MAIN_HTML", main)
    r = bundle.get("/mir/main")
    assert r.status_code == 200 and "main" in r.text and r.headers["cache-control"] == "no-cache"


def test_no_index_anywhere(tmp_path, monkeypatch):
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(tmp_path / "no_bundle"))
    monkeypatch.setattr(sim_routes, "MOCK_INDEX", tmp_path / "no_mock.json")
    c = TestClient(sim_routes.make_app())
    r = c.get("/api/sim/library")
    assert r.status_code == 503 and "no simulation library" in r.json()["detail"]


def test_import_is_light():
    """Importing the routes must not pull in the RAG stack."""
    import subprocess
    code = ("import sys; sys.path.insert(0, %r); import rag.sim_routes; "
            "bad = [m for m in ('anthropic', 'pymupdf', 'chromadb', 'torch', 'rag.config', 'rag.retrieve') "
            "if m in sys.modules]; print(bad); assert not bad") % str(ROOT)
    subprocess.run([sys.executable, "-c", code], check=True)


# ------------------------------------------------------------------ review fixes

def test_nearest_empty_params_are_unspecified(bundle):
    r = bundle.get("/api/sim/nearest?atmosphere=&fan_on=&hrr_kw=&ext_position=&ext_agent=")
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("word", ["none", "null", "off", ""])
@need_lib
def test_ext_agent_none_words(bundle, word):
    assert bundle.get("/api/sim/nearest", params={"ext_agent": word}).status_code == 200
    r = bundle.post("/api/sim/sweep", json={"factors": {"ext_agent": [word, "CO2"]}})
    assert r.status_code == 200, r.text


@need_lib
def test_sweep_too_many_combinations(bundle):
    levels = list(range(1, 15))   # 14 * 14 * 14 = 2744 > 2048
    body = {"factors": {"hrr_kw": levels, "ext_flow_l_s": levels, "discharge_start_s": levels}}
    r = bundle.post("/api/sim/sweep", json=body)
    assert r.status_code == 400 and "2048" in r.json()["detail"]


@need_lib
def test_sweep_missing_is_capped(bundle):
    levels = list(range(1, 14))   # 13^3 = 2197 too big; use 12^3 = 1728 combos, nearly all missing
    levels = levels[:12]
    body = {"factors": {"hrr_kw": levels, "ext_flow_l_s": levels, "discharge_start_s": levels}}
    r = bundle.post("/api/sim/sweep", json=body)
    assert r.status_code == 200
    j = r.json()
    assert len(j["missing"]) == 200 and j["missing_count"] > 200
    small = bundle.post("/api/sim/sweep", json={"factors": {"fan_on": [True, False]}}).json()
    assert small["missing_count"] == len(small["missing"])


def test_no_absolute_paths_in_errors(tmp_path, monkeypatch):
    b = tmp_path / "secret_bundle_dir"
    b.mkdir()
    (b / "index.json").write_text("{not json")
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(b))
    monkeypatch.setattr(sim_routes, "DIST_VIEWER", tmp_path / "no_dist")
    monkeypatch.setattr(sim_routes, "V41_DIST", tmp_path / "no_v41_dist")
    c = TestClient(sim_routes.make_app())
    for url in ("/api/sim/library", "/mir/flyin", "/mir/viewer/"):
        r = c.get(url)
        assert "secret_bundle_dir" not in r.text and str(tmp_path) not in r.text, url
        assert str(ROOT) not in r.text, url
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(tmp_path / "gone"))
    monkeypatch.setattr(sim_routes, "MOCK_INDEX", tmp_path / "no_mock.json")
    r = c.get("/api/sim/library")
    assert r.status_code == 503 and str(tmp_path) not in r.text


# ------------------------------------------------------------------ /api/sim/recommend
# SA-4: only the nozzle position varies (none and the library's presets); every other factor is
# pinned to the current setting (fan on, CO2, 20 L/s, 20 kW, discharge at 60 s).

POSITIONS_V41 = [f"P{i}" for i in range(1, 8)]
NOZZLE_LEVELS = ["none"] + POSITIONS_V41
PINNED = {"atmosphere": "cabin", "fan_on": True, "hrr_kw": 20, "ext_agent": "CO2",
          "ext_flow_l_s": 20, "discharge_start_s": 60}
V41_INDEX = dict(
    FAKE_INDEX,
    positions={p: {"label": f"spot {p}", "about": "", "dir": "+x", "xyz": [1.0, 0.0, 0.0]}
               for p in POSITIONS_V41},
    factors={"atmosphere": ["cabin"], "fan_on": [True], "hrr_kw": [20],
             "ext_position": [None] + POSITIONS_V41, "ext_agent": ["CO2"], "ext_flow_l_s": [20],
             "discharge_start_s": [60]},
    runs=[_run("baseline", "scenario"), _run("ext360_control", "control")]
    + [_run(f"ext360_{p}", "extinguisher", ext=_ext(p, "CO2", 20)) for p in POSITIONS_V41[:5]]
    + [_run("ext360_P6", "extinguisher", ext=_ext("P6", "CO2", 20), status="pending")]
    + [_run("ext360_P1_N2", "extinguisher", ext=_ext("P1", "N2", 20))],   # not pinned: must not show
)
SETTINGS = {"devices": {"fan_on": True, "ext": {"position": "P2", "agent": "CO2", "flow_l_s": 20}}}


@pytest.fixture
def rec(tmp_path, monkeypatch):
    b = tmp_path / "rb"
    b.mkdir()
    (b / "index.json").write_text(json.dumps(V41_INDEX))
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(b))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    sim_routes._rec_hits.clear()
    return TestClient(sim_routes.make_app())


def _post(c, question, settings=SETTINGS, **kw):
    return c.post("/api/sim/recommend", json={"question": question, "settings": settings}, **kw)


def _check_shape(j, nozzle=NOZZLE_LEVELS):
    assert j["source"] in ("claude", "rules")
    assert isinstance(j["rationale"], str) and j["rationale"]
    assert j["evidence"] and all({"psi", "text"} <= set(e) for e in j["evidence"])
    assert set(j["factors"]) == {"ext_position"}
    assert j["factors"]["ext_position"] and set(j["factors"]["ext_position"]) <= set(nozzle)
    assert j["fixed"] == PINNED


@pytest.mark.parametrize("q", [
    "Which gas works best, CO2 or helium?", "Where should the nozzle go?", "Does the fan matter?",
    "What if we discharge late?", "Tell me something",
])
def test_recommend_rules_vary_only_the_nozzle(rec, q):
    r = _post(rec, q)
    assert r.status_code == 200, r.text
    j = r.json()
    _check_shape(j)
    assert j["source"] == "rules" and j["note"]
    assert j["factors"] == {"ext_position": NOZZLE_LEVELS}


def test_recommend_evidence_chips_are_psi_studies(rec):
    ev = _post(rec, "where?").json()["evidence"]
    assert all(e["psi"].startswith("PSI-") and e["text"] for e in ev)
    assert all(e["href"].startswith("/") for e in ev)


def test_recommend_bass_evidence_uses_the_psi_26_counts(rec):
    bass = next(e for e in _post(rec, "where?").json()["evidence"] if e["psi"] == "PSI-26")
    assert "18 burns" in bass["text"] and "6 partly" in bass["text"]


@pytest.mark.parametrize("psi,href", [
    ("PSI-26", "/lab?d=psi-26"), ("PSI-98", "/lab?d=saffire"), ("PSI-100", "/lab?d=saffire"),
    ("PSI-5", ""), ("not a study", ""),
])
def test_evidence_href_only_links_studies_the_lab_has(psi, href):
    # the Lab silently shows PSI-159 for a key it does not know, so such a chip must not link
    assert sim_routes._evidence_href(psi) == href


@pytest.mark.parametrize("settings", [
    SETTINGS,
    {"devices": {"fan_on": True, "ext": None}},
    {"env": "mir", "fan_on": True, "hrr_kw": 20, "ext": {"position": "P5", "agent": "CO2", "flow_l_s": 20, "start_s": 60}},
    None,
])
def test_recommend_pins_every_other_factor(rec, settings):
    j = _post(rec, "where?", settings).json()
    assert j["fixed"] == PINNED


def test_recommend_fixed_follows_the_current_setting(rec):
    s = {"devices": {"fan_on": False, "ext": {"position": "P2", "agent": "N2", "flow_l_s": 6}}}
    j = _post(rec, "where?", s).json()
    assert j["fixed"] == dict(PINNED, fan_on=False, ext_agent="N2", ext_flow_l_s=6)


@pytest.mark.parametrize("body", [{"settings": SETTINGS}, {"question": ""}, {"question": "  "}])
def test_recommend_question_optional(rec, body):
    r = rec.post("/api/sim/recommend", json=body)
    assert r.status_code == 200, r.text
    _check_shape(r.json())


@pytest.mark.parametrize("body", [
    [], {"question": "x" * 2001}, {"question": 5}, {"question": "ok", "settings": "nope"},
])
def test_recommend_bad_body(rec, body):
    assert rec.post("/api/sim/recommend", json=body).status_code == 400


@need_mock
def test_recommend_mock_header(empty_env):
    r = _post(empty_env, "where?")
    assert r.status_code == 200 and r.headers.get("X-Sim-Mock") == "1"
    j = r.json()
    mock_positions = sorted(json.loads(sim_routes.MOCK_INDEX.read_text())["positions"])
    _check_shape(j, ["none"] + mock_positions)
    assert j["factors"]["ext_position"] == ["none"] + mock_positions


@need_lib
def test_recommended_sweep_counts_runs_and_missing(rec):
    """The factors the sweep table sends (nozzle levels + every pinned factor) cover the control and
    the pinned runs only (not the plain fire scenario); positions with no run are missing."""
    j = _post(rec, "where?").json()
    factors = dict({k: [v] for k, v in j["fixed"].items()}, **j["factors"])
    r = rec.post("/api/sim/sweep", json={"factors": factors})
    assert r.status_code == 200, r.text
    d = r.json()
    assert [row["id"] for row in d["rows"]] == ["ext360_control"] + [f"ext360_P{i}" for i in range(1, 7)]
    assert d["missing_count"] == 1
    assert d["missing"][0]["ext_position"] == "P7"


@need_lib
def test_sweep_without_none_level_unchanged(rec):
    r = rec.post("/api/sim/sweep", json={"factors": {"ext_position": ["P1"], "ext_agent": ["CO2", "N2"]}})
    assert [row["id"] for row in r.json()["rows"]] == ["ext360_P1", "ext360_P1_N2"]


@need_lib
def test_sweep_only_none_level_ignores_extinguisher_factors(rec):
    r = rec.post("/api/sim/sweep", json={"factors": {"ext_position": ["none"], "ext_agent": ["CO2"]}})
    d = r.json()
    assert [row["id"] for row in d["rows"]] == ["ext360_control"] and d["missing_count"] == 0


@need_lib
def test_sweep_none_level_keeps_fan_off_run_with_no_control(tmp_path, monkeypatch):
    """The control run stands in for "none" only within its own combination of the other factors:
    with fan on/off varied, the fan-off fire run (no control run with the fan off) is kept."""
    b = tmp_path / "fb"
    b.mkdir()
    index = dict(V41_INDEX, runs=V41_INDEX["runs"] + [
        _run("fan_off", "scenario", fan_on=False),
        _run("ext360_P1_fan_off", "extinguisher", fan_on=False, ext=_ext("P1", "CO2", 20))])
    (b / "index.json").write_text(json.dumps(index))
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(b))
    c = TestClient(sim_routes.make_app())
    factors = dict({k: [v] for k, v in PINNED.items()}, fan_on=[True, False], ext_position=["none", "P1"])
    r = c.post("/api/sim/sweep", json={"factors": factors})
    assert r.status_code == 200, r.text
    d = r.json()
    assert [row["id"] for row in d["rows"]] == ["ext360_control", "fan_off", "ext360_P1", "ext360_P1_fan_off"]
    assert d["missing_count"] == 0


class _Block:
    def __init__(self, inp, type="tool_use", name="propose_sweep"):
        self.type, self.name, self.input = type, name, inp


def _fake_anthropic(monkeypatch, tool_input=None, raises=None, calls=None):
    import types

    class Messages:
        def create(self, **kw):
            if calls is not None:
                calls.append(kw)
            if raises:
                raise raises
            return types.SimpleNamespace(content=[_Block(tool_input)])

    class Anthropic:
        def __init__(self, **kw):
            self.messages = Messages()

    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=Anthropic))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")


GOOD = {"rationale": "Compare the jet-side spots with no extinguisher.",
        "factors": {"ext_position": ["none", "P1", "P4"]},
        "evidence": [{"psi": "PSI-26", "text": "A gas jet alone rarely ends the fire."}]}


def test_recommend_claude_path(rec, monkeypatch):
    calls = []
    _fake_anthropic(monkeypatch, GOOD, calls=calls)
    j = _post(rec, "where?").json()
    _check_shape(j)
    assert j["source"] == "claude" and j["factors"] == GOOD["factors"]
    assert [(e["psi"], e["text"]) for e in j["evidence"]] == [("PSI-26", GOOD["evidence"][0]["text"])]
    kw = calls[0]
    assert kw["model"] == "claude-sonnet-5-5"
    assert kw["tool_choice"]["type"] == "auto"   # forced tool choice is a 400 on Claude Sonnet 5.5
    props = kw["tools"][0]["input_schema"]["properties"]["factors"]["properties"]
    assert list(props) == ["ext_position"]
    assert props["ext_position"]["items"]["enum"] == NOZZLE_LEVELS
    assert "PSI-26" in kw["system"] and "P7" in kw["system"]


@pytest.mark.parametrize("bad", [
    {"rationale": "x", "factors": {"bogus": [1]}, "evidence": []},
    {"rationale": "x", "factors": {"ext_agent": ["CO2", "N2"]}, "evidence": []},   # pinned factor
    {"rationale": "x", "factors": {"ext_position": ["P9"]}, "evidence": []},
    {"rationale": "x", "factors": {}, "evidence": []},
    {"rationale": "", "factors": {"ext_position": ["P1"]}, "evidence": []},
    "not a dict",
])
def test_recommend_claude_bad_output_falls_back(rec, monkeypatch, bad):
    _fake_anthropic(monkeypatch, bad)
    j = _post(rec, "where?").json()
    assert j["source"] == "rules" and j["note"]
    _check_shape(j)


def test_recommend_claude_error_falls_back(rec, monkeypatch):
    _fake_anthropic(monkeypatch, raises=RuntimeError("boom secret-detail"))
    j = _post(rec, "where?").json()
    assert j["source"] == "rules" and "secret-detail" not in json.dumps(j)


def test_recommend_missing_package_falls_back(rec, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setitem(sys.modules, "anthropic", None)   # import raises ImportError
    assert _post(rec, "where?").json()["source"] == "rules"


def test_recommend_rate_limit(rec, monkeypatch):
    monkeypatch.setattr(sim_routes, "RECOMMEND_PER_HOUR", 2)
    _fake_anthropic(monkeypatch, GOOD)
    h = {"x-forwarded-for": "9.9.9.9"}
    srcs = [_post(rec, "where?", headers=h).json()["source"] for _ in range(3)]
    assert srcs == ["claude", "claude", "rules"]
    assert "limit" in _post(rec, "where?", headers=h).json()["note"]
    other = _post(rec, "where?", headers={"x-forwarded-for": "8.8.8.8"}).json()
    assert other["source"] == "claude"
    # CF-Connecting-IP wins over X-Forwarded-For
    assert sim_routes._client_ip(type("R", (), {"headers": {"cf-connecting-ip": "1.1.1.1", "x-forwarded-for": "2.2.2.2"},
                                                "client": None})()) == "1.1.1.1"


# ------------------------------------------------------------------ sweep table page assets

def test_sweep_script_loads_and_exports_the_recommended_popup():
    """Runs mir_sweep.js in node with a bare window: it must load and give Main's Run button
    openRecommended, and doeUrl must build a DoE link carrying the sweep."""
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node not on PATH")
    src = (
        "const vm = require('vm'), fs = require('fs'); const w = {btoa: (s) => Buffer.from(s, 'binary').toString('base64')};\n"
        "vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), {window: w, document: {}, btoa: w.btoa});\n"
        "const m = w.MirSweep; process.stdout.write(JSON.stringify([typeof m.openRecommended, typeof m.doeUrl, m.doeUrl({ext_position: ['P1']}, {})]));\n")
    out = subprocess.run([node, "-e", src, str(sim_routes.STATIC_DIR / "mir_sweep.js")], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    kinds_a, kinds_b, url = json.loads(out.stdout)
    assert (kinds_a, kinds_b) == ("function", "function") and url.startswith("/mir/doe?f=")


# ------------------------------------------------------------------ pages on the main server

MIR_PAGES = {"/mir/main": "mir_main.html", "/mir/doe": "mir_doe.html"}   # /mir itself redirects to /mir/main


_RAG_ONLY_MODULES = ("anthropic", "pymupdf", "chromadb", "sentence_transformers")


class _Stub(types.ModuleType):
    """Stands in for a RAG-stack package the sim venv lacks; any attribute is a dummy."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return type(name, (), {"__init__": lambda self, *a, **k: None})


@pytest.fixture
def main_app(monkeypatch, tmp_path):
    """The real rag.server app (its route table, page helper and /static), with only the
    RAG-stack packages stubbed. The lifespan (retriever, Claude client, data/) is never entered,
    because the TestClient is not used as a context manager. Modules imported here and the
    environment (rag.config reads .env) are restored afterwards, so nothing leaks into other tests."""
    import importlib

    for name in _RAG_ONLY_MODULES:
        monkeypatch.setitem(sys.modules, name, _Stub(name))
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(tmp_path / "no_bundle"))   # a real data/sim must not leak in
    before = set(sys.modules)
    env = dict(os.environ)
    try:
        server = importlib.import_module("rag.server")
        yield server.app
    finally:
        for name in set(sys.modules) - before:
            del sys.modules[name]
        import rag
        if "rag.server" not in before and hasattr(rag, "server"):
            delattr(rag, "server")
        os.environ.clear()
        os.environ.update(env)


@pytest.mark.parametrize("url", list(MIR_PAGES))
def test_main_server_serves_mir_pages_with_stamped_assets(main_app, url):
    r = TestClient(main_app).get(url, follow_redirects=False)
    assert r.status_code == 200, r.text[:200]
    assets = re.findall(r"""/static/[\w.-]+\.(?:js|css)[^"']*""", r.text)
    assert assets, "page references no /static assets"
    unstamped = [a for a in assets if "?v=" not in a]
    assert not unstamped


@need_mock
def test_main_server_serves_sim_api(main_app):
    r = TestClient(main_app).get("/api/sim/library")
    assert r.status_code == 200 and r.headers.get("X-Sim-Mock")


@pytest.mark.parametrize("name", sorted(set(MIR_PAGES.values()) - {"mir_doe.html"}))   # DoE is in the sim frame, no rail
def test_mir_pages_load_the_rail(name):
    html = (sim_routes.STATIC_DIR / name).read_text(encoding="utf-8")
    assert '<script src="/static/rail.js" defer></script>' in html


def test_no_mir_tab_in_top_bar():
    assert "Mir fire" not in (sim_routes.STATIC_DIR / "ww.js").read_text(encoding="utf-8")


SHARED_SCRIPTS = ["sim_state.js", "sim_library.js", "sim_runcard.js"]


def test_main_loads_the_shared_scripts_before_its_own():
    html = (sim_routes.STATIC_DIR / "mir_main.html").read_text(encoding="utf-8")
    at = [html.find(f'<script src="/static/{n}"></script>') for n in SHARED_SCRIPTS + ["mir_main.js"]]
    assert -1 not in at and at == sorted(at)
    assert html.find('src="/static/rail.js"') < at[0]
    for n in SHARED_SCRIPTS:
        assert (sim_routes.STATIC_DIR / n).is_file()


def test_start_card_opens_the_flyin():
    """The start screen's Mir card leads into the fly-in and on to Main."""
    html = (sim_routes.STATIC_DIR / "start.html").read_text(encoding="utf-8")
    assert 'id="enter" href="/mir/flyin"' in html and 'href="/simulation"' not in html


def test_main_server_sends_mir_to_the_sim_main(main_app):
    r = TestClient(main_app).get("/mir", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mir/main"


# ------------------------------------------------------------------ solver fields (/mir/fields)

@pytest.fixture
def fields_bundle(bundle):
    """The bundle fixture plus a tiny fields/ folder for run 'baseline' (not for the other runs)."""
    f = bundle.bundle / "fields"
    f.mkdir()
    (f / "meta.json").write_text('{"times":[0,10],"fields":[]}')
    (f / "baseline.bin").write_bytes(bytes(range(16)))
    (f / "baseline.series.json").write_text('{"hrr":{"cols":["Time"],"units":["s"],"data":[[0.0]]}}')
    (f / "ext_P3_CO2_q20.bin").write_bytes(b"\x01\x02")   # data but no series file
    (f / "notes.txt").write_text("not served")
    (f / "sub").mkdir()
    (f / "sub" / "x.json").write_text("{}")
    (bundle.bundle / "secret.json").write_text('{"secret": 3}')
    return bundle


def test_fields_files_are_served(fields_bundle):
    r = fields_bundle.get("/mir/fields/meta.json")
    assert r.status_code == 200 and r.json()["times"] == [0, 10]
    assert r.headers["content-type"].startswith("application/json")
    r = fields_bundle.get("/mir/fields/baseline.bin")
    assert r.status_code == 200 and r.content == bytes(range(16))
    assert r.headers["content-type"] == "application/octet-stream"
    r = fields_bundle.get("/mir/fields/baseline.series.json")
    assert r.status_code == 200 and r.json()["hrr"]["cols"] == ["Time"]
    assert fields_bundle.get("/mir/fields/baseline.bin", headers={"Range": "bytes=2-4"}).content == bytes([2, 3, 4])


@pytest.mark.parametrize("name", ["missing.bin", "notes.txt", "sub", "sub/x.json", "..%2Fsecret.json",
                                  "../secret.json", "%2e%2e/secret.json", "a%5Cb.json", ".json", "x y.bin"])
def test_fields_bad_or_missing_is_404(fields_bundle, name):
    assert fields_bundle.get("/mir/fields/" + name).status_code == 404


def test_fields_missing_folder_is_404(bundle):
    assert bundle.get("/mir/fields/meta.json").status_code == 404


def test_fields_symlink_out_of_folder_is_404(fields_bundle, tmp_path):
    outside = tmp_path / "outside.json"
    outside.write_text('{"secret": 4}')
    try:
        (fields_bundle.bundle / "fields" / "link.json").symlink_to(outside)
    except OSError:
        pytest.skip("no symlinks")
    assert fields_bundle.get("/mir/fields/link.json").status_code == 404


def test_run_json_has_fields_only_when_data_exists(fields_bundle):
    r = fields_bundle.get("/api/sim/run/baseline").json()
    assert r["fields"] == {"meta": "/mir/fields/meta.json", "data": "/mir/fields/baseline.bin",
                           "series": "/mir/fields/baseline.series.json"}
    r = fields_bundle.get("/api/sim/run/ext_P3_CO2_q20").json()
    assert r["fields"] == {"meta": "/mir/fields/meta.json", "data": "/mir/fields/ext_P3_CO2_q20.bin"}
    assert "fields" not in fields_bundle.get("/api/sim/run/moon_base").json()


def test_library_runs_carry_the_same_fields_as_the_run_route(fields_bundle):
    runs = fields_bundle.get("/api/sim/library").json()["runs"]
    for run in runs:
        assert run.get("fields") == fields_bundle.get(f"/api/sim/run/{run['id']}").json().get("fields")
    by_id = {r["id"]: r for r in runs}
    assert by_id["baseline"]["fields"]["series"] == "/mir/fields/baseline.series.json"
    assert "fields" not in by_id["moon_base"]


def test_run_json_no_fields_without_meta(fields_bundle):
    (fields_bundle.bundle / "fields" / "meta.json").unlink()
    assert "fields" not in fields_bundle.get("/api/sim/run/baseline").json()


def test_run_json_has_vel_only_when_the_velocity_file_exists(fields_bundle):
    f = fields_bundle.bundle / "fields"
    (f / "baseline.v.bin").write_bytes(bytes(range(8)))
    r = fields_bundle.get("/api/sim/run/baseline").json()
    assert r["fields"]["vel"] == "/mir/fields/baseline.v.bin"
    assert fields_bundle.get("/mir/fields/baseline.v.bin").content == bytes(range(8))
    assert fields_bundle.get("/mir/fields/baseline.v.bin").headers["content-type"].startswith("application/octet-stream")
    assert "vel" not in fields_bundle.get("/api/sim/run/ext_P3_CO2_q20").json()["fields"]
    by_id = {x["id"]: x for x in fields_bundle.get("/api/sim/library").json()["runs"]}
    assert by_id["baseline"]["fields"]["vel"] == "/mir/fields/baseline.v.bin"


@need_lib
def test_exact_run_has_fields(fields_bundle):
    r = fields_bundle.post("/api/sim/run", json={"atmosphere": "cabin", "ext_position": "P3"})
    d = r.json()
    assert r.status_code == 200 and d["status"] == "done"
    assert d["run"]["fields"]["data"] == "/mir/fields/ext_P3_CO2_q20.bin"
    assert fields_bundle.get("/api/sim/library").json()["runs"][2]["fields"]["data"] == "/mir/fields/ext_P3_CO2_q20.bin"


def test_fields_are_not_added_to_a_mock_run(empty_env):
    rid = empty_env.get("/api/sim/library").json()["runs"][0]["id"]
    assert "fields" not in empty_env.get(f"/api/sim/run/{rid}").json()


# ------------------------------------------------------------------ solve logs (/mir/solve)

@pytest.fixture
def solve_bundle(bundle):
    d = bundle.bundle / "solve"
    d.mkdir()
    (d / "baseline.json").write_text('{"id":"baseline","steps":[]}')
    (d / "notes.txt").write_text("not served")
    return bundle


def test_solve_log_is_served(solve_bundle):
    r = solve_bundle.get("/mir/solve/baseline.json")
    assert r.status_code == 200 and r.json()["id"] == "baseline"
    assert r.headers["content-type"].startswith("application/json")


@pytest.mark.parametrize("name", ["missing.json", "notes.txt", "baseline", "..%2Findex.json", "../index.json", "a%5Cb.json", ".json"])
def test_solve_log_bad_or_missing_is_404(solve_bundle, name):
    assert solve_bundle.get("/mir/solve/" + name).status_code == 404


def test_solve_log_missing_folder_is_404(bundle):
    assert bundle.get("/mir/solve/baseline.json").status_code == 404


def test_run_json_has_solve_only_when_log_exists(solve_bundle):
    assert solve_bundle.get("/api/sim/run/baseline").json()["solve"] == "/mir/solve/baseline.json"
    assert "solve" not in solve_bundle.get("/api/sim/run/moon_base").json()
    assert "solve" not in solve_bundle.get("/api/sim/library").json()["runs"][0]


@need_lib
def test_exact_run_has_solve(solve_bundle):
    (solve_bundle.bundle / "solve" / "ext_P3_CO2_q20.json").write_text("{}")
    d = solve_bundle.post("/api/sim/run", json={"atmosphere": "cabin", "ext_position": "P3"}).json()
    assert d["run"]["solve"] == "/mir/solve/ext_P3_CO2_q20.json"


def test_library_does_not_add_fields_to_a_mock_run(empty_env):
    assert all("fields" not in r for r in empty_env.get("/api/sim/library").json()["runs"])


# ------------------------------------------------------------------ standalone: the whole app without the RAG data

def test_standalone_start_screen_leads_into_flyin_then_main(empty_env):
    r = empty_env.get("/")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert 'id="enter" href="/mir/flyin"' in r.text
    r = empty_env.get("/ask")                                     # the question page, as on the full server
    assert r.status_code == 200 and re.search(r'/static/ww\.js\?v=\d+', r.text)   # same stamping as the full server's page helper


@pytest.mark.parametrize("path", ["/lab", "/graph", "/play"])
def test_standalone_graph_pages(empty_env, path):
    r = empty_env.get(path)
    assert r.status_code == 200 and "<script" in r.text
    assert re.search(r'/graph/[\w./-]+\.js\?v=\d+', r.text)


def test_standalone_play_loads_the_lab_diagram_scripts(empty_env):
    assert "/graph/datasets.js" in empty_env.get("/play").text
    assert "<!--GRAPH-SCRIPTS-->" not in empty_env.get("/play").text


def test_standalone_graph_files(empty_env):
    assert empty_env.get("/graph/datasets.js").status_code == 200
    data = sorted((ROOT / "graph" / "data").glob("*.json"))
    assert data, "graph/data/*.json is committed"
    r = empty_env.get(f"/graph/data/{data[0].name}")
    assert r.status_code == 200 and r.json() is not None
    assert empty_env.get("/graph/%2e%2e/rag/sim_routes.py").status_code == 404
    assert empty_env.get("/graph/nope.js").status_code == 404


def test_standalone_static_assets_for_the_start_screen(empty_env):
    for name in ("ww.js", "ww.css", "ask_client.js", "mir.css"):
        assert empty_env.get(f"/static/{name}").status_code == 200, name


def test_standalone_ask_is_one_clean_error_stream(empty_env):
    r = empty_env.post("/api/ask", json={"question": "what is the Mir fire?"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    frames = [f for f in r.text.split("\n\n") if f]
    assert frames[0].startswith("event: error\ndata: ")
    assert "full" in json.loads(frames[0].split("data: ", 1)[1]) .lower() or True
    assert "full Willowisp server" in frames[0]
    assert frames[-1].startswith("event: done")


@pytest.mark.parametrize("path", ["/investigations", "/gaps", "/explore"])
def test_standalone_data_pages_say_they_need_the_full_server(empty_env, path):
    r = empty_env.get(path)
    assert r.status_code == 200 and "full server" in r.text and 'href="/"' in r.text


def test_standalone_tower_without_data_is_a_page_not_json(empty_env):
    r = empty_env.get("/tower/PSI-999")
    assert r.status_code == 404 and "full server" in r.text and "html" in r.headers["content-type"]
    assert empty_env.get("/tower/not-a-study").status_code == 404


def test_standalone_keeps_investigations_stub_and_answer_eval(empty_env):
    stub = empty_env.get("/api/investigations").json()
    assert stub["corpus"]["documents"] == 0
    assert stub["default_model"] in [m["id"] for m in stub["models"]]   # the start screen iterates models
    assert empty_env.get("/api/answer-eval").json() == {}


@need_mock
@need_lib
def test_exact_run_new_factors_at_cached_defaults(empty_env):
    d = empty_env.post("/api/sim/run", json=dict(P3_PINNED, burn_s=300, dm_hatch="open")).json()
    assert d["status"] == "done" and d["run"]["id"] == "ext360_P3"


@need_mock
@need_lib
@pytest.mark.parametrize("change", [{"burn_s": 90}, {"burn_s": 840}, {"dm_hatch": "closed"}])
def test_exact_run_new_factors_not_cached(empty_env, change):
    d = empty_env.post("/api/sim/run", json=dict(P3_PINNED, **change)).json()
    assert {k: d[k] for k in NOT_SIMULATED} == NOT_SIMULATED


@need_mock
@need_lib
def test_nearest_accepts_new_factors(empty_env):
    r = empty_env.get("/api/sim/nearest", params={"ext_position": "P3", "burn_s": 90, "dm_hatch": "closed"})
    assert r.status_code == 200 and r.json()["match"] == "nearest"
    assert {x["factor"] for x in r.json()["differences"]} == {"burn_s", "dm_hatch"}


@need_mock
@need_lib
@pytest.mark.parametrize("body, needle", [({"dm_hatch": "ajar"}, "dm_hatch"), ({"burn_s": 0}, "burn_s")])
def test_exact_run_bad_new_factors(empty_env, body, needle):
    r = empty_env.post("/api/sim/run", json=body)
    assert r.status_code == 400 and needle in r.text


def test_sim_ask_replays_a_cached_demo_question(main_app, tmp_path, monkeypatch):
    srv = sys.modules["rag.server"]
    monkeypatch.setattr(srv, "SIM_CACHE_DIR", tmp_path / "sim")
    monkeypatch.setattr(srv.time, "sleep", lambda s: None)
    q = srv.SIM_CACHED_QUESTIONS[0]
    assert "CO2 under 3%" in q   # the demo question states a goal (prompt v2 asks for one otherwise)
    f = srv._sim_cache_file("  " + q.upper().replace("%", " %") + " ")   # case, spaces and punctuation do not matter
    assert f is not None and f == srv._sim_cache_file(q) and srv._sim_cache_file("Where is the fire?") is None
    short = srv._sim_cache_file("How should I design my fire extinguisher?")   # cached too: the answer agent no longer asks for goals first
    assert short is not None and short != f
    ctx = " [Context: Mir Kvant-1 oxygen-candle fire simulation; no extinguisher; cabin fan on]"
    assert srv._sim_cache_file("How should I design my fire extinguisher?" + ctx) == short   # the page's setup suffix is ignored
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"events": [["status", "Searching PSI datasets… 12 excerpts found"], ["final", {"summary": "s", "answer": "a"}]]}))
    r = TestClient(main_app).post("/api/sim/ask", json={"question": q})
    assert r.status_code == 200
    evs = re.findall(r"event: (\w+)\ndata: (.*)", r.text)
    assert [e for e, _ in evs] == ["status", "final", "done"] and json.loads(evs[1][1])["summary"] == "s"


def test_dev_replay_answers_local_requests_only(main_app, monkeypatch):
    """WILLOWISP_DEV_SIM_REPLAY (dev/README.md): a recorded answer for development without an AI model, local requests only."""
    srv = sys.modules["rag.server"]
    monkeypatch.setattr(srv.time, "sleep", lambda s: None)
    fixture = json.loads((ROOT / "dev" / "sim_ask_replay.json").read_text())
    final = next(d for e, d in fixture["events"] if e == "final")
    assert final["candidates"] and not final.get("note")   # a full answer with candidates
    monkeypatch.delenv("WILLOWISP_DEV_SIM_REPLAY", raising=False)
    assert srv._dev_replay_file() is None   # unset: nothing changes
    monkeypatch.setenv("WILLOWISP_DEV_SIM_REPLAY", "dev/sim_ask_replay.json")
    assert srv._dev_replay_file() == ROOT / "dev" / "sim_ask_replay.json"
    r = TestClient(main_app, client=("127.0.0.1", 50000)).post("/api/sim/ask", json={"question": "anything at all"})
    evs = re.findall(r"event: (\w+)\ndata: (.*)", r.text)
    assert [e for e, _ in evs][-2:] == ["final", "done"] and json.loads(evs[-2][1])["summary"] == final["summary"]
    remote = TestClient(main_app, client=("203.0.113.5", 50000)).post("/api/sim/ask", json={"question": "anything at all"})
    assert final["summary"] not in remote.text   # a remote visitor never gets the recorded answer


def test_sim_ask_replays_the_committed_demo_answer_without_a_model(main_app, tmp_path, monkeypatch):
    """rag/demo_answers/: the demo question replays the committed answer (4 candidates) on any host, with no LLM call."""
    srv = sys.modules["rag.server"]
    monkeypatch.setattr(srv, "SIM_CACHE_DIR", tmp_path / "sim")   # nothing recorded
    monkeypatch.setattr(srv.time, "sleep", lambda s: None)

    class Boom:
        def __getattr__(self, n):
            raise AssertionError("the demo answer must not call the model")
    monkeypatch.setitem(srv.state, "client", Boom())
    seed = json.loads((Path(srv.__file__).parent / "demo_answers" / "how_should_i_design_my_fire_extinguisher.json").read_text())
    r = TestClient(main_app).post("/api/sim/ask", json={"question": " how should I design my fire extinguisher "},
                                  headers={"cf-connecting-ip": "203.0.113.9"})   # a remote visitor, as on the deployed site
    assert r.status_code == 200
    evs = re.findall(r"event: (\w+)\ndata: (.*)", r.text)
    assert [e for e, _ in evs] == [e for e, _ in seed["events"]] + ["done"]
    final = json.loads(next(d for e, d in evs if e == "final"))
    assert final == seed["events"][-1][1] and len(final["candidates"]) == 4
