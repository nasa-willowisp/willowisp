"""Consistency checks for the Kvant-1 fire case. Needs only numpy + pytest.

Run from the repo root:  python -m pytest simulation/mir/tests
"""
import glob
import json
import os
import re
import sys

import numpy as np
import pytest

MIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAD = os.path.join(MIR, "geometry", "cad")
INPUTS = os.path.join(MIR, "simulation", "inputs")
sys.path.insert(0, os.path.join(MIR, "simulation"))
import scenarios as SC  # noqa: E402


def _json(*p):
    with open(os.path.join(MIR, *p)) as f:
        return json.load(f)


REPORT = _json("geometry", "cad", "report.json")
PARTS = _json("geometry", "parts.json")
COND = SC.load()                      # conditions.json with the extinguisher sweep expanded
SCENARIOS = list(COND["scenarios"])
EXT = [s for s in SCENARIOS if SC.apply_scenario(COND, s)["extinguisher"]["enabled"]]
EXT_AGENT = [s for s in EXT if SC.apply_scenario(COND, s)["extinguisher"]["agent"]]
TAGS = {"CONFIRMED", "SECONDARY", "ESTIMATED"}


# ---------------------------------------------------------------- 1. report
def test_report_numbers():
    c = REPORT["checks"]
    assert abs(c["kvant1_sealed_volume_m3"]["model"] - 40.0) <= 1.0
    assert c["kvant1_length_mm"]["model"] == 5800
    assert c["kvant1_max_outer_dia_mm"]["model"] <= 4150
    assert 55 <= c["gas_domain_volume_m3"] <= 70


# ---------------------------------------------------------------- 2. STLs
def _read_ascii_stl(path):
    with open(path) as f:
        txt = f.read()
    v = re.findall(r"vertex\s+(\S+)\s+(\S+)\s+(\S+)", txt)
    a = np.array(v, dtype=float).reshape(-1, 3, 3)
    return a


STLS = sorted(glob.glob(os.path.join(CAD, "*.stl")))


def test_stl_files_present():
    assert len(STLS) >= 10


@pytest.mark.parametrize("path", STLS, ids=[os.path.basename(p) for p in STLS])
def test_stl_closed_and_outward(path):
    tri = _read_ascii_stl(path)
    nt = len(tri)
    assert nt > 0
    q = np.round(tri.reshape(-1, 3) / 1e-3).astype(np.int64)  # 1e-3 m weld
    _, idx = np.unique(q, axis=0, return_inverse=True)
    idx = np.asarray(idx).reshape(nt, 3)
    e = np.concatenate([idx[:, [0, 1]], idx[:, [1, 2]], idx[:, [2, 0]]])
    e.sort(axis=1)
    _, counts = np.unique(e, axis=0, return_counts=True)
    bad = int((counts != 2).sum())
    assert bad <= 6, f"{bad} non-manifold edges"
    vol = np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6.0
    assert vol > 0, f"signed volume {vol} (inward normals?)"


# ---------------------------------------------------------------- 3. parts
def test_parts_parameters_tagged():
    params = PARTS["parameters"]
    assert params
    for name, p in params.items():
        assert "value" in p, name
        assert p.get("tag") in TAGS, f"{name}: tag {p.get('tag')}"
        assert isinstance(p.get("source"), str) and p["source"].strip(), name


