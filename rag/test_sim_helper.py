"""Tests for rag/sim_helper.py (the helper AI's plan and summary) and the Main page hooks that show it.

    .venv/bin/python -m pytest rag/test_sim_helper.py -q
"""
import json
import re
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from rag import sim_helper, sim_routes  # noqa: E402

STATIC = ROOT / "rag" / "static"
POSITIONS = [f"P{i}" for i in range(1, 8)]


def _run(rid, group, ext=None, status="done", metrics=None):
    return {"id": rid, "label": rid, "group": group,
            "params": {"atmosphere": "cabin", "o2": 0.21, "p_kpa": 101.325, "fan_on": True, "fan_flow_m3_s": 0.065,
                       "hrr_kw": 20, "burn_s": 300, "t_end_s": 360, "ext": ext},
            "status": status, "metrics": metrics or ({"completed": True, "peak_hrr_kw": 20.0} if status == "done" else {}),
            "series": {"hrr": [[0, 0.0], [60, 20.0]]}, "flow": None}


def _ext(pos, agent="CO2", q=20):
    i = POSITIONS.index(pos)
    return {"position": pos, "agent": agent, "flow_l_s": q, "start_s": 60, "duration_s": 20, "xyz": [1.1 + 0.2 * i, 0.1, 0.1], "aim": "+x"}


AT_FLAME = {"P1": 0.10, "P2": 0.09, "P3": 0.11, "P4": 0.28, "P5": 0.36, "P6": 0.0, "P7": 0.0}
INDEX = {
    "schema": "willowisp.mir.library/1", "mock": False, "generated": "2026-11-15T01:30:00+09:00", "case": "mir_kvant1_1997",
    "family": "ext360", "control": "ext360_control",
    "geometry": {"version": "v4.1", "origin": [-4.2, -2.2, -2.2], "dx": 0.2, "shape": [77, 22, 22], "candle_xyz": [2.8, 1.1, -0.7],
                 "jet_axis": "-y", "candle_cell": [34, 15, 7]},
    "atmospheres": {"cabin": {"o2": 0.21, "p_kpa": 101.325, "label": "Mir cabin"}},
    "positions": {p: {"label": f"spot {p}", "about": "about " + p, "aim": "+x", "dir": "+x", "xyz": [1.1 + 0.2 * i, 0.1, 0.1]} for i, p in enumerate(POSITIONS)},
    "factors": {"atmosphere": ["cabin"], "fan_on": [True], "hrr_kw": [20], "ext_position": [None] + POSITIONS,
                "ext_agent": ["CO2"], "ext_flow_l_s": [20], "discharge_start_s": [60]},
    "runs": [_run("ext360_control", "control", metrics={"completed": True, "peak_hrr_kw": 20.0, "core_hatch_max_co2": 0.0, "outcome": None})]
    + [_run(f"ext360_{p}", "extinguisher", ext=_ext(p),
            metrics={"completed": True, "peak_hrr_kw": 20.5, "flame_base_max_agent": AT_FLAME[p],
                     "outcome": "reached" if AT_FLAME[p] >= 0.2 else "partial" if AT_FLAME[p] >= 0.05 else "missed",
                     "knockdown_pct": 0.1, "crew_co2_excess": 0.002 * i, "core_hatch_max_co2": 0.002 * i, "core_hatch_min_o2": 0.205,
                     "module_center_max_temp_c": 40.0, "soyuz_hatch_min_vis_m": 8.0, "agent_kg": 0.723})
       for i, p in enumerate(POSITIONS[:6], 1)]
    + [_run("ext360_P7", "extinguisher", ext=_ext("P7"), status="pending")],
}
SETTINGS = {"devices": {"fan_on": True, "hrr_kw": 20, "burn_s": 300, "dm_hatch": "open", "ext": {"position": "P2", "agent": "CO2", "flow_l_s": 20, "start_s": 60}}}


@pytest.fixture
def app(tmp_path, monkeypatch):
    b = tmp_path / "bundle"
    b.mkdir()
    (b / "index.json").write_text(json.dumps(INDEX))
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(b))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    sim_routes._rec_hits.clear()
    return TestClient(sim_routes.make_app())


def _plan(c, question="Where should the extinguisher go?", settings=SETTINGS, **kw):
    return c.post("/api/sim/helper/plan", json={"question": question, "settings": settings}, **kw)


