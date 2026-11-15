"""The second pass over a chat answer (rag/sim_candidates.py): candidates placed in the geometry and the answer formatted.

    .venv/bin/python -m pytest -q rag/test_sim_candidates.py
"""
import json
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from rag import sim_candidates as SC, sim_routes  # noqa: E402

STATIC = ROOT / "rag" / "static"
CARDS = [   # Goal A cards carry v2 coordinates: P3 sits at z = -1.4, inside the v4.1 floor equipment
    {"accepted": True, "name": "P3 +z CO2", "nozzle_xyz": [2.65, 0.85, -1.4], "nozzle_aim": "+z", "apply": {"agent": "CO2", "flow": 20}, "why": "floor below the jet"},
    {"accepted": True, "name": "P4 +y CO2", "nozzle_xyz": [2.65, -1.6, -0.95], "nozzle_aim": "+y", "apply": {"agent": "CO2", "flow": 20}, "why": "counterflow"},
    {"accepted": False, "name": "refused", "nozzle_xyz": [0, 0, 0], "reason": "x"},
]
ANSWER = "Put **CO2** at 20 L/s on the opposite panel [1]. FLEX droplets went out at 20 % CO2 [2].\n\nThe candle re-lights after the burst."


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(tmp_path / "none"))   # the committed sample bundle or mock: has the open-air mask
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    sim_routes._rec_hits.clear()
    return TestClient(sim_routes.make_app())


def _post(c, question="Where should the extinguisher go?", answer=ANSWER, cards=CARDS, **kw):
    return c.post("/api/sim/candidates", json={"question": question, "answer": answer, "cards": cards}, **kw)


def _check(j):
    assert set(j) >= {"candidate_question", "source", "formatted", "candidates", "dropped", "note", "mock"}
    for k, c in enumerate(j["candidates"], 1):
        assert c["id"] == f"C{k}" and c["name"] and len(c["xyz"]) == 3 and c["aim"] in ("+x", "-x", "+y", "-y", "+z", "-z")
        assert isinstance(c["moved_m"], (int, float)) and c["agent"] in SC.AGENTS and c["flow_l_s"] > 0
        assert (c["cached"] is None) == (c["at_flame"] is None)


# ------------------------------------------------------------------ without Claude: the answer's cards

def test_cards_become_candidates_moved_into_open_air(app):
    j = _post(app).json()
    _check(j)
    assert j["candidate_question"] is True and j["source"] == "cards" and "no Claude key" in j["note"] and j["formatted"] == ""
    assert [c["name"] for c in j["candidates"]] == ["P3 +z CO2", "P4 +y CO2"]   # the refused card is left out
    p3 = j["candidates"][0]
    assert p3["moved_m"] > 0 and p3["xyz"][2] > -0.87   # out of the floor equipment (its top is at z = -0.873)


def test_no_cards_no_claude_is_not_a_candidate_question(app):
    j = _post(app, question="What is FLEX?", answer="FLEX burned droplets.", cards=[]).json()
    assert j["candidate_question"] is False and j["candidates"] == []


@pytest.mark.parametrize("body", [[], {"question": 5, "answer": ""}, {"question": "q", "answer": "x" * 40001}])
def test_bad_bodies(app, body):
    assert app.post("/api/sim/candidates", json=body).status_code == 400


def test_place_keeps_an_open_point_and_moves_a_blocked_one():
    index, _ = sim_routes.load_index()
    ok = SC.place(index, 0.0, 2.6, 0.0, "+y")   # P4's own point
    assert ok["moved_m"] == 0.0 and ok["xyz"] == index["positions"]["P4"]["xyz"]
    moved = SC.place(index, 0.0, -0.1, 0.0, "jet")   # inside the TGK box
    assert moved["moved_m"] > 0
    with pytest.raises(ValueError):
        SC.place(index, -4.0, 3.0, -1.0, "+x")   # far outside: nothing open within 0.6 m


# ------------------------------------------------------------------ with Claude

class _Block:
    type = "tool_use"

    def __init__(self, name, inp):
        self.name, self.input = name, inp


def _fake(monkeypatch, tool_input=None, raises=None, calls=None):
    class Messages:
        def create(self, **kw):
            if calls is not None:
                calls.append(kw)
            if raises:
                raise raises
            return types.SimpleNamespace(stop_reason="tool_use", content=[_Block(kw["tools"][0]["name"], tool_input)])

    class Anthropic:
        def __init__(self, **kw):
            self.beta = types.SimpleNamespace(messages=Messages())

    monkeypatch.setitem(sys.modules, "anthropic", types.SimpleNamespace(Anthropic=Anthropic))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")


PRETTY = "==Put **CO2** at **20 L/s** on the opposite panel [1].==\n\n- FLEX droplets went out at **20 %** CO2 [2].\n- The candle re-lights after the burst."
OUT = {"candidate_question": True, "formatted": PRETTY,
       "candidates": [{"name": "opposite panel", "u": 0.0, "v": 2.6, "w": 0.0, "aim": "+y", "agent": "CO2", "flow_l_s": 20, "why": "counterflow"},
                      {"name": "aisle upstream", "u": -1.0, "v": 1.0, "w": 0.3, "aim": "auto", "agent": "N2", "flow_l_s": 6, "why": "with the fan"}]}


def test_claude_path_formats_and_lists(app, monkeypatch):
    calls = []
    _fake(monkeypatch, OUT, calls=calls)
    j = _post(app).json()
    _check(j)
    assert j["source"] == "claude" and j["formatted"] == PRETTY
    c1, c2 = j["candidates"]
    assert c1["preset"] == "P4" and c1["moved_m"] == 0.0 and c2["agent"] == "N2" and c2["flow_l_s"] == 6
    kw = calls[0]
    assert kw["tool_choice"]["type"] == "auto" and kw["output_config"] == {"effort": "low"}
    assert "P3 +z CO2" in kw["system"] and "==double equals==" in kw["system"] and "Answer:" in kw["messages"][0]["content"]


