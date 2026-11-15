"""DoE results page (/mir/doe): what the served page and its script promise (SA-16).

Run: <venv>/bin/python -m pytest -q rag/test_mir_doe.py
The click behaviour (row select -> 3D view and charts) is checked in the browser (seam 2); the JS
checks here are source guards on the exact expressions, so dropping a key or a call fails them.
"""
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from rag import sim_routes  # noqa: E402

JS = (sim_routes.STATIC_DIR / "mir_doe.js").read_text(encoding="utf-8")
HTML = (sim_routes.STATIC_DIR / "mir_doe.html").read_text(encoding="utf-8")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(tmp_path))
    from fastapi import FastAPI
    app = FastAPI()
    app.include_router(sim_routes.router)
    return TestClient(app)


def test_doe_page_served_with_its_script(client):
    r = client.get("/mir/doe?f=x&sel=y")
    assert r.status_code == 200
    assert '<script src="/static/mir_doe.js"></script>' in r.text
    assert client.get("/static/mir_doe.js").status_code in (200, 404)  # static mount lives in server.py


def test_missing_count_uses_the_total():
    # the sweep route caps "missing" at MAX_MISSING; the page must count "missing_count"
    assert "const missing = num(data.missing_count) ? data.missing_count : (data.missing || []).length;" in JS
    assert "${missing} missing`" in JS
    assert not re.search(r"missing\.length\s*===?\s*1", JS)


def test_one_postmessage_target():
    targets = re.findall(r"postMessage\([^,]+,\s*([^)]+)\)", JS)
    assert targets and set(t.strip() for t in targets) == {"location.origin"}
    assert "ev.origin !== location.origin" in JS


def _function_body(name):
    m = re.search(r"\n(\s*)function " + name + r"\([^)]*\) \{\n(.*?)\n\1\}\n", JS, re.S)
    assert m, f"function {name} not found"
    return m.group(2)


def test_row_select_redraws_charts():
    # an unconditional statement, not a guarded or commented-out call
    body = _function_body("select")
    assert re.search(r"^\s*drawCharts\(\);\s*$", body, re.M)
    assert re.search(r"^\s*showScenario\(\);\s*$", body, re.M)


def test_links_to_dashboard_and_main_with_settings():
    # Main gets the settings and question back; Dashboard gets the sweep too, plus the selected row
    assert 'const mainHref = () => link("/mir/main", ["s", "q"]);' in JS
    assert 'const dashHref = () => link("/mir/dashboard", ["f", "s", "q"], { sel: selected });' in JS
    assert "for (const k of keys) if (params.get(k)) u.set(k, params.get(k));" in JS
    assert JS.count("mainHref()") >= 1 and JS.count("dashHref()") >= 2  # head link, and refreshed on select


def test_two_charts_only_and_no_explanatory_text():
    ids = set(re.findall(r'id="(doe-ch-[a-z]+)"', HTML))
    assert ids == {"doe-ch-hrr", "doe-ch-sc"}
    for gone in ("Read this with care", "What NASA's experiments say", "Up and to the left"):
        assert gone not in HTML
    assert '<script src="/static/rail.js" defer></script>' in HTML