def _check_plan(j):
    assert j["source"] in ("claude", "rules")
    assert [s["id"] for s in j["sections"]] == ["agent", "position", "flow"]
    ns = {e["n"] for e in j["evidence"]}
    assert ns == set(range(1, len(j["evidence"]) + 1))
    for s in j["sections"]:
        assert s["title"] and s["rationale"] and s["candidates"] and s["pick"] in s["candidates"]
        assert set(s["cites"]) <= ns and set(int(n) for n in re.findall(r"\[(\d+)\]", s["rationale"])) <= ns
        assert s["chart"]["type"] in ("flex_agents", "bass_jets", "air_speeds") and s["chart"]["lab"].startswith("/lab?d=")
    assert j["bottom_line"] and 1 <= len(j["runs"]) <= sim_helper.MAX_RUNS
    for r in j["runs"]:
        assert r["ext_position"] in j["levels"]["ext_position"] and r["ext_agent"] in j["levels"]["ext_agent"]
        assert r["ext_flow_l_s"] in j["levels"]["ext_flow_l_s"] and isinstance(r["cached"], bool)
        assert (r["run"] is None) == (not r["cached"])


# ------------------------------------------------------------------ the evidence packs

def test_flex_pack_limits_are_the_lowest_o2_tests_that_still_burned():
    fx = sim_helper.flex_pack()
    assert fx["points"] and all(p["agent"] in ("CO2", "N2", "He") and p["out"] in ("se", "ft", "none") for p in fx["points"])
    lim = {(l["agent"], l["fuel"]): l for l in fx["limits"]}
    assert lim[("CO2", "heptane")]["o2"] == 17.0 and lim[("CO2", "heptane")]["agent_pct"] == 20.0
    assert lim[("CO2", "methanol")]["o2"] == 14.0 and lim[("CO2", "methanol")]["agent_pct"] == 36.0
    assert lim[("He", "methanol")]["agent_pct"] == 40.0 and lim[("N2", "methanol")]["o2"] == 12.0
    for l in fx["limits"]:   # a limit is a test that burned, drawn from the same points
        p = next(x for x in fx["points"] if x["id"] == l["id"])
        assert p["out"] in ("se", "ft") and p["o2"] == l["o2"]


def test_bass_pack_counts_the_jet_attempts_as_the_dashboard_does():
    b = sim_helper.bass_pack()
    assert len(b["jets"]) == 18 and b["jet_tally"] == {"out": 2, "partial": 6, "not": 10}
    assert all(x["end"] in sim_helper.BASS_END.values() and x["air"] >= 0 for x in b["burns"])


def test_evidence_items_are_numbered_and_point_at_real_pages():
    items = sim_helper.evidence_list(sim_helper.evidence_packs(INDEX))
    assert [it["n"] for it in items] == list(range(1, len(items) + 1))
    assert all(it["study"].startswith("PSI-") and it["label"] and it["lab"].startswith("/lab?d=") for it in items)
    flex = [it for it in items if it["study"] == "PSI-69"]
    assert {it["agent"] for it in flex} == {"CO2", "N2", "He"}
    for it in items:
        if it["doc"]:
            assert it["doc"].startswith(("/pdf/data/pdfs/", "/psi-table/PSI-")) and it["doc_name"]
    kinds = {it.get("kind") for it in items}
    assert "jet" in kinds and "flow" in kinds


def test_speeds_from_the_index_geometry():
    sp = sim_helper.speeds(INDEX)
    assert sp["fan_m3_s"] == 0.065 and sp["jet_cm_s"] == {"2": 5.0, "6": 15.0, "20": 50.0, "60": 150.0}
    assert sp["cabin_air_cm_s"] is None   # no open-air mask in this index
    mock = json.loads(sim_routes.MOCK_INDEX.read_text())
    v = sim_helper.speeds(mock)["cabin_air_cm_s"]
    assert v is not None and 0.5 < v < 5


# ------------------------------------------------------------------ /api/sim/helper/plan (rules)

def test_plan_rules_shape(app):
    r = _plan(app)
    assert r.status_code == 200, r.text
    j = r.json()
    _check_plan(j)
    assert j["source"] == "rules" and "rules" in j["note"] and j["mock"] is False
    assert j["question"] == "Where should the extinguisher go?"
    assert j["fixed"] == {"atmosphere": "cabin", "fan_on": True, "hrr_kw": 20, "burn_s": 300, "dm_hatch": "open", "discharge_start_s": 60}
    assert j["levels"]["ext_position"] == ["none"] + POSITIONS and j["levels"]["ext_agent"] == ["CO2", "N2", "He"]
    assert j["levels"]["ext_flow_l_s"] == [2, 6, 20, 60]


