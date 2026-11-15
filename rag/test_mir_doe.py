"""DoE results page (/mir/doe): what the served page and its script promise (SA-16).

Run: <venv>/bin/python -m pytest -q rag/test_mir_doe.py
The click behaviour (row select -> 3D view and charts) is checked in the browser (seam 2); the JS
checks here are source guards on the exact expressions, so dropping a key or a call fails them.
"""
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from rag import sim_routes  # noqa: E402

JS = (sim_routes.STATIC_DIR / "mir_doe.js").read_text(encoding="utf-8")
HTML = (sim_routes.STATIC_DIR / "mir_doe.html").read_text(encoding="utf-8")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(tmp_path))
    from fastapi import FastAPI
    app = FastAPI()
    app.include_router(sim_routes.router)
    return TestClient(app)


def test_doe_page_served_with_its_script(client):
    r = client.get("/mir/doe?f=x&sel=y")
    assert r.status_code == 200
    assert '<script src="/static/mir_doe.js"></script>' in r.text


def test_scatter_hover_signs_the_crew_co2_value():
    # a negative excess must read "-0.1 %", not "+-0.1 %"
    assert "%{x:+.1f} % CO" in JS and "+%{x" not in JS


def test_missing_list_says_when_it_is_cut():
    assert "of ${missing} not simulated yet are listed" in JS


def test_missing_count_uses_the_total():
    # the sweep route caps "missing" at MAX_MISSING; the page must count "missing_count"
    assert "const missing = num(data.missing_count) ? data.missing_count : (data.missing || []).length;" in JS
    assert "missing_count" in JS
    assert not re.search(r"missing\.length\s*===?\s*1", JS)


def test_row_select_drives_the_viewer_through_the_bridge():
    # no second postMessage channel: sim_viewer.js owns it
    assert "postMessage" not in JS
    assert "SimViewer.mount(" in JS and "viewer.setScenario(" in JS and "viewer.highlight(" in JS


def _function_body(name):
    m = re.search(r"\n(\s*)function " + name + r"\([^)]*\) \{\n(.*?)\n\1\}\n", JS, re.S)
    assert m, f"function {name} not found"
    return m.group(2)


def test_row_select_redraws_charts():
    # an unconditional statement, not a guarded or commented-out call
    body = _function_body("select")
    assert re.search(r"^\s*drawCharts\(\);\s*$", body, re.M)
    assert re.search(r"^\s*showScenario\(\);\s*$", body, re.M)


def test_chips_open_the_dashboard_with_sweep_setup_and_dataset():
    assert 'u.set("f", fparam); u.set("s", stateS());' in JS
    assert 'if (d) u.set("d", d);' in JS and 'if (selected) u.set("sel", selected);' in JS
    for d in ("psi-69", "psi-26", "saffire"):
        assert f'["{d}",' in JS
    assert "exploreHref: () => dashHref(null)" in JS         # Q&A: every dataset the sweep cites
    assert "q=" not in JS and 'set("q"' not in JS            # the question rides inside s only
    assert "openHref(r.id)" in JS and "run: id" in JS


def test_sim_frame_not_the_site_rail():
    for gone in ('<header class="top"', "rail.js"):
        assert gone not in HTML
    for need in ("sim_shell.js", "sim_viewer.js", "mir_qa.js", "mir_sweep.js", "mir_dashboard.js"):
        assert f'<script src="/static/{need}"></script>' in HTML
    assert "SimShell.mount(" in JS and 'sh.setView("sweep")' in JS


def test_two_charts_and_titles_and_no_explanatory_text():
    ids = set(re.findall(r'id="(doe-ch-[a-z]+)"', JS))
    assert ids == {"doe-ch-hrr", "doe-ch-sc"}
    assert "Fire effect vs crew cost" in JS and "Heat release vs control" in JS
    assert "FLEX limit (context)" in JS
    for gone in ("Read this with care", "What NASA's experiments say", "Up and to the left"):
        assert gone not in HTML and gone not in JS


def test_control_row_shows_its_crew_co2():
    # the control is the reference: its excess is 0, shown, not left blank
    assert 'd.control ? "" : num(d.co2x)' not in JS
    assert re.search(r"d\.control && num\(m\.core_hatch_max_co2\)\) d\.co2x = 0", JS)


def test_viewer_resets_quantity_and_time_for_a_new_run():
    sv = (sim_routes.STATIC_DIR / "sim_viewer.js").read_text(encoding="utf-8")
    assert "defaultQ" in sv and "id !== want.scenario" in sv
    tpl = (sim_routes.MIR / "geometry_v41" / "viewer_template.html").read_text(encoding="utf-8")
    assert "FLOW.id !== name" in tpl and "FLOW.frame = 0" in tpl
    # playback bar is its own element, pinned to the bottom edge in embed mode
    assert 'id="playbar"' in tpl and "html.embed .playbar" in tpl and "bottom: max(12px" in tpl


def test_outcome_badge_is_the_agent_at_the_flame_and_ranks_by_it():
    """D3: badge words from the CO2 agent at the flame, never "put out"; rows best first by that agent, then crew CO2."""
    assert 'reached: "Agent reached flame", partial: "Partial", missed: "Missed"' in JS
    assert "Put out" not in JS and "No effect" not in JS
    assert "const AGENT_REACHED = 0.20, AGENT_PARTIAL = 0.05" in JS
    sort = JS[JS.index("function sortRows()"):JS.index("const posLabel")]
    assert "a.d.atJet" in sort and "a.d.co2x" in sort and sort.index("atJet") < sort.index("co2x")
    assert "No discharge" in JS     # the control row's badge
