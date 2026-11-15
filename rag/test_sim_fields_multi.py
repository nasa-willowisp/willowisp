"""Field map with three linked cuts (sim_fields.js, multi mode): view titles, the ortho layout and the linked cursor,
run in node; plus the static checks (the workbench mounts the three views, canvas colours come from tokens).

    .venv/bin/python -m pytest -q rag/test_sim_fields_multi.py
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

# the bundle's three cuts (fields-contract.md), without the solid masks
META = {
    "order": ["z", "y", "x"],
    "planes": {
        "z": {"label": "Through the fire", "shape": [77, 22], "ext": [-4.2, 11.2, -2.2, 2.2], "ax": ["x", "y"]},
        "y": {"label": "Along the axis", "shape": [77, 22], "ext": [-4.2, 11.2, -2.2, 2.2], "ax": ["x", "z"]},
        "x": {"label": "Across the fire", "shape": [22, 22], "ext": [-2.2, 2.2, -2.2, 2.2], "ax": ["y", "z"]},
    },
    "layers": {"z": [-0.8, -0.6], "y": [0, 0.2], "x": [2.6, 2.8]},
    "cell_m": 0.2,
}


def _call(expr):
    src = f"""
const vm = require('vm'), fs = require('fs');
const ctx = {{ console, getComputedStyle: () => ({{ getPropertyValue: () => '' }}) }};
ctx.globalThis = ctx; ctx.window = ctx; vm.createContext(ctx);
vm.runInContext(fs.readFileSync({json.dumps(str(STATIC / 'sim_fields.js'))}, 'utf8'), ctx);
ctx.META = {json.dumps(META)};
process.stdout.write(JSON.stringify(vm.runInContext({json.dumps(expr)}, ctx)));
"""
    out = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@need_node
def test_view_titles_name_the_cut_and_its_position():
    assert _call("['z','y','x'].map((p) => SimFields.viewTitle(META, p))") == [
        "Plan · z −0.7 m", "Side · y 0.1 m", "Section · x 2.7 m"]


@need_node
def test_ortho_layout_plan_over_side_section_beside_side():
    L = _call("SimFields.ortho(META, {W: 540, H: 330})")
    assert L["lay"] in ("below", "side", "corner")
    s = L["s"]
    assert s > 3
    # one scale for every view, so a metre is the same length in all three
    assert L["size"] == {"z": [round(77 * s), round(22 * s)], "y": [round(77 * s), round(22 * s)], "x": [round(22 * s), round(22 * s)]}
    # everything fits in the box
    assert 99 * s + 8 <= 540 and 44 * s + 42 <= 330


@need_node
def test_ortho_layout_puts_the_inspector_beside_when_the_box_is_wide():
    assert _call("SimFields.ortho(META, {W: 1200, H: 330}).lay") == "side"
    assert _call("SimFields.ortho(META, {W: 540, H: 420}).lay") == "below"


@need_node
def test_ortho_layout_uses_the_corner_beside_the_plan_when_height_is_short():
    L = _call("SimFields.ortho(META, {W: 534, H: 313})")
    assert L["lay"] == "corner"
    assert 77 * L["s"] + 8 + 150 <= 534 + 1


@need_node
def test_ortho_layout_one_view_fills_the_box():
    L = _call("SimFields.ortho(META, {W: 540, H: 330, solo: 'x'})")
    assert list(L["size"]) == ["x"]
    assert L["size"]["x"][0] > 200


@need_node
def test_linked_cursor_from_a_plan_cell():
    # cell (col 30, row 5) of the plan (z) view sits at x = -4.2 + 30.5 * 0.2 = 1.9, y = 2.2 - 5.5 * 0.2 = 1.1
    side = _call("SimFields.links(META, {pl: 'z', at: [30, 5]}, 'y')")
    assert side["cross"][0] == pytest.approx(1.9)            # the side view shares x
    assert side["cross"][1] == pytest.approx(-0.7)           # and shows the plan's height as its horizontal line
    sec = _call("SimFields.links(META, {pl: 'z', at: [30, 5]}, 'x')")
    assert sec["cross"] == pytest.approx([1.1, -0.7])
    # no crosshair in the view the cursor is in
    assert _call("SimFields.links(META, {pl: 'z', at: [30, 5]}, 'z').cross") is None


@need_node
def test_other_cuts_show_as_lines():
    planes = _call("SimFields.links(META, null, 'z').planes")
    assert sorted((p["p"], p["axis"], round(p["at"], 2)) for p in planes) == [("x", 0, 2.7), ("y", 1, 0.1)]
    assert _call("SimFields.links(META, null, 'y').cross") is None


def test_workbench_mounts_the_three_views():
    js = (STATIC / "sim_workbench.js").read_text()
    assert re.search(r"SimFields\.mount\([^)]*multi:\s*true", js)
    fields = (STATIC / "sim_fields.js").read_text()
    assert 'aria-label="Cut"' in fields            # the single-view page keeps its Cut dropdown


def test_canvas_colours_come_from_tokens():
    src = (STATIC / "sim_fields.js").read_text()
    code = "\n".join(l.split("//")[0] for l in src.splitlines())
    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\(\d", code)
    css = (STATIC / "sim_workbench.css").read_text()
    for t in ("--sf-on-map", "--sf-map-shade", "--sf-flame", "--sf-bc-candle", "--sf-bc-nozzle"):
        assert t + ":" in css