def test_plan_marks_cached_runs_including_the_control(app):
    j = _plan(app).json()
    by = {r["ext_position"]: r for r in j["runs"]}
    assert by["none"]["cached"] and by["none"]["run"] == "ext360_control"
    assert by["P4"]["cached"] and by["P4"]["run"] == "ext360_P4"
    if "P7" in by:   # pending in the library: not a result
        assert not by["P7"]["cached"]


def test_plan_charts_carry_the_data(app):
    j = _plan(app).json()
    agent, pos, flow = j["sections"]
    assert len(agent["chart"]["points"]) > 100 and len(agent["chart"]["limits"]) == 6 and agent["chart"]["reached_pct"] == 20
    assert len(pos["chart"]["jets"]) == 18 and len(pos["chart"]["positions"]) == 7
    assert pos["chart"]["positions"][3]["cached"] is True and pos["chart"]["positions"][3]["agent_at_flame"] == 0.28
    assert len(flow["chart"]["burns"]) > 50 and flow["chart"]["jet_cm_s"]["20"] == 50.0


def test_plan_follows_the_current_agent_and_flow(app):
    s = {"devices": {"fan_on": False, "ext": {"position": "P5", "agent": "He", "flow_l_s": 6}}}
    j = _plan(app, settings=s).json()
    assert j["fixed"]["fan_on"] is False
    assert j["sections"][0]["pick"] == "He" and j["sections"][2]["pick"] == 6
    assert all(r["ext_agent"] == "He" and r["ext_flow_l_s"] == 6 for r in j["runs"] if r["ext_position"] != "none")
    assert not any(r["cached"] for r in j["runs"] if r["ext_position"] != "none")   # the library has CO2 at 20 L/s only


@pytest.mark.parametrize("body", [{"settings": SETTINGS}, {"question": ""}, {}])
def test_plan_question_optional(app, body):
    r = app.post("/api/sim/helper/plan", json=body)
    assert r.status_code == 200, r.text
    _check_plan(r.json())


@pytest.mark.parametrize("body", [[], {"question": "x" * 2001}, {"question": 5}, {"question": "ok", "settings": "nope"}])
def test_plan_bad_body(app, body):
    assert app.post("/api/sim/helper/plan", json=body).status_code == 400


def test_plan_mock_header(tmp_path, monkeypatch):
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(tmp_path / "none"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    c = TestClient(sim_routes.make_app())
    r = _plan(c)
    assert r.status_code == 200 and r.headers.get("X-Sim-Mock") == "1" and r.json()["mock"] is True


def test_evidence_route(app):
    j = app.get("/api/sim/helper/evidence").json()
    assert set(j) >= {"flex", "bass", "saffire", "speeds", "items"} and j["items"]


# ------------------------------------------------------------------ /api/sim/helper/plan (Claude)

class _Block:
    type = "tool_use"

    def __init__(self, name, inp):
        self.name, self.input = name, inp


def _fake_anthropic(monkeypatch, tool_input=None, raises=None, calls=None, name=None):
    class Messages:
        def create(self, **kw):
            if calls is not None:
                calls.append(kw)
            if raises:
                raise raises
            return types.SimpleNamespace(content=[_Block(name or kw["tools"][0]["name"], tool_input)])

    class Anthropic:
        def __init__(self, **kw):
            self.messages = Messages()
            self.beta = types.SimpleNamespace(messages=self.messages)

    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=Anthropic))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")


GOOD = {"bottom_line": "Blow CO2 into the jet from P4 and P5; keep the control.",
        "sections": [
            {"id": "agent", "pick": "CO2", "candidates": ["CO2", "N2"], "rationale": "CO2 stopped heptane at 17 % O2 [E1]; nitrogen needs more [E5] [E99]."},
            {"id": "position", "pick": "P4", "candidates": ["P4", "P5", "none"], "rationale": "Jets that reach the flame matter [E7]."},
            {"id": "flow", "pick": 20, "candidates": [20, 60], "rationale": "Flames die when flow drops."}],
        "runs": [{"ext_position": "none"}, {"ext_position": "P4"}, {"ext_position": "P5", "ext_agent": "CO2", "ext_flow_l_s": 20}, {"ext_position": "P4"}]}


