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
FINAL = {"on_topic": True, "summary": "==Blow **CO2** at the flame base== [1] [9].", "answer": "Put **CO2** at the base [1]. **FLEX** [2].",
         "candidate_question": True, "show_graph": True, "show_dag": False,
         "candidates": [{"name": "bad point", "u": 9, "v": 9, "w": 9, "aim": "+x", "agent": "Xe", "flow_l_s": 20, "why": "x", "graph_x": 1, "graph_y": 1},
                        {"name": "aisle, facing the jet", "u": 0.0, "v": 2.6, "w": 0.0, "aim": "+y", "agent": "CO2", "flow_l_s": 20, "why": "opposed flow",
                         "graph_x": 200, "graph_y": 21, "graph_basis": "20 L/s x 10 cm/s; cabin O2"}]}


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
    assert f["summary"] == "==Blow **CO2** at the flame base== [1] ."   # unknown citations dropped
    assert f["answer"] == "Put **CO2** at the base [1]. **FLEX** [2]."   # the researcher's answer, formatted
    assert f["graph"] == GRAPH and f["path"] is None   # show_dag false
    assert f["candidate_question"] and f["candidates"][0]["id"] == "C1" and len(f["candidates"][0]["xyz"]) == 3
    assert f["candidates"][0]["name"] == "aisle, facing the jet" and f["candidates"][0]["graph"] == {"x": 200, "y": 21, "basis": "20 L/s x 10 cm/s; cabin O2"}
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
    assert any(e == "status" and "graph (nothing to show)" in d for e, d in ev) and ev[-1][0] == "final"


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
    assert "drawChart(el, g, cands, 300)" in ga and "onStudy: openStudy" in ga and "SimLabTabs.open(key" in ga
    assert "function bubbles(pts)" in ga and "function replay(tests)" in ga and "/play?d=" in ga
    assert "function logLine(msg)" in qa and "Worked for" in qa
    assert "window.SimLabTabs = " in main and 'sh.setView("lab")' in main
    assert "typeof opts.onStudy" in (STATIC / "path.js").read_text()
    assert "body:has(> .sim-shell) .path-a p" in (STATIC / "mir.css").read_text()
    html = (STATIC / "mir_main.html").read_text()
    for src in ("marked.min.js", "purify.min.js", "plotly-basic.min.js", "/static/charts.js", "/static/path.js"):
        assert src in html
    assert '@app.post("/api/sim/ask")' in (ROOT / "rag" / "server.py").read_text()


def test_a_rewritten_answer_falls_back_to_the_researchers(agents, monkeypatch):
    monkeypatch.setattr(P, "final_agent", lambda *a: dict(FINAL, answer="Something else entirely, with 99 % and [2]."))
    assert _run()[-1][1]["answer"] == ANS["text"]


def test_short_summary_keeps_two_sentences():
    assert P.short_summary("One. Two two. Three.") == "One. Two two."
    assert P.short_summary(" ".join(["word"] * 80) + ".").endswith("…")


def test_agents_report_steps_as_they_work(monkeypatch, tmp_path):
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(tmp_path / "none"))
    def ans(*a):
        a[-1]("Answer: searched the PSI documents again (3 new excerpts)")
        return ANS
    monkeypatch.setattr(P, "answer_agent", ans)
    monkeypatch.setattr(P, "dag_agent", lambda *a: PATH)
    monkeypatch.setattr(P, "graph_agent", lambda *a: GRAPH)
    monkeypatch.setattr(P, "final_agent", lambda *a: dict(FINAL))
    lines = [d for e, d in _run() if e == "status"]
    assert "Answer: searched the PSI documents again (3 new excerpts)" in lines and "Done: the PSI-dataset graph" in lines


def test_graph_axes():
    assert P.graph_axes({"type": "flammability_map"})[0].startswith("air speed")
    assert P.graph_axes({"type": "o2_limits"}) is None
    assert P.graph_axes({"type": "conditions_3d", "axes": {"x": {"title": "O2", "unit": "%"}, "y": {"title": "CO2", "unit": "%"}}}) == ("O2, %", "CO2, %")


