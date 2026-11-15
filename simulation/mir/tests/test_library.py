"""Run library (library/library.py) and its exporter (library/export.py). Needs only pytest.

Run from the repo root:  python -m pytest simulation/mir/tests/test_library.py
"""
import importlib.util
import json
import math
import os
import re
import sys

import pytest

MIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB_DIR = os.path.join(MIR, "library")
MOCK = os.path.join(LIB_DIR, "mock", "index.json")


def _module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


L = _module("mir_library", os.path.join(LIB_DIR, "library.py"))
X = _module("mir_library_export", os.path.join(LIB_DIR, "export.py"))
IDX = L.load_index(MOCK)
# the v2 mock (39 runs, many factor levels, no geometry): exercises the generic nearest/sweep rules
V2 = L.load_index(os.path.join(MIR, "tests", "fixtures", "v2_index.json"))


def _run(rid, group, status="done", atmosphere="cabin", fan_on=True, hrr_kw=20, ext=None, metrics=None):
    return {"id": rid, "label": rid, "group": group, "status": status,
            "params": {"atmosphere": atmosphere, "o2": 0.21 if atmosphere == "cabin" else 0.30,
                       "p_kpa": 101.325 if atmosphere == "cabin" else 70.3, "fan_on": fan_on,
                       "fan_flow_m3_s": 0.1 if fan_on else 0.0, "hrr_kw": hrr_kw, "burn_s": 300,
                       "t_end_s": 360 if group != "scenario" else 600, "ext": ext},
            "metrics": metrics or {}, "series": {"hrr": [[0, 0], [60, hrr_kw]]}, "flow": None}


def _ext(pos, agent="CO2", flow=20, start=60):
    return {"position": pos, "agent": agent, "flow_l_s": flow, "start_s": start, "duration_s": 20}


def _index(runs, mock=False):
    return {"schema": L.SCHEMA, "mock": mock, "runs": runs}


# ---------------------------------------------------------------- nearest
def test_exact_match():
    r = L.nearest(V2, {"ext_position": "P2", "ext_agent": "N2", "ext_flow_l_s": 6})
    assert r["match"] == "exact" and r["distance"] == 0 and r["differences"] == []
    assert r["run"]["id"] == "ext_P2_N2_q6" and "series" not in r["run"]
    assert r["mock"] is True


def test_exact_match_from_http_strings():
    r = L.nearest(V2, {"ext_position": "p1", "ext_agent": "co2", "ext_flow_l_s": "20", "fan_on": "false",
                        "hrr_kw": "", "atmosphere": "cabin"})
    assert r["run"]["id"] == "ext_P1_CO2_q20_fan_off" and r["match"] == "exact"


def test_nearest_with_differences():
    # P3 was only run with CO2 at 20 L/s: N2 at 20 L/s goes to the closest N2 run or to P3 CO2
    r = L.nearest(V2, {"ext_position": "P3", "ext_agent": "N2", "ext_flow_l_s": 20})
    assert r["match"] == "nearest"
    got = {d["factor"]: (d["asked"], d["got"]) for d in r["differences"]}
    assert r["run"]["id"] == "ext_P3_CO2_q20"          # agent 5 < position 10
    assert got == {"ext_agent": ("N2", "CO2")} and r["distance"] == 5
    # 10 L/s sits between 6 and 20: |log2(6/10)| = 0.74 < |log2(20/10)| = 1, so q6
    r = L.nearest(V2, {"ext_position": "P1", "ext_agent": "CO2", "ext_flow_l_s": 10})
    assert r["run"]["id"] == "ext_P1_CO2_q6"
    assert r["distance"] == pytest.approx(2 * abs(math.log2(6 / 10)), abs=1e-6)
    assert r["differences"] == [{"factor": "ext_flow_l_s", "asked": 10, "got": 6}]


def test_weights_between_factors():
    idx = _index([_run("a", "extinguisher", ext=_ext("P1", "CO2", 20), fan_on=False),
                  _run("b", "extinguisher", ext=_ext("P2", "CO2", 20)),
                  _run("c", "control")])
    # fan differs (4) beats position differs (10)
    assert L.nearest(idx, {"ext_position": "P1", "fan_on": True})["run"]["id"] == "a"
    # asking for no extinguisher never picks an extinguisher run while a no-discharge run exists
    assert L.nearest(idx, {"ext_position": "none", "fan_on": False})["run"]["id"] == "c"
    # hrr: |40 - 20| / 20 * 2 = 2
    r = L.nearest(idx, {"ext_position": "P2", "hrr_kw": 40})
    assert r["run"]["id"] == "b" and r["distance"] == 2


