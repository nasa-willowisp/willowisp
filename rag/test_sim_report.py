"""The Final report (rag/sim_report.py): finished runs compared with the PSI (FLEX) data, story by Claude or by rules.

    .venv/bin/python -m pytest -q rag/test_sim_report.py
"""
import json
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from rag import flex_series, sim_report as S, sim_routes  # noqa: E402

STATIC = ROOT / "rag" / "static"
RUNS = [{"id": "ext360_C1_CO2q5", "name": "C1"}, {"id": "ext360_C2_CO2q3", "name": "C2"}, {"id": "ext360_C4_Heq3", "name": "C4"}]


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(sim_routes.SAMPLE_BUNDLE))
    monkeypatch.setattr(S, "REPORTS", tmp_path / "reports")
    monkeypatch.setattr(flex_series, "nearest", lambda agent, n=2: [{"agent": agent, "d0_mm": 3.0,
        "test": {"id": "X01M101_2011", "fuel": "methanol", "o2": 21.0, "co2": 15.0 if agent == "CO2" else 0, "he": 15.0 if agent == "He" else 0,
                 "p": 1.0, "d0": 3.0, "endMode": "disruption", "tBurn": 15.0, "dExt": 1.2},
        "series": {"flame": [[0, 10.0], [15.0, 4.0]], "d2": [[0, 1.0], [15.0, 0.1]]}}])


def test_without_claude_the_story_is_written_from_the_numbers():
    r = S.create(None, "m", RUNS + [{"id": "nope"}])
    assert r["writer"] == "numbers" and "no AI" in r["note"]
    assert [x["short"] for x in r["runs"]] == ["C1", "C2", "C4"] and r["missing"] == ["nope"]
    assert r["verdict"] == "burning" and r["headline"].startswith("No run put the fire out") and len(r["findings"]) >= 3
    assert {s["agent"] for s in r["flex_stats"]} == {"CO2", "He"} and r["flex_series"] and len(r["flex"]) > 100
    assert json.loads((S.REPORTS / f"{r['id']}.json").read_text())["id"] == r["id"]


class _Use:
    type = "tool_use"

    def __init__(self, inp):
        self.name, self.input = S.TOOL, inp


STORY = {"title": "Ceiling CO2 falls short", "headline": "No head put the fire out.", "verdict": "burning", "summary": "s",
         "findings": [{"title": "a", "text": "b"}] * 3, "comparison": "c", "recommendation": {"title": "t", "text": "x"}, "caveats": []}


def test_with_claude_the_story_comes_from_the_tool(monkeypatch):
    seen = {}

    def call(client, model, system, tools, messages, **kw):
        seen.update(system=system, user=messages[0]["content"], tool=tools[0]["name"])
        return types.SimpleNamespace(content=[_Use(STORY)], stop_reason="tool_use")
    monkeypatch.setattr("rag.sim_pipeline._call", call)
    r = S.create(object(), "m", RUNS, "How should I design my fire extinguisher?")
    assert r["writer"] == "ai" and r["title"] == "Ceiling CO2 falls short" and r["note"] == ""
    assert seen["tool"] == S.TOOL and "Use ONLY the numbers" in seen["system"] and '"peak_agent_at_flame_base_pct"' in seen["user"]
    assert S.create(None, "m", RUNS, "How should I design my fire extinguisher?")["writer"] == "ai"   # an AI report is kept


def test_a_claude_error_falls_back_and_says_why(monkeypatch):
    def call(*a, **k):
        raise RuntimeError("Your credit balance is too low to access the Anthropic API.")
    monkeypatch.setattr("rag.sim_pipeline._call", call)
    r = S.create(object(), "m", RUNS)
    assert r["writer"] == "numbers" and "credit is used up" in r["note"]


def test_bad_requests():
    with pytest.raises(HTTPException):
        S.create(None, "m", [])
    with pytest.raises(HTTPException):
        S.create(None, "m", [{"id": "nope"}])
    with pytest.raises(HTTPException):
        S.path("../x")


def test_routes_serve_the_report_and_the_page():
    r = S.create(None, "m", RUNS)
    c = TestClient(sim_routes.make_app())
    assert c.get(f"/api/sim/report/{r['id']}").json()["id"] == r["id"]
    assert c.get("/api/sim/report/0123456789abcdef").status_code == 404
    page = c.get("/mir/report")
    assert page.status_code == 200 and "/api/sim/report/" in page.text and 'id="mix"' in page.text and 'id="rank"' in page.text


def test_main_has_the_button_and_report_tabs():
    m = (STATIC / "mir_main.js").read_text()
    assert 'fetch("/api/sim/report"' in m and "<span>★</span> Final report" in m and '"/mir/report?id="' in m
    assert "@app.post(\"/api/sim/report\")" in (ROOT / "rag" / "server.py").read_text()


