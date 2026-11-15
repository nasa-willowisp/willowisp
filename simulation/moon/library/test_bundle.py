"""Checks of the committed moon bundle (simulation/moon/bundle) against the Mir sample bundle's formats.

    /Users/eric/ws/0_misc/school/nasa_apps/willowisp/.venv/bin/python -m pytest simulation/moon/library/test_bundle.py

Needs numpy only. Decodes the fields the way rag/static/sim_fields.js does (offset + plane offset + (t * rows + r) * cols + c).
"""
import importlib.util
import json
import os

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
MOON = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(MOON))
BUNDLE = os.path.join(MOON, "bundle")
MIR = os.path.join(REPO, "simulation", "mir", "sample_bundle")
RID = "moon_baseline"
FIRE = (0.1, -1.1, 0.9)


def _json(*p):
    with open(os.path.join(*p), encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def meta():
    return _json(BUNDLE, "fields", "meta.json")


@pytest.fixture(scope="module")
def blob():
    return np.fromfile(os.path.join(BUNDLE, "fields", RID + ".bin"), np.uint8)


def decode(meta, blob, key, plane, t, u, v):
    """Value of field `key` on cut `plane` at time t (s), world coordinates (u, v) on the cut's own axes."""
    f = next(x for x in meta["fields"] if x["key"] == key)
    pl = meta["planes"][plane]
    cols, rows = pl["shape"]
    e, cm = pl["ext"], meta["cell_m"]
    c = int((u - e[0]) // cm)
    r = int((e[3] - v) // cm)          # r = 0 is the top row
    ti = meta["times"].index(t)
    b = int(blob[f["offset"] + meta["layout"]["plane_offsets"][plane] + (ti * rows + r) * cols + c])
    assert b >= 1
    s = (b - 1) / 254
    return f["lo"] + (f["hi"] - f["lo"]) * (s * s if f["scale"] == "sqrt" else s)


def test_index_loads_with_mir_library():
    spec = importlib.util.spec_from_file_location("mir_library", os.path.join(REPO, "simulation", "mir", "library", "library.py"))
    L = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(L)
    idx = L.load_index(BUNDLE)
    run = L.get_run(idx, RID)
    assert run and run["status"] == "done"
    hit = L.nearest(idx, {"gravity_m_s2": 1.62, "hrr_kw": 20, "fan_on": True})
    assert hit["run"]["id"] == RID and hit["match"] == "exact"
    assert L.sweep(idx, {"gravity_m_s2": [1.62, 0, 9.81]})["rows"][0]["id"] == RID


def test_index_key_sets_match_mir():
    mir, moon = _json(MIR, "index.json"), _json(BUNDLE, "index.json")
    assert set(moon) == set(mir)
    assert set(moon["geometry"]) == set(mir["geometry"])
    run_keys = set(mir["runs"][0])
    for r in moon["runs"]:
        assert set(r) == run_keys
    r = moon["runs"][0]
    assert set(r["params"]) - set(mir["runs"][0]["params"]) == {"gravity_m_s2"}   # the one new experiment property
    assert set(mir["runs"][0]["params"]) <= set(r["params"])
    assert r["params"] == {"gravity_m_s2": 1.62, "atmosphere": "moon", "o2": 0.3, "p_kpa": 70.3, "fan_on": True,
                           "fan_flow_m3_s": 0.1, "hrr_kw": 20, "burn_s": 300, "t_end_s": 600, "ext": None}
    assert moon["control"] == RID and moon["case"] == "moon_habitat" and moon["positions"] == {}
    assert moon["runs"][0]["flow"]["file"] == "flow/flow_moon_baseline.b64.txt"


def test_meta_key_sets_match_mir(meta):
    mir = _json(MIR, "fields", "meta.json")
    assert set(meta) == set(mir)
    assert meta["order"] == ["z", "y", "x"]
    for p in "zyx":
        assert set(meta["planes"][p]) == set(mir["planes"][p])
    assert set(meta["fields"][0]) == set(mir["fields"][0])
    assert set(meta["layout"]) == set(mir["layout"])
    assert set(meta["geo"][RID]) == set(mir["geo"]["ext360_control"])
    assert set(meta["files"][RID]) == set(mir["files"]["ext360_control"])
    assert [f["key"] for f in meta["fields"]] == ["T", "speed", "vis"] == [f["key"] for f in mir["fields"]][:3]


def test_layout_offsets_match_file_sizes(meta, blob):
    L = meta["layout"]
    nt = len(meta["times"])
    assert os.path.getsize(os.path.join(BUNDLE, "fields", RID + ".bin")) == L["bytes_per_run"] == len(meta["fields"]) * L["field_bytes"]
    sizes = {p: nt * meta["planes"][p]["shape"][0] * meta["planes"][p]["shape"][1] for p in meta["order"]}
    off = 0
    for p in meta["order"]:
        assert L["plane_offsets"][p] == off
        assert len(meta["planes"][p]["solid"]) == meta["planes"][p]["shape"][0] * meta["planes"][p]["shape"][1]
        off += sizes[p]
    assert off == L["field_bytes"]
    assert [f["offset"] for f in meta["fields"]] == [i * L["field_bytes"] for i in range(len(meta["fields"]))]
    voff = 0
    for p in meta["order"]:
        assert L["vel_plane_offsets"][p] == voff
        voff += 2 * sizes[p]
    assert os.path.getsize(os.path.join(BUNDLE, "fields", RID + ".v.bin")) == L["vel_bytes_per_run"] == voff
    assert blob.min() >= 1 or (blob == 0).sum() == 0


def test_temperature_at_fire_and_far(meta, blob):
    # the x = 0 cut passes the burner cell (x 0..0.2); the fire cell is at (y, z) = (-1.1, 0.9)
    hot = decode(meta, blob, "T", "x", 200, FIRE[1], FIRE[2])
    plume = max(decode(meta, blob, "T", "x", 200, FIRE[1], z) for z in (0.9, 1.1, 1.3, 1.5))
    far = decode(meta, blob, "T", "x", 200, 1.7, 0.5)
    amb0 = decode(meta, blob, "T", "x", 0, FIRE[1], FIRE[2])
    assert plume > 100, plume                  # burning rack face / plume, well above ambient
    assert 20 <= far < 40, far                 # far corner of the habitat, near the 22 C ambient
    assert abs(amb0 - 22) < 2, amb0            # nothing burns at t = 0
    assert hot > far + 10
    # visibility drops in the smoke and the plume rises (positive vertical velocity above the fire)
    assert decode(meta, blob, "vis", "x", 200, FIRE[1], 2.5) < 20


def test_walls_and_velocity(meta):
    x = meta["planes"]["x"]
    cols, rows = x["shape"]
    at = lambda y, z: x["solid"][int((5.6 - z) // 0.2) * cols + int((y + 2.2) // 0.2)]   # noqa: E731
    assert at(-1.5, 0.9) and not at(FIRE[1], FIRE[2]), "battery rack is solid, the fire cell next to it is gas"
    assert all(at(y, 2.5) for y in (-1.5, 0.0, 1.5)), "the deck between the two levels is solid across the section"
    v = np.fromfile(os.path.join(BUNDLE, "fields", RID + ".v.bin"), np.int8)
    ti = meta["times"].index(200)
    off = meta["layout"]["vel_plane_offsets"]["x"]
    c, r = int((FIRE[1] + 2.2) // 0.2), int((5.6 - 2.1) // 0.2)
    w = v[off + ((ti * 2 + 1) * rows + r) * cols + c] * meta["vmax"] / 127   # component 1 = vertical, + up
    assert w > 0.1, w


def test_series_solve_flow_files():
    s = _json(BUNDLE, "fields", RID + ".series.json")
    assert set(s) <= {"hrr", "devc", "mass"} and s["hrr"]["cols"][:2] == ["Time", "HRR"]
    assert "above_fire_temperature" in s["devc"]["cols"]
    sv = _json(BUNDLE, "solve", RID + ".json")
    assert sv["id"] == RID and sv["completed"] and sv["steps"]
    fi = _json(BUNDLE, "viewer", "flow", "index.json")
    assert fi[RID]["file"] == "flow/flow_moon_baseline.b64.txt"
    assert os.path.getsize(os.path.join(BUNDLE, "viewer", fi[RID]["file"])) > 1_000_000


def test_export_run_other_id(tmp_path):
    """export_run into a scratch bundle under another run id and gravity (what the job runner does)."""
    import sys
    sys.path.insert(0, HERE)
    import export as E
    run_dir = os.path.join(MOON, "runs", "baseline")
    if not os.path.isdir(run_dir):
        pytest.skip("no FDS run folder")
    E.export_run(run_dir, "moon_g0", {"gravity_m_s2": 0}, str(tmp_path), flow=False)
    E.export_run(run_dir, RID, {}, str(tmp_path), flow=False)
    idx = json.load(open(tmp_path / "index.json"))
    assert [r["id"] for r in idx["runs"]] == ["moon_g0", RID]
    assert idx["runs"][0]["label"].startswith("Orbit 0 m/s²")
    assert idx["factors"]["gravity_m_s2"] == [1.62, 0, 9.81]
    m = json.load(open(tmp_path / "fields" / "meta.json"))
    assert m["runs"] == ["moon_g0", RID] and set(m["files"]) == {"moon_g0", RID}
    assert (tmp_path / "fields" / "moon_g0.bin").stat().st_size == m["layout"]["bytes_per_run"]