def test_atmosphere_preference():
    # Moon is matched first even though the cabin run matches every other factor exactly
    idx = _index([_run("cab", "extinguisher", ext=_ext("P1", "CO2", 20)),
                  _run("moon", "moon", atmosphere="moon", ext=_ext("P2", "He", 2), fan_on=False)])
    r = L.nearest(idx, {"atmosphere": "moon", "ext_position": "P1", "ext_agent": "CO2", "ext_flow_l_s": 20})
    assert r["run"]["id"] == "moon" and r["match"] == "nearest"
    # only crossed when the asked atmosphere has no run, and then said so
    r = L.nearest(_index([idx["runs"][0]]), {"atmosphere": "moon", "ext_position": "P1"})
    assert r["run"]["id"] == "cab"
    assert {"factor": "atmosphere", "asked": "moon", "got": "cabin"} in r["differences"]
    # on the mock: Moon with no extinguisher -> moon_base, Moon with P1 CO2 q20 -> the moon variant
    assert L.nearest(V2, {"atmosphere": "moon"})["run"]["id"] == "moon_base"
    r = L.nearest(V2, {"atmosphere": "moon", "ext_position": "P1", "ext_agent": "CO2", "ext_flow_l_s": 20})
    assert r["run"]["id"] == "ext_P1_CO2_q20_moon" and r["match"] == "exact"


def test_control_preferred_over_scenario():
    assert L.nearest(V2, {})["run"]["id"] == "ext_control"
    assert L.nearest(V2, {"ext_position": None})["run"]["id"] == "ext_control"
    assert L.nearest(V2, {"ext_position": "none", "atmosphere": "cabin"})["run"]["id"] == "ext_control"
    # a scenario that matches better still wins
    assert L.nearest(V2, {"fan_on": False})["run"]["id"] == "fan_off"
    assert L.nearest(V2, {"hrr_kw": 40})["run"]["id"] == "hrr_40kw"


def test_status_filtering():
    idx = _index([_run("p1", "extinguisher", status="pending", ext=_ext("P1")),
                  _run("f1", "extinguisher", status="failed", ext=_ext("P1")),
                  _run("p2", "extinguisher", ext=_ext("P2"))])
    r = L.nearest(idx, {"ext_position": "P1"})
    assert r["run"]["id"] == "p2"                      # only done runs are candidates
    assert {"factor": "ext_position", "asked": "P1", "got": "P2"} in r["differences"]
    # nothing done: fall back to any status and say so
    idx = _index([_run("p1", "extinguisher", status="pending", ext=_ext("P1"))])
    r = L.nearest(idx, {"ext_position": "P1"})
    assert r["run"]["id"] == "p1" and r["match"] == "nearest"
    assert any(d["factor"] == "status" for d in r["differences"])


def test_get_run_and_unknown_factor():
    assert L.get_run(V2, "baseline")["series"]["hrr"]
    assert L.get_run(V2, "nope") is None
    with pytest.raises(ValueError):
        L.nearest(V2, {"colour": "red"})


# ---------------------------------------------------------------- sweep
def test_sweep_rows_and_missing():
    s = L.sweep(V2, {"ext_position": ["P1", "P3"], "ext_agent": ["CO2", "N2"], "ext_flow_l_s": [6, 20]})
    ids = [r["id"] for r in s["rows"]]
    assert ids[:2] == ["ext_P1_CO2_q6", "ext_P1_CO2_q20"]
    # factors not listed are free, so the P1 CO2 q20 variants (fan_off, late, hrr40, moon) come too
    assert "ext_P1_CO2_q20_fan_off" in ids and "ext_P3_CO2_q20" in ids
    assert {"ext_position": "P3", "ext_agent": "N2", "ext_flow_l_s": 6} in s["missing"]
    assert {"ext_position": "P3", "ext_agent": "CO2", "ext_flow_l_s": 6} in s["missing"]
    assert len(s["missing"]) == 3
    assert s["columns"] == L.SWEEP_COLUMNS and s["columns"][0] == "outcome"
    row = s["rows"][0]
    assert set(row) == {"id", "label", "params", "metrics", "status"}
    # one factor pinned removes the variants
    s = L.sweep(V2, {"ext_position": ["P1"], "ext_agent": ["CO2"], "ext_flow_l_s": [20],
                      "fan_on": [True], "atmosphere": ["cabin"], "hrr_kw": [20], "discharge_start_s": [60]})
    assert [r["id"] for r in s["rows"]] == ["ext_P1_CO2_q20"] and s["missing"] == []


def test_sweep_no_extinguisher_level():
    s = L.sweep(V2, {"ext_position": [None], "atmosphere": ["cabin"]})
    ids = {r["id"] for r in s["rows"]}
    assert ids == {"baseline", "fan_off", "short_90s", "long_14min", "hrr_40kw", "ext_control"}


# ---------------------------------------------------------------- v4.1 positions
PRESET_XYZ = {"P1": ([2.5, 1.3, -0.7], "-y"), "P2": ([2.3, 1.1, -0.7], "+x"), "P3": ([2.7, 1.3, -0.3], "-z"),
              "P4": ([2.7, -1.5, -0.7], "+y"), "P5": ([3.3, 1.1, -0.7], "-x"), "P6": ([0.1, 0.3, 0.3], "+x"),
              "P7": ([1.7, 0.1, -0.3], "+x")}


