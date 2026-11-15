"""Goal A case builder: one setup dict -> .fds text. Needs numpy + pytest only (reuses the stored voxel grid).

Run from the repo root:  .venv/bin/python -m pytest simulation/mir/tests/test_goal_a_case.py -q
"""
import os
import re
import sys

import numpy as np
import pytest

MIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(MIR, "simulation"))
import make_inputs as MI  # noqa: E402

C0, V, P = MI.load_context()
T_IGN, T_END = 30.0, 360.0
T0 = T_IGN + 30.0                                                  # default start_s = 30


def setup(**kw):
    s = {"nozzle": {"spot": "P5", "xyz": None, "aim": "-x"}, "agent": "CO2", "flow_l_s": 20,
         "mode": "discharge", "fan_on": True, "hatch": "open", "timing": "continuous"}
    s.update(kw)
    return s


def build(tmp_path, s):
    path = tmp_path / "case.fds"
    MI.write_goal_a(str(path), "case", s, C0, V, P)
    return path.read_text().splitlines()


def lines_of(L, key):
    return [ln for ln in L if ln.startswith(key)]


def xb(ln):
    return [float(v) for v in re.search(r"XB=([-\d.]+(?:,[-\d.]+){5})", ln).group(1).split(",")]


def ramp(L):
    return [(float(re.search(r"T=([\d.]+)", r).group(1)), float(re.search(r"F=([\d.]+)", r).group(1)))
            for r in lines_of(L, "&RAMP ID='AGENT'")]


def agent_vents(L):
    return [ln for ln in L if ln.startswith("&VENT") and "SURF_ID='AGENT'" in ln]


@pytest.mark.parametrize("agent,flow,spec", [("CO2", 2, "CARBON DIOXIDE"), ("N2", 6, "NITROGEN"),
                                             ("He", 60, "HELIUM"), ("CO2", 20, "CARBON DIOXIDE"),
                                             ("CO2", 12.5, "CARBON DIOXIDE"), ("Ar", 20, "ARGON"),
                                             ("SF6", 8, "SULFUR HEXAFLUORIDE")])
def test_continuous_ramp_spec_and_flux(tmp_path, agent, flow, spec):
    L = build(tmp_path, setup(agent=agent, flow_l_s=flow))
    r = ramp(L)
    assert r[0] == (T0, 0) and r[1] == (T0 + 1, 1)
    assert r[-1] == (T_END, 1) and all(f == 1 for t, f in r[1:])      # no ramp-down before T_END
    assert f"T_END={T_END:g}" in " ".join(lines_of(L, "&TIME"))
    assert any(ln.startswith("&SPEC ID='AGENT'") and spec in ln for ln in L)
    surf = lines_of(L, "&SURF ID='AGENT'")[0]
    flux = float(re.search(r"MASS_FLUX\(1\)=([\d.]+)", surf).group(1))
    vol_area = sum(MI.vent_area(xb(v)) for v in agent_vents(L))
    molar = {"CO2": 44.01, "N2": 28.013, "He": 4.003, "Ar": 39.948, "SF6": 146.06}[agent] / 1000
    mdot = flow / 1000 * 101325 * molar / (8.314462618 * 298.15)
    assert flux * vol_area == pytest.approx(mdot, rel=2e-3)
    assert "continuous from 60" in surf and f"{agent} {flow:g} L/s" in surf
    mass = [ln for ln in L if ln.startswith("! agent mass used = flow x time:")][0]
    assert f"x {T_END - T0:g} s = {mdot * (T_END - T0):.3f} kg" in mass


@pytest.mark.parametrize("start_s,t0", [(0, 30.0), (30, 60.0), (100, 130.0)])
def test_start_s_moves_ramp(tmp_path, start_s, t0):
    r = ramp(build(tmp_path, setup(start_s=start_s)))
    assert r[0] == (t0, 0) and r[1] == (t0 + 1, 1) and r[-1] == (T_END, 1)


def test_inconsistent_setup_refused(tmp_path):
    with pytest.raises(ValueError):
        build(tmp_path, setup(flow_l_s=500))
    with pytest.raises(ValueError):
        build(tmp_path, setup(agent="Kr"))


def test_preset_nozzle_uses_existing_path(tmp_path):
    L = build(tmp_path, setup())
    v = agent_vents(L)
    assert len(v) == 1 and "P5 downstream bracket (-x)" in v[0]
    b = xb(v[0])
    assert b[0] == b[1]                                           # a plane normal to x
    assert any("nozzle bracket" in ln for ln in L)


def test_explicit_nozzle_cell_and_direction(tmp_path):
    for aim, axis, sgn in (("+x", 0, 1), ("-x", 0, -1), ("+y", 1, 1), ("-z", 2, -1)):
        pt = [2.57, 0.31, -0.83]
        L = build(tmp_path, setup(nozzle={"spot": None, "xyz": pt, "aim": aim}))
        (vent,) = agent_vents(L)
        assert "explicit nozzle (2.57,0.31,-0.83) aim " + aim in vent
        b = xb(vent)
        lo, hi = b[0::2], b[1::2]
        assert lo[axis] == hi[axis]
        for a in range(3):
            if a != axis:                                         # transverse cell holds the point, 0.1 m (fire zone)
                assert hi[a] - lo[a] == pytest.approx(0.1) and lo[a] - 1e-9 <= pt[a] <= hi[a] + 1e-9
        assert abs(lo[axis] - pt[axis]) <= 0.05 + 1e-9            # snapped to the nearest grid line
        body = [xb(ln) for ln in L if ln.startswith("&OBST") and "nozzle" in ln]
        assert len(body) == 1
        bl, bh = body[0][0::2], body[0][1::2]
        assert bh[axis] - bl[axis] == pytest.approx(0.1)
        # the body is behind the vent: the vent plane is its face on the aim side
        assert (bh[axis] if sgn > 0 else bl[axis]) == pytest.approx(lo[axis])