def test_plan_claude_path(app, monkeypatch):
    calls = []
    _fake_anthropic(monkeypatch, GOOD, calls=calls)
    j = _plan(app).json()
    _check_plan(j)
    assert j["source"] == "claude" and j["note"] == ""
    agent, pos, flow = j["sections"]
    assert agent["rationale"] == "CO2 stopped heptane at 17 % O2 [1]; nitrogen needs more [5] ." and agent["cites"] == [1, 5]   # E99 dropped
    assert pos["pick"] == "P4" and pos["candidates"] == ["P4", "P5", "none"] and flow["pick"] == 20
    assert [r["ext_position"] for r in j["runs"]] == ["none", "P4", "P5"]   # the duplicate dropped, defaults filled in
    assert all(r["ext_agent"] == "CO2" and r["ext_flow_l_s"] == 20 for r in j["runs"])
    kw = calls[0]
    assert kw["model"] == sim_routes.RECOMMEND_MODEL and kw["tool_choice"]["type"] == "auto"   # forced tool choice is a 400 on Sonnet 5.5
    assert "propose_plan exactly once" in kw["messages"][0]["content"]
    props = kw["tools"][0]["input_schema"]["properties"]["runs"]["items"]["properties"]
    assert props["ext_position"]["enum"] == ["none"] + POSITIONS and props["ext_agent"]["enum"] == ["CO2", "N2", "He"]
    assert "E1:" in kw["system"] and "P7" in kw["system"] and "not simulated yet" in kw["system"]
    assert "Where should the extinguisher go?" in kw["messages"][0]["content"] and "extinguisher at P2" in kw["messages"][0]["content"]


@pytest.mark.parametrize("bad", [
    "not a dict",
    {"bottom_line": "x", "sections": [], "runs": [{"ext_position": "P1"}]},
    dict(GOOD, runs=[]),
    dict(GOOD, runs=[{"ext_position": "P9"}]),
    dict(GOOD, sections=GOOD["sections"][:2]),
    dict(GOOD, sections=[dict(GOOD["sections"][0], pick="Xe")] + GOOD["sections"][1:]),
    dict(GOOD, sections=[dict(GOOD["sections"][0], rationale="")] + GOOD["sections"][1:]),
    dict(GOOD, bottom_line=""),
])
def test_plan_claude_bad_output_falls_back(app, monkeypatch, bad):
    _fake_anthropic(monkeypatch, bad)
    j = _plan(app).json()
    assert j["source"] == "rules" and "could not be used" in j["note"]
    _check_plan(j)


def test_plan_claude_error_falls_back_without_leaking(app, monkeypatch):
    _fake_anthropic(monkeypatch, raises=RuntimeError("boom secret-detail"))
    j = _plan(app).json()
    assert j["source"] == "rules" and "secret-detail" not in json.dumps(j)


def test_plan_rate_limit(app, monkeypatch):
    monkeypatch.setattr(sim_routes, "RECOMMEND_PER_HOUR", 2)
    _fake_anthropic(monkeypatch, GOOD)
    h = {"x-forwarded-for": "9.9.9.9"}
    assert [_plan(app, headers=h).json()["source"] for _ in range(3)] == ["claude", "claude", "rules"]
    assert "limit" in _plan(app, headers=h).json()["note"]


# ------------------------------------------------------------------ /api/sim/helper/summary

IDS = ["ext360_control"] + [f"ext360_P{i}" for i in range(1, 7)]


def test_summary_rules(app):
    r = app.post("/api/sim/helper/summary", json={"run_ids": IDS + ["ext360_P7"]})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["source"] == "rules" and j["best"] == "ext360_P5" and j["summary"].startswith("P5 put the most CO₂")
    assert j["ranking"][:2] == ["ext360_P5", "ext360_P4"] and j["ranking"][-2:] == ["ext360_control", "ext360_P7"]
    assert len(j["rows"]) == 8 and j["rows"][0]["control"] is True and j["rows"][-1]["status"] == "pending"
    assert {l["agent"] for l in j["flex_limits"]} == {"CO2", "N2", "He"} and j["thresholds"] == {"reached": 0.2, "partial": 0.05}
    assert j["evidence"] and all(e["agent"] for e in j["evidence"])
    assert set(int(n) for n in re.findall(r"\[(\d+)\]", j["summary"])) <= {e["n"] for e in j["evidence"]}