@pytest.mark.parametrize("pos,xyz,aim", [
    ({"u": -0.3, "v": -0.2, "w": 0.0, "aim": "jet"}, [2.5, 1.3, -0.7], "-y"),
    ({"u": 0.0, "v": 2.6, "w": 0.0, "aim": "+y"}, [2.7, -1.5, -0.7], "+y"),
    ({"u": -1.1, "v": 1.1, "w": 0.3, "aim": "auto"}, [1.7, 0.1, -0.3], "+x"),
    ({"u": -1.1, "v": 1.1, "w": 0.3}, [1.7, 0.1, -0.3], "+x"),        # aim defaults to auto
    ({"u": 0.53, "v": 0.04, "w": 0.06, "aim": "-x"}, [3.3, 1.1, -0.7], "-x"),   # snapped to the 0.2 m cell
    ("P3", [2.7, 1.3, -0.3], "-z"),
])
def test_resolve_position(pos, xyz, aim):
    r = L.resolve_position(IDX, pos)
    assert r["xyz"] == pytest.approx(xyz) and r["aim"] == aim


@pytest.mark.parametrize("bad", [{"u": 99, "v": 0, "w": 0}, {"u": 0, "v": 0, "w": 0, "aim": "up"},
                                 {"u": "a", "v": 0, "w": 0}, {"u": 0, "v": 0}, "P9"])
def test_resolve_position_rejects(bad):
    with pytest.raises(ValueError):
        L.resolve_position(IDX, L.normalize("ext_position", bad))


def test_normalize_position_forms():
    assert L.normalize("ext_position", "p4") == "P4"
    assert L.normalize("ext_position", "none") is None
    want = {"u": -0.6, "v": 0.8, "w": 0.2, "aim": "auto"}
    assert L.normalize("ext_position", '{"u": -0.6, "v": 0.8, "w": 0.2}') == want
    assert L.normalize("ext_position", {"u": "-0.6", "v": 0.8, "w": 0.2, "aim": "AUTO", "xyz": [0, 0, 0]}) == want


def test_presets_resolve_to_their_own_cells():
    for pid, (xyz, aim) in PRESET_XYZ.items():
        p = IDX["positions"][pid]
        assert p["xyz"] == pytest.approx(xyz) and p["aim"] == aim and p["dir"] == aim, pid
        r = L.resolve_position(IDX, dict(zip("uvw", p["uvw"]), aim=p["aim_spec"]))
        assert r["xyz"] == pytest.approx(xyz) and r["aim"] == aim, pid


def test_uvw_same_cell_as_preset_is_exact():
    q = {"ext_position": {"u": 0.0, "v": 2.6, "w": 0.0, "aim": "+y"}}
    r = L.nearest(IDX, q)
    assert r["match"] == "exact" and r["run"]["id"] == "ext360_P4" and r["differences"] == []
    q = {"ext_position": {"u": -0.05, "v": 2.55, "w": 0.05, "aim": "+y"}}   # same 0.2 m cell
    assert L.nearest(IDX, q)["match"] == "exact"


def test_uvw_off_grid_point_is_nearest_with_distance():
    r = L.nearest(IDX, {"ext_position": {"u": 0.42, "v": 2.6, "w": 0.0, "aim": "+y"}})
    assert r["match"] == "nearest" and r["run"]["id"] == "ext360_P4"
    (d,) = r["differences"]
    assert d["factor"] == "ext_position" and d["got"] == "P4"
    assert d["asked"] == {"u": 0.42, "v": 2.6, "w": 0.0, "aim": "+y"}
    assert d["distance_m"] == pytest.approx(0.6)
    # same cell, other aim: nearest, not exact
    r = L.nearest(IDX, {"ext_position": {"u": 0.0, "v": 2.6, "w": 0.0, "aim": "-x"}})
    assert r["match"] == "nearest" and r["run"]["id"] == "ext360_P4"


@pytest.mark.parametrize("pos,needle", [
    ({"u": -0.1, "v": 0.2, "w": 0, "aim": "-y"}, "candle's own cell"),
    ({"u": -0.3, "v": -0.2, "w": 0, "aim": "+y"}, "blows into is not open air"),
    ({"u": 1e308, "v": 0, "w": 0}, "outside the computational grid"),
    ({"u": -1e308, "v": 0, "w": 0}, "outside the computational grid"),
])
def test_uvw_nozzle_rules_and_huge_coordinates_are_value_errors(pos, needle):
    with pytest.raises(ValueError, match=needle):
        L.resolve_position(IDX, pos)


def test_uvw_aim_alone_makes_a_point_nearest():
    r = L.nearest(IDX, {"ext_position": {"u": 0.0, "v": 2.6, "w": 0.0, "aim": "+x"}})
    assert r["match"] == "nearest" and r["run"]["id"] == "ext360_P4" and r["distance"] == 2


