"""Run card outcome badge and crew-side temperature tile (desk decisions D3 and D4), run in node.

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


def _head(run):
    """The run card head HTML of `run`, with sim_state.js and sim_runcard.js loaded as in the page."""
    src = f"""
const vm = require('vm'), fs = require('fs');
const ctx = {{ location: {{ search: '', href: 'http://x/', pathname: '/', hash: '' }}, history: {{ replaceState() {{}} }},
  document: {{ documentElement: {{}} }}, localStorage: {{ getItem() {{ return null; }}, setItem() {{}} }},
  URLSearchParams, console, getComputedStyle: () => ({{ getPropertyValue: () => '' }}) }};
ctx.globalThis = ctx; ctx.window = ctx; vm.createContext(ctx);
for (const f of ['sim_state.js', 'sim_runcard.js']) vm.runInContext(fs.readFileSync({json.dumps(str(STATIC))} + '/' + f, 'utf8'), ctx);
const host = {{}};
ctx.SimRunCard.renderHead(host, {{ run: {json.dumps(run)} }});
process.stdout.write(host.innerHTML);
"""
    out = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return out.stdout


def _run(at, ext=True, **m):
    metrics = dict(m)
    if at is not None:
        metrics["flame_base_max_agent"] = at
    return {"id": "x", "label": "P5 aft bracket", "params": {"ext": {"position": "P5"} if ext else None}, "metrics": metrics}


def _badges(html):
    return re.findall(r'<span class="mir-badge ([^"]*)">([^<]*)</span>', html)


@need_node
@pytest.mark.parametrize("at,cls,label", [(0.358, "reached", "Agent reached flame"), (0.20, "reached", "Agent reached flame"),
                                           (0.199, "partial", "Partial"), (0.05, "partial", "Partial"),
                                           (0.0499, "missed", "Missed"), (0.0, "missed", "Missed")])
def test_run_card_badge_thresholds(at, cls, label):
    assert _badges(_head(_run(at))) == [(cls, label)]


@need_node
def test_run_card_control_and_missing_metric():
    assert _badges(_head(_run(None, ext=False))) == [("none", "No discharge")]
    assert _badges(_head(_run(None))) == []                    # discharge but no metric: no badge
    assert _badges(_head(_run(0.4, outcome="out"))) == [("reached", "Agent reached flame")]   # old vocabulary ignored


@need_node
def test_run_card_crew_side_temperature_tile_and_candle_note():
    h = _head(_run(0.36, module_center_max_temp_c=140.8, core_hatch_max_temp_c=104.7))
    assert "Max T module centre / core hatch" in h and "141 / 105 °C" in h
    assert "Candle O₂ is a tracer" in h
    assert "– / – °C" not in _head(_run(0.36)) and "<div class=\"v\">–</div>" in _head(_run(0.36))
    assert "put out" not in h.lower()
