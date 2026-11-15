"""Main's run tabs (sim_tabs.js) and draggable dividers (sim_layout.js), run in node.

    .venv/bin/python -m pytest -q rag/test_sim_tabs_layout.py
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
STATIC = sim_routes.STATIC_DIR
needs_node = pytest.mark.skipif(not NODE, reason="node not on PATH")


def _node(body, files=("sim_tabs.js",), store=None):
    """Run `body` (JS; its result is printed as JSON) with the files loaded; localStorage starts as `store`."""
    src = f"""
const vm = require('vm'), fs = require('fs');
const store = {json.dumps(store or {})};
const mkEl = () => {{ const st = {{}}, kids = [], ls = {{}}; const el = {{ style: {{ setProperty(k, v) {{ st[k] = v; }}, removeProperty(k) {{ delete st[k]; }}, _st: st }},
  classList: {{ add() {{}}, remove() {{}}, contains() {{ return false; }} }}, dataset: {{}}, children: kids, setAttribute() {{}},
  addEventListener(t, f) {{ ls[t] = f; }}, appendChild(c) {{ kids.push(c); return c; }}, insertBefore(c) {{ kids.push(c); return c; }},
  querySelector() {{ return null; }}, querySelectorAll() {{ return []; }}, offsetWidth: 1000, clientWidth: 1000,
  getBoundingClientRect() {{ return {{ width: 1000 }}; }}, _ls: ls }}; return el; }};
const ctx = {{ console, JSON, localStorage: {{ getItem(k) {{ return k in store ? store[k] : null; }}, setItem(k, v) {{ store[k] = String(v); }} }},
  document: {{ createElement: mkEl }}, getComputedStyle: () => ({{ columnGap: '12px' }}), Event: class {{ constructor(t) {{ this.type = t; }} }},
  dispatchEvent() {{}}, CSS: {{ escape: (s) => s }} }};
