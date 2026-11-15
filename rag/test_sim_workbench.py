"""Run result workbench (sim_workbench.js): the chart grid built from a run's series.json, run in node.

    .venv/bin/python -m pytest -q rag/test_sim_workbench.py
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rag import sim_routes  # noqa: E402

NODE = shutil.which("node")
need_node = pytest.mark.skipif(not NODE, reason="node not on PATH")
STATIC = sim_routes.STATIC_DIR


def _series(n=40):
    """A small series document shaped like the bundle's (hrr, devc, mass tables, time in column 0)."""
    t = [i * 10.0 for i in range(n)]
    hrr_cols = ["Time", "HRR", "Q_RADI", "Q_CONV", "Q_COND", "Q_TOTAL", "MLR_AIR", "MLR_CARBON_DIOXIDE"]
    probes = ["module_center", "flame_base"]
    qty = ["temperature", "oxygen", "agent"]
    devc_cols = ["Time"] + [f"{p}_{q}" for p in probes for q in qty]
    devc_units = ["s"] + ["C" if q == "temperature" else "mol/mol" for p in probes for q in qty]
    mass_cols = ["Time", "OXYGEN", "CARBON_DIOXIDE", "LUMPED_X", "Total"]
    row = lambda cols, k: [[x] + [(j + 1) * k * (1 + x / 100) for j in range(len(cols) - 1)] for x in t]
    return {
        "hrr": {"cols": hrr_cols, "units": ["s"] + ["kW"] * 5 + ["kg/s"] * 2, "data": row(hrr_cols, 1)},
        "devc": {"cols": devc_cols, "units": devc_units, "data": row(devc_cols, 0.01)},
        "mass": {"cols": mass_cols, "units": ["s"] + ["kg"] * 4, "data": row(mass_cols, 2)},
    }


def _specs(**o):
    src = f"""
const vm = require('vm'), fs = require('fs');
const ctx = {{ location: {{ search: '', href: 'http://x/', pathname: '/', hash: '' }}, history: {{ replaceState() {{}} }},
  document: {{ documentElement: {{}} }}, localStorage: {{ getItem() {{ return null; }}, setItem() {{}} }},
  URLSearchParams, console, getComputedStyle: () => ({{ getPropertyValue: () => '' }}) }};
ctx.globalThis = ctx; ctx.window = ctx; vm.createContext(ctx);
for (const f of ['sim_state.js', 'sim_runcard.js', 'sim_workbench.js']) vm.runInContext(fs.readFileSync({json.dumps(str(STATIC))} + '/' + f, 'utf8'), ctx);
process.stdout.write(JSON.stringify(ctx.SimWorkbench.chartSpecs({json.dumps(o)})));
"""
    # the script carries a run's series: from a file, since Windows caps a command line at 32 767 characters
    with tempfile.TemporaryDirectory() as tmp:
        js = Path(tmp) / "chart_specs.js"
        js.write_text(src, encoding="utf-8")
        out = subprocess.run([NODE, str(js)], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


RUN = {"id": "ext360_P5", "params": {"ext": {"position": "P5", "start_s": 60, "duration_s": 20}}}
CONTROL = {"id": "ext360_control", "params": {"ext": None}}


def _by_id(specs):
    return {s["id"]: s for s in specs}


@need_node
def test_chart_grid_sections_and_charts():
    S = _series()
    secs = _by_id(_specs(run=RUN, control=CONTROL, series=S, controlSeries=S,
                         others=[{"id": "ext360_P1", "series": S}, {"id": "ext360_P2", "series": S}]))
    assert list(secs) == ["heat", "flows", "probes", "mass"]
    assert [c["title"] for c in secs["heat"]["charts"]] == ["Heat release rate", "Energy budget"]
    assert len(secs["flows"]["charts"]) == 2
    # one probe chart per quantity, one line per probe
    probes = secs["probes"]["charts"]
    assert [c["title"] for c in probes] == ["Temperature", "O₂", "CO₂ agent"]
    assert all(len(c["series"]) == 2 for c in probes)
    assert probes[1]["unit"] == "%"
    # gas mass per species (no lumped species), each against the control
    mass = secs["mass"]["charts"]
    assert [c["title"] for c in mass] == ["Oxygen", "Carbon dioxide", "Total gas"]
    assert all(len(c["series"]) == 2 for c in mass)
    # the discharge band on every chart
    assert all(c["band"] == [60, 80] for s in secs.values() for c in s["charts"])


@need_node
def test_heat_release_run_accent_control_dashed_others_faint():
    S = _series()
    hrr = _by_id(_specs(run=RUN, control=CONTROL, series=S, controlSeries=S,
                        others=[{"id": "ext360_P1", "series": S}, {"id": "ext360_P2", "series": S}]))["heat"]["charts"][0]
    *others, ctrl, run = hrr["series"]
    assert len(others) == 2 and all(o["op"] < 0.5 and not o.get("dash") for o in others)
    assert ctrl.get("dash") and ctrl["color"] != run["color"]
    assert run["color"] == "var(--accent)" and not run.get("dash") and run["w"] > ctrl["w"]


@need_node
def test_control_run_has_no_dashed_twin():
    S = _series()
    secs = _by_id(_specs(run=CONTROL, control=CONTROL, series=S, controlSeries=S, others=[]))
    assert all(not l.get("dash") for s in secs.values() for c in s["charts"] for l in c["series"])
    assert secs["mass"]["title"] == "Gas mass"


@need_node
def test_no_series_gives_no_charts():
    assert _specs(run=RUN, control=CONTROL, series=None) == []


def test_main_mounts_the_workbench_for_a_result():
    html = (STATIC / "mir_main.html").read_text()
    assert "/static/sim_workbench.js" in html and "/static/sim_workbench.css" in html
    assert html.index("sim_fields.js") < html.index("sim_workbench.js") < html.index("mir_main.js")
    js = (STATIC / "mir_main.js").read_text()
    assert re.search(r"SimWorkbench\.mount\(", js)
    assert 'data-t="solve"' in js            # the Solve log tab stays
    assert "SimConfig.mount(centre)" in js   # and the configuration bar