# ---------------------------------------------------------------- 4. conditions
def _walk(o, path=""):
    if isinstance(o, dict):
        yield path, o
        for k, v in o.items():
            yield from _walk(v, f"{path}.{k}" if path else k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from _walk(v, f"{path}[{i}]")


def test_conditions_values_tagged():
    n = 0
    for path, d in _walk(COND):
        if "value" in d:
            n += 1
            assert "tag" in d and "source" in d, path
    assert n > 10


def _resolve(root, dotted):
    cur = root
    for k in dotted.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return False
        cur = cur[k]
    return True


@pytest.mark.parametrize("name", SCENARIOS)
def test_scenario_changes_resolve(name):
    for key in COND["scenarios"][name]["changes"]:
        assert _resolve(COND, key), f"{name}: {key}"


def _t_end(name):
    t = COND["fire_source"]["timing"]["t_end_s"]["value"]
    ch = COND["scenarios"][name]["changes"]
    return ch.get("fire_source.timing.t_end_s", t)


# ---------------------------------------------------------------- 5. FDS text
def _fds(name):
    path = os.path.join(INPUTS, f"kvant1_{name}.fds")
    assert os.path.isfile(path), path
    with open(path) as f:
        return f.read().splitlines()


def _code(line):
    return line.split("!", 1)[0]


@pytest.mark.parametrize("name", SCENARIOS)
def test_fds_structure(name):
    lines = _fds(name)
    for n, ln in enumerate(lines, 1):
        assert _code(ln).count("&") <= 1, f"line {n}: two namelist groups: {ln[:80]}"
    code = [_code(l) for l in lines]
    vents = [l for l in code if l.lstrip().startswith("&VENT")]
    assert sum("SURF_ID='OPEN'" in l for l in vents) == 1
    assert sum("'CANDLE'" in l for l in vents) == 1
    meshes = [l for l in code if l.lstrip().startswith("&MESH")]
    assert len(meshes) == (3 if name in EXT else COND["mesh"]["n_mpi"])
    m = [re.search(r"T_END\s*=\s*([-+0-9.eE]+)", l) for l in code if l.lstrip().startswith("&TIME")]
    m = [x for x in m if x]
    assert len(m) == 1
    assert float(m[0].group(1)) == float(_t_end(name))
    fans = [l for l in vents if "FAN_SUPPLY" in l]
    if _fan_off(name):
        assert not fans
    else:
        assert len(fans) == 1
    comb = [l for l in code if l.lstrip().startswith("&COMB")]
    assert len(comb) == 1
    assert ("SUPPRESSION=.FALSE." in comb[0]) == (name not in EXT)


def _fan_off(name):
    return SC.value(SC.apply_scenario(COND, name)["boundaries"]["cabin_fan"]["volume_flow_m3_s"]) == 0


# ---------------------------------------------------------------- 6. vents on solid faces
GRID = np.load(os.path.join(INPUTS, "fds_grid.npz"))


def _vent_xb(name, surf):
    for ln in _fds(name):
        c = _code(ln)
        if c.lstrip().startswith("&VENT") and f"'{surf}'" in c:
            m = re.search(r"XB\s*=\s*([^A-Za-z/]+)", c)
            xb = [float(x) for x in m.group(1).replace(",", " ").split()]
            assert len(xb) == 6
            return xb
    return None


def _assert_on_solid_face(xb):
    fluid, o, dx = GRID["fluid"], np.asarray(GRID["origin"], float), np.asarray(GRID["dx"], float)
    if dx.ndim == 0:
        dx = np.full(3, float(dx))
    lo, hi = np.array(xb[0::2]), np.array(xb[1::2])
    flat = np.where(np.isclose(lo, hi))[0]
    assert len(flat) == 1, f"vent is not planar: {xb}"
    a = int(flat[0])
    plane = (lo[a] - o[a]) / dx[a]
    k = int(round(plane))
    assert abs(plane - k) < 1e-6, "vent plane is not on a grid line"
    ranges = []
    for ax in range(3):  # ax order x,y,z -> array index [k,j,i] = [z,y,x]
        if ax == a:
            ranges.append(None)
        else:
            i0 = int(np.floor((lo[ax] - o[ax]) / dx[ax] + 1e-6))
            i1 = int(np.ceil((hi[ax] - o[ax]) / dx[ax] - 1e-6))
            ranges.append(range(i0, i1))
    n = 0
    for u in ranges[(a + 1) % 3]:
        for w in ranges[(a + 2) % 3]:
            cell = [0, 0, 0]
            cell[(a + 1) % 3], cell[(a + 2) % 3] = u, w
            sides = []
            for side in (k - 1, k):
                cell[a] = side
                i, j, kk = cell
                sides.append(bool(fluid[kk, j, i]))
            assert sides[0] != sides[1], f"vent cell {cell} not on a gas/solid face (sides fluid={sides})"
            n += 1
    assert n > 0


@pytest.mark.parametrize("name", SCENARIOS)
def test_candle_on_solid_face(name):
    xb = _vent_xb(name, "CANDLE")
    assert xb is not None
    _assert_on_solid_face(xb)


@pytest.mark.parametrize("name", [s for s in SCENARIOS if not _fan_off(s)])
def test_fan_on_solid_face(name):
    xb = _vent_xb(name, "FAN_SUPPLY")
    assert xb is not None
    _assert_on_solid_face(xb)


# ---------------------------------------------------------------- 7. extinguisher sweep
def test_sweep_size():
    sw = COND["sweeps"]
    s1, s2 = sw["stage1"], sw["stage2"]
    runs = {(p, a, q) for s in (s1, s2) for p in s["positions"] for a in s["agents"] for q in s["flows"]}
    assert len(EXT) == 1 + len(runs) + len(sw["stage3"]["variants"])
    assert set(EXT) - set(EXT_AGENT) == {sw["stage0"]["name"]}
    for s in EXT:
        assert os.path.isfile(os.path.join(INPUTS, f"kvant1_{s}.fds")), s
    stale = {os.path.basename(f)[7:-4] for f in glob.glob(os.path.join(INPUTS, "kvant1_ext_*.fds"))} - set(EXT)
    assert not stale, f"inputs not in conditions.json: {sorted(stale)}"


def _xbs(name, prefix, surf=None):
    out = []
    for ln in _fds(name):
        c = _code(ln)
        if c.lstrip().startswith(prefix) and (surf is None or f"'{surf}'" in c):
            out.append([float(x) for x in re.search(r"XB\s*=\s*([^A-Za-z/]+)", c).group(1).replace(",", " ").split()])
    return out


def _on_bracket(xb, brackets):
    lo, hi = np.array(xb[0::2]), np.array(xb[1::2])
    a = int(np.where(np.isclose(lo, hi))[0][0])
    for ob in brackets:
        olo, ohi = np.array(ob[0::2]), np.array(ob[1::2])
        others = [i for i in range(3) if i != a]
        if (np.isclose(lo[a], olo[a]) or np.isclose(lo[a], ohi[a])) and all(
                olo[i] - 1e-9 <= lo[i] and hi[i] <= ohi[i] + 1e-9 for i in others):
            return True
    return False


@pytest.mark.parametrize("name", EXT_AGENT)
def test_nozzle_on_a_solid_face_and_mass_flow(name):
    C = SC.apply_scenario(COND, name)
    vents = _xbs(name, "&VENT", "AGENT")
    brackets = [b for b, l in zip(_xbs(name, "&OBST"), [l for l in _fds(name) if _code(l).lstrip().startswith("&OBST")])
                if "nozzle bracket" in l]
    assert vents
    for xb in vents:
        if not _on_bracket(xb, brackets):
            _assert_on_solid_face(xb)
    # agent mass flow written into the SURF matches the flow level
    surf = [_code(l) for l in _fds(name) if _code(l).lstrip().startswith("&SURF") and "ID='AGENT'" in _code(l)]
    assert len(surf) == 1
    flux = float(re.search(r"MASS_FLUX\(1\)\s*=\s*([-+0-9.eE]+)", surf[0]).group(1))
    area = sum(sorted(abs(x[2 * i + 1] - x[2 * i]) for i in range(3))[1] *
               sorted(abs(x[2 * i + 1] - x[2 * i]) for i in range(3))[2] for x in vents)
    assert flux * area == pytest.approx(SC.agent_mass_flow(C), rel=2e-3)
    # every nozzle but the fan-duct one is inside the fire-zone mesh, on its grid
    Z = C["extinguisher"]["fire_zone_mesh"]
    f = SC.value(Z["dx_m"])
    if C["extinguisher"]["positions"][C["extinguisher"]["position"]]["kind"] != "fan":
        for xb in vents:
            assert Z["x0_m"] - 1e-9 <= min(xb[0:2]) and max(xb[0:2]) <= Z["x1_m"] + 1e-9
            for v in xb:
                assert abs(v / f - round(v / f)) < 1e-6, xb


@pytest.mark.parametrize("name", EXT)
def test_extinction_and_probes(name):
    code = [_code(l) for l in _fds(name)]
    reac = [l for l in code if l.lstrip().startswith("&REAC")]
    assert len(reac) == 1 and "CRITICAL_FLAME_TEMPERATURE" in reac[0]
    # an AIT stops extinguished fuel re-igniting everywhere (FDS default -273 C); it must stay below
    # the candle jet's temperature, which is the pilot that lights the fire
    ait = re.search(r"AUTO_IGNITION_TEMPERATURE\s*=\s*([-+0-9.eE]+)", reac[0])
    candle = [l for l in code if l.lstrip().startswith("&SURF") and "ID='CANDLE'" in l][0]
    tjet = float(re.search(r"TMP_FRONT\s*=\s*([-+0-9.eE]+)", candle).group(1))
    assert ait and COND["initial_conditions"]["temperature_c"]["value"] < float(ait.group(1)) < tjet
    ids = re.findall(r"&DEVC ID='([^']+)'", "\n".join(code))
    assert len(ids) == len(set(ids)), "duplicate DEVC ids"
    assert "flame_base_oxygen" in ids
    assert ("flame_base_agent" in ids) == (name in EXT_AGENT)
