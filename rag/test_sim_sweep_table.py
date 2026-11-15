"""The recommended sweep table's cell check (mir_sweep.js MirSweep.check), run in node.

    .venv/bin/python -m pytest -q rag/test_sim_sweep_table.py
"""
import json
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
pytestmark = pytest.mark.skipif(not NODE, reason="node not on PATH")


def _checks(cases):
    src = f"""
const vm = require('vm'), fs = require('fs');
const w = {{ btoa: (s) => Buffer.from(s, 'binary').toString('base64') }};
vm.runInNewContext(fs.readFileSync({json.dumps(str(sim_routes.STATIC_DIR / "mir_sweep.js"))}, 'utf8'), {{ window: w, document: {{}}, btoa: w.btoa }});
const m = w.MirSweep;
process.stdout.write(JSON.stringify({{ cols: m.COLUMNS.map((c) => [c.key, c.kind]), out: {json.dumps(cases)}.map(([k, t]) => m.check(k, t)) }}));
"""
    with tempfile.TemporaryDirectory() as tmp:
        js = Path(tmp) / "sweep_check.js"
        js.write_text(src, encoding="utf-8")
        out = subprocess.run([NODE, str(js)], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_cells_take_a_level_or_a_number_in_range_and_say_why_not():
    r = _checks([["ext_agent", "co2"], ["ext_agent", "Xe"], ["ext_flow_l_s", "35"], ["ext_flow_l_s", "500"],
                 ["ext_flow_l_s", "abc"], ["ext_position", "p3"], ["hrr_kw", "40"], ["hrr_kw", "30"], ["burn_s", "short"], ["ext_agent", ""]])
    ok = [c["ok"] for c in r["out"]]
    assert ok == [True, False, True, False, False, True, True, False, True, False]
    assert r["out"][0]["value"] == "CO2" and r["out"][2]["value"] == 35 and r["out"][5]["value"] == "P3" and r["out"][8]["value"] == 90
    assert "not one of" in r["out"][1]["error"] and "outside 0.5" in r["out"][3]["error"]


def test_every_setting_is_one_column_kind_and_on_off_ones_are_toggles():
    cols = dict(_checks([])["cols"])
    assert len(cols) == 9
    assert {k for k, kind in cols.items() if kind == "toggle"} == {"fan_on", "core_hatch", "dm_hatch"}
