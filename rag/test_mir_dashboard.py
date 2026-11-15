"""Tests for the Sim + Dashboard page (/mir/dashboard, rag/static/mir_dashboard.html + .js).

    .venv/bin/python -m pytest rag/test_mir_dashboard.py -q

Route tests use FastAPI's TestClient; the page logic (best runs, evidence per run, links) runs in node
when node is on PATH, against the static Lab files in graph/data.
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi import FastAPI  # noqa: E402
from fastapi.responses import Response  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from rag import sim_routes  # noqa: E402

JS = sim_routes.STATIC_DIR / "mir_dashboard.js"
HTML = sim_routes.STATIC_DIR / "mir_dashboard.html"
NODE = shutil.which("node")
need_node = pytest.mark.skipif(not NODE, reason="node not on PATH")


# ------------------------------------------------------------------ route and page

def test_dashboard_route_serves_the_page():
    c = TestClient(sim_routes.make_app())
    r = c.get("/mir/dashboard")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert '<script src="/static/mir_dashboard.js"></script>' in r.text and '<script src="/static/sim_shell.js"></script>' in r.text
    assert "rail.js" not in r.text and '<header class="top"' not in r.text   # sim frame top bar, no site rail
    assert 'data-page="dashboard"' in r.text and "Sim + Dashboard" not in r.text
    assert '/static/ww.css' in r.text and '/static/mir.css' in r.text
    js = c.get("/static/mir_dashboard.js")
    assert js.status_code == 200 and "/graph/data/" in js.text


def test_dashboard_with_no_params_returns_the_page_not_an_error():
    c = TestClient(sim_routes.make_app())
    r = c.get("/mir/dashboard")           # no f, s or d: the page falls back to the default sweep
    assert r.status_code == 200
    assert "not valid" not in r.text and "not valid" not in c.get("/static/mir_dashboard.js").text
    assert c.get("/mir/dashboard?f=%21%21bad").status_code == 200   # an unreadable sweep link still returns the page


def test_every_asset_the_page_requests_is_served_and_no_favicon_404():
    c = TestClient(sim_routes.make_app())
    html = c.get("/mir/dashboard").text
    srcs = re.findall(r'(?:src|href)="(/[^"]+)"', html)
    assert "/static/sim_shell.js" in srcs and "/graph/datasets.js" in srcs
    for u in srcs:
        assert c.get(u).status_code == 200, u
    assert c.get("/favicon.ico").status_code in (200, 204)


def test_standalone_server_serves_the_evidence_and_its_lab_and_tower_links():
    c = TestClient(sim_routes.make_app())
    for k in ("psi-69", "psi-26", "saffire"):
        r = c.get(f"/graph/data/{k}.json")
        assert r.status_code == 200 and r.json()["tests"], k
    lab = c.get("/lab?d=psi-69")
    assert lab.status_code == 200 and lab.headers["content-type"].startswith("text/html")
    assert '/graph/graph.js' in lab.text
    assert c.get("/graph/graph.js").status_code == 200
    tower = c.get("/tower/PSI-69")
    assert tower.status_code == 200 and tower.headers["content-type"].startswith("text/html")
    assert c.get("/tower/PSI-9999").status_code == 404
    assert c.get("/graph/..%2Frag%2Fconfig.py").status_code == 404


def test_dashboard_goes_through_page_helper():
    calls = []

    def page(name):
        calls.append(name)
        return Response(f"stamped {name}", media_type="text/html; charset=utf-8")

    app = FastAPI()
    sim_routes.mount(app, page=page)
    r = TestClient(app).get("/mir/dashboard")
    assert r.status_code == 200 and calls == ["mir_dashboard.html"]


# ------------------------------------------------------------------ page logic (node)

def _node(expr: str):
    """Evaluate expr with D = the dashboard module and the three static evidence files loaded."""
    src = f"""