def test_graph_agent_falls_back_to_the_bass_ii_map(monkeypatch):
    import types
    from rag import testdb
    msgs = iter([types.SimpleNamespace(stop_reason="end_turn", content=[]), types.SimpleNamespace(stop_reason="end_turn", content=[])])
    monkeypatch.setattr(P, "_call", lambda *a, **k: next(msgs))
    said = []
    spec = P.graph_agent(None, "m", testdb.connect, "Where should the extinguisher go?", [], said.append)
    assert spec and spec["type"] == "flammability_map" and len(spec["points"]) > 50 and any("BASS-II" in m for m in said)
    msgs2 = iter([types.SimpleNamespace(stop_reason="end_turn", content=[])] * 2)
    monkeypatch.setattr(P, "_call", lambda *a, **k: next(msgs2))
    assert P.graph_agent(None, "m", testdb.connect, "banana bread?", []) is None


def test_a_one_test_chart_is_replaced(monkeypatch):
    import types
    from rag import testdb
    use = types.SimpleNamespace(type="tool_use", name="show_flammability_map", id="u1",
                                input={"title": "wax candle", "filters": {"sample_group": "Wax candle"}})
    msgs = iter([types.SimpleNamespace(stop_reason="tool_use", content=[use])] + [types.SimpleNamespace(stop_reason="end_turn", content=[])] * 3)
    monkeypatch.setattr(P, "_call", lambda *a, **k: next(msgs))
    spec = P.graph_agent(None, "m", testdb.connect, "Which gas should the extinguisher use?", [])
    assert spec and len(spec["points"]) >= P.MIN_ITEMS


def test_candidates_on_the_air_speed_map_without_agent_values(agents, monkeypatch):
    fin = dict(FINAL, candidates=[dict(FINAL["candidates"][1], graph_x=None, graph_y=None, flow_l_s=6)])
    monkeypatch.setattr(P, "final_agent", lambda *a: fin)
    monkeypatch.setattr(P, "graph_agent", lambda *a: dict(GRAPH, type="flammability_map"))
    c = _run()[-1][1]["candidates"][0]
    assert c["graph"]["x"] == 60.0 and c["graph"]["y"] == 21.0 and "6 L/s" in c["graph"]["basis"]


def test_summary_is_one_short_paragraph():
    s = P.short_summary("**PSI has no test.** Try the aisle.\n\n- Aim into the jet.\n- Speed matters.")
    assert "\n" not in s and not s.lstrip().startswith("-") and s == "**PSI has no test.** Try the aisle."


def test_the_summary_box_is_not_an_answer_box():
    qa = (STATIC / "mir_qa.js").read_text()
    assert 'sum.className = "mqa-sum";' in qa and '"mqa-ans mqa-sum"' not in qa


def test_chart_points_link_to_their_lab_replay():
    from rag import chat, testdb
    con = testdb.connect()
    _, ev = chat.run_tool(con, "show_flammability_map", {"title": "t"})
    g = P.add_lab_links(ev[0][1])
    assert all(p["lab"] and p["lab"]["d"] == "psi-25" for p in g["points"])
    _, ev = chat.run_tool(con, "show_evidence_map", {"title": "t", "selectors": [{"investigation": "FLEX"}]})
    g = P.add_lab_links(ev[0][1])
    linked = [p for p in g["points"] if p["lab"]]
    assert len(linked) > 0.9 * len(g["points"]) and all(p["lab"]["d"] == "psi-69" and "_" in p["lab"]["t"] for p in linked)   # FLEX-001 -> 20CAL08_...
    assert P._lab("PSI-999", "x") is None and P.add_lab_links(None) is None


def test_summary_is_positive():
    s = P._final_system({"geometry": {"candle_xyz": [2.8, 1.1, -0.7], "jet_axis": "-y"}})
    assert "No exact match in PSI, but nearby" in s and "Never open with a warning" in s


