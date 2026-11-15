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
sys.path.insert(0, os.path.join(MIR, "simulation"))
import scenarios as SC  # noqa: E402


def _module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


L = _module("mir_library", os.path.join(LIB_DIR, "library.py"))
X = _module("mir_library_export", os.path.join(LIB_DIR, "export.py"))
IDX = L.load_index(MOCK)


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
    r = L.nearest(IDX, {"ext_position": "P2", "ext_agent": "N2", "ext_flow_l_s": 6})
    assert r["match"] == "exact" and r["distance"] == 0 and r["differences"] == []
    assert r["run"]["id"] == "ext_P2_N2_q6" and "series" not in r["run"]
    assert r["mock"] is True


def test_exact_match_from_http_strings():
    r = L.nearest(IDX, {"ext_position": "p1", "ext_agent": "co2", "ext_flow_l_s": "20", "fan_on": "false",
                        "hrr_kw": "", "atmosphere": "cabin"})
    assert r["run"]["id"] == "ext_P1_CO2_q20_fan_off" and r["match"] == "exact"


def test_nearest_with_differences():
    # P3 was only run with CO2 at 20 L/s: N2 at 20 L/s goes to the closest N2 run or to P3 CO2
    r = L.nearest(IDX, {"ext_position": "P3", "ext_agent": "N2", "ext_flow_l_s": 20})
    assert r["match"] == "nearest"
    got = {d["factor"]: (d["asked"], d["got"]) for d in r["differences"]}
    assert r["run"]["id"] == "ext_P3_CO2_q20"          # agent 5 < position 10
    assert got == {"ext_agent": ("N2", "CO2")} and r["distance"] == 5
    # 10 L/s sits between 6 and 20: |log2(6/10)| = 0.74 < |log2(20/10)| = 1, so q6
    r = L.nearest(IDX, {"ext_position": "P1", "ext_agent": "CO2", "ext_flow_l_s": 10})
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
    assert L.nearest(IDX, {"atmosphere": "moon"})["run"]["id"] == "moon_base"
    r = L.nearest(IDX, {"atmosphere": "moon", "ext_position": "P1", "ext_agent": "CO2", "ext_flow_l_s": 20})
    assert r["run"]["id"] == "ext_P1_CO2_q20_moon" and r["match"] == "exact"


def test_control_preferred_over_scenario():
    assert L.nearest(IDX, {})["run"]["id"] == "ext_control"
    assert L.nearest(IDX, {"ext_position": None})["run"]["id"] == "ext_control"
    assert L.nearest(IDX, {"ext_position": "none", "atmosphere": "cabin"})["run"]["id"] == "ext_control"
    # a scenario that matches better still wins
    assert L.nearest(IDX, {"fan_on": False})["run"]["id"] == "fan_off"
    assert L.nearest(IDX, {"hrr_kw": 40})["run"]["id"] == "hrr_40kw"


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
    assert L.get_run(IDX, "baseline")["series"]["hrr"]
    assert L.get_run(IDX, "nope") is None
    with pytest.raises(ValueError):
        L.nearest(IDX, {"colour": "red"})


# ---------------------------------------------------------------- sweep
def test_sweep_rows_and_missing():
    s = L.sweep(IDX, {"ext_position": ["P1", "P3"], "ext_agent": ["CO2", "N2"], "ext_flow_l_s": [6, 20]})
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
    s = L.sweep(IDX, {"ext_position": ["P1"], "ext_agent": ["CO2"], "ext_flow_l_s": [20],
                      "fan_on": [True], "atmosphere": ["cabin"], "hrr_kw": [20], "discharge_start_s": [60]})
    assert [r["id"] for r in s["rows"]] == ["ext_P1_CO2_q20"] and s["missing"] == []


def test_sweep_no_extinguisher_level():
    s = L.sweep(IDX, {"ext_position": [None], "atmosphere": ["cabin"]})
    ids = {r["id"] for r in s["rows"]}
    assert ids == {"baseline", "fan_off", "short_90s", "long_14min", "hrr_40kw", "ext_control"}


# ---------------------------------------------------------------- mock / export
REQUIRED_TOP = {"schema", "mock", "generated", "case", "atmospheres", "positions", "factors", "runs"}
REQUIRED_RUN = {"id", "label", "group", "params", "status", "metrics", "series", "flow"}
REQUIRED_PARAMS = {"atmosphere", "o2", "p_kpa", "fan_on", "fan_flow_m3_s", "hrr_kw", "burn_s", "t_end_s", "ext"}