def test_summary_claude_path(app, monkeypatch):
    _fake_anthropic(monkeypatch, {"summary": "P5 reached 36 % [E1], above FLEX [E99].", "best": "ext360_P5", "ranking": ["ext360_P5", "bogus"]})
    j = app.post("/api/sim/helper/summary", json={"run_ids": IDS}).json()
    assert j["source"] == "claude" and j["best"] == "ext360_P5"
    assert j["summary"] == "P5 reached 36 % [1], above FLEX ."
    assert j["ranking"][0] == "ext360_P5" and set(j["ranking"]) == set(IDS) and "bogus" not in j["ranking"]


def test_summary_claude_bad_output_falls_back(app, monkeypatch):
    _fake_anthropic(monkeypatch, {"summary": ""})
    j = app.post("/api/sim/helper/summary", json={"run_ids": IDS}).json()
    assert j["source"] == "rules" and "could not be used" in j["note"]


@pytest.mark.parametrize("body,code", [({"run_ids": []}, 400), ({}, 400), ({"run_ids": ["bad id!"]}, 400), ({"run_ids": ["ext360_P99"]}, 404)])
def test_summary_bad_body(app, body, code):
    assert app.post("/api/sim/helper/summary", json=body).status_code == code


# ------------------------------------------------------------------ the Main page shows it

def test_main_page_loads_the_helper_after_its_dependencies():
    html = (STATIC / "mir_main.html").read_text()
    assert '<link rel="stylesheet" href="/static/sim_helper.css">' in html
    order = re.findall(r'<script src="/static/([\w.]+\.js)"', html)
    assert "sim_helper.js" in order
    for dep in ("sim_state.js", "sim_library.js", "sim_jobs.js", "sim_viewer.js"):
        assert order.index(dep) < order.index("sim_helper.js")
    assert order.index("sim_helper.js") < order.index("mir_main.js")


def test_shell_lets_the_page_take_over_recommended_run():
    src = (STATIC / "sim_shell.js").read_text()
    assert 'typeof opts.onRecommended === "function"' in src
    main = (STATIC / "mir_main.js").read_text()
    assert "onRecommended: () => openPlan()" in main and "SimHelper.mount(centre" in main
    assert 'sh.setView("plan")' in main and 'get("helper") === "1"' in main


def test_helper_script_uses_tokens_not_hex():
    src = (STATIC / "sim_helper.js").read_text()
    assert not re.search(r"#[0-9a-fA-F]{6}\b", src)
    css = (STATIC / "sim_helper.css").read_text()
    assert not re.search(r"#[0-9a-fA-F]{3,6}\b", css)
    assert '.sim-centre[data-view="plan"] > .sh-host' in css


# ------------------------------------------------------------------ /api/sim/helper/ask: the answer, 3-5 placed candidates, the DAG

MOCK_IDX = json.loads(sim_routes.MOCK_INDEX.read_text())   # has the open-air mask, so points are checked


@pytest.fixture
def ask(tmp_path, monkeypatch):
    b = tmp_path / "ask"
    b.mkdir()
    (b / "index.json").write_text(json.dumps(dict(MOCK_IDX, mock=False)))
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(b))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(sim_helper, "_path_spec", lambda q, res: {"type": "answer_path", "studies": res["studies"]})   # no test DB needed
    sim_routes._rec_hits.clear()
    return TestClient(sim_routes.make_app())


def _ask(c, question="Where should the extinguisher go?", settings=SETTINGS, **kw):
    return c.post("/api/sim/helper/ask", json={"question": question, "settings": settings}, **kw)


