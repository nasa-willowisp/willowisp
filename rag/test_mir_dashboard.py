"""Tests for the Sim + Dashboard page (/mir/dashboard, rag/static/mir_dashboard.html + .js).

    .venv/bin/python -m pytest rag/test_mir_dashboard.py -q

Route tests use FastAPI's TestClient; the page logic (best runs, evidence per run, links) runs in node
when node is on PATH, against the static Lab files in graph/data.
"""
import json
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
    assert '<script src="/static/mir_dashboard.js"></script>' in r.text
    assert "rail.js" not in r.text and '<header class="top"' not in r.text   # sim frame top bar, no site rail
    assert 'id="db-back"' in r.text and "Sim + Dashboard" not in r.text
    assert '/static/ww.css' in r.text and '/static/mir.css' in r.text
    js = c.get("/static/mir_dashboard.js")
    assert js.status_code == 200 and "/graph/data/" in js.text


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


def _row(rid, pos, outcome, knock, agent="CO2", status="done", fan=True):
    ext = None if pos is None else {"position": pos, "agent": agent, "flow_l_s": 20, "start_s": 60, "duration_s": 20}
    return {"id": rid, "status": status,
            "params": {"fan_on": fan, "ext": ext},
            "metrics": {"outcome": outcome, "knockdown_pct": knock,
                        "flame_base_min_o2": 0.096, "flame_base_max_agent": 0.4}}


ROWS = [
    _row("ext_control", None, None, None),
    _row("a", "P1", "relit", 0.5),
    _row("b", "P3", "out", 0.9),
    _row("c", "P4", "out", 0.95),
    _row("d", "P6", "reduced", 0.3),
    _row("e", "P2", "out", 0.99, status="running"),
]


@need_node
def test_best_runs_are_done_extinguisher_runs_best_first():
    ids = _node(f"D.bestRuns({json.dumps(ROWS)}, 3).map(r => r.id)")
    assert ids == ["c", "b", "a"]


@need_node
def test_one_block_per_dataset_best_runs_are_model_rows_in_flex():
    h = _node(f"D.blocksHtml(D.bestRuns({json.dumps(ROWS)}, 3), {{flex, bass, saffire}}, '')")
    assert h.count('class="panel db-block"') == 3          # FLEX, BASS, Saffire: each once
    assert h.count("/lab?d=psi-26#") == 18 and h.count("/lab?d=saffire#I-S1") == 1
    assert h.count('class="run"') == 3                      # the three best runs, on top of the FLEX table
    assert h.index("P4 (model)") < h.index("P3 (model)") < h.index("P1 (model)") < h.index("C04H101_20110817")
    assert "/tower/PSI-69" in h and "/lab?d=psi-69#C04H101_20110817" in h


@need_node
@pytest.mark.parametrize("d,keep,drop", [
    ("psi-69", "/tower/PSI-69", ["/lab?d=psi-26#", "/lab?d=saffire#"]),
    ("psi-26", "/lab?d=psi-26#", ["/tower/PSI-69", "/lab?d=saffire#"]),
    ("saffire", "/lab?d=saffire#", ["/tower/PSI-69", "/lab?d=psi-26#"]),
])
def test_d_shows_only_that_dataset(d, keep, drop):
    h = _node(f"D.blocksHtml(D.bestRuns({json.dumps(ROWS)}, 3), {{flex, bass, saffire}}, '{d}')")
    assert h.count('class="panel db-block"') == 1 and keep in h
    assert not any(x in h for x in drop)


@need_node
def test_no_d_or_unknown_d_shows_all_three():
    for d in ("", "psi-99"):
        h = _node(f"D.blocksHtml([], {{flex, bass, saffire}}, '{d}')")
        assert h.count('class="panel db-block"') == 3


@need_node
def test_block_without_evidence_files_says_so():
    h = _node(f"D.blocksHtml(D.bestRuns({json.dumps(ROWS)}, 1), {{}}, '')")
    assert "FLEX data not available" in h and "BASS data not available" in h and "Saffire data not available" in h


@need_node
def test_no_per_run_tiles():
    h = _node(f"D.blocksHtml(D.bestRuns({json.dumps(ROWS)}, 3), {{flex, bass, saffire}}, '')")
    for gone in ("Knock-down", "Flame O", "mir-kv", "Sweep results"):
        assert gone not in h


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