def test_fluid_mask_must_match_the_hand_written_grid(tmp_path):
    import zipfile
    npz = os.path.join(MIR, "geometry_v41", "4_conditions", "fds_grid.npz")
    assert X.fluid_b64(npz)                                  # the committed grid agrees with GEOMETRY
    with zipfile.ZipFile(npz) as z:
        raw = z.read("fluid.npy")
    assert b"(22, 22, 77)" in raw
    bad = tmp_path / "regridded.npz"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("fluid.npy", raw.replace(b"(22, 22, 77)", b"(22, 22, 78)"))
    with pytest.raises(ValueError, match="re-gridded"):
        X.fluid_b64(str(bad))


def test_export_reads_a_csv_fds_has_just_created(tmp_path):
    run = tmp_path / "ext360_P1"
    run.mkdir()
    for kind in ("hrr", "devc"):
        (run / f"kvant1_ext360_P1_{kind}.csv").write_text("")
    assert X.read_run("ext360_P1", str(tmp_path))[0] == "running"


def test_preset_and_control_exact_in_mock():
    for pid in PRESET_XYZ:
        r = L.nearest(IDX, {"ext_position": pid})
        assert r["match"] == "exact" and r["run"]["id"] == f"ext360_{pid}"
    r = L.nearest(IDX, {"ext_position": "none"})
    assert r["match"] == "exact" and r["run"]["id"] == "ext360_control"


def test_sweep_over_presets_and_points():
    s = L.sweep(IDX, {"ext_position": ["P1", "P2", "P3", "P4", "P5", "P6", "P7"]})
    assert [r["id"] for r in s["rows"]] == [f"ext360_P{i}" for i in range(1, 8)] and s["missing"] == []
    s = L.sweep(IDX, {"ext_position": [{"u": 0.0, "v": 2.6, "w": 0.0, "aim": "+y"}, {"u": 0.4, "v": 0, "w": 0}]})
    assert [r["id"] for r in s["rows"]] == ["ext360_P4"] and len(s["missing"]) == 1


# ---------------------------------------------------------------- mock / export (v4.1, ext360 family)
REQUIRED_TOP = {"schema", "mock", "generated", "case", "geometry", "family", "control", "atmospheres",
                "positions", "factors", "runs"}
REQUIRED_RUN = {"id", "label", "group", "params", "status", "metrics", "series", "flow"}
REQUIRED_PARAMS = {"atmosphere", "o2", "p_kpa", "fan_on", "fan_flow_m3_s", "hrr_kw", "burn_s", "t_end_s", "ext"}
IDS = ["ext360_control"] + [f"ext360_P{i}" for i in range(1, 8)]


def test_mock_schema():
    d = json.load(open(MOCK, encoding="utf-8"))
    assert REQUIRED_TOP <= set(d) and d["schema"] == "willowisp.mir.library/1" and d["mock"] is True
    assert d["case"] == "mir_kvant1_1997" and "synthetic" in d["note"]
    assert d["family"] == "ext360" and d["control"] == "ext360_control"
    g = d["geometry"]
    assert g["version"] == "v4.1" and g["dx"] == 0.2 and g["shape"] == [77, 22, 22]
    assert g["origin"] == [-4.2, -2.2, -2.2] and g["candle_xyz"] == [2.8, 1.1, -0.7] and g["jet_axis"] == "-y"
    assert list(d["positions"]) == list(PRESET_XYZ)
    for p in d["positions"].values():
        assert {"label", "about", "dir", "aim", "aim_spec", "xyz", "uvw"} <= set(p)
    f = d["factors"]
    assert f == {"atmosphere": ["cabin"], "fan_on": [True], "hrr_kw": [20],
                 "ext_position": [None] + list(PRESET_XYZ), "ext_agent": ["CO2"], "ext_flow_l_s": [20],
                 "discharge_start_s": [60]}
    assert [r["id"] for r in d["runs"]] == IDS
    for r in d["runs"]:
        assert REQUIRED_RUN <= set(r), r["id"]
        assert REQUIRED_PARAMS <= set(r["params"]), r["id"]
        assert r["status"] == "done" and r["flow"] is None and r["params"]["t_end_s"] == 360
        assert r["metrics"]["completed"] is True and "peak_hrr_kw" in r["metrics"]
        e = r["params"]["ext"]
        if r["id"] == "ext360_control":
            assert e is None and r["group"] == "control"
            continue
        pid = r["id"].split("_")[1]
        assert r["group"] == "extinguisher"
        assert e["position"] == pid and e["agent"] == "CO2" and e["flow_l_s"] == 20
        assert e["start_s"] == 60 and e["duration_s"] == 20
        assert e["xyz"] == PRESET_XYZ[pid][0] and e["aim"] == PRESET_XYZ[pid][1]
        for k in ("t_out_after_discharge_s", "agent_kg", "flame_base_min_o2", "core_hatch_max_co2", "outcome"):
            assert k in r["metrics"], (r["id"], k)


def test_mock_derived_consistent():
    for r in IDX["runs"]:
        m = r["metrics"]
        if not r["params"]["ext"]:
            assert m["outcome"] is None, r["id"]
            continue
        a = m["flame_base_max_agent"]
        want = "reached" if a >= 0.20 else "partial" if a >= 0.05 else "missed"
        assert m["outcome"] == want, r["id"]
        assert 0 <= m["knockdown_pct"] <= 1 and m["min_hrr_after_discharge_kw"] >= 0
    assert {r["metrics"]["outcome"] for r in IDX["runs"]} >= {None, "reached", "partial", "missed"}