def _check_ask(j):
    assert j["source"] in ("claude", "rules") and j["answer"] and j["question"] and j["bottom_line"]
    ns = {e["n"] for e in j["evidence"]}
    cited = set(int(n) for n in re.findall(r"\[(\d+)\]", j["answer"] + " ".join(c["why"] for c in j["candidates"])))
    assert cited == ns
    assert 1 <= len(j["candidates"]) <= sim_helper.MAX_CANDS
    assert [c["id"] for c in j["candidates"]] == [f"C{k}" for k in range(1, len(j["candidates"]) + 1)]
    for c in j["candidates"]:
        assert all(isinstance(c[k], (int, float)) for k in ("u", "v", "w")) and c["aim"] in ("+x", "-x", "+y", "-y", "+z", "-z")
        assert len(c["xyz"]) == 3 and len(c["cell"]) == 3 and c["nearest"]["id"].startswith("P") and c["label"]
        assert c["agent"] in ("CO2", "N2", "He") and c["flow_l_s"] in (2, 6, 20, 60)
        if c["preset"]:
            assert c["position"] == c["preset"]
        else:
            assert {"u", "v", "w", "aim"} <= set(json.loads(c["position"]))
        assert (c["cached"] is None) == (c["at_flame"] is None)
    assert set(j["charts"]) == {"flex", "jets", "air", "library"} and j["geometry"]["candle_xyz"]


def test_ask_rules_lists_the_best_library_spots(ask):
    r = _ask(ask)
    assert r.status_code == 200, r.text
    j = r.json()
    _check_ask(j)
    assert j["source"] == "rules" and "rules" in j["note"]
    best = sorted((r for r in MOCK_IDX["runs"] if r["params"]["ext"]), key=lambda r: -r["metrics"]["flame_base_max_agent"])[:3]
    assert [c["preset"] for c in j["candidates"]] == [r["params"]["ext"]["position"] for r in best]
    assert [c["cached"] for c in j["candidates"]] == [r["id"] for r in best]
    assert j["path"]["studies"][0]["investigation"] == "PSI-69"


def test_ask_default_question_and_bad_bodies(ask):
    j = ask.post("/api/sim/helper/ask", json={}).json()
    assert j["question"].startswith("Where should")
    for body in ([], {"question": "x" * 2001}, {"question": 5}, {"question": "ok", "settings": "nope"}):
        assert ask.post("/api/sim/helper/ask", json=body).status_code == 400


def _cand(u, v, w, aim, agent="CO2", flow=20, label="spot", why="because [E1]"):
    return {"label": label, "u": u, "v": v, "w": w, "aim": aim, "agent": agent, "flow_l_s": flow, "why": why, "role": "best"}


ASK_GOOD = {"bottom_line": "Blow into the jet.", "answer": "Blow into the jet from the right panel [E1].\n\nDroplets died at 20 % CO2 [E2] [E99].",
            "candidates": [_cand(0.0, 2.6, 0.0, "+y", label="opposite panel"), _cand(-1.0, 1.6, 0.7, "auto", flow="60", label="aisle high", why="upstream [E7]"),
                           _cand(0.5, 0.0, 0.0, "-x", agent="N2", label="aft bracket", why="")],
            "studies": [{"investigation": "PSI-69 (FLEX)", "role": "direct", "takeaway": "CO2 works", "tests": ["E1", "E2"]},
                        {"investigation": "BASS", "role": "supporting", "takeaway": "jets rarely work", "tests": ["E7"]}]}


def test_ask_claude_path_places_every_candidate(ask, monkeypatch):
    calls = []
    _fake_anthropic(monkeypatch, ASK_GOOD, calls=calls)
    j = _ask(ask, "Where?").json()
    _check_ask(j)
    assert j["source"] == "claude" and j["answer"] == "Blow into the jet from the right panel [1].\n\nDroplets died at 20 % CO2 [2] ."
    c1, c2, c3 = j["candidates"]
    assert c1["preset"] == "P4" and c1["position"] == "P4" and c1["cached"] == "ext360_P4" and c1["at_flame"] is not None
    assert c2["preset"] is None and json.loads(c2["position"]) == {"u": -1.0, "v": 1.6, "w": 0.7, "aim": "auto"} and c2["flow_l_s"] == 60
    assert c3["preset"] == "P5" and c3["agent"] == "N2" and c3["cached"] is None   # the library has CO2 runs only
    studies = j["path"]["studies"]
    assert studies[0]["investigation"] == "PSI-69" and studies[0]["tests"] and all(not t.startswith("E") for t in studies[0]["tests"])
    kw = calls[0]
    assert kw["tool_choice"]["type"] == "auto" and kw["tools"][0]["name"] == "answer_and_place" and kw["max_tokens"] >= 8000
    assert kw["output_config"] == {"effort": "medium"}
    assert "candle face centre" in kw["system"] and "E1:" in kw["system"] and "Where?" in kw["messages"][0]["content"]


