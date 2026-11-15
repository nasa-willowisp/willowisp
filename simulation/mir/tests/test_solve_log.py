"""FDS .out parser (library/solve_log.py) on a tiny fixture log.

Run from the repo root:  python -m pytest simulation/mir/tests/test_solve_log.py
"""
import importlib.util
import json
import os

MIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(MIR, "tests", "fixtures", "tiny.out")


def _module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


S = _module("mir_solve_log", os.path.join(MIR, "library", "solve_log.py"))
DOC = S.parse_file(FIXTURE, "ext360_P2")


def test_header():
    assert DOC["id"] == "ext360_P2" and DOC["chid"] == "kvant1_ext360full_P2"
    assert DOC["processes"] == 2 and DOC["cells"] == 37268 and DOC["t_end_s"] == 360.0
    assert DOC["meshes"] == [{"mesh": 1, "cells": 18876}, {"mesh": 2, "cells": 18392}]
    assert DOC["completed"] is True
    assert DOC["wall_total_s"] == 245.879 and DOC["wall_stepping_s"] == 242.93


def test_steps():
    st = DOC["steps"]
    assert [s["step"] for s in st] == [1, 2, 1900, 1923]
    assert [s["t"] for s in st] == [0.22759, 0.47793, 355.90148, 360.0]
    assert st[0]["dt"] == 0.228 and st[-1]["dt"] == 0.0417
    assert st[0]["iters"] == 1 and st[0]["cfl"] == 0.2 and st[0]["vn"] == 0.039
    assert st[0]["vel_err"] == 0.022 and st[-1]["p_err"] == 0.14


def test_wall_clock_from_stamps():
    assert [s["wall"] for s in DOC["steps"]] == [0.0, 0.0, 240.0, 243.0]


def test_per_mesh_monitors():
    m = DOC["steps"][0]["meshes"]
    assert [x["mesh"] for x in m] == [1, 2]
    assert m[0] == {"mesh": 1, "cfl": 0.2, "div_max": 0.0006, "div_min": -1.2e-7, "vn": 0.039}
    assert m[1]["cfl"] == 0.027 and m[1]["div_max"] == -6.1e-10


def test_empty_or_unfinished_log():
    d = S.parse_out(" Fire Dynamics Simulator\n Job ID string    : x\n", "r")
    assert d["steps"] == [] and d["completed"] is False and d["wall_total_s"] is None


def test_midnight_wrap():
    t = "Current Date : November 15, 2026  23:59:58\n Time Step 1 November 16, 2026  00:00:03\n Step Size: 0.1E+00 s, Total Time: 0.1 s\n"
    assert S.parse_out(t)["steps"][0]["wall"] == 5.0


def test_build_writes_json(tmp_path):
    runs = tmp_path / "runs" / "ext360full_P2"
    runs.mkdir(parents=True)
    (runs / "kvant1_ext360full_P2.out").write_text(open(FIXTURE).read())
    bundle = tmp_path / "b"
    assert S.build(str(tmp_path / "runs"), str(bundle), ["ext360_P2", "ext360_P3"], "ext360full") == ["ext360_P2"]
    j = json.loads((bundle / "solve" / "ext360_P2.json").read_text())
    assert j["steps"][-1]["t"] == 360.0
