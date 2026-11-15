"""input_schema / normalise_inputs: validation of Goal A card edits. Standard library + pytest only."""
import json
import os
import sys

import pytest

MIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(MIR, "simulation"))
import scenarios as SC  # noqa: E402

C = SC.load()
SPOT = {"nozzle": {"spot": "P5"}}


def test_schema_json_and_enums():
    sch = SC.input_schema(C)
    json.dumps(sch)
    by = {i["key"]: i for i in sch}
    assert by["nozzle.spot"]["enum"] == ["P1", "P2", "P3", "P4", "P5", "P6"]
    assert by["nozzle.spot"]["positions"]["P5"]["dir"] == "-x"
    assert set(by["agent"]["enum"]) == {"CO2", "N2", "He", "Ar", "SF6"}
    ag = by["agent"]["agents"]
    assert ag["CO2"]["crew_toxic"] and ag["CO2"]["molar_mass_g_mol"] == pytest.approx(44.01)
    assert ag["Ar"]["psi"] is None and ag["Ar"]["psi_note"] and ag["N2"]["psi"] == "PSI-69"
    assert by["flow_l_s"]["default"] == 20 and by["start_s"]["default"] == 30
    assert all("enum_from" not in i for i in sch)


def test_defaults():
    s = SC.normalise_inputs(C, SPOT)
    assert s == {"nozzle": {"spot": "P5", "xyz": None, "aim": "-x"}, "agent": "CO2", "flow_l_s": 20.0,
                 "start_s": 30.0, "mode": "discharge", "fan_on": True, "hatch": "open", "timing": "continuous"}


def test_modes():
    n = SC.normalise_inputs(C, {"mode": "none"})
    assert n["nozzle"] is None and n["agent"] is None and n["flow_l_s"] is None and n["start_s"] is None
    assert n["fan_on"] and n["hatch"] == "open"
    f = SC.normalise_inputs(C, {**SPOT, "mode": "fan_off"})
    assert not f["fan_on"] and f["hatch"] == "open" and f["agent"] == "CO2"
    h = SC.normalise_inputs(C, {**SPOT, "mode": "hatch_closed"})
    assert not h["fan_on"] and h["hatch"] == "closed"


@pytest.mark.parametrize("a", ["co2", "CO₂", " Co2 ", "CO2"])
def test_agent_case_insensitive(a):
    assert SC.normalise_inputs(C, {**SPOT, "agent": a})["agent"] == "CO2"


@pytest.mark.parametrize("f,v", [(12, 12.0), (12.5, 12.5), ("7.5", 7.5), (" 30 ", 30.0)])
def test_flow_forms(f, v):
    assert SC.normalise_inputs(C, {**SPOT, "flow_l_s": f})["flow_l_s"] == v


def test_explicit_xyz():
    s = SC.normalise_inputs(C, {"nozzle": {"xyz": [2, "0.5", 0], "aim": "+y"}, "start_s": 0})
    assert s["nozzle"] == {"spot": None, "xyz": [2.0, 0.5, 0.0], "aim": "+y"} and s["start_s"] == 0.0


def test_preset_other_aim_kept():
    assert SC.normalise_inputs(C, {"nozzle": {"spot": "p2", "aim": "+z"}})["nozzle"]["aim"] == "+z"
    assert SC.normalise_inputs(C, {"nozzle": {"spot": "P2"}})["nozzle"]["aim"] == "+x"


@pytest.mark.parametrize("edits,frag", [
    ({"mode": "burst"}, "allowed: discharge"),
    ({"nozzle": {"spot": "P9"}}, "allowed: P1"),
    ({**SPOT, "agent": "Kr"}, "allowed: CO2"),
    ({**SPOT, "flow_l_s": 0.1}, "0.5 to 100 L/s"),
    ({**SPOT, "flow_l_s": 150}, "0.5 to 100 L/s"),
    ({**SPOT, "flow_l_s": "lots"}, "number"),
    ({**SPOT, "start_s": -1}, "0 to 240"),
    ({**SPOT, "start_s": 300}, "0 to 240"),
    ({"nozzle": {"xyz": [1, 2], "aim": "+x"}}, "3 numbers"),
    ({"nozzle": {"xyz": [1, 2, "a"], "aim": "+x"}}, "number"),
    ({"nozzle": {"xyz": [10, 0, 0], "aim": "+x"}}, "-4.2 to 9.2 m"),
    ({"nozzle": {"xyz": [0, 3, 0], "aim": "+x"}}, "-2.2 to 2.2 m"),
    ({"nozzle": {"xyz": [1, 0, 0], "aim": "up"}}, "invalid aim"),
    ({"nozzle": {"xyz": [1, 0, 0]}}, "needs nozzle.aim"),
    ({"nozzle": {"spot": "P1", "xyz": [1, 0, 0], "aim": "+x"}}, "not both"),
    ({"nozzle": {"aim": "+x"}}, "spot"),
    ({}, "needs a nozzle"),
    ({"mode": "fan_off"}, "needs a nozzle"),
    ({**SPOT, "duration_s": 20}, "no duration"),
    ({**SPOT, "colour": 1}, "unknown input"),
    ({"nozzle": {"spot": "P1", "speed": 3}}, "unknown nozzle field"),
])
def test_refusals(edits, frag):
    with pytest.raises(ValueError) as e:
        SC.normalise_inputs(C, edits)
    assert frag in str(e.value)


def test_mass_flow_uses_flow_l_s():
    import copy
    D = copy.deepcopy(C)
    D["extinguisher"].update(agent="CO2", flow="q20", flow_l_s=None)
    base = SC.agent_mass_flow(D)
    D["extinguisher"]["flow_l_s"] = 20
    assert SC.agent_mass_flow(D) == pytest.approx(base)
    D["extinguisher"]["flow_l_s"] = 10
    assert SC.agent_mass_flow(D) == pytest.approx(base / 2)
