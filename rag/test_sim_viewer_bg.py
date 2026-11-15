"""Viewer bridge (sim_viewer.js): the host page's --viewer-bg reaches the 3D viewer as ?bg=, run in node.

    .venv/bin/python -m pytest -q rag/test_sim_viewer_bg.py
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


def _frame_src(viewer_bg):
    """Mount the bridge on a stub host whose computed --viewer-bg is `viewer_bg`; return the iframe's src."""
    src = f"""
const vm = require('vm'), fs = require('fs');
const made = [];
function node(tag) {{
  const n = {{ tag, style: {{}}, children: [], hidden: false, appendChild(c) {{ this.children.push(c); return c; }},
    insertBefore(c) {{ this.children.push(c); return c; }}, replaceChildren(...c) {{ this.children = c; }} }};
  made.push(n); return n;
}}
const host = node('div');
const ctx = {{ location: {{ origin: 'http://x' }}, console, URLSearchParams,
  document: {{ createElement: node }}, addEventListener() {{}}, removeEventListener() {{}},
  getComputedStyle: (el) => ({{ getPropertyValue: (n) => (el === host && n === '--viewer-bg' ? {json.dumps(viewer_bg)} : '') }}),
  fetch: () => Promise.resolve({{ ok: true, json: () => Promise.resolve({{ built: true }}) }}) }};
ctx.window = ctx; vm.createContext(ctx);
vm.runInContext(fs.readFileSync({json.dumps(str(STATIC))} + '/sim_viewer.js', 'utf8'), ctx);
ctx.SimViewer.mount(host, {{ q: 'temp' }});
setTimeout(() => {{ const f = made.find((n) => n.tag === 'iframe'); process.stdout.write(f ? f.src : ''); }}, 20);
"""
    out = subprocess.run([NODE, "-e", src], check=True, capture_output=True, text=True, timeout=20)
    return out.stdout


def test_light_host_passes_its_viewer_bg():
    src = _frame_src(" #E6EBEE")
    assert src.startswith("/mir/viewer/?")
    assert "embed=1" in src and "bg=E6EBEE" in src


def test_host_without_viewer_bg_keeps_the_viewer_default():
    assert "bg=" not in _frame_src("")


def test_a_non_hex_viewer_bg_is_not_sent():
    assert "bg=" not in _frame_src("red;x")
