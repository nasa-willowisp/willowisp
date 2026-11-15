"""HTTP tests for the Goal A validation endpoints (POST /api/sim/validate, /api/sim/kpi) and the propose_setup_runs tool.
A fixture run library stands in for the real one; the geometry grid and scene.json presets are the real ones."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag import goal_a, sim_routes

BASE = {"id": "baseline", "stage": "extinguisher case", "timing": "none",
        "setup": {"spot": None, "agent": None, "flow": None, "fan": True, "fire": 20},
        "metrics": {"hrr_after": 20.0, "crew_co2": 0.006, "crew_min_o2": 0.194}}
GA = {"id": "ga_P5_CO2_q20", "stage": "extinguisher case", "timing": "continuous",
      "setup": {"spot": "P5", "agent": "CO2", "flow": 20, "fan": True, "fire": 20},
      "metrics": {"hrr_after": 9.0, "crew_co2": 0.019, "crew_min_o2": 0.18}}
BURST = {"id": "old_P4_CO2_q20", "stage": "extinguisher case", "timing": "burst 60 s start, 20 s",
         "setup": {"spot": "P4", "agent": "CO2", "flow": 20, "fan": True, "fire": 20},
         "metrics": {"hrr_after": 12.0, "crew_co2": 0.01, "crew_min_o2": 0.19}}
FANOFF = {"id": "ga_P5_CO2_q20_fanoff", "stage": "extinguisher case", "timing": "continuous",
          "setup": {"spot": "P5", "agent": "CO2", "flow": 20, "fan": False, "fire": 20},
          "metrics": {"hrr_after": 15.0, "crew_co2": 0.02, "crew_min_o2": 0.185}}
LIB = {"source": "fixture", "runs": [BASE, GA, BURST, FANOFF], "levels": {}, "nozzles": {}}


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(sim_routes, "library", lambda: LIB)
    app = FastAPI()
    app.include_router(sim_routes.router)
    return TestClient(app)


def validate(client, edits, **kw):
    r = client.post("/api/sim/validate", json={"edits": edits, **kw})
    assert r.status_code == 200
    return r.json()


P5 = {"spot": "P5"}


def test_preset_p5_exact(client):
    j = validate(client, {"nozzle": P5, "agent": "CO2", "flow_l_s": 20})
    assert j["accepted"] is True
    assert j["setup"]["nozzle"] == {"spot": "P5", "xyz": None, "aim": "-x"}
    assert (j["setup"]["agent"], j["setup"]["flow_l_s"], j["setup"]["mode"]) == ("CO2", 20, "discharge")
    assert j["setup"]["fan_on"] is True and j["setup"]["hatch"] == "open" and j["setup"]["timing"] == "continuous"
    assert j["geometry"] is None
    assert j["library"]["kind"] == "exact" and j["library"]["run"] == "ga_P5_CO2_q20" and j["library"]["differences"] == []
    assert j["card_library"] == "exists" and j["fds_minutes"] is None
    k = j["kpi"]
    assert k["knockdown"]["value_pct"] == 45.0 and k["knockdown"]["pass"] is True
    assert k["crew_co2"]["value_pct"] == 1.9 and k["crew_co2"]["pass"] is True
    assert k["crew_min_o2"]["value_pct"] == 18.0 and k["crew_min_o2"]["pass"] is True
    assert k["all_pass"] is True
    assert j["apply"]["spot"] == "P5" and j["apply"]["nozzle"] is None


def test_preset_other_aim(client):
    j = validate(client, {"nozzle": {"spot": "P5", "aim": "+y"}, "agent": "CO2", "flow_l_s": 20}, name="P5 up")
    assert j["accepted"] is True
    assert j["library"]["kind"] == "nearest" and j["library"]["run"] == "ga_P5_CO2_q20"
    assert j["library"]["differences"] == ["aim +y vs -x"]
    assert j["card_library"] == "new FDS run" and j["fds_minutes"] == goal_a.FDS_MINUTES_PER_RUN
    assert j["kpi"] is None
    n = j["apply"]["nozzle"]
    assert n["xyz"] == [3.3, 0.95, -0.95] and n["aim"] == "+y" and n["label"] == "P5 up"
    assert j["apply"]["spot"] == "P5"


def test_xyz_in_air(client):
    j = validate(client, {"nozzle": {"xyz": [2.9, -0.3, -0.95], "aim": "+y"}, "agent": "N2", "flow_l_s": 6})
    assert j["accepted"] is True
    g = j["geometry"]
    assert g["checked"] and g["in_air"] and "snapped_from" not in g
    assert g["xyz"] == [2.9, -0.3, -0.95]
    assert g["nearest_spot"][0] in sim_routes._presets()
    assert j["setup"]["nozzle"] == {"spot": None, "xyz": [2.9, -0.3, -0.95], "aim": "+y"}
    assert j["card_library"] == "new FDS run" and j["fds_minutes"]
    assert j["apply"]["nozzle"]["xyz"] == [2.9, -0.3, -0.95]


def test_xyz_snapped_and_far_outside(client):
    j = validate(client, {"nozzle": {"xyz": [2.5, -1.8, -0.95], "aim": "+y"}, "agent": "CO2", "flow_l_s": 20})
    assert j["accepted"] is True
    assert j["geometry"]["snapped_from"] == [2.5, -1.8, -0.95]
    assert j["geometry"]["xyz"] == [2.5, -1.5, -0.9] and j["geometry"]["in_air"]
    assert j["setup"]["nozzle"]["xyz"] == [2.5, -1.5, -0.9]
    far = validate(client, {"nozzle": {"xyz": [2.8, 3.0, -0.9], "aim": "+y"}, "agent": "CO2", "flow_l_s": 20})
    assert far["accepted"] is False and "nozzle at" in far["reason"] and "nothing open" in far["reason"]


@pytest.mark.parametrize("edits,word", [
    ({"nozzle": {"xyz": [2.9, -0.3, -0.95]}, "agent": "CO2", "flow_l_s": 20}, "aim"),
    ({"nozzle": P5, "agent": "Xe", "flow_l_s": 20}, "agent"),
    ({"nozzle": P5, "agent": "CO2", "flow_l_s": 7}, "flow must be one of"),
    ({"nozzle": {"spot": "P9"}, "agent": "CO2", "flow_l_s": 20}, "P9"),
    ({"nozzle": P5, "agent": "CO2", "flow_l_s": 20, "start_s": 30}, "timing"),
    ({"nozzle": P5, "agent": "CO2", "flow_l_s": 20, "duration_s": 30}, "timing"),
    ({"nozzle": {"spot": "P5", "aim": "up"}, "agent": "CO2", "flow_l_s": 20}, "aim"),
    ({"agent": "CO2", "flow_l_s": 20}, "nozzle"),
    ({"nozzle": P5, "agent": "CO2", "flow_l_s": 20, "mode": "foam"}, "mode"),
    ({"nozzle": {"xyz": [1, 2], "aim": "+x"}, "agent": "CO2", "flow_l_s": 20}, "xyz"),
    ({"nozzle": P5, "flow_l_s": 20}, "agent"),
])
def test_refused(client, edits, word):
    j = validate(client, edits)
    assert j["accepted"] is False and word in j["reason"]


def test_modes(client):
    base = {"nozzle": P5, "agent": "CO2", "flow_l_s": 20}
    d = validate(client, {**base, "mode": "discharge"})
    assert (d["setup"]["fan_on"], d["setup"]["hatch"]) == (True, "open")
    f = validate(client, {**base, "mode": "fan_off"})
    assert (f["setup"]["fan_on"], f["setup"]["hatch"], f["setup"]["mode"]) == (False, "open", "fan_off")
    assert f["library"]["kind"] == "exact" and f["library"]["run"] == "ga_P5_CO2_q20_fanoff"
    assert f["apply"]["fan"] is False
    h = validate(client, {**base, "mode": "hatch_closed"})
    assert (h["setup"]["fan_on"], h["setup"]["hatch"], h["setup"]["mode"]) == (False, "closed", "hatch_closed")
    assert h["library"]["kind"] == "nearest" and h["library"]["differences"][0].startswith("mode hatch_closed vs ")
    assert h["apply"]["hatch"] == "closed"
    n = validate(client, {"mode": "none"})
    assert n["accepted"] and n["setup"]["nozzle"] is None and n["setup"]["agent"] is None and n["setup"]["flow_l_s"] is None
    assert n["library"]["kind"] == "exact" and n["library"]["run"] == "baseline" and n["card_library"] == "exists"
    assert n["apply"]["spot"] is None and n["apply"]["nozzle"] is None
    assert "agent_kg_per_min" not in n


def test_baseline_kpi_knockdown_fail(client):
    k = validate(client, {"mode": "none"})["kpi"]
    assert k["knockdown"]["value_pct"] == 100.0 and k["knockdown"]["pass"] is False
    assert k["all_pass"] is False


def test_burst_never_exact(client):
    j = validate(client, {"nozzle": {"spot": "P4"}, "agent": "CO2", "flow_l_s": 20})
    assert j["accepted"]
    assert j["library"]["kind"] == "nearest" and j["library"]["run"] == "old_P4_CO2_q20"
    assert any(d.startswith("timing continuous vs burst") for d in j["library"]["differences"])
    assert j["card_library"] == "new FDS run" and j["kpi"] is None


def test_custom_targets(client):
    e = {"nozzle": P5, "agent": "CO2", "flow_l_s": 20}
    k = validate(client, e, targets={"knockdown_pct": 40})["kpi"]
    assert k["knockdown"]["pass"] is False and k["all_pass"] is False and k["crew_co2"]["pass"] is True
    k = validate(client, e, targets={"crew_co2_pct": 1.5})["kpi"]
    assert k["crew_co2"]["pass"] is False and k["knockdown"]["pass"] is True
    k = validate(client, e, targets={"crew_min_o2_pct": 19})["kpi"]
    assert k["crew_min_o2"]["pass"] is False


def test_kpi_endpoint(client):
    j = client.post("/api/sim/kpi", json={}).json()
    assert j["baseline"] == {"run": "baseline", "hrr_kw": 20.0}
    assert j["targets"] == goal_a.DEFAULT_TARGETS
    rows = {r["id"]: r for r in j["runs"]}
    assert set(rows) == {"baseline", "ga_P5_CO2_q20", "old_P4_CO2_q20", "ga_P5_CO2_q20_fanoff"}
    for r in rows.values():
        assert set(r["metrics"]) == set(goal_a.KPI_FIELDS)
        assert set(r["kpi"]) == {"knockdown", "crew_co2", "crew_min_o2", "all_pass"}
    assert rows["ga_P5_CO2_q20"]["kpi"]["all_pass"] is True
    assert rows["baseline"]["kpi"]["knockdown"]["pass"] is False
    assert rows["old_P4_CO2_q20"]["timing"].startswith("burst")
    j2 = client.post("/api/sim/kpi", json={"targets": {"knockdown_pct": 40}}).json()
    assert j2["targets"]["knockdown_pct"] == 40.0
    assert {r["id"]: r for r in j2["runs"]}["ga_P5_CO2_q20"]["kpi"]["knockdown"]["pass"] is False


RECORDED = [
    {"nozzle": {"spot": "P5", "aim": "-x"}, "agent": "N2", "flow_l_s": 20, "mode": "discharge"},
    {"nozzle": {"spot": "P5", "aim": "-x"}, "agent": "CO2", "flow_l_s": 60},
    {"nozzle": {"spot": "P5", "aim": "-x"}, "agent": "CO2", "flow_l_s": 20, "mode": "fan_off"},
    {"mode": "none"},
]


@pytest.mark.parametrize("edits", RECORDED)
def test_recorded_cards_accepted(client, edits):
    j = validate(client, edits)
    assert j["accepted"] is True, j


def test_run_tool_propose_setup_runs(client):
    ctx = sim_routes.goal_a_ctx(None, lib=LIB)
    cards = [{"name": "P5 CO2", "why": "w", "edits": {"nozzle": P5, "agent": "CO2", "flow_l_s": 20}},
             {"name": "bad", "why": "w", "edits": {"nozzle": P5, "agent": "Xe", "flow_l_s": 20}},
             {"name": "base", "why": "w", "edits": {"mode": "none"}}]
    text, events = goal_a.run_tool("propose_setup_runs", {"cards": cards}, ctx)
    assert len(events) == 1 and events[0][0] == "setup_runs"
    out = events[0][1]
    assert [c["accepted"] for c in out] == [True, False, True]
    assert "agent" in out[1]["reason"]
    assert out[0]["card_library"] == "exists" and out[0]["edits"] == cards[0]["edits"]
    import json
    m = json.loads(text)
    assert m["cards"][1]["accepted"] is False and "reason" in m["cards"][1]
    assert m["cards"][0]["library"] == "exists"