def test_explicit_nozzle_outside_fire_zone_uses_screening_cell(tmp_path):
    L = build(tmp_path, setup(nozzle={"spot": None, "xyz": [1.0, 0.1, 0.1], "aim": "+x"}))
    b = xb(agent_vents(L)[0])
    assert b[3] - b[2] == pytest.approx(0.2) and b[5] - b[4] == pytest.approx(0.2)


def test_preset_with_other_aim_becomes_explicit(tmp_path):
    L = build(tmp_path, setup(nozzle={"spot": "P2", "xyz": None, "aim": "+z"}))
    (vent,) = agent_vents(L)
    assert "explicit nozzle" in vent and "aim +z" in vent
    b = xb(vent)
    assert b[4] == b[5]


def test_nozzle_pointing_into_a_wall_is_refused(tmp_path):
    with pytest.raises(ValueError):
        build(tmp_path, setup(nozzle={"spot": None, "xyz": [2.5, 2.15, 0.0], "aim": "+y"}))


@pytest.mark.parametrize("fan_on,present", [(True, True), (False, False)])
def test_fan_vent(tmp_path, fan_on, present):
    L = build(tmp_path, setup(fan_on=fan_on))
    assert any("SURF_ID='FAN_SUPPLY'" in ln for ln in L if ln.startswith("&VENT")) is present


def test_mode_fan_off(tmp_path):
    L = build(tmp_path, setup(mode="fan_off", fan_on=False))
    assert not any("FAN_SUPPLY" in ln for ln in L) and len(agent_vents(L)) == 1


def test_hatch_open_has_no_obst_or_zone(tmp_path):
    L = build(tmp_path, setup())
    assert not any("core hatch closed" in ln or ln.startswith("&ZONE") for ln in L)


def test_hatch_closed(tmp_path):
    L = build(tmp_path, setup(mode="hatch_closed", hatch="closed"))
    obst = [xb(ln) for ln in L if ln.startswith("&OBST") and "core hatch closed" in ln]
    assert obst and all(b[0] == -0.2 and b[1] == 0.0 for b in obst)
    area = sum((b[3] - b[2]) * (b[5] - b[4]) for b in obst)
    assert area == pytest.approx(12 * 0.04)                        # the 12 open throat cells
    zone = lines_of(L, "&ZONE")
    assert len(zone) == 1 and "ID='KVANT'" in zone[0] and "LEAK_AREA(0)=0.001" in zone[0] and "ESTIMATED" in zone[0]
    k, j, i = MI.cell_index(V, (3.0, 0.0, 0.0))
    assert V["fluid"][k, j, i]                                     # the zone point is gas
    assert any("SURF_ID='OPEN'" in ln for ln in L if ln.startswith("&VENT"))
    assert not any("FAN_SUPPLY" in ln for ln in L)                 # closed hatch implies fan off
    assert len(agent_vents(L)) == 1                                # still discharging


def test_velocity_device_at_flame_base(tmp_path):
    for s in (setup(), setup(mode="none", nozzle=None, agent=None, flow_l_s=None)):
        L = build(tmp_path, s)
        d = lines_of(L, "&DEVC ID='flame_base_velocity'")
        assert len(d) == 1 and "QUANTITY='VELOCITY'" in d[0] and "XYZ=2.45,0.75,-0.95" in d[0]


def test_mode_none_has_no_agent(tmp_path):
    L = build(tmp_path, setup(mode="none", nozzle=None, agent=None, flow_l_s=None))
    assert not any("'AGENT'" in ln for ln in L if not ln.startswith("&DEVC"))
    assert not any(ln.startswith("! agent mass") for ln in L)
    assert "EXTINCTION_MODEL='EXTINCTION 2'" in "\n".join(L)       # baseline still has extinction on
    assert any(ln.startswith("&MESH ID='FIRE_ZONE'") for ln in L)


def test_old_burst_behaviour_unchanged(tmp_path):
    import scenarios as SC
    C = SC.apply_scenario(C0, "ext_P1_CO2_q20")
    path = tmp_path / "old.fds"
    MI.write_fds(str(path), "ext_P1_CO2_q20", C, V, P)
    L = path.read_text().splitlines()
    assert ramp(L) == [(60.0, 0), (61.0, 1), (80.0, 1), (81.0, 0)]
    assert not any("flame_base_velocity" in ln or ln.startswith("&ZONE") for ln in L)


@pytest.mark.parametrize("agent,prim", [("He", "HELIUM"), ("Ar", "ARGON"), ("SF6", "SULFUR HEXAFLUORIDE")])
def test_primitive_species_declared_before_agent(tmp_path, agent, prim):
    """FDS 6.11 stops with ERROR(168) 'Sub-species 1 not found' unless a primitive outside the default simple chemistry
    is declared before the lumped AGENT (checked with FDS 6.11.1 on 2026-11-15)."""
    L = build(tmp_path, setup(agent=agent))
    i = next(k for k, l in enumerate(L) if l.startswith(f"&SPEC ID='{prim}' /"))
    j = next(k for k, l in enumerate(L) if l.startswith("&SPEC ID='AGENT'"))
    assert i < j


def test_co2_n2_need_no_declaration(tmp_path):
    for agent in ("CO2", "N2"):
        L = build(tmp_path, setup(agent=agent))
        assert not any(l.startswith("&SPEC ID='CARBON DIOXIDE' /") or l.startswith("&SPEC ID='NITROGEN' /") for l in L)