def test_not_a_candidate_question_still_formats(app, monkeypatch):
    _fake(monkeypatch, dict(OUT, candidate_question=False, candidates=[]))
    j = _post(app, cards=[]).json()
    assert j["candidate_question"] is False and j["candidates"] == [] and j["formatted"] == PRETTY


@pytest.mark.parametrize("bad", [
    PRETTY.replace("20 L/s", "40 L/s"),           # a number the original lacks
    PRETTY.replace(" [2]", " [3]"),               # a citation the original lacks
    PRETTY.replace(" [2]", ""),                   # a citation dropped
    "Use CO2 [1] [2].",                           # far too short
])
def test_formatted_that_changes_facts_is_dropped(app, monkeypatch, bad):
    _fake(monkeypatch, dict(OUT, formatted=bad))
    assert _post(app).json()["formatted"] == ""


def test_claude_error_falls_back_to_the_cards(app, monkeypatch):
    _fake(monkeypatch, raises=RuntimeError("boom secret"))
    j = _post(app).json()
    assert j["source"] == "cards" and "could not be used" in j["note"] and "secret" not in json.dumps(j)
    assert [c["name"] for c in j["candidates"]] == ["P3 +z CO2", "P4 +y CO2"]


def test_check_formatted_rules():
    assert SC.check_formatted(ANSWER, PRETTY) == PRETTY
    assert SC.check_formatted(ANSWER, "") == ""
    assert SC.check_formatted("See [1-3] and [5].", "See **[1-3]** and [5].") == "See **[1-3]** and [5]."


# ------------------------------------------------------------------ the page

def test_main_wires_the_second_pass():
    qa = (STATIC / "mir_qa.js").read_text()
    assert "opts.afterAnswer(t, { question: question, text: text, cards: cards })" in qa and "opts.redrawExtra(t, rec.extra)" in qa
    assert "rec.raw = rec.text; rec.text = r.text" in qa
    assert "afterAnswer: opts.afterAnswer, redrawExtra: opts.redrawExtra" in (STATIC / "sim_shell.js").read_text()
    # Main now uses the full pipeline (rag/sim_pipeline.py); the second-pass hooks stay available to the chat
    ga = (STATIC / "mir_goal_a.js").read_text()
    assert '"/api/sim/candidates"' in ga and "Modify run" in ga and "modifyId(x.id)" in ga and "runId(x.id)" in ga
    # Run sweep under the candidates opens the Setup panel's sweep popup with them as its rows
    assert "Run sweep (" in ga and "sweepFn({ rationale" in ga and "onSweep: (fn)" in ga
    main = (STATIC / "mir_main.js").read_text()
    assert "window.MirGoalA.onSweep((given) => runRecommended(given))" in main and "addJob(nm, r.devices, r.hint || null, { fds: true })" in main
    sw = (STATIC / "mir_sweep.js").read_text()
    assert "const given = Array.isArray(opts.rows)" in sw and "hint: ownPos(x.r) ? x.r.hint : null" in sw
    # Modify run, Setup changed, pressed again: the Setup is saved into the card
    assert "Save edits ↻" in ga and "function saveEdits(x)" in ga and "if (keepEdits(id)) return;" in ga
    assert 'if (!e.target.closest("button")) applyId(c.id)' in ga   # a click on the card itself places it in the geometry


# ------------------------------------------------------------------ fixed heads: on a surface, never hovering

def test_a_hovering_point_is_moved_onto_a_surface():
    index, _ = sim_routes.load_index()
    g = index["geometry"]
    p = SC.place(index, 0.0, 1.0, 0.8, "+y")   # mid-air above the aisle
    assert p["moved_m"] > 0 and p["mount"] in SC.MOUNT_LABEL and p["mount_label"]
    assert SC.mount_sides(g, p["cell"])   # the cell it lands on touches structure


def test_a_point_on_the_floor_equipment_stays():
    index, _ = sim_routes.load_index()
    p = SC.place(index, 0.0, 1.5, 0.0, "+y")
    assert p["moved_m"] == 0.0 and p["mount"] == "-z" and p["mount_label"] == "on the floor equipment"


def test_the_candle_box_is_not_a_mount():
    index, _ = sim_routes.load_index()
    g = index["geometry"]
    cc = g["candle_cell"]
    for side in SC.mount_sides(g, [cc[0], cc[1] - 1, cc[2]]):   # the cell just in front of the candle
        n = [cc[0], cc[1] - 1, cc[2]]
        n["xyz".index(side[1])] += 1 if side[0] == "+" else -1
        assert max(abs(n[a] - cc[a]) for a in range(3)) > 1


def test_prompts_ask_for_mounted_heads():
    from rag import sim_pipeline as P
    assert "never hovering" in P._final_system({"geometry": {"candle_xyz": [2.8, 1.1, -0.7], "jet_axis": "-y"}})
    assert "never hovering" in SC._system({"geometry": {"candle_xyz": [2.8, 1.1, -0.7], "jet_axis": "-y"}}, [])
    assert "mount_label" in (STATIC / "mir_goal_a.js").read_text()


def test_the_mount_is_the_surface_behind_the_head():
    index, _ = sim_routes.load_index()
    p = SC.place(index, 0.0, 1.5, 0.0, "+z")   # on the floor equipment, aimed up
    assert p["aim"] == "+z" and p["mount"] == "-z"
