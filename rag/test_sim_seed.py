"""First visit to Main (mir_main.js + sim_jobs.js): an empty job list is seeded once with the library's runs, run in node.

    .venv/bin/python -m pytest -q rag/test_sim_seed.py

The page script runs against the real SimState, SimLibrary and SimJobs (fetch answered from an index fixture); the
frame, viewer, config bar and workbench are stubs that record what Main asks them to show.
"""
import copy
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
STATIC = sim_routes.STATIC_DIR
MOCK = json.loads(sim_routes.MOCK_INDEX.read_text())
SAMPLE = json.loads((sim_routes.SAMPLE_BUNDLE / "index.json").read_text())


def _fields(rid):
    return {"meta": "/mir/fields/meta.json", "data": f"/mir/fields/{rid}.bin", "series": f"/mir/fields/{rid}.series.json"}


def _served(index, with_fields=True):
    """The index as /api/sim/library serves it: every run gets field URLs (a real bundle with all field files)."""
    ix = copy.deepcopy(index)
    if with_fields:
        ix["runs"] = [{**r, "fields": _fields(r["id"])} for r in ix["runs"]]
    return ix


def _full():
    """A full 8-run bundle (control + P1..P7), built from the sample's P5 run."""
    p5 = SAMPLE["runs"][0]
    runs = [{**copy.deepcopy(p5), "id": "ext360_control", "label": "Control · no discharge", "group": "control",
             "params": {**copy.deepcopy(p5["params"]), "ext": None}}]
    for i in range(1, 8):
        r = copy.deepcopy(p5)
        r["id"], r["label"] = f"ext360_P{i}", f"P{i} somewhere · CO2 · 20 L/s"
        r["params"]["ext"]["position"] = f"P{i}"
        runs.append(r)
    ix = copy.deepcopy(SAMPLE)
    ix["runs"] = runs
    ix["factors"] = {**ix["factors"], "ext_position": [None] + [f"P{i}" for i in range(1, 8)]}
    return _served(ix)