def test_export_mock_idempotent(tmp_path):
    assert X.main(["--mock", "--out", str(tmp_path)]) == 0
    first = (tmp_path / "index.json").read_bytes()
    assert X.main(["--mock", "--out", str(tmp_path)]) == 0
    assert (tmp_path / "index.json").read_bytes() == first
    # the committed mock is what --mock writes now
    assert first == open(MOCK, "rb").read(), "rerun: python simulation/mir/library/export.py --mock"
    assert not (tmp_path / "viewer").exists()


def _csv(path, units, head, rows):
    path.write_text("\n".join([",".join(units), ",".join(head)] + [",".join(f"{v:.6E}" for v in r) for r in rows]) + "\n")


def _fake_run(runs, rid, hrr_rows, done=True, agent=0.05):
    d = runs / rid
    d.mkdir(parents=True)
    chid = f"kvant1_{rid}"
    _csv(d / f"{chid}_hrr.csv", ["s", "kW"], ["Time", "HRR"], hrr_rows)
    probes = ["flame_base_oxygen", "core_hatch_oxygen", "core_hatch_visibility", "core_hatch_temperature",
              "soyuz_hatch_visibility", "soyuz_hatch_temperature", "soyuz_hatch_carbon_monoxide"]
    if rid != "ext360_control":
        probes += ["flame_base_agent", "core_hatch_agent"]
    rows = []
    for t, _ in hrr_rows:
        vals = {"flame_base_oxygen": 0.2, "core_hatch_oxygen": 0.205, "core_hatch_visibility": 30.0 - t / 20,
                "core_hatch_temperature": 25 + t / 60, "soyuz_hatch_visibility": 30 - t / 10,
                "soyuz_hatch_temperature": 25.0, "soyuz_hatch_carbon_monoxide": 1e-4,
                "flame_base_agent": agent if 60 <= t <= 90 else 0.0, "core_hatch_agent": agent / 10}
        rows.append([t] + [vals[p] for p in probes])
    _csv(d / f"{chid}_devc.csv", ["s"] + ["x"] * len(probes), ["Time"] + probes, rows)
    tail = "STOP: FDS completed successfully" if done else ""
    t_last = hrr_rows[-1][0]
    (d / f"{chid}.out").write_text(f" Step Size:  0.1E+00 s, Total Time:  {t_last:.5f} s\n{tail}\n")


def test_export_extra_free_point_runs_merge_into_a_bundle(tmp_path):
    flat = [[float(t), 0.0 if t < 30 else 20.0] for t in range(0, 361, 10)]
    geo = tmp_path / "geo"
    _fake_run(geo / "runs", "ext360_control", flat)
    cache = tmp_path / "demo_cache"
    _fake_run(cache, "ext360full_C2_CO2q3", flat, agent=0.01)
    _fake_run(cache, "ext360full_C3_N2q4", flat)
    manifest = cache / "cached_demo_runs.json"
    manifest.write_text(json.dumps({
        "ext360full_C2_CO2q3": {"about": "C2 ceiling, above the candle (as proposed)", "uvw_asked": {"u": 0.0, "v": 0.6, "w": 1.65},
                                "xyz": [2.7, 0.5, 0.9], "aim": "-z", "agent": "CO2", "flow_l_s": 3, "start_s": 60.0, "duration_s": 300.0},
        "ext360full_C3_N2q4": {"about": "C3 floor, modified: N2 4 L/s (was CO2 5)", "xyz": [3.9, 0.3, -0.7], "aim": "+z",
                               "agent": "N2", "flow_l_s": 4, "start_s": 60, "duration_s": 300}}))
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    p5 = {"id": "ext360_P5", "label": "P5", "group": "extinguisher", "status": "done", "metrics": {"outcome": "reached"},
          "series": {"hrr": []}, "flow": None, "params": X.params_of("ext360_P5")}
    (bundle / "index.json").write_text(json.dumps({"schema": X.SCHEMA, "runs": [p5], "factors": X.factors_of([p5])}))
    assert X.main(["--geo", str(geo), "--extra", str(manifest), "--into", str(bundle)]) == 0
    d = json.loads((bundle / "index.json").read_text())
    assert [r["id"] for r in d["runs"]] == ["ext360_P5", "ext360_C2_CO2q3", "ext360_C3_N2q4"]
    assert d["runs"][0] == p5                                        # the run already there is kept as it was
    c2, c3 = d["runs"][1], d["runs"][2]
    assert c2["params"]["ext"] == {"position": "pt", "agent": "CO2", "flow_l_s": 3, "start_s": 60, "duration_s": 300,
                                   "uvw": [0, 0.6, 1.65], "xyz": [2.7, 0.5, 0.9], "aim": "-z"}
    assert c2["label"] == "C2 ceiling, above the candle · CO2 · 3 L/s" and c3["label"] == "C3 floor (modified) · N2 · 4 L/s"
    assert c2["status"] == "done" and c2["metrics"]["agent_kg"] == pytest.approx(3 / 1000 * 1.808 * 300, abs=1e-3)
    assert c2["metrics"]["flame_base_max_agent"] == 0.01 and c2["metrics"]["outcome"] == "missed"
    assert c2["metrics"]["core_hatch_max_co2"] == pytest.approx(0.001) and c2["metrics"]["knockdown_pct"] is not None
    assert c3["metrics"]["core_hatch_max_co2"] == 0.0 and c3["metrics"]["core_hatch_max_agent"] == pytest.approx(0.005)
    assert d["factors"]["ext_agent"] == ["CO2", "N2"] and d["factors"]["ext_flow_l_s"] == [20, 3, 4]
    assert d["factors"]["ext_position"] == ["P5"] and c2["seed"] is False and "seed" not in d["runs"][0]
    assert sorted(os.listdir(bundle)) == ["index.json"]               # --into writes nothing else
    with pytest.raises(SystemExit):
        X.main(["--extra", str(manifest)])                            # needs --into