def test_mock_schema():
    d = json.load(open(MOCK, encoding="utf-8"))
    assert REQUIRED_TOP <= set(d) and d["schema"] == "willowisp.mir.library/1" and d["mock"] is True
    assert d["case"] == "mir_kvant1_1997" and "synthetic" in d["note"]
    assert d["atmospheres"] == {"cabin": {"o2": 0.21, "p_kpa": 101.325, "label": "Mir cabin"},
                                "moon": {"o2": 0.30, "p_kpa": 70.3, "label": "Moon Base"}}
    assert list(d["positions"]) == ["P1", "P2", "P3", "P4", "P5", "P6"]
    for p in d["positions"].values():
        assert {"label", "about", "dir", "xyz"} <= set(p) and len(p["xyz"]) == 3
    assert d["positions"]["P1"]["dir"] == "-y" and d["positions"]["P1"]["xyz"] == [2.7, 1.4, -0.9]
    f = d["factors"]
    assert f["atmosphere"] == ["cabin", "moon"] and f["fan_on"] == [True, False] and f["hrr_kw"] == [20, 40]
    assert f["ext_position"] == [None, "P1", "P2", "P3", "P4", "P5", "P6"]
    assert f["ext_agent"] == ["CO2", "N2", "He"] and f["ext_flow_l_s"] == [2, 6, 20, 60]
    assert f["discharge_start_s"] == [60, 150]
    assert [r["id"] for r in d["runs"]] == list(SC.load()["scenarios"])
    for r in d["runs"]:
        assert REQUIRED_RUN <= set(r), r["id"]
        assert REQUIRED_PARAMS <= set(r["params"]), r["id"]
        assert r["status"] == "done" and r["flow"] is None
        assert 30 <= len(r["series"]["hrr"]) <= 50
        assert r["metrics"]["completed"] is True and "peak_hrr_kw" in r["metrics"]
        if r["group"] in ("extinguisher", "control") or r["id"].startswith("ext_"):
            for k in ("t_out_after_discharge_s", "mean_hrr_after_discharge_kw", "flame_base_min_o2",
                      "core_hatch_max_co2", "core_hatch_min_o2"):
                assert k in r["metrics"], (r["id"], k)
        if r["params"]["ext"]:
            for k in ("agent_kg", "flame_base_max_agent", "core_hatch_max_agent"):
                assert k in r["metrics"], (r["id"], k)


def _expected(rid):
    """Params implied by the scenario id alone."""
    e = {"atmosphere": "cabin", "fan_on": True, "hrr_kw": 20, "burn_s": 300, "t_end_s": 600, "ext": None,
         "group": "scenario"}
    m = re.match(r"ext_(P\d)_(CO2|N2|He)_q(\d+)(?:_(\w+))?$", rid)
    if rid == "ext_control":
        e.update(t_end_s=360, group="control")
    elif m:
        e.update(t_end_s=360, group="extinguisher",
                 ext={"position": m.group(1), "agent": m.group(2), "flow_l_s": int(m.group(3)),
                      "start_s": 60, "duration_s": 20})
        var = m.group(4)
        if var == "fan_off":
            e["fan_on"] = False
        elif var == "late":
            e["ext"]["start_s"] = 150
        elif var == "hrr40":
            e["hrr_kw"] = 40
        elif var == "moon":
            e.update(atmosphere="moon", group="moon")
        else:
            assert var is None, rid
    else:
        e.update({"fan_off": {"fan_on": False}, "short_90s": {"burn_s": 90}, "long_14min": {"burn_s": 840},
                  "hrr_40kw": {"hrr_kw": 40}, "baseline": {},
                  "moon_base": {"atmosphere": "moon", "group": "moon"}}[rid])
    return e


def test_mock_params_consistent_with_id():
    for r in IDX["runs"]:
        e, p = _expected(r["id"]), r["params"]
        assert r["group"] == e.pop("group"), r["id"]
        for k, v in e.items():
            assert p[k] == v, (r["id"], k, p[k], v)
        atm = IDX["atmospheres"][p["atmosphere"]]
        assert p["o2"] == atm["o2"] and p["p_kpa"] == atm["p_kpa"], r["id"]
        assert (p["fan_flow_m3_s"] > 0) == p["fan_on"]
        if p["ext"]:
            assert r["label"].startswith(f"{p['ext']['position']} {IDX['positions'][p['ext']['position']]['label']} · "
                                         f"{p['ext']['agent']} · {p['ext']['flow_l_s']} L/s"), r["label"]