def test_an_incomplete_story_is_retried_then_filled(monkeypatch):
    calls = []

    def call(client, model, system, tools, messages, **kw):
        calls.append(messages)
        bad = dict(STORY, findings="<invoke>", comparison=None, recommendation=None)
        u = _Use(bad); u.id = "t1"
        return types.SimpleNamespace(content=[u], stop_reason="tool_use")
    monkeypatch.setattr("rag.sim_pipeline._call", call)
    r = S.create(object(), "m", RUNS)
    assert len(calls) == 2 and "Incomplete" in json.dumps(calls[1][-1]["content"])
    assert r["writer"] == "ai" and r["title"] == STORY["title"]
    assert isinstance(r["findings"], list) and len(r["findings"]) >= 3 and r["recommendation"]["title"] and r["comparison"]


def test_the_best_place_leads_even_when_no_run_put_the_fire_out():
    r = S.create(None, "m", RUNS + [{"id": "ext360_C3_N2q4", "name": "C3"}])
    b = r["best"]
    assert b["short"] == "C3" and "least fire" in b["why"]                  # lowest mean heat release after discharge (18.39 kW)
    assert b["place"]["mount"] == "on the floor equipment" and "aimed up" in b["place"]["text"]
    assert "best place so far is C3" in r["summary"] and r["recommendation"]["title"].startswith("Build on C3")


def test_a_run_that_puts_the_fire_out_wins():
    mk = lambda short, hrr, out=None, temp=90.0: {"short": short, "id": short, "agent": "CO2", "flow_l_s": 5, "xyz": None, "aim": "+x",   # noqa: E731
                                                  "metrics": {"mean_hrr_after_discharge_kw": hrr, "t_out_after_discharge_s": out, "core_hatch_max_temp_c": temp}}
    b = S.best_of([mk("A", 5.0), mk("B", 12.0, out=40.0), mk("C", 6.0, temp=50.0)])
    assert b["short"] == "B" and "put the fire out 40 s" in b["why"] and b["coolest"]["short"] == "C"


def test_among_put_outs_the_safest_crew_air_wins_over_the_fastest():
    runs = [{"id": i, "short": i, "agent": "CO2", "flow_l_s": q, "xyz": None, "aim": "+y",
             "metrics": {"mean_hrr_after_discharge_kw": 1.0, "t_out_after_discharge_s": t, "core_hatch_max_co2": c, "core_hatch_min_o2": o, "core_hatch_max_temp_c": 80}}
            for i, q, t, c, o in (("q40", 40, 36.0, 0.269, 0.1475), ("q80", 80, 12.0, 0.4456, 0.1119), ("q160", 160, 8.4, 0.6729, 0.0656))]
    b = S.best_of(runs)
    assert b["short"] == "q40" and "safest crew air" in b["why"] and "unsafe (CO2 26.9 %, O2 14.8 %)" in b["why"] and b["crew_unsafe"]


def test_every_report_is_kept_and_listed():
    a = S.create(None, "m", RUNS[:1])
    b = S.create(None, "m", RUNS[:2])
    assert S.create(None, "m", RUNS[:1])["id"] == a["id"]   # the same runs replay the saved report
    c = TestClient(sim_routes.make_app())
    ids = [x["id"] for x in c.get("/api/sim/reports").json()["reports"]]
    assert set(ids) == {a["id"], b["id"]}


def test_the_page_and_main_show_the_best_place_and_saved_reports():
    page = (STATIC / "mir_report.html").read_text()
    assert 'id="best"' in page and "Best place found" in page and "Heat release, all runs" in page
    m = (STATIC / "mir_main.js").read_text()
    assert '"/api/sim/reports?limit=8"' in m and "savedReports" in m
    assert '(j.created || 0) >= visitStart' in m and '"sim-visit-start"' in m   # only the runs of this visit go into a report
    assert "repBtn.hidden = !n" in m and "Ask the assistant first" in m and '"sim-ask-first"' in m   # ask first; the report button after a run


def test_the_moon_base_card_opens_main_in_moon_mode():
    start = (STATIC / "start.html").read_text()
    # the card now enters the lunar habitat case (?case=moon, through its fly-in); the Mir page's Moon-atmosphere mode
    # (?env=moon, asserted below) is still there, reached by URL
    assert 'href="/mir/flyin?case=moon&amp;next=%2Fmir%2Fmain%3Fcase%3Dmoon"' in start and "coming later</span></div>\n      </article>\n      <article class=\"card custom\"" not in start
    assert "sessionStorage.removeItem('sim-env')" in start
    m = (STATIC / "mir_main.js").read_text()
    assert 'q === "moon"' in m and "return { env: ENV" in m and "no Moon runs are simulated yet" in m
    assert 'settings.env === "moon"' in (STATIC / "ask_client.js").read_text()
