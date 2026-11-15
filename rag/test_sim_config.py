"""Shared sim state and run library client for the Main configuration bar, run in node.

    .venv/bin/python -m pytest -q rag/test_sim_config.py
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rag import sim_routes  # noqa: E402

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node not on PATH")
STATIC = sim_routes.STATIC_DIR
MOCK = json.loads(sim_routes.MOCK_INDEX.read_text())


def _node(body, search=""):
    """Run `body` (JS, result printed as JSON) with sim_state.js and sim_library.js loaded as in the page."""
    src = f"""
const vm = require('vm'), fs = require('fs');
const store = {{}};
const ctx = {{ location: {{ search: {json.dumps(search)}, href: 'http://x/mir/main' + {json.dumps(search)}, pathname: '/mir/main', hash: '' }},
  history: {{ replaceState(s, t, u) {{ ctx.location.search = u.slice(u.indexOf('?')); }} }},
  document: {{ documentElement: {{}} }}, localStorage: {{ getItem() {{ return null; }}, setItem() {{}} }},
  sessionStorage: {{ getItem(k) {{ return store[k] || null; }}, setItem(k, v) {{ store[k] = v; }} }},
  URLSearchParams, URL, console, btoa: (s) => Buffer.from(s, 'binary').toString('base64'), atob: (s) => Buffer.from(s, 'base64').toString('binary'),
  escape, unescape, encodeURIComponent, decodeURIComponent,
  fetch: async () => ({{ ok: true, headers: {{ get: () => null }}, json: async () => ({json.dumps(MOCK)}) }}),
  getComputedStyle: () => ({{ getPropertyValue: () => '' }}) }};
ctx.globalThis = ctx; ctx.window = ctx; vm.createContext(ctx);
for (const f of ['sim_state.js', 'sim_library.js']) vm.runInContext(fs.readFileSync({json.dumps(str(STATIC))} + '/' + f, 'utf8'), ctx);
(async () => {{ const S = ctx.SimState, L = ctx.SimLibrary; const out = await (async () => {{ {body} }})(); process.stdout.write(JSON.stringify(out)); }})();
"""
    out = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_defaults_are_the_cached_family():
    d = _node("return S.get().devices")
    assert d == {"fan_on": True, "hrr_kw": 20, "burn_s": 300, "dm_hatch": "open", "ext": None}


def test_query_pins_every_factor_and_p5_carries_ext_defaults():
    q = _node("S.set({devices: {ext: S.extAt('P5')}}); return S.toQuery(S.get())")
    assert q == {"atmosphere": "cabin", "fan_on": True, "hrr_kw": 20, "burn_s": 300, "dm_hatch": "open", "ext_position": "P5",
                 "ext_agent": "CO2", "ext_flow_l_s": 20, "discharge_start_s": 60}


def test_no_extinguisher_query_has_no_ext_detail():
    q = _node("return S.toQuery(S.get())")
    assert q["ext_position"] == "none" and "ext_agent" not in q and q["burn_s"] == 300


def test_settings_round_trip_through_the_url():
    r = _node("""S.set({devices: {fan_on: false, hrr_kw: 40, burn_s: 90, dm_hatch: 'closed',
        ext: S.extAt('P2', {agent: 'N2', flow_l_s: 6, start_s: 90})}});
      const u = ctx.location.search; ctx.location.search = u;
      return {u, d: S.get().devices}""")
    assert r["d"] == {"fan_on": False, "hrr_kw": 40, "burn_s": 90, "dm_hatch": "closed",
                      "ext": {"position": "P2", "agent": "N2", "flow_l_s": 6, "start_s": 90}}
    again = _node("return S.get().devices", search=r["u"])
    assert again == r["d"]


def test_old_url_state_without_new_fields_reads_with_defaults():
    old = _node("return S.encode({devices: {fan_on: false, ext: {position: 'P3', agent: 'CO2', flow_l_s: 20}}})")
    d = _node("return S.get().devices", search="?s=" + old)
    assert d["fan_on"] is False and d["burn_s"] == 300 and d["ext"]["start_s"] == 60


def test_the_eight_cached_runs_match_exactly():
    r = _node("""await L.load(); const out = {};
      for (const run of L.index.runs) out[run.id] = L.cachedRun(S.devicesOf(run.params)).id;
      return out""")
    assert len(r) == 8 and all(k == v for k, v in r.items())


def test_other_settings_are_not_simulated():
    r = _node("""await L.load(); const p5 = S.extAt('P5'), with_ = (o) => Object.assign({fan_on: true, hrr_kw: 20, burn_s: 300, dm_hatch: 'open', ext: p5}, o);
      return {p5: L.cached(with_({})), none: L.cached(with_({ext: null})),
              n2: L.cached(with_({ext: S.extAt('P5', {agent: 'N2'})})), fanoff: L.cached(with_({fan_on: false})),
              kw40: L.cached(with_({hrr_kw: 40})), short: L.cached(with_({burn_s: 90})), hatch: L.cached(with_({dm_hatch: 'closed'})),
              flow: L.cached(with_({ext: S.extAt('P5', {flow_l_s: 60})})), start: L.cached(with_({ext: S.extAt('P5', {start_s: 120})}))}""")
    assert r["p5"] is True and r["none"] is True
    assert not any(v for k, v in r.items() if k not in ("p5", "none"))


def test_cached_is_null_before_the_library_loads():
    assert _node("return L.cached(S.get().devices)") is None


def test_core_hatch_is_kept_only_when_closed_and_round_trips_through_the_url():
    r = _node("""const base = {fan_on: false, hrr_kw: 20, burn_s: 300, dm_hatch: 'open', ext: S.extAt('P5')};
      S.set({devices: Object.assign({core_hatch: 'closed'}, base)}); const closed = S.get().devices, url = S.url('/mir/main');
      S.set({devices: Object.assign({core_hatch: 'open'}, base)}); const open = S.get().devices;
      return {closed: closed.core_hatch, open: 'core_hatch' in open, url, text: S.levelText('core_hatch', 'closed')}""")
    assert r["closed"] == "closed" and r["open"] is False and r["text"] == "Closed"
    back = _node("return S.get().devices", search=r["url"][r["url"].index("?"):])
    assert back["core_hatch"] == "closed"


def test_a_closed_core_hatch_is_not_in_the_library():
    r = _node("""await L.load(); const d = {fan_on: true, hrr_kw: 20, burn_s: 300, dm_hatch: 'open', ext: S.extAt('P5')};
      return {open: L.cached(d), closed: L.cached(Object.assign({core_hatch: 'closed'}, d))}""")
    assert r == {"open": True, "closed": False}


def test_goal_a_agents_have_display_text():
    r = _node("return ['CO2', 'N2', 'He', 'Ar', 'SF6'].map((a) => S.levelText('ext_agent', a))")
    assert r == ["CO₂", "N₂", "He", "Ar", "SF₆"]