def test_export_v41_from_run_folders(tmp_path):
    geo = tmp_path / "geo"
    runs = geo / "runs"
    flat = [[float(t), 0.0 if t < 30 else 20.0] for t in range(0, 361, 10)]
    out_series = [[t, (h if t < 60 or t >= 330 else (0.5 if t >= 70 else h))] for t, h in flat]
    _fake_run(runs, "ext360_control", flat)
    _fake_run(runs, "ext360_P1", out_series)
    _fake_run(runs, "ext360_P2", flat[:12], done=False)            # still writing, t 110 < 360
    flow = geo / "viewer" / "flow"
    flow.mkdir(parents=True)
    (flow / "index.json").write_text(json.dumps({"ext360_P1": {"file": "flow/flow_ext360_P1.b64.txt",
                                                               "frames": 3, "bytes": 4}, "baseline": {}}))
    (flow / "flow_ext360_P1.b64.txt").write_text("QUJD")
    (flow / "flow_baseline.b64.txt").write_text("QUJD")
    out = tmp_path / "bundle"
    assert X.main(["--geo", str(geo), "--out", str(out), "--flyin", str(tmp_path / "absent.html")]) == 0
    d = L.load_index(str(out / "index.json"))
    assert d["mock"] is False and REQUIRED_TOP <= set(d) and [r["id"] for r in d["runs"]] == IDS
    st = {r["id"]: r["status"] for r in d["runs"]}
    assert st["ext360_control"] == "done" and st["ext360_P1"] == "done" and st["ext360_P2"] == "running"
    assert st["ext360_P7"] == "pending" and L.get_run(d, "ext360_P7")["metrics"] == {}
    p1 = L.get_run(d, "ext360_P1")
    m = p1["metrics"]
    assert m["t_out_after_discharge_s"] == 10.0 and m["reignited_s"] is None and m["outcome"] == "partial"   # 5 % at the flame
    assert m["flame_base_max_agent"] == 0.05 and m["agent_kg"] == pytest.approx(0.723, abs=1e-3)
    assert m["core_hatch_max_co2"] == pytest.approx(0.005) and m["crew_co2_excess"] == pytest.approx(0.005)
    assert m["knockdown_pct"] > 0.8 and m["soyuz_hatch_vis_below_3m_s"] is not None
    assert p1["params"]["ext"]["xyz"] == [2.5, 1.3, -0.7] and p1["params"]["ext"]["aim"] == "-y"
    assert p1["flow"] == {"file": "flow/flow_ext360_P1.b64.txt", "frames": 3, "bytes": 4}
    assert (out / "viewer" / "flow" / "flow_ext360_P1.b64.txt").read_text() == "QUJD"
    assert not (out / "viewer" / "flow" / "flow_baseline.b64.txt").exists()
    assert d["factors"]["ext_position"] == [None, "P1", "P2", "P3", "P4", "P5", "P6", "P7"]
    r = L.nearest(d, {"ext_position": "P1"})
    assert r["run"]["id"] == "ext360_P1" and r["match"] == "exact" and r["mock"] is False
    # a pending preset is never returned while done runs exist
    assert L.nearest(d, {"ext_position": "P7"})["run"]["status"] == "done"


# ---------------------------------------------------------------- status: running vs failed
def test_run_status(tmp_path):
    def log(sid, text):
        (tmp_path / sid).mkdir(exist_ok=True)
        (tmp_path / sid / "run.log").write_text(text)
    log("a", "Time Step: 100\n")
    log("b", "Time Step: 100\nERROR: Numerical Instability\n")
    log("c", "Time Step: 100\nSTOP: FDS completed successfully\n")
    d = str(tmp_path)
    assert X.run_status("a", {"completed": False, "t_last_s": 100.0}, 360, d) == "running"
    assert X.run_status("b", {"completed": False, "t_last_s": 100.0}, 360, d) == "failed"
    assert X.run_status("c", {"completed": True, "t_last_s": 360.0}, 360, d) == "done"
    assert X.run_status("none", {"completed": False, "t_last_s": 359.0}, 360, d) == "running"
    assert X.run_status("a", {"completed": False, "t_last_s": 360.0}, 360, d) == "failed"   # reached the end, no STOP