def test_sim_pages_are_black():
    css = (STATIC / "mir.css").read_text()
    block = css[css.index("html:has(> body > .sim-shell) {"):]
    block = block[:block.index("}")]
    assert "color-scheme: dark" in block and "--bg: #0b0c10" in block and "--viewer-bg: #000000" in block


def test_second_press_removes_and_empty_chat_greets():
    ga = (STATIC / "mir_goal_a.js").read_text()
    assert "if (activeId === id) {" in ga and "ext: null" in ga and "In Setup ✓" in ga and "onClear:" in ga
    main = (STATIC / "mir_main.js").read_text()
    assert "window.MirGoalA.onClear(" in main and 'examples: ["How should I design my fire extinguisher?"' in main   # a greeting line, the demo question first
    qa = (STATIC / "mir_qa.js").read_text()
    assert 'hi.className = "mqa-hi"' in qa and "opts.examples" in qa and 'thread.querySelector(".mqa-hi")' in qa
    assert "welcome: opts.welcome, examples: opts.examples" in (STATIC / "sim_shell.js").read_text()


# ------------------------------------------------------------------ the router (first step)

def test_small_talk_gets_a_natural_reply_and_no_agents(agents, monkeypatch):
    monkeypatch.setattr(P, "route", lambda c, m, q: {"kind": "chat", "reply": "Hello! How can I help? I can answer from NASA's PSI fire data."})
    ev = _run("Hello")
    f = ev[-1][1]
    assert agents == [] and ev[-1][0] == "final" and f["chat"] and not f["on_topic"]
    assert f["summary"].startswith("Hello!") and f["answer"] == "" and f["candidates"] == [] and f["graph"] is None and f["sources"] == []


class _Use:
    type = "tool_use"

    def __init__(self, inp):
        self.name, self.input = P.ROUTE_TOOL, inp


@pytest.mark.parametrize("inp, kind", [({"kind": "chat", "reply": "Bananas are great!  I'm the sim assistant."}, "chat"),
                                       ({"kind": "psi"}, "psi"), ({"kind": "chat", "reply": ""}, "psi"), ({}, "psi")])
def test_route_reads_the_tool(monkeypatch, inp, kind):
    monkeypatch.setattr(P, "_call", lambda *a, **k: type("M", (), {"content": [_Use(inp)]})())
    r = P.route(None, "m", "I like banana")
    assert r["kind"] == kind and (kind == "psi" or r["reply"] == "Bananas are great! I'm the sim assistant.")


