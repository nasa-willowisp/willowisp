"""Run card head: setup fields, result tiles, no outcome badge (run in node).

    .venv/bin/python -m pytest -q rag/test_sim_runcard_badge.py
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

from rag import sim_routes  # noqa: E402

NODE = shutil.which("node")
need_node = pytest.mark.skipif(not NODE, reason="node not on PATH")
STATIC = sim_routes.STATIC_DIR


def _head(run, **opts):
    """The run card head HTML of `run`, with sim_state.js and sim_runcard.js loaded as in the page."""
    src = f"""
const vm = require('vm'), fs = require('fs');
const ctx = {{ location: {{ search: '', href: 'http://x/', pathname: '/', hash: '' }}, history: {{ replaceState() {{}} }},
  document: {{ documentElement: {{}} }}, localStorage: {{ getItem() {{ return null; }}, setItem() {{}} }},
  URLSearchParams, console, getComputedStyle: () => ({{ getPropertyValue: () => '' }}) }};
ctx.globalThis = ctx; ctx.window = ctx; vm.createContext(ctx);
for (const f of ['sim_state.js', 'sim_runcard.js']) vm.runInContext(fs.readFileSync({json.dumps(str(STATIC))} + '/' + f, 'utf8'), ctx);
const host = {{}};
ctx.SimRunCard.renderHead(host, {{ run: {json.dumps(run)}, ...{json.dumps(opts)} }});
process.stdout.write(host.innerHTML);
"""
    out = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return out.stdout


def _run(at=None, ext=True, **m):
    metrics = dict(m)
    if at is not None:
        metrics["flame_base_max_agent"] = at
    e = {"position": "P5", "agent": "CO2", "flow_l_s": 20, "start_s": 30, "xyz": [3.3, 1.1, -0.7], "aim": "-x"}
    return {"id": "x", "label": "P5 aft bracket", "params": {"fan_on": True, "hrr_kw": 20, "ext": e if ext else None}, "metrics": metrics}


def _fields(html):
    return dict(re.findall(r'<span class="k">([^<]*)</span><span class="v">([^<]*)</span>', html))


def _tiles(html):
    return {k: (v, s) for k, v, s in re.findall(r'<div class="k">([^<]*)</div><div class="v">([^<]*)</div>(?:<div class="s">([^<]*)</div>)?', html)}


@need_node
def test_run_card_has_no_outcome_badges():
    for r in (_run(0.358), _run(0.1), _run(0.0), _run(None, ext=False)):
        h = _head(r)
        assert "mir-badge" not in h and "Agent reached flame" not in h and "Partial" not in h and "Missed" not in h
    assert 'mir-badge mock">Synthetic data' in _head(_run(0.3), mock=True)


@need_node
def test_run_card_setup_fields():
    f = _fields(_head(_run(0.3), name="Run 1"))
    assert f["Experiment name"] == "Run 1"
    assert f["Extinguisher position"] == "(3.30, 1.10, \u22120.70) m, aim \u2212x"
    assert (f["Agent"], f["Flow"], f["Discharge start"], f["Fan"], f["Core hatch"]) == ("CO\u2082", "20 L/s", "30 s", "on", "open")
    assert "Soyuz hatch" not in f                       # no baseline given: only differing fields are listed, none known
    none = _fields(_head(_run(None, ext=False)))
    assert none["Extinguisher position"] == "none" and none["Agent"] == "none"
    p = _run(0.3); p["params"].update(core_hatch="closed", fan_on=False)
    g = _fields(_head(p, point=[1, 2, 3]))
    assert (g["Fan"], g["Core hatch"], g["Extinguisher position"][:15]) == ("off", "closed", "(1.00, 2.00, 3.")


@need_node
def test_run_card_differs_from_baseline_only():
    base = {"id": "c", "params": {"fan_on": True, "hrr_kw": 20, "dm_hatch": "open", "ext": None}, "metrics": {}}
    r = _run(0.3); r["params"].update(hrr_kw=40, dm_hatch="open")
    f = _fields(_head(r, control=base))
    assert f["Heat release"] == "40 kW" and "Soyuz hatch" not in f


@need_node
def test_run_card_results_with_units():
    base = {"id": "c", "params": {}, "metrics": {}, "series": {"hrr": [[0, 30], [30, 20], [60, 19.8]]}}
    h = _head(_run(0.36, hrr_after=12.3, crew_co2=0.0194, crew_min_o2=0.1865, agent_kg=0.723, jet_speed_at_flame_cm_s=450, t_out=41,
                   module_center_max_temp_c=140.8, core_hatch_max_temp_c=104.7), control=base)
    t = _tiles(h)
    assert t["Mean heat release after discharge"] == ("12.3 kW", "vs 19.9 kW baseline, \u221238 %")
    assert t["Crew CO\u2082 (peak)"][0] == "1.94 %" and t["Crew O\u2082 (min)"][0] == "18.6 %"
    assert t["Agent mass"][0] == "0.72 kg" and t["Jet speed at the flame"][0] == "4.5 m/s" and t["Time to extinguish"][0] == "41 s"
    assert t["Max T module centre / core hatch"][0] == "141 / 105 \u00b0C"
    assert "Candle O\u2082 is a tracer" in h


@need_node
def test_run_card_missing_metrics_show_dash():
    t = _tiles(_head(_run(None)))
    assert t["Agent mass"][0] == "\u2013" and t["Jet speed at the flame"][0] == "\u2013" and t["Mean heat release after discharge"][0] == "\u2013"