def test_running_is_not_a_candidate():
    runs = [_run("ext_control", "control", status="running"), _run("baseline", "scenario")]
    r = L.nearest(_index(runs), {})
    assert r["run"]["id"] == "baseline"
    assert [x["id"] for x in L.sweep(_index(runs), {"hrr_kw": [20]})["rows"]] == ["ext_control", "baseline"]


# ---------------------------------------------------------------- derived metrics
def _hrr_run(rid, group, series, ext=None, **metrics):
    r = _run(rid, group, ext=ext, metrics=dict(metrics))
    r["series"] = {"hrr": series}
    return r


@pytest.mark.parametrize("agent,want", [(0.358, "reached"), (0.20, "reached"), (0.199, "partial"), (0.05, "partial"),
                                         (0.0499, "missed"), (0.0, "missed"), (None, None)])
def test_outcome_badge_thresholds(agent, want):
    """D3: CO2 agent at the flame (flame_base probe) >= 20 % reached, 5-20 % partial, < 5 % missed; no metric, no badge."""
    flat = [[0, 0], [30, 20], [60, 20], [330, 20], [360, 0]]
    ctl = _hrr_run("ext_control", "control", flat)
    extra = {} if agent is None else {"flame_base_max_agent": agent}
    r = _hrr_run("x", "extinguisher", flat, ext=_ext("P5"), **extra)
    X.add_derived([ctl, r], {"ext_control": 330, "x": 330})
    assert ctl["metrics"]["outcome"] is None and "knockdown_pct" not in ctl["metrics"]
    assert r["metrics"]["outcome"] == want


def test_outcome_ignores_hrr():
    """HRR (knock-down, extinction) no longer decides the outcome; it is still reported."""
    flat = [[0, 0], [30, 20], [60, 20], [330, 20], [360, 0]]
    ctl = _hrr_run("ext_control", "control", flat)
    out = _hrr_run("o", "extinguisher", flat, ext=_ext("P2"), t_out_after_discharge_s=5.0, flame_base_max_agent=0.01)
    red = _hrr_run("r", "extinguisher", [[0, 0], [30, 20], [60, 20], [61, 10], [330, 10], [360, 0]], ext=_ext("P3"),
                   flame_base_max_agent=0.3)
    X.add_derived([ctl, out, red], {r: 330 for r in ("ext_control", "o", "r")})
    assert out["metrics"]["outcome"] == "missed" and red["metrics"]["outcome"] == "reached"
    assert red["metrics"]["knockdown_pct"] == pytest.approx(0.5, abs=0.02)
    assert out["metrics"]["knockdown_mean_hrr_kw"] == 20.0


def test_add_derived_without_control_and_not_done():
    r = _hrr_run("x", "extinguisher", [[0, 20], [360, 20]], ext=_ext("P1"), core_hatch_max_co2=0.01)
    p = _hrr_run("p", "extinguisher", [], ext=_ext("P1"))
    p["status"] = "pending"
    X.add_derived([r, p], {"x": 330})
    assert r["metrics"]["knockdown_pct"] is None and r["metrics"]["crew_co2_excess"] is None
    assert r["metrics"]["outcome"] is None and p["metrics"] == {}


def test_moon_uses_cabin_control_fallback():
    ctl = _hrr_run("ext_control", "control", [[0, 20], [360, 20]], core_hatch_max_co2=0.001)
    moon = _hrr_run("ext_P1_CO2_q20_moon", "moon", [[0, 10], [360, 10]], ext=_ext("P1"), atmosphere="moon")
    moon["params"]["atmosphere"] = "moon"
    X.add_derived([ctl, moon], {"ext_P1_CO2_q20_moon": 330})
    assert moon["metrics"]["knockdown_pct"] == pytest.approx(0.5)


# ---------------------------------------------------------------- nearest tie-break (plain over variants)
def test_plain_run_preferred_over_variant_on_tie():
    runs = [_run("ext_P1_CO2_q20_fan_off", "extinguisher", fan_on=False, ext=_ext("P1")),
            _run("ext_P1_CO2_q20_moon", "moon", atmosphere="moon", ext=_ext("P1")),
            _run("ext_P1_CO2_q20", "extinguisher", ext=_ext("P1"))]
    assert L.nearest(_index(runs), {"ext_position": "P1"})["run"]["id"] == "ext_P1_CO2_q20"
    assert L.nearest(_index(runs), {"ext_position": "P1", "fan_on": "false"})["run"]["id"] == "ext_P1_CO2_q20_fan_off"


def test_default_flyin_only_if_exists():
    assert X.DEFAULT_FLYIN is None or os.path.exists(X.DEFAULT_FLYIN)