def test_ask_rejected_points_are_asked_again_then_dropped(ask, monkeypatch):
    calls = []
    bad = dict(ASK_GOOD, candidates=[_cand(0.0, -0.1, 0.0, "jet", label="inside the box")] + ASK_GOOD["candidates"][:2])
    _fake_anthropic(monkeypatch, bad, calls=calls)
    j = _ask(ask).json()
    assert len(calls) == 2 and "rejected" in calls[1]["messages"][0]["content"] and "candidate 1" in calls[1]["messages"][0]["content"]
    assert j["source"] == "claude" and [c["label"] for c in j["candidates"]] == ["opposite panel", "aisle high"]   # the bad one dropped
    _check_ask(j)


def test_ask_all_points_rejected_gives_the_rules(ask, monkeypatch):
    _fake_anthropic(monkeypatch, dict(ASK_GOOD, candidates=[_cand(0.0, -0.1, 0.0, "jet"), _cand(9, 0, 0, "+x")]))
    j = _ask(ask).json()
    assert j["source"] == "rules" and "could not be used" in j["note"]
    _check_ask(j)


@pytest.mark.parametrize("bad", [
    "not a dict", dict(ASK_GOOD, answer=""), dict(ASK_GOOD, candidates=[]),
    dict(ASK_GOOD, candidates=[_cand(0, 2.6, 0, "+y", agent="Xe")]), dict(ASK_GOOD, candidates=[_cand(0, 2.6, 0, "+y", flow=7)]),
])
def test_ask_claude_bad_output_falls_back(ask, monkeypatch, bad):
    _fake_anthropic(monkeypatch, bad)
    j = _ask(ask).json()
    assert j["source"] == "rules"
    _check_ask(j)


def test_norm_study_maps_names_and_evidence_tests():
    items = sim_helper.evidence_list(sim_helper.evidence_packs(MOCK_IDX))
    st = sim_helper._norm_study({"investigation": "psi-26 (BASS)", "tests": ["E7", "E8", "x1", "E8"]}, items)
    assert st["investigation"] == "PSI-26" and st["tests"] == [items[7]["id"], "x1"]   # E7 = the jets summary (no test id), E8 a BASS test


def test_viewer_takes_candidates_instead_of_presets():
    tpl = (ROOT / "simulation" / "mir" / "geometry_v41" / "viewer_template.html").read_text()
    assert "'mir:setCandidates'" in tpl and "extMarks.visible = false" in tpl and "mir:pickCandidate" in tpl
    bridge = (STATIC / "sim_viewer.js").read_text()
    assert "setCandidates(list, active)" in bridge and '"mir:pickCandidate": "pickCandidate"' in bridge and "sendCands();" in bridge
    helper = (STATIC / "sim_helper.js").read_text()
    for need in ("viewer.setCandidates(viewerList(), sel)", "WWPath.answerPath", "WW.evidenceMap", "sh-ctab", "moduleView", "libraryChart"):
        assert need in helper
    html = (STATIC / "mir_main.html").read_text()
    order = re.findall(r'<script src="/static/([\w.]+\.js)"', html)
    assert order.index("charts.js") < order.index("sim_helper.js") and order.index("path.js") < order.index("sim_helper.js")


def test_main_page_takes_a_point_position():
    main = (STATIC / "mir_main.js").read_text()
    assert "viewer.setPosition(pt)" in main and 'position.charAt(0) !== "{"' in main
    jobs = (STATIC / "sim_jobs.js").read_text()
    assert "function posText" in jobs and "posText," in jobs
    cfg = (STATIC / "sim_config.js").read_text()
    assert "isPoint(cur.position)" in cfg
    helper = (STATIC / "sim_helper.js").read_text()
    assert "/api/sim/helper/ask" in helper and "data-place" in helper


def test_a_reload_starts_with_an_empty_chat_and_helper():
    state = (STATIC / "sim_state.js").read_text()
    assert 'nav.type === "reload"' in state and 'if (reloaded && state.question) { state.question = ""; writeUrl(); }' in state
    qa = (STATIC / "mir_qa.js").read_text()
    assert "window.SimState.reloaded" in qa and "sessionStorage.removeItem(key)" in qa
    helper = (STATIC / "sim_helper.js").read_text()
    assert "SimState.reloaded" in helper and "sessionStorage.removeItem(KEY)" in helper