def test_route_failure_goes_to_the_agents(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(P, "_call", boom)
    assert P.route(None, "m", "Hello") == {"kind": "psi"}


def test_answer_agent_runs_without_the_goal_a_guide(monkeypatch):
    seen = {}

    def fake(client, con, question, hits, **kw):
        seen.update(kw)
        yield "delta", "ok [1]"
    monkeypatch.setattr(P.chat, "stream_with_tools", fake)
    out = P.answer_agent(None, "m", lambda: None, "How should I design my fire extinguisher?", [], {"text": "guide"}, None)
    assert out["text"] == "ok [1]" and "goal" not in seen


# ---------------------------------------------------------------- one-variable sweeps
AISLE = {"name": "aisle, facing the jet", "u": 0.0, "v": 2.6, "w": 0.0, "aim": "+y", "agent": "CO2", "flow_l_s": 20, "why": "opposed flow",
         "graph_x": 200, "graph_y": 21, "graph_basis": "20 L/s x 10 cm/s; cabin O2"}


def test_sweep_of_agent_changes_only_the_agent(agents, monkeypatch):
    fin = dict(FINAL, candidates=[], sweep={"base": AISLE, "vary": "agent", "values": ["N2", "He", "CO2"], "next": "Next: sweep the flow."})
    monkeypatch.setattr(P, "final_agent", lambda *a: fin)
    f = _run()[-1][1]
    c = f["candidates"]
    assert [x["agent"] for x in c] == ["CO2", "N2", "He"] and [x["id"] for x in c] == ["C1", "C2", "C3"]
    assert len({(tuple(x["cell"]), x["aim"], x["flow_l_s"]) for x in c}) == 1          # same point, aim and flow
    assert [x["sweep_role"] for x in c] == ["reference", "variant", "variant"]
    assert f["sweep"] == {"vary": "agent", "next": "Next: sweep the flow."}
    assert c[0]["name"] == "aisle, facing the jet · CO2" and c[1]["name"] == "aisle, facing the jet · N2"


def test_sweep_of_flow_recomputes_the_chart_point(agents, monkeypatch):
    fin = dict(FINAL, candidates=[], sweep={"base": AISLE, "vary": "flow_l_s", "values": [6, 60]})
    monkeypatch.setattr(P, "final_agent", lambda *a: fin)
    f = _run()[-1][1]
    assert [x["flow_l_s"] for x in f["candidates"]] == [20, 6, 60] and f["sweep"]["vary"] == "flow_l_s"
    assert [x["graph"]["x"] for x in f["candidates"]] == [200, 60, 600]   # flow x 10 cm/s, not the base's point
    assert {x["agent"] for x in f["candidates"]} == {"CO2"}


def test_mixed_candidates_are_cut_to_one_input(agents, monkeypatch):
    mixed = [AISLE, dict(AISLE, name="N2", agent="N2"), dict(AISLE, name="N2 fast", agent="N2", flow_l_s=60),
             dict(AISLE, name="He", agent="He")]
    monkeypatch.setattr(P, "final_agent", lambda *a: dict(FINAL, candidates=mixed))
    f = _run()[-1][1]
    assert [x["name"] for x in f["candidates"]] == ["aisle, facing the jet", "N2", "He"]
    assert f["sweep"] == {"vary": "agent"} and [x["id"] for x in f["candidates"]] == ["C1", "C2", "C3"]


def test_bad_sweep_falls_back_to_the_candidates(agents, monkeypatch):
    monkeypatch.setattr(P, "final_agent", lambda *a: dict(FINAL, sweep={"base": AISLE, "vary": "fan", "values": [True]}))
    f = _run()[-1][1]
    assert [x["name"] for x in f["candidates"]] == ["aisle, facing the jet"] and f["sweep"] is None


def test_final_prompt_and_tool_ask_for_a_sweep():
    s = P._final_system({"geometry": {"candle_xyz": [2.8, 1.1, -0.7], "jet_axis": "-y"}})
    assert "ONE-VARIABLE SWEEP" in s and "each a different point or agent" not in s
    t = P._final_tool()["input_schema"]["properties"]["sweep"]["properties"]
    assert t["vary"]["enum"] == list(P.SWEEP_VARS) and "next" in t


def test_final_agent_is_reminded_once_to_call_the_tool(monkeypatch):
    from types import SimpleNamespace as NS
    replies = [NS(content=[NS(type="text", text="Here is my answer in prose.")], stop_reason="end_turn"),
               NS(content=[NS(type="tool_use", name=P.FINAL_TOOL, input={"on_topic": True})], stop_reason="tool_use")]
    seen = []
    monkeypatch.setattr(P, "_call", lambda c, m, s, t, msgs, **k: seen.append(msgs) or replies[len(seen) - 1])
    out = P.final_agent(None, "m", "q", ANS, None, None, [], {"geometry": {"candle_xyz": [2.8, 1.1, -0.7], "jet_axis": "-y"}})
    assert out == {"on_topic": True} and len(seen) == 2
    assert seen[1][-2] == {"role": "assistant", "content": "Here is my answer in prose."} and P.FINAL_TOOL in seen[1][-1]["content"]
    seen.clear(); replies[1] = replies[0]
    with pytest.raises(ValueError):
        P.final_agent(None, "m", "q", ANS, None, None, [], {"geometry": {"candle_xyz": [2.8, 1.1, -0.7], "jet_axis": "-y"}})
    assert len(seen) == 2   # one reminder, not a loop
