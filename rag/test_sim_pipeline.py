"""The sim Main page's assistant pipeline (rag/sim_pipeline.py): three agents in parallel, then one final response.

    .venv/bin/python -m pytest -q rag/test_sim_pipeline.py
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rag import sim_pipeline as P  # noqa: E402

STATIC = ROOT / "rag" / "static"


class Hit:
    def __init__(self, n):
        self.id = f"h{n}"


def card(n, h):
    return {"n": n, "title": f"source {n}", "page": n}


GRAPH = {"type": "flammability_map", "title": "air speed vs O2", "points": [{"x": i} for i in 20 * [0]]}
PATH = {"type": "answer_path", "bottom_line": "Blow at the flame base.", "studies": [{"acr": "FLEX", "role": "direct", "takeaway": "CO2 33 %"}]}
ANS = {"text": "Put CO2 at the base [1]. FLEX [2].", "cards": [], "hits": [Hit(1), Hit(2)]}
FINAL = {"on_topic": True, "summary": "==Blow **CO2** at the flame base== [1] [9].", "answer": "Long answer [2] [7].",
         "candidate_question": True, "show_graph": True, "show_dag": False,
         "candidates": [{"name": "aisle, facing the jet", "u": 0.0, "v": 2.6, "w": 0.0, "aim": "+y", "agent": "CO2", "flow_l_s": 20, "why": "opposed flow"}]}


@pytest.fixture
def agents(monkeypatch, tmp_path):
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(tmp_path / "none"))
    calls = []
    monkeypatch.setattr(P, "answer_agent", lambda *a: calls.append("answer") or ANS)
    monkeypatch.setattr(P, "dag_agent", lambda *a: calls.append("dag") or PATH)
    monkeypatch.setattr(P, "graph_agent", lambda *a: calls.append("graph") or GRAPH)
    monkeypatch.setattr(P, "final_agent", lambda *a: calls.append("final") or dict(FINAL))
    return calls


def _run(question="Where should the extinguisher go?"):
    return list(P.run(None, "m", question, [Hit(1), Hit(2)], None, None, lambda: None, card))


def test_three_agents_then_one_final(agents):
    ev = _run()
    names = [e for e, _ in ev]
    assert names[0] == "status" and "Searching PSI datasets" in ev[0][1] and names[-1] == "final"
    assert names.count("final") == 1 and "delta" not in names   # nothing of the agents' work is shown before the final
    assert set(agents[:3]) == {"answer", "dag", "graph"} and agents[3] == "final"
    f = ev[-1][1]
    assert f["summary"] == "==Blow **CO2** at the flame base== [1] ." and f["answer"] == "Long answer [2] ."   # unknown citations dropped
    assert f["graph"] == GRAPH and f["path"] is None   # show_dag false
    assert f["candidate_question"] and f["candidates"][0]["id"] == "C1" and len(f["candidates"][0]["xyz"]) == 3
    assert [s["n"] for s in f["sources"]] == [1, 2]


def test_off_topic_shows_nothing_but_the_summary(agents, monkeypatch):
    monkeypatch.setattr(P, "final_agent", lambda *a: dict(FINAL, on_topic=False, summary="This assistant answers from PSI data."))
    f = _run("banana bread?")[-1][1]
    assert not f["on_topic"] and f["answer"] == "" and f["graph"] is None and f["path"] is None and f["candidates"] == [] and f["sources"] == []


def test_final_agent_failure_falls_back_to_the_answer(agents, monkeypatch):
    def boom(*a):
        raise RuntimeError("x")
    monkeypatch.setattr(P, "final_agent", boom)
    f = _run()[-1][1]
    assert f["answer"] == ANS["text"] and f["summary"] == PATH["bottom_line"] and f["note"]


def test_one_agent_failing_leaves_the_others(agents, monkeypatch):
    def boom(*a):
        raise RuntimeError("x")
    monkeypatch.setattr(P, "graph_agent", boom)
    ev = _run()
    assert any(e == "status" and "the graph (nothing to show)" in d for e, d in ev) and ev[-1][0] == "final"


def test_nothing_at_all_is_an_error(agents, monkeypatch):
    monkeypatch.setattr(P, "answer_agent", lambda *a: {"text": "", "cards": [], "hits": []})
    monkeypatch.setattr(P, "dag_agent", lambda *a: None)
    monkeypatch.setattr(P, "graph_agent", lambda *a: None)
    assert _run()[-1][0] == "error"


def test_prompts_keep_to_psi_and_the_order():
    s = P._final_system({"geometry": {"candle_xyz": [2.8, 1.1, -0.7], "jet_axis": "-y"}})
    assert "Never quote simulation results" in s and "on_topic false" in s
    assert "wax candle" in P.GRAPH_SYSTEM and P.MIN_ITEMS >= 10


def test_page_wiring():
    qa = (STATIC / "mir_qa.js").read_text()
    assert 'url: opts.pipeline ? "/api/sim/ask" : undefined' in qa and "function drawFinal(f)" in qa and "opts.renderFinal(extra, f)" in qa
    main = (STATIC / "mir_main.js").read_text()
    assert "pipeline: !!window.MirGoalA" in main and "window.MirGoalA.drawFinal(host, f)" in main
    ga = (STATIC / "mir_goal_a.js").read_text()
    assert "WWPath.answerPath" in ga and "WW.experimentChart" in ga and "function drawFinal" in ga
    html = (STATIC / "mir_main.html").read_text()
    for src in ("marked.min.js", "purify.min.js", "plotly-basic.min.js", "/static/charts.js", "/static/path.js"):
        assert src in html
    assert '@app.post("/api/sim/ask")' in (ROOT / "rag" / "server.py").read_text()
