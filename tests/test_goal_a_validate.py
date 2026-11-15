"""HTTP tests for the Goal A validation endpoints (POST /api/mir/validate, /api/mir/kpi) and the propose_setup_runs tool.
A fixture run library stands in for the real one; the geometry grid and scene.json presets are the real ones."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag import goal_a, mir_routes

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
    monkeypatch.setattr(mir_routes, "library", lambda: LIB)
    app = FastAPI()
    app.include_router(mir_routes.router)
    return TestClient(app)


def validate(client, edits, **kw):
    r = client.post("/api/mir/validate", json={"edits": edits, **kw})
    assert r.status_code == 200
    return r.json()


P5 = {"xyz": [3.3, 0.95, -0.95], "aim": "-x"}


GOALS = {"hrr_vs_baseline_pct": 50, "crew_co2_pct": 3, "crew_min_o2_pct": 17}   # goals a user might state in chat


def test_no_targets_values_only(client):
    """No targets: the values are computed, nothing is judged (no hidden 50 / 3 / 17 defaults)."""
    k = validate(client, {"nozzle": P5, "agent": "CO2", "flow_l_s": 20})["kpi"]
    assert k["hrr_vs_baseline"]["value_pct"] == 45.0 and k["hrr_vs_baseline"]["reduction_pct"] == 55.0
    assert k["crew_co2"]["value_pct"] == 1.9 and k["crew_min_o2"]["value_pct"] == 18.0
    for key in ("hrr_vs_baseline", "crew_co2", "crew_min_o2"):
        assert k[key]["pass"] is None and k[key]["target"] is None
    assert k["all_pass"] is None
    assert not hasattr(goal_a, "DEFAULT_TARGETS")


def test_partial_targets_judge_only_what_was_given(client):
    k = validate(client, {"nozzle": P5, "agent": "CO2", "flow_l_s": 20}, targets={"crew_co2_pct": 2})["kpi"]
    assert k["crew_co2"]["pass"] is True and k["hrr_vs_baseline"]["pass"] is None and k["crew_min_o2"]["pass"] is None
    assert k["all_pass"] is True        # every target that was stated passes


def test_preset_p5_exact(client):
    j = validate(client, {"nozzle": P5, "agent": "CO2", "flow_l_s": 20}, targets=GOALS)
    assert j["accepted"] is True
    assert j["setup"]["nozzle"] == {"xyz": [3.3, 0.95, -0.95], "aim": "-x"}
    assert (j["setup"]["agent"], j["setup"]["flow_l_s"], j["setup"]["mode"]) == ("CO2", 20, "discharge")
    assert j["setup"]["fan_on"] is True and j["setup"]["hatch"] == "open" and j["setup"]["timing"] == "continuous"
    assert j["library"]["kind"] == "exact" and j["library"]["run"] == "ga_P5_CO2_q20" and j["library"]["differences"] == []
    assert j["card_library"] == "exists" and j["fds_minutes"] is None
    k = j["kpi"]
    assert k["hrr_vs_baseline"]["value_pct"] == 45.0 and k["hrr_vs_baseline"]["pass"] is True
    assert k["crew_co2"]["value_pct"] == 1.9 and k["crew_co2"]["pass"] is True
    assert k["crew_min_o2"]["value_pct"] == 18.0 and k["crew_min_o2"]["pass"] is True
    assert k["all_pass"] is True
    assert "spot" not in j["apply"]


def test_point_near_library_run_is_exact_far_or_other_aim_is_new(client):
    near = {"nozzle": {"xyz": [3.3, 1.2, -0.95], "aim": "-x"}, "agent": "CO2", "flow_l_s": 20}   # 0.25 m from the run
    j = validate(client, near)
    assert j["library"]["kind"] == "exact" and j["library"]["run"] == "ga_P5_CO2_q20" and j["card_library"] == "exists"
    for nz in ({"xyz": [3.3, 1.45, -0.95], "aim": "-x"}, {"xyz": [3.3, 0.95, -0.95], "aim": "+y"}):   # 0.5 m away; other aim
        j = validate(client, {**near, "nozzle": nz})
        assert j["library"]["kind"] == "nearest" and j["card_library"] == "new FDS run" and j["kpi"] is None


def test_xyz_in_air(client):
    j = validate(client, {"nozzle": {"xyz": [2.9, -0.3, -0.95], "aim": "+y"}, "agent": "N2", "flow_l_s": 6})
    assert j["accepted"] is True
    g = j["geometry"]
    assert g["checked"] and g["in_air"] and "snapped_from" not in g
    assert g["xyz"] == [2.9, -0.3, -0.95]
    assert "nearest_spot" not in g
    assert j["setup"]["nozzle"] == {"xyz": [2.9, -0.3, -0.95], "aim": "+y"}
    assert j["card_library"] == "new FDS run" and j["fds_minutes"]
    assert j["apply"]["nozzle"]["xyz"] == [2.9, -0.3, -0.95]


def test_xyz_snapped_and_far_outside(client):
    j = validate(client, {"nozzle": {"xyz": [2.5, -1.8, -0.95], "aim": "+y"}, "agent": "CO2", "flow_l_s": 20})
    assert j["accepted"] is True
    assert j["geometry"]["snapped_from"] == [2.5, -1.8, -0.95]
    assert j["geometry"]["xyz"] == [2.5, -1.5, -0.9] and j["geometry"]["in_air"]
    assert j["setup"]["nozzle"]["xyz"] == [2.5, -1.5, -0.9]
    far = validate(client, {"nozzle": {"xyz": [2.8, 2.15, -0.9], "aim": "+y"}, "agent": "CO2", "flow_l_s": 20})
    assert far["accepted"] is False and "nozzle at" in far["reason"] and "nothing open" in far["reason"]
    box = validate(client, {"nozzle": {"xyz": [2.8, 3.0, -0.9], "aim": "+y"}, "agent": "CO2", "flow_l_s": 20})
    assert box["accepted"] is False and "xyz" in box["reason"]   # outside the schema's cabin box


@pytest.mark.parametrize("edits,word", [
    ({"nozzle": {"xyz": [2.9, -0.3, -0.95]}, "agent": "CO2", "flow_l_s": 20}, "aim"),
    ({"nozzle": P5, "agent": "Xe", "flow_l_s": 20}, "agent"),
    ({"nozzle": P5, "agent": "CO2", "flow_l_s": 200}, "0.5 to 100"),
    ({"nozzle": P5, "agent": "CO2", "flow_l_s": 0.1}, "flow"),
    ({"nozzle": P5, "agent": "CO2", "flow_l_s": 20, "start_s": 500}, "start"),
    ({"nozzle": {"spot": "P5"}, "agent": "CO2", "flow_l_s": 20}, "no preset nozzle spots"),
    ({"nozzle": P5, "agent": "CO2", "flow_l_s": 20, "duration_s": 30}, "duration"),
    ({"nozzle": {**P5, "aim": "up"}, "agent": "CO2", "flow_l_s": 20}, "aim"),
    ({"agent": "CO2", "flow_l_s": 20}, "nozzle"),
    ({"nozzle": P5, "agent": "CO2", "flow_l_s": 20, "mode": "foam"}, "mode"),
    ({"nozzle": {"xyz": [1, 2], "aim": "+x"}, "agent": "CO2", "flow_l_s": 20}, "xyz"),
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
    assert n["apply"]["nozzle"] is None
    assert "agent_kg_per_min" not in n


def test_baseline_kpi_knockdown_fail(client):
    k = validate(client, {"mode": "none"}, targets=GOALS)["kpi"]
    assert k["hrr_vs_baseline"]["value_pct"] == 100.0 and k["hrr_vs_baseline"]["pass"] is False
    assert k["all_pass"] is False


def test_burst_never_exact(client):
    j = validate(client, {"nozzle": {"xyz": [2.65, -1.6, -0.95], "aim": "+y"}, "agent": "CO2", "flow_l_s": 20})
    assert j["accepted"]
    assert j["library"]["kind"] == "nearest" and j["library"]["run"] == "old_P4_CO2_q20"
    assert any(d.startswith("timing continuous vs burst") for d in j["library"]["differences"])
    assert j["card_library"] == "new FDS run" and j["kpi"] is None


def test_custom_targets(client):
    e = {"nozzle": P5, "agent": "CO2", "flow_l_s": 20}
    k = validate(client, e, targets={**GOALS, "hrr_vs_baseline_pct": 40})["kpi"]
    assert k["hrr_vs_baseline"]["pass"] is False and k["all_pass"] is False and k["crew_co2"]["pass"] is True
    k = validate(client, e, targets={"knockdown_pct": 40})["kpi"]          # the old name still works
    assert k["hrr_vs_baseline"]["pass"] is False
    k = validate(client, e, targets={**GOALS, "crew_co2_pct": 1.5})["kpi"]
    assert k["crew_co2"]["pass"] is False and k["hrr_vs_baseline"]["pass"] is True
    k = validate(client, e, targets={"crew_min_o2_pct": 19})["kpi"]
    assert k["crew_min_o2"]["pass"] is False


def test_kpi_endpoint(client):
    j0 = client.post("/api/mir/kpi", json={}).json()
    assert j0["targets"] == {} and all(r["kpi"]["all_pass"] is None for r in j0["runs"])
    j = client.post("/api/mir/kpi", json={"targets": GOALS}).json()
    assert j["baseline"] == {"run": "baseline", "hrr_kw": 20.0}
    assert j["targets"] == {k: float(v) for k, v in GOALS.items()}
    rows = {r["id"]: r for r in j["runs"]}
    assert {"baseline", "ga_P5_CO2_q20", "old_P4_CO2_q20", "ga_P5_CO2_q20_fanoff"} <= set(rows)   # + the sim team's v41_* runs, if a bundle exists
    for r in rows.values():
        assert set(r["metrics"]) == set(goal_a.KPI_FIELDS)
        assert set(r["kpi"]) == {"hrr_vs_baseline", "crew_co2", "crew_min_o2", "all_pass"}
    assert rows["ga_P5_CO2_q20"]["kpi"]["all_pass"] is True
    assert rows["baseline"]["kpi"]["hrr_vs_baseline"]["pass"] is False
    assert rows["old_P4_CO2_q20"]["timing"].startswith("burst")
    j2 = client.post("/api/mir/kpi", json={"targets": {"hrr_vs_baseline_pct": 40}}).json()
    assert j2["targets"] == {"hrr_vs_baseline_pct": 40.0}
    assert {r["id"]: r for r in j2["runs"]}["ga_P5_CO2_q20"]["kpi"]["hrr_vs_baseline"]["pass"] is False


RECORDED = [
    {"nozzle": P5, "agent": "N2", "flow_l_s": 20, "mode": "discharge"},
    {"nozzle": P5, "agent": "CO2", "flow_l_s": 60},
    {"nozzle": P5, "agent": "CO2", "flow_l_s": 20, "mode": "fan_off"},
    {"mode": "none"},
]


@pytest.mark.parametrize("edits", RECORDED)
def test_recorded_cards_accepted(client, edits):
    j = validate(client, edits)
    assert j["accepted"] is True, j


def test_run_tool_propose_setup_runs(client):
    ctx = mir_routes.goal_a_ctx(None, lib=LIB)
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


def test_schema_inputs_numeric_flow_new_agents_start(client):
    """Inputs come from conditions.json agent_inputs: any flow in bounds, the agent catalog, the discharge start."""
    j = validate(client, {"nozzle": P5, "agent": "Ar", "flow_l_s": 12.5, "start_s": 10})
    assert j["accepted"] is True
    assert j["setup"]["flow_l_s"] == 12.5 and j["setup"]["start_s"] == 10 and j["setup"]["agent"] == "Ar"
    assert j["agent_info"]["psi_backed"] is False and j["agent_info"]["crew_toxic"] is False
    assert j["card_library"] == "new FDS run"
    d = validate(client, {"nozzle": P5, "flow_l_s": 20})            # agent defaults to CO2, start to 30 s
    assert d["accepted"] is True and d["setup"]["agent"] == "CO2" and d["setup"]["start_s"] == 30
    assert d["agent_info"]["psi_backed"] is True and d["agent_info"]["crew_toxic"] is True
    other = validate(client, {"nozzle": P5, "agent": "CO2", "flow_l_s": 20, "start_s": 60})
    assert other["library"]["kind"] == "nearest" and any("start" in x for x in other["library"]["differences"])


def test_inputs_endpoint_and_tool_schema_from_conditions(client):
    from rag import goal_a
    j = client.get("/api/mir/inputs").json()
    keys = [i["key"] for i in j["inputs"]]
    assert {"mode", "nozzle.xyz", "nozzle.aim", "agent", "flow_l_s", "start_s"} <= set(keys)
    assert {"CO2", "N2", "He", "Ar"} <= set(j["agents"])
    t = goal_a.propose_tool()["input_schema"]["properties"]["cards"]["items"]["properties"]["edits"]["properties"]
    flow = next(i for i in j["inputs"] if i["key"] == "flow_l_s")
    assert t["flow_l_s"]["minimum"] == flow["min"] and t["flow_l_s"]["maximum"] == flow["max"]
    assert set(t["agent"]["enum"]) == set(j["agents"])


def test_run_tool_targets_from_the_conversation(client):
    """The agent passes the goals the user stated; without them the cards carry values only."""
    import json
    ctx = mir_routes.goal_a_ctx(None, lib=LIB)
    cards = [{"name": "P5 CO2", "why": "w", "edits": {"nozzle": P5, "agent": "CO2", "flow_l_s": 20}}]
    text, ev = goal_a.run_tool("propose_setup_runs", {"cards": cards}, ctx)
    assert ev[0][1][0]["kpi"]["all_pass"] is None and "none stated" in json.loads(text)["targets_used"]
    text, ev = goal_a.run_tool("propose_setup_runs", {"cards": cards, "targets": {"crew_co2_pct": 1.5}}, ctx)
    m = json.loads(text)
    assert ev[0][1][0]["kpi"]["crew_co2"]["pass"] is False and m["targets_used"] == {"crew_co2_pct": 1.5}
    assert {r["id"] for r in m["library_against_targets"]} >= {"R01", "R02"}      # neutral ids, not library ids
    t = goal_a.propose_tool()["input_schema"]["properties"]
    assert set(t["targets"]["properties"]) == set(goal_a.TARGET_KEYS)


def test_context_without_targets_has_no_pass_fail(client):
    text = goal_a.context_text(LIB, mir_routes._presets(), None, None)
    assert "none sent with this request" in text and "PASS" not in text and "FAIL" not in text
    text = goal_a.context_text(LIB, mir_routes._presets(), {"crew_co2_pct": 2}, None)
    assert "crew CO2 at the core hatch < 2%" in text and "PASS" in text


def test_clear_conversation_keeps_runs_and_history(client, tmp_path, monkeypatch):
    monkeypatch.setattr(mir_routes, "STORE", tmp_path / "store.json")
    monkeypatch.setattr(mir_routes, "SIMDATA", tmp_path)
    store = client.get("/api/mir/store").json()
    client.post("/api/mir/conversation", json={"role": "user", "text": "hello"})
    client.post("/api/mir/history", json={"q": "a question"})
    before = client.get("/api/mir/store").json()
    assert before["conversation"] and before["history"]
    r = client.delete("/api/mir/conversation").json()
    assert r["cleared"] == 1
    after = client.get("/api/mir/store").json()
    assert after["conversation"] == [] and after["history"] == before["history"] and after["runs"] == store["runs"]


def test_guide_asks_for_goals_and_states_assumptions():
    g = goal_a.guide()
    assert "What matters most" in g and "never invent targets" in g
    assert "Built-in assumptions" in g and "20 kW TGK" in g and "Do not ask the engineer about them" in g


def test_context_carries_the_conversation(client):
    hist = [{"role": "user", "text": "Keep crew CO2 under 2% and cut heat release by a third."},
            {"role": "assistant", "text": "Noted."}]
    text = goal_a.context_text(LIB, mir_routes._presets(), None, None, hist)
    assert "engineer: Keep crew CO2 under 2%" in text and "agent: Noted." in text
    assert "Conversation so far: none" in goal_a.context_text(LIB, mir_routes._presets(), None, None)


MIDPOINT_P5_P4 = [2.975, -0.325, -0.95]   # (3.3, 0.95, -0.95) and (2.65, -1.6, -0.95) from scene.json


def test_recorded_card_midpoint_of_p5_and_p4(client):
    """A recorded agent card for "put it between P5 and P4": the real midpoint, validated against the grid."""
    j = validate(client, {"nozzle": {"xyz": MIDPOINT_P5_P4, "aim": "+y"}, "agent": "N2", "flow_l_s": 8})
    assert j["accepted"] is True and j["geometry"]["checked"] and j["geometry"]["in_air"]
    assert all(abs(a - b) <= 0.06 for a, b in zip(j["setup"]["nozzle"]["xyz"], MIDPOINT_P5_P4))
    assert j["apply"]["nozzle"]["xyz"] == j["setup"]["nozzle"]["xyz"] and j["apply"]["nozzle"]["aim"] == "+y"


def test_check_nozzle_point(client):
    import json
    ctx = mir_routes.goal_a_ctx(None, lib=LIB)
    out = json.loads(goal_a.run_tool("check_nozzle_point", {"xyz": [3.3, 1.2, -0.95], "aim": "-x"}, ctx)[0])
    assert out["in_air"] is True and out["flame"]["distance_m"] > 0 and out["core_hatch_distance_m"] > 0
    assert out["nearest_finished_run"]["distance_m"] <= goal_a.MATCH_M and out["nearest_finished_run"]["same_aim"] is True
    far = json.loads(goal_a.run_tool("check_nozzle_point", {"xyz": [1.0, 0.1, 0.1], "aim": "+x"}, ctx)[0])
    assert far["nearest_finished_run"] is None
    wall = json.loads(goal_a.run_tool("check_nozzle_point", {"xyz": [2.8, 2.15, -0.9], "aim": "+y"}, ctx)[0])
    assert wall["in_air"] is False and wall["status"].startswith("not usable")
    assert "error" in json.loads(goal_a.run_tool("check_nozzle_point", {"xyz": [1, 2], "aim": "+x"}, ctx)[0])


def test_guide_and_context_have_no_preset_names(client):
    import re
    g = goal_a.guide()
    assert "check_nozzle_point" in g and "locate_nozzle_point" not in g and not re.search(r"\bP[1-6]\b", g)
    text = goal_a.context_text(LIB, mir_routes._presets(), None, None)
    assert not re.search(r"\bP[1-6]\b", text) and "(3.30, 0.95, -0.95) -x" in text


def test_cards_sent_as_json_text_are_read(client):
    import json
    ctx = mir_routes.goal_a_ctx(None, lib=LIB)
    cards = [{"name": "aisle", "why": "w", "edits": {"nozzle": {"xyz": [2.8, 0.3, -0.7], "aim": "+y"}, "agent": "CO2", "flow_l_s": 20}}]
    _, ev = goal_a.run_tool("propose_setup_runs", {"cards": json.dumps(cards)}, ctx)
    assert ev and ev[0][1][0]["accepted"]
    text, ev = goal_a.run_tool("propose_setup_runs", {"cards": "not json"}, ctx)
    assert ev == [] and "again" in json.loads(text)["error"]


# ---------------------------------------------------------------- one-variable sweeps

def _sweep(ctx, **sw):
    import json
    text, ev = goal_a.run_tool("propose_setup_runs", {"sweep": {"why": "FLEX PSI-69", **sw}}, ctx)
    return json.loads(text), (ev[0][1] if ev else [])


def test_sweep_of_agent_changes_only_the_agent(client):
    ctx = mir_routes.goal_a_ctx(None, lib=LIB)
    m, cards = _sweep(ctx, base={"nozzle": P5, "agent": "CO2", "flow_l_s": 20}, vary="agent", values=["N2", "He"],
                      include_baseline=True)
    assert [c["sweep"]["role"] for c in cards] == ["reference", "variant", "variant", "baseline"]
    assert all(c["accepted"] for c in cards), [c.get("reason") for c in cards]
    assert [c["setup"]["agent"] for c in cards[:3]] == ["CO2", "N2", "He"]
    for c in cards[1:3]:   # every other input is the reference's
        assert goal_a.changed_inputs(c["setup"], cards[0]["setup"]) == ["agent"]
    assert cards[0]["card_library"] == "exists" and cards[3]["setup"]["mode"] == "none"
    assert m["sweep"]["vary"] == "agent" and "agent" not in m["sweep"]["held_fixed"]
    assert [c["sweep_role"] for c in m["cards"]] == ["reference", "variant", "variant", "baseline"]


def test_sweep_of_flow_skips_the_base_value_and_caps_cards(client):
    ctx = mir_routes.goal_a_ctx(None, lib=LIB)
    _, cards = _sweep(ctx, base={"nozzle": P5, "agent": "CO2", "flow_l_s": 20}, vary="flow_l_s", values=[20, 2, 6, 60])
    assert [c["setup"]["flow_l_s"] for c in cards] == [20, 2, 6, 60]
    assert cards[0]["name"].startswith("Reference") and cards[1]["name"] == "flow 2 L/s"
    _, many = _sweep(ctx, base={"nozzle": P5, "agent": "CO2", "flow_l_s": 20}, vary="flow_l_s",
                     values=[1, 2, 3, 4, 5, 6, 7], include_baseline=True)
    assert len(many) == goal_a.MAX_CARDS and many[-1]["sweep"]["role"] == "baseline"


def test_sweep_of_nozzle_keeps_agent_and_flow(client):
    ctx = mir_routes.goal_a_ctx(None, lib=LIB)
    other = {"xyz": [2.8, 0.3, -0.7], "aim": "+y"}
    _, cards = _sweep(ctx, base={"nozzle": P5, "agent": "N2", "flow_l_s": 6}, vary="nozzle", values=[other])
    assert len(cards) == 2 and all(c["accepted"] for c in cards)
    assert cards[1]["setup"]["agent"] == "N2" and cards[1]["setup"]["flow_l_s"] == 6
    assert goal_a.changed_inputs(cards[1]["setup"], cards[0]["setup"]) == ["nozzle"]


@pytest.mark.parametrize("sw, why", [
    ({"base": {"nozzle": P5}, "vary": "fan", "values": [True]}, "vary"),
    ({"base": {"mode": "none"}, "vary": "agent", "values": ["N2"]}, "discharge"),
    ({"base": {"nozzle": P5, "agent": "CO2"}, "vary": "agent", "values": ["CO2"]}, "only repeat"),
    ({"base": {"nozzle": P5}, "vary": "flow_l_s", "values": ["fast"]}, "not a number"),
    ({"base": {"nozzle": P5}, "vary": "nozzle", "values": [[1, 2, 3]]}, "xyz"),
])
def test_bad_sweep_is_sent_back(client, sw, why):
    ctx = mir_routes.goal_a_ctx(None, lib=LIB)
    m, cards = _sweep(ctx, **sw)
    assert cards == [] and m["cards"] == [] and why in m["error"] and "again" in m["error"]


def test_plain_cards_that_mix_two_inputs_are_refused(client):
    ctx = mir_routes.goal_a_ctx(None, lib=LIB)
    cards = [{"name": "ref", "why": "w", "edits": {"nozzle": P5, "agent": "CO2", "flow_l_s": 20}},
             {"name": "N2 only", "why": "w", "edits": {"nozzle": P5, "agent": "N2", "flow_l_s": 20}},
             {"name": "N2 and 6 L/s", "why": "w", "edits": {"nozzle": P5, "agent": "N2", "flow_l_s": 6}},
             {"name": "base", "why": "w", "edits": {"mode": "none"}}]
    _, ev = goal_a.run_tool("propose_setup_runs", {"cards": cards}, ctx)
    out = ev[0][1]
    assert [c["accepted"] for c in out] == [True, True, False, True]
    assert "agent and flow_l_s" in out[2]["reason"] and "sweep" in out[2]["reason"] and "apply" not in out[2]


def test_tool_schema_and_guide_offer_the_sweep():
    p = goal_a.propose_tool()["input_schema"]
    assert "sweep" in p["properties"] and "required" not in p
    assert p["properties"]["sweep"]["properties"]["vary"]["enum"] == list(goal_a.SWEEP_VARS)
    g = goal_a.guide()
    assert "ONE-VARIABLE SWEEP" in g and "include_baseline" in g