# ---------------------------------------------------------------- export, then serve through the router
def test_exported_flow_is_served(tmp_path, monkeypatch):
    """A bundle built with flow files plays them: the router lists the run and serves its file."""
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient
    sys.path.insert(0, os.path.dirname(os.path.dirname(MIR)))
    from rag import sim_routes
    geo = tmp_path / "geo"
    flat = [[float(t), 0.0 if t < 30 else 20.0] for t in range(0, 361, 10)]
    _fake_run(geo / "runs", "ext360_control", flat)
    _fake_run(geo / "runs", "ext360_P1", flat)
    flow = geo / "viewer" / "flow"
    flow.mkdir(parents=True)
    (flow / "index.json").write_text(json.dumps({"ext360_P1": {"file": "flow/flow_ext360_P1.b64.txt",
                                                               "frames": 3, "bytes": 4}}))
    (flow / "flow_ext360_P1.b64.txt").write_text("QUJD")
    out = tmp_path / "bundle"
    assert X.main(["--geo", str(geo), "--out", str(out), "--flyin", str(tmp_path / "absent.html")]) == 0
    assert (out / "viewer" / "index.html").is_file()
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(out))
    monkeypatch.setattr(sim_routes, "DIST_VIEWER", tmp_path / "no_dist")
    monkeypatch.setattr(sim_routes, "V41_DIST", tmp_path / "no_v41_dist")
    c = TestClient(sim_routes.make_app())
    assert c.get("/api/sim/viewer").json() == {"built": True, "scenarios": ["ext360_P1"]}
    r = c.get("/mir/viewer/flow/flow_ext360_P1.b64.txt")
    assert r.status_code == 200 and r.text == "QUJD"
    page = c.get("/mir/viewer/")
    assert page.status_code == 200 and "<html" in page.text
    assert c.get("/mir/viewer/detail/soyuz_dm.json").status_code == 200


def test_export_without_flow_writes_no_viewer(tmp_path):
    """No flow files: no frozen page in the bundle, so the router keeps assembling the current one."""
    geo = tmp_path / "geo"
    _fake_run(geo / "runs", "ext360_control", [[float(t), 20.0] for t in range(0, 361, 10)])
    out = tmp_path / "bundle"
    assert X.main(["--geo", str(geo), "--out", str(out), "--flyin", str(tmp_path / "absent.html")]) == 0
    assert not (out / "viewer").exists()


def test_export_flow_from_other_folder(tmp_path):
    """--flow DIR reads the flow index and files from DIR (e.g. <geo>/viewer/flow_ext360)."""
    geo = tmp_path / "geo"
    _fake_run(geo / "runs", "ext360_control", [[float(t), 20.0] for t in range(0, 361, 10)])
    flow = geo / "viewer" / "flow_ext360"
    flow.mkdir(parents=True)
    (flow / "index.json").write_text(json.dumps({"ext360_control": {"file": "flow/flow_ext360_control.b64.txt",
                                                                    "frames": 2, "bytes": 4}}))
    (flow / "flow_ext360_control.b64.txt").write_text("QUJD")
    out = tmp_path / "bundle"
    assert X.main(["--geo", str(geo), "--flow", str(flow), "--out", str(out),
                   "--flyin", str(tmp_path / "absent.html")]) == 0
    d = L.load_index(str(out / "index.json"))
    assert L.get_run(d, "ext360_control")["flow"]["file"] == "flow/flow_ext360_control.b64.txt"
    assert (out / "viewer" / "flow" / "flow_ext360_control.b64.txt").read_text() == "QUJD"
    assert json.loads((out / "viewer" / "flow" / "index.json").read_text())["ext360_control"]["frames"] == 2
    assert (out / "viewer" / "index.html").is_file()


# ---------------------------------------------------------------- burn time and Soyuz hatch factors
def test_burn_and_hatch_default_to_the_cached_family():
    run = L.get_run(IDX, "ext360_P3")
    assert L.run_value(run, "burn_s") == 300 and L.run_value(run, "dm_hatch") == "open"
    r = L.nearest(IDX, {"ext_position": "P3", "burn_s": 300, "dm_hatch": "open"})
    assert r["match"] == "exact" and r["run"]["id"] == "ext360_P3"


@pytest.mark.parametrize("change", [{"burn_s": 90}, {"burn_s": 840}, {"dm_hatch": "closed"}])
def test_burn_or_hatch_change_is_not_exact(change):
    r = L.nearest(IDX, dict({"ext_position": "P3"}, **change))
    assert r["match"] == "nearest" and r["differences"][0]["factor"] in ("burn_s", "dm_hatch")


def test_hatch_is_normalised():
    assert L.normalize("dm_hatch", " Closed ") == "closed"
    with pytest.raises(ValueError):
        L.normalize("dm_hatch", "ajar")
    assert L.normalize("burn_s", "90") == 90


def test_sweep_over_burn():
    s = L.sweep(IDX, {"burn_s": [300, 90]})
    assert len(s["rows"]) == 8 and s["missing"] == [{"burn_s": 90}]