def test_mock_extinguisher_numbers_are_monotone():
    """Synthetic t_out: better position, agent or more flow never puts the fire out later."""
    def t_out(rid):
        v = L.get_run(IDX, rid)["metrics"]["t_out_after_discharge_s"]
        return float("inf") if v is None else v
    for a in ("CO2", "N2", "He"):
        for p in ("P1", "P2"):
            seq = [t_out(f"ext_{p}_{a}_q{q}") for q in (2, 6, 20, 60)]
            assert seq == sorted(seq, reverse=True), (p, a, seq)
    seq = [t_out(f"ext_P{i}_CO2_q20") for i in range(1, 7)]
    assert seq == sorted(seq)


def test_export_mock_idempotent(tmp_path):
    assert X.main(["--mock", "--out", str(tmp_path)]) == 0
    first = (tmp_path / "index.json").read_bytes()
    assert X.main(["--mock", "--out", str(tmp_path)]) == 0
    assert (tmp_path / "index.json").read_bytes() == first
    # the committed mock is what --mock writes now
    assert first == open(MOCK, "rb").read(), "rerun: python simulation/mir/library/export.py --mock"
    assert not (tmp_path / "viewer").exists()


def test_export_real_statuses(tmp_path, monkeypatch):
    monkeypatch.setattr(X, "RUNS_DIR", str(tmp_path / "no_runs"))
    """Real mode with a fake results.json: done / failed / pending and the flattened metrics."""
    summ = {"completed": True, "t_last_s": 360.0, "peak_hrr_kw": 21.0,
            "extinguisher": {"position": "P1", "agent": "CO2", "flow": "q20", "agent_kg": 0.72,
                             "t_out_after_discharge_s": 3.0, "reignited_s": None}}
    res = {"scenarios": {"ext_P1_CO2_q20": {"summary": summ, "hrr": [[0, 0], [60, 20]], "t": [], "probes": {}},
                         "ext_control": {"summary": {"completed": False, "t_last_s": 100.0, "peak_hrr_kw": 20.0},
                                         "hrr": [[0, 0]], "t": [], "probes": {}},
                         "not_a_scenario": {"summary": {"completed": True}, "hrr": []}}}
    rp = tmp_path / "results.json"
    rp.write_text(json.dumps(res))
    out = tmp_path / "bundle"
    assert X.main(["--out", str(out), "--results", str(rp), "--flyin", str(tmp_path / "absent.html")]) == 0
    d = L.load_index(str(out / "index.json"))
    assert d["mock"] is False and REQUIRED_TOP <= set(d)
    assert L.get_run(d, "ext_P1_CO2_q20")["status"] == "done"
    assert L.get_run(d, "ext_control")["status"] == "running"   # not completed, t_last 100 < 360, no error line
    assert L.get_run(d, "baseline")["status"] == "pending" and L.get_run(d, "baseline")["metrics"] == {}
    assert L.get_run(d, "not_a_scenario") is None
    m = L.get_run(d, "ext_P1_CO2_q20")["metrics"]
    assert m["t_out_after_discharge_s"] == 3.0 and m["agent_kg"] == 0.72 and "extinguisher" not in m
    assert L.get_run(d, "ext_P1_CO2_q20")["series"]["hrr"] == [[0, 0], [60, 20]]
    assert not (out / "flyin.html").exists()
    r = L.nearest(d, {"ext_position": "P1"})
    assert r["run"]["id"] == "ext_P1_CO2_q20" and r["mock"] is False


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