ctx.globalThis = ctx; ctx.window = ctx; vm.createContext(ctx);
for (const f of {json.dumps(list(files))}) vm.runInContext(fs.readFileSync({json.dumps(str(STATIC))} + '/' + f, 'utf8'), ctx);
ctx.mkEl = mkEl; ctx.store = store;
const out = vm.runInContext('(function () {{ ' + {json.dumps(body)} + ' }})()', ctx);
process.stdout.write(JSON.stringify(out));
"""
    r = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@needs_node
def test_single_click_reuses_one_preview_tab():
    out = _node("""
      const t = SimTabs.create({});
      t.preview('a'); const s1 = t.state();
      t.preview('b'); const s2 = t.state();          // replaces a in place
      t.pin('c'); t.preview('d'); const s3 = t.state();
      t.preview('c'); const s4 = t.state();          // already open: only activated, stays kept
      return [s1, s2, s3, s4];""")
    assert out[0] == {"tabs": [{"id": "a", "pinned": False}], "active": "a"}
    assert out[1] == {"tabs": [{"id": "b", "pinned": False}], "active": "b"}
    assert out[2] == {"tabs": [{"id": "d", "pinned": False}, {"id": "c", "pinned": True}], "active": "d"}
    assert out[3]["active"] == "c" and {"id": "c", "pinned": True} in out[3]["tabs"]


@needs_node
def test_double_click_keeps_a_tab():
    out = _node("""
      const t = SimTabs.create({});
      t.preview('a'); t.pin('a');                    // double click on the preview: it stays
      t.preview('b');                                // the next single click opens a new preview beside it
      return t.state();""")
    assert out == {"tabs": [{"id": "a", "pinned": True}, {"id": "b", "pinned": False}], "active": "b"}


@needs_node
def test_move_reorders_tabs_and_keeps_a_moved_preview():
    out = _node("""
      const t = SimTabs.create({});
      t.pin('a'); t.pin('b'); t.preview('c');
      t.move('c', 0); const s1 = t.state();          // the preview goes first and is kept
      t.move('a', 99); const s2 = t.state();         // past the end: last
      t.move('b', -3); const s3 = t.state();         // before the start: first
      return [s1, s2, s3];""")
    assert [x["id"] for x in out[0]["tabs"]] == ["c", "a", "b"] and all(x["pinned"] for x in out[0]["tabs"])
    assert [x["id"] for x in out[1]["tabs"]] == ["c", "b", "a"]
    assert [x["id"] for x in out[2]["tabs"]] == ["b", "c", "a"]


@needs_node
def test_close_activates_a_neighbour_and_main_last():
    out = _node("""
      const t = SimTabs.create({});
      t.pin('a'); t.pin('b'); t.pin('c'); t.activate('b');
      const r = [t.close('b')];                      // right neighbour
      r.push(t.close('c'));                          // no right one: left neighbour
      r.push(t.close('a'));                          // none left: Main
      t.pin('x'); t.pin('y'); t.activate('x');
      r.push(t.close('y'));                          // closing another tab keeps the active one
      return r;""")
    assert out == ["c", "a", None, "x"]


@needs_node
def test_tabs_active_and_views_survive_a_reload():
    out = _node("""
      const a = SimTabs.create({});
      a.pin('j1'); a.preview('j2'); a.setView('j2', {tab: 'solve', time: 42.5});
      a.pin('j3'); a.activate('j2');
      const b = SimTabs.create({});
      return {state: b.state(), view: b.view('j2'), missing: b.view('nope')};""")
    assert out["state"] == {"tabs": [{"id": "j1", "pinned": True}, {"id": "j2", "pinned": False}, {"id": "j3", "pinned": True}], "active": "j2"}
    assert out["view"] == {"tab": "solve", "time": 42.5}
    assert out["missing"] is None


@needs_node
def test_bad_store_is_cleaned_on_load():
    bad = {"sim-tabs": json.dumps({"tabs": [{"id": "a"}, {"id": "a", "pinned": True}, {"id": 5}, {"id": "b"}, None],
                                   "active": "zzz", "views": {"a": {"tab": "result"}, "gone": {"tab": "solve"}}})}
    out = _node("const t = SimTabs.create({}); return t.state();", store=bad)
    # duplicates and bad ids dropped, one preview at most (the last), an unknown active falls back to Main
    assert out == {"tabs": [{"id": "a", "pinned": True}, {"id": "b", "pinned": False}], "active": None}


@needs_node
def test_prune_drops_jobs_that_are_gone():
    out = _node("""
      const live = {a: 1, c: 1};
      const t = SimTabs.create({exists: (id) => !!live[id]});
      t.pin('a'); t.pin('b'); t.pin('c'); t.activate('b');
      t.prune();
      return t.state();""")
    assert out == {"tabs": [{"id": "a", "pinned": True}, {"id": "c", "pinned": True}], "active": None}


@needs_node
def test_saved_sizes_become_css_variables():
    store = {"sim-layout": json.dumps({"chat": 512.4, "wbSplit": 0.4, "wbTop": 0.6, "cfgH": "x"})}
    out = _node("""
      const root = mkEl(), sh = {root, chat: mkEl()};
      SimLayout.mountShell(sh);
      const vars = Object.assign({}, root.style._st);
      SimLayout.reset('chat');
      return {vars, after: Object.assign({}, root.style._st), saved: JSON.parse(store['sim-layout']),
              gutters: root.children.length};""", files=("sim_layout.js",), store=store)
    assert out["vars"] == {"--sim-chat": "512px", "--sw-a": "0.4000fr", "--sw-b": "0.6000fr", "--sw-tg": "0.6000", "--sw-cg": "0.4000"}
    assert "--sim-chat" not in out["after"] and out["after"]["--sw-a"] == "0.4000fr"
    assert out["saved"] == {"wbSplit": 0.4, "wbTop": 0.6}       # the bad cfgH is dropped, chat reset
    assert out["gutters"] == 2                                   # left column | centre, centre | chat


@needs_node
def test_chart_zoom_reads_a_line_between_its_points():
    out = _node("""
      const at = SimChartZoom.at, p = [[0, 0], [10, 20], [20, 20], [30, -10]];
      return [at(p, 0), at(p, 5), at(p, 15), at(p, 25), at(p, 30), at(p, -1), at(p, 31), at([[0, 1]], 0)];""",
                files=("sim_chartzoom.js",))
    assert out == [0, 10, 20, 5, -10, None, None, None]


def test_main_page_loads_tabs_and_layout():
    html = (STATIC / "mir_main.html").read_text(encoding="utf-8")
    scripts = re.findall(r'<script src="/static/([\w.]+)"', html)
    assert scripts.index("sim_tabs.js") < scripts.index("mir_main.js")
    assert scripts.index("sim_layout.js") < scripts.index("mir_main.js")
    css = re.findall(r'href="/static/([\w.]+\.css)"', html)
    assert css[-1] == "sim_layout.css", "sim_layout.css must load last: it overrides the fixed pane sizes"
    js = (STATIC / "mir_main.js").read_text(encoding="utf-8")
    assert "onPin" in js and "SimLayout.attachWorkbench" in js and "SimLayout.attachSetup" in js
    assert "onPin" in (STATIC / "sim_jobs.js").read_text(encoding="utf-8")