def _main(index, search="", local=None):
    """Load Main at /mir/main<search> with localStorage `local`; return what it shows once the library has loaded."""
    src = f"""
const vm = require('vm'), fs = require('fs');
const local = {json.dumps(local or {})}, sess = {{}}, bench = [], views = [];
const INDEX = {json.dumps(index)};
function el() {{
  const e = {{ hidden: false, disabled: false, dataset: {{}}, style: {{}}, children: [], classList: {{ add() {{}}, remove() {{}}, toggle() {{}} }},
    setAttribute() {{}}, removeAttribute() {{}}, appendChild(c) {{ return c; }}, insertBefore(c) {{ return c; }}, before() {{}}, after() {{}}, insertAdjacentHTML() {{}},
    querySelector() {{ return el(); }}, querySelectorAll() {{ return []; }}, addEventListener() {{}}, focus() {{}}, closest() {{ return null; }}, innerHTML: '' }};
  e.parentNode = e; return e;
}}
const loc = {{ href: 'http://x/mir/main' + {json.dumps(search)}, search: {json.dumps(search)}, pathname: '/mir/main', hash: '' }};
const json = (o) => ({{ ok: true, status: 200, headers: {{ get: () => null }}, json: async () => o }});
const ctx = {{ location: loc,
  history: {{ state: null, replaceState(s, t, u) {{ const x = new URL(u, 'http://x'); loc.href = x.href; loc.search = x.search; }} }},
  document: {{ body: el(), documentElement: el(), getElementById: () => el(), createElement: () => el(), addEventListener() {{}} }},
  localStorage: {{ getItem(k) {{ return k in local ? local[k] : null; }}, setItem(k, v) {{ local[k] = String(v); }} }},
  sessionStorage: {{ getItem(k) {{ return sess[k] || null; }}, setItem(k, v) {{ sess[k] = v; }} }},
  URLSearchParams, URL, console, setTimeout, clearTimeout, setInterval, clearInterval, performance,
  btoa: (s) => Buffer.from(s, 'binary').toString('base64'), atob: (s) => Buffer.from(s, 'base64').toString('binary'),
  escape, unescape, encodeURIComponent, decodeURIComponent, addEventListener() {{}},
  fetch: async (u) => {{
    if (u === '/api/sim/library') return json(INDEX);
    const m = /^\\/api\\/sim\\/run\\/(.+)$/.exec(u), r = m && INDEX.runs.find((x) => x.id === decodeURIComponent(m[1]));
    return r ? json(r) : {{ ok: false, status: 404, statusText: 'Not Found', headers: {{ get: () => null }}, json: async () => ({{ detail: 'unknown run id' }}) }};
  }},
  getComputedStyle: () => ({{ getPropertyValue: () => '' }}) }};
ctx.globalThis = ctx; ctx.window = ctx; vm.createContext(ctx);
const run = (f) => vm.runInContext(fs.readFileSync({json.dumps(str(STATIC))} + '/' + f, 'utf8'), ctx);
['sim_state.js', 'sim_library.js', 'sim_jobs.js', 'sim_tabs.js'].forEach(run);
Object.assign(ctx.SimJobs, {{
  mountForm: () => ({{ render() {{}}, reset() {{}}, name: () => '', setName() {{}}, input: {{ parentNode: el(), focus() {{}}, addEventListener() {{}}, classList: {{ add() {{}}, remove() {{}} }}, value: '' }} }}),
  mountList: () => ({{ render() {{}}, tick() {{}} }}),
}});
ctx.SimShell = {{ mount: () => ({{ root: el(), centre: el(), list: el(), runBtn: el(), setStatus() {{}}, setView(v) {{ views.push(v); }}, refreshContext() {{}}, setMock() {{}} }}) }};
ctx.SimLayout = {{ mountShell() {{}}, attachSetup() {{}}, attachWorkbench() {{}} }};
ctx.SimViewer = {{ mount: () => ({{ on() {{}}, highlight() {{}}, setScenario() {{}}, setTime() {{}} }}) }};
ctx.SimConfig = {{ mount() {{}} }};
ctx.SimRunCard = {{ notSimulated() {{}} }};
ctx.SimFields = {{ mount: () => ({{ setRun() {{}}, onTime() {{}}, destroy() {{}} }}) }};
ctx.SimWorkbench = {{ mount: (host, o) => {{ bench.push(o.run.id); return {{ destroy() {{}} }}; }} }};
run('mir_main.js');
(async () => {{
  for (let i = 0; i < 20; i++) await new Promise((r) => setTimeout(r, 5));
  const s = ctx.SimState.get(), p = new URLSearchParams(loc.search);
  process.stdout.write(JSON.stringify({{ jobs: ctx.SimJobs.list(), job: p.get('job'), devices: s.devices, run: s.run,
    cached: ctx.SimLibrary.cached(s.devices), bench, views, local }}));
  process.exit(0);
}})();
"""
    # the script carries a whole run index: from a file, since Windows caps a command line at 32 767 characters
    with tempfile.TemporaryDirectory() as tmp:
        js = Path(tmp) / "main_seed.js"
        js.write_text(src, encoding="utf-8")
        out = subprocess.run([NODE, str(js)], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _url_s(devices):
    """The ?s= of a state with these devices (SimState.encode: base64url JSON)."""
    import base64
    return "?s=" + base64.urlsafe_b64encode(json.dumps({"devices": devices}).encode()).decode().rstrip("=")


def test_sample_bundle_first_visit_seeds_p5_and_opens_it():
    out = _main(_served(SAMPLE))
    jobs = out["jobs"]
    assert [(j["name"], j["status"], j["run"]) for j in jobs] == [("(3.30, 1.10, -0.70) m · -x · CO₂ 20", "done", "ext360_P5")]
    assert jobs[0]["devices"]["ext"]["position"] == "P5"
    # the seeded run is open: its id is in the URL and the workbench shows it
    assert out["job"] == jobs[0]["id"] and out["run"] == "ext360_P5"
    assert out["bench"] == ["ext360_P5"] and out["views"][-1] == "run"
    # the default setting (no extinguisher) has no run in the sample: Main starts on the first run with fields
    assert out["devices"]["ext"]["position"] == "P5" and out["cached"] is True


def test_full_bundle_seeds_one_entry_per_run_and_opens_the_first():
    out = _main(_full())
    names = [j["name"] for j in out["jobs"]]
    assert len(names) == 8 and names[0] == "Control" and names[1].startswith("(")   # a point, not a preset id (the stub bundle has one point for all, so a clashing name falls back to the run id)
    assert all(j["status"] == "done" for j in out["jobs"])
    assert [j["run"] for j in out["jobs"]] == ["ext360_control"] + [f"ext360_P{i}" for i in range(1, 8)]
    assert out["job"] == out["jobs"][0]["id"] and out["bench"] == ["ext360_control"]
    # the default setting is cached here, so it stays
    assert out["devices"]["ext"] is None and out["cached"] is True


def test_mock_library_seeds_nothing_and_changes_nothing():
    out = _main(MOCK)
    assert out["jobs"] == [] and out["job"] is None and out["bench"] == []
    assert out["devices"]["ext"] is None
    assert "sim-jobs-seeded" not in out["local"]


def test_seed_happens_once_removed_entries_stay_removed():
    first = _main(_served(SAMPLE))
    jobs = first["jobs"]
    assert len(jobs) == 1
    # seeded entries are ordinary jobs: the second visit keeps a renamed one as it is
    renamed = [{**jobs[0], "name": "mine"}]
    again = _main(_served(SAMPLE), local={**first["local"], "sim-jobs": json.dumps(renamed)})
    assert [j["name"] for j in again["jobs"]] == ["mine"]
    # removed: a reload of a bare /mir/main does not add them back
    gone = _main(_served(SAMPLE), local={**first["local"], "sim-jobs": "[]"})
    assert gone["jobs"] == [] and gone["job"] is None and gone["bench"] == []


def test_existing_jobs_are_left_alone():
    mine = [{"id": "j1", "name": "run-1", "devices": {"fan_on": True, "hrr_kw": 20, "burn_s": 300, "dm_hatch": "open", "ext": None},
             "run": None, "status": "missing", "created": 1}]
    out = _main(_served(SAMPLE), local={"sim-jobs": json.dumps(mine)})
    assert [j["id"] for j in out["jobs"]] == ["j1"] and out["job"] is None and out["bench"] == []


def test_explicit_state_url_is_not_seeded_and_keeps_its_setting():
    none = {"fan_on": True, "hrr_kw": 20, "burn_s": 300, "dm_hatch": "open", "ext": None}
    out = _main(_served(SAMPLE), search=_url_s(none))
    assert out["jobs"] == [] and out["job"] is None and out["bench"] == []
    assert out["devices"]["ext"] is None and out["cached"] is False


def test_job_param_is_not_seeded():
    out = _main(_served(SAMPLE), search="?job=jgone")
    assert out["jobs"] == [] and out["job"] is None and out["devices"]["ext"] is None


def test_question_from_start_still_seeds():
    out = _main(_served(SAMPLE), search="?q=what%20happens")
    assert [j["name"] for j in out["jobs"]] == ["(3.30, 1.10, -0.70) m · -x · CO₂ 20"] and out["bench"] == ["ext360_P5"]