def test_add_derived_outcomes():
    flat = [[0, 0], [30, 20], [60, 20], [120, 20], [330, 20], [360, 0]]
    ctl = _hrr_run("ext_control", "control", flat, core_hatch_max_co2=0.002)
    relit = _hrr_run("ext_P1_CO2_q20", "extinguisher", [[0, 0], [30, 20], [60, 20], [62, 2], [90, 1.8], [100, 18],
                     [330, 20], [360, 0]], ext=_ext("P1"), t_out_after_discharge_s=20.5, reignited_s=32.5,
                     core_hatch_max_co2=0.055)
    out = _hrr_run("o", "extinguisher", flat, ext=_ext("P2"), t_out_after_discharge_s=5.0, core_hatch_max_co2=0.003)
    red = _hrr_run("r", "extinguisher", [[0, 0], [30, 20], [60, 20], [61, 10], [330, 10], [360, 0]], ext=_ext("P3"),
                   core_hatch_max_co2=0.002)
    none = _hrr_run("n", "extinguisher", flat, ext=_ext("P4"), core_hatch_max_co2=0.002)
    runs = [ctl, relit, out, red, none]
    X.add_derived(runs, {r["id"]: 330 for r in runs})
    assert ctl["metrics"]["outcome"] is None and "knockdown_pct" not in ctl["metrics"]
    m = relit["metrics"]
    assert m["outcome"] == "relit" and m["min_hrr_after_discharge_kw"] == 1.8
    assert 0.2 < m["knockdown_pct"] < 0.6 and m["crew_co2_excess"] == pytest.approx(0.053)
    assert out["metrics"]["outcome"] == "out"
    assert red["metrics"]["outcome"] == "reduced" and red["metrics"]["knockdown_pct"] == pytest.approx(0.5, abs=0.02)
    assert none["metrics"]["outcome"] == "none" and none["metrics"]["knockdown_pct"] == 0.0
    assert none["metrics"]["knockdown_mean_hrr_kw"] == 20.0


def test_add_derived_without_control_and_not_done():
    r = _hrr_run("x", "extinguisher", [[0, 20], [360, 20]], ext=_ext("P1"), core_hatch_max_co2=0.01)
    p = _hrr_run("p", "extinguisher", [], ext=_ext("P1"))
    p["status"] = "pending"
    X.add_derived([r, p], {"x": 330})
    assert r["metrics"]["knockdown_pct"] is None and r["metrics"]["crew_co2_excess"] is None
    assert r["metrics"]["outcome"] == "none" and p["metrics"] == {}


def test_moon_uses_cabin_control_fallback():
    ctl = _hrr_run("ext_control", "control", [[0, 20], [360, 20]], core_hatch_max_co2=0.001)
    moon = _hrr_run("ext_P1_CO2_q20_moon", "moon", [[0, 10], [360, 10]], ext=_ext("P1"), atmosphere="moon")
    moon["params"]["atmosphere"] = "moon"
    X.add_derived([ctl, moon], {"ext_P1_CO2_q20_moon": 330})
    assert moon["metrics"]["knockdown_pct"] == pytest.approx(0.5)


def test_mock_derived_consistent():
    for r in IDX["runs"]:
        m = r["metrics"]
        if not r["params"]["ext"]:
            assert m["outcome"] is None, r["id"]
            continue
        t_out, back = m["t_out_after_discharge_s"], m.get("reignited_s")
        want = ("out" if back is None else "relit") if t_out is not None else (
            "reduced" if (m["knockdown_pct"] or 0) >= 0.2 else "none")
        assert m["outcome"] == want, r["id"]
        assert 0 <= m["knockdown_pct"] <= 1 and m["min_hrr_after_discharge_kw"] >= 0
    assert {r["metrics"]["outcome"] for r in IDX["runs"]} == {None, "out", "relit", "reduced", "none"}


# ---------------------------------------------------------------- nearest tie-break (plain over variants)
def test_plain_run_preferred_over_variant_on_tie():
    runs = [_run("ext_P1_CO2_q20_fan_off", "extinguisher", fan_on=False, ext=_ext("P1")),
            _run("ext_P1_CO2_q20_moon", "moon", atmosphere="moon", ext=_ext("P1")),
            _run("ext_P1_CO2_q20", "extinguisher", ext=_ext("P1"))]
    assert L.nearest(_index(runs), {"ext_position": "P1"})["run"]["id"] == "ext_P1_CO2_q20"
    assert L.nearest(_index(runs), {"ext_position": "P1", "fan_on": "false"})["run"]["id"] == "ext_P1_CO2_q20_fan_off"
    assert L.nearest(L.load_index(MOCK), {"ext_position": "P1"})["run"]["id"] == "ext_P1_CO2_q20"


def test_default_flyin_only_if_exists():
    assert X.DEFAULT_FLYIN is None or os.path.exists(X.DEFAULT_FLYIN)