const D = require({json.dumps(str(JS))});
const fs = require('fs');
const load = (k) => JSON.parse(fs.readFileSync({json.dumps(str(ROOT / 'graph' / 'data'))} + '/' + k + '.json', 'utf8'));
const flex = load('psi-69'), bass = load('psi-26'), saffire = load('saffire');
process.stdout.write(JSON.stringify({expr}));
"""
    out = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _row(rid, pos, at, status="done", fan=True, co2=0.05, **extra):
    """at = peak CO2 agent at the flame (flame_base probe); None = the metric is missing."""
    ext = None if pos is None else {"position": pos, "agent": "CO2", "flow_l_s": 20, "start_s": 60, "duration_s": 20}
    m = {"crew_co2_excess": co2, "flame_base_min_o2": 0.096}
    if at is not None:
        m["flame_base_max_agent"] = at
    return {"id": rid, "label": f"{pos} spot", "status": status, "params": {"fan_on": fan, "ext": ext},
            "metrics": {**m, **extra}}


ROWS = [
    _row("ext_control", None, None),
    _row("a", "P1", 0.10),
    _row("b", "P3", 0.12),
    _row("c", "P4", 0.28),
    _row("d", "P6", 0.0),
    _row("e", "P2", 0.40, status="running"),
    _row("f", "P5", 0.30),
    _row("g", "P7", 0.02),
    _row("h", "P2", 0.30, co2=0.02),
]


def _html(d="", sel=None, rows=ROWS, ev="{flex, bass, saffire}", combos="[]"):
    return _node(f"D.rowsHtml({json.dumps(rows)}, {ev}, '{d}', {json.dumps(sel)}, {combos})")


@need_node
def test_runs_rank_best_first_then_not_done_then_the_control_last():
    ids = _node(f"D.rankRuns({json.dumps(ROWS)}).map(r => r.id)")
    # agent at the flame, then least crew CO2
    assert ids == ["h", "f", "c", "b", "a", "g", "d", "e", "ext_control"]


@need_node
def test_default_factors_are_none_plus_p1_to_p7_at_the_fixed_settings():
    f = _node("D.defaultFactors()")
    assert f["ext_position"] == ["none"] + [f"P{i}" for i in range(1, 8)]
    assert f["ext_agent"] == ["CO2"] and f["ext_flow_l_s"] == [20] and f["fan_on"] == [True]
    assert f["hrr_kw"] == [20] and f["discharge_start_s"] == [60] and f["atmosphere"] == ["cabin"]


@need_node
def test_each_run_sits_beside_its_evidence_with_links():
    h = _html()
    assert h.count('class="db-run') == 9 and h.count('class="rk">1<') == 1
    assert h.index('id="run-c"') < h.index('id="run-b"') < h.index('id="run-a"')    # best first (28, 12, 10 %)
    assert h.count("/lab?d=saffire#I-S1") == 7                      # every extinguisher run shows the fan tests (7 done runs)
    assert "/tower/PSI-69" in h and "/lab?d=psi-69#C04H101_20110817" in h and "/lab?d=psi-26#" in h
    assert 'class="db-run ctl"' in h and "reference run, no extinguisher" in h


@need_node
def test_bass_only_beside_jet_style_nozzle_spots():
    for rid, pos in [("b", "P3"), ("c", "P4"), ("f", "P5")]:
        card = _html(rows=[r for r in ROWS if r["id"] == rid])
        assert card.count("/lab?d=psi-26#") == 18, pos
    for rid in ("a", "d", "g"):                                      # P1, P6, P7
        assert "/lab?d=psi-26#" not in _html(rows=[r for r in ROWS if r["id"] == rid])


@need_node
def test_flex_limit_is_drawn_as_a_line_against_the_runs_agent_at_the_flame():
    card = _html(rows=[r for r in ROWS if r["id"] == "f"])          # P5, 30 % agent at the flame
    assert card.count('<line ') == 2 and 'class="bar"' in card  # a dashed line per fuel and the run's bar
    assert "heptane 20 %" in card and "methanol 36 %" in card and "30.0 %" in card


@need_node
@pytest.mark.parametrize("d,keep,drop", [
    ("psi-69", "/lab?d=psi-69#", ["/lab?d=psi-26#", "/lab?d=saffire#"]),
    ("psi-26", "/lab?d=psi-26#", ["/lab?d=psi-69#", "/lab?d=saffire#"]),
    ("saffire", "/lab?d=saffire#", ["/lab?d=psi-69#", "/lab?d=psi-26#"]),
])
def test_d_shows_only_that_evidence(d, keep, drop):
    h = _html(d)
    assert keep in h and not any(x in h for x in drop)


@need_node
def test_selected_run_is_highlighted_and_unknown_d_shows_everything():
    assert 'class="db-run sel" id="run-b"' in _html(sel="b")
    h = _html("psi-99")
    assert "/lab?d=psi-69#" in h and "/lab?d=psi-26#" in h and "/lab?d=saffire#" in h


@need_node
def test_negative_crew_co2_excess_is_not_shown_with_a_plus():
    h = _html(rows=[_row("n", "P1", 0.4, co2=-0.0014)])
    assert "-0.1 %" in h and "+-0.1" not in h
    assert "+5.0 %" in _html(rows=[_row("p", "P1", 0.4, co2=0.05)])


@need_node
def test_missing_combinations_and_runs_not_done_say_not_simulated_yet():
    h = _html(combos='[{ext_position: "P2"}]')
    assert h.count("not simulated yet") == 2                         # run "e" (running) and the missing combo


@need_node
def test_missing_evidence_files_say_so_instead_of_failing():
    h = _html(rows=[r for r in ROWS if r["id"] == "b"], ev="{}")
    assert "FLEX data not available" in h and "BASS data not available" in h and "Saffire data not available" in h


@need_node
def test_flex_limit_is_the_agent_value_of_the_lowest_o2_test():
    got = _node("[D.flexLimit('CO2', flex), D.flexLimit('N2', flex), D.flexLimit('He', flex), D.flexLimit('CO2', null)]")
    tests = _node("D.flexTests('CO2', flex)")
    low = min((t for t in tests if t["o2"] is not None and t["agent"] is not None), key=lambda t: t["o2"])
    assert got[0] == low["agent"]
    assert got[1] is None and got[3] is None


@need_node
@pytest.mark.parametrize("agent", ["CO2", "N2", "He"])
def test_flex_tests_for_each_agent_exist_in_lab_data(agent):
    rows = _node(f"D.flexTests('{agent}', flex)")
    assert len(rows) >= 2
    assert {r["fuel"] for r in rows} == {"heptane", "methanol"}
    for r in rows:
        assert r["href"] == "/lab?d=psi-69#" + r["id"]
        assert r["o2"] is not None


@need_node
def test_bass_jet_tests_are_the_18_n2_burns():
    rows = _node("D.bassJetTests(bass)")
    assert len(rows) == 18
    counts = {k: sum(r["result"] == k for r in rows) for k in ("out", "partial", "not")}
    assert counts == {"out": 2, "partial": 6, "not": 10}
    assert all(r["href"].startswith("/lab?d=psi-26#") for r in rows)


@need_node
def test_saffire_fan_tests_exist_in_lab_data():
    rows = _node("D.saffireTests(saffire)")
    ids = [r["id"] for r in rows]
    assert {"I-S1", "III-S2", "II-2-8", "II-2-9"} <= set(ids)
    assert all(r["href"] == "/lab?d=saffire#" + r["id"] for r in rows)
    assert sum(r["fan"] for r in rows) == 4


@need_node
def test_links_keep_the_sweep_setup_and_selection_only():
    got = _node("[D.doeHref('?f=eyJ4IjpbMV19&s=SET&sel=b&d=psi-69&q=old&env=moon'), D.doeHref('?f=F&s=SET&sel=b', 'c'), "
                "D.TOWER.flex, D.towerFor('PSI-26')]")
    assert got[0] == "/mir/doe?f=eyJ4IjpbMV19&s=SET&sel=b"
    assert got[1] == "/mir/doe?f=F&s=SET&sel=c"
    assert got[2] == "/tower/PSI-69" and got[3] is None


@need_node
@pytest.mark.parametrize("at,label", [(0.358, "Agent reached flame"), (0.20, "Agent reached flame"), (0.199, "Partial"),
                                       (0.05, "Partial"), (0.0499, "Missed"), (0.0, "Missed")])
def test_outcome_badge_thresholds(at, label):
    assert _node(f"D.outcomeOf({json.dumps(_row('x', 'P5', at))})") == {"Agent reached flame": "reached", "Partial": "partial", "Missed": "missed"}[label]
    card = _html(rows=[_row("x", "P5", at)])
    badges = re.findall(r'<span class="mir-badge [^"]*">([^<]*)</span>', card)
    assert badges == [label]                                          # one badge, never "put out"


@need_node
def test_outcome_badge_control_and_missing_metric():
    assert _node(f"D.outcomeOf({json.dumps(_row('x', 'P5', None))})") is None
    assert '<span class="mir-badge ' not in _html(rows=[_row("x", "P5", None)])       # no metric, no badge
    ctl = _html(rows=[_row("ext_control", None, None)])
    assert ">No discharge</span>" in ctl
    # an outcome from the library wins over nothing, an old-vocabulary one is ignored in favour of the agent
    assert _node(f"D.outcomeOf({json.dumps(_row('x', 'P5', 0.4, outcome='missed'))})") == "missed"
    assert _node(f"D.outcomeOf({json.dumps(_row('x', 'P5', 0.4, outcome='out'))})") == "reached"
