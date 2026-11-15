"""DoE results page (/mir/doe): what the served page and its script promise (SA-16).

Run: <venv>/bin/python -m pytest -q rag/test_mir_doe.py
The click behaviour (row select -> 3D view and charts) is checked in the browser (seam 2).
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
    assert "missing_count" in JS
    assert not re.search(r"missing\.length\s*===?\s*1", JS)


def test_one_postmessage_target():
    targets = re.findall(r"postMessage\([^,]+,\s*([^)]+)\)", JS)
    assert targets and set(t.strip() for t in targets) == {"location.origin"}
    assert "ev.origin !== location.origin" in JS


def test_row_select_redraws_charts():
    body = JS[JS.index("function select("):]
    body = body[:body.index("\n  }\n")]
    assert "drawCharts()" in body


def test_links_to_dashboard_and_main_with_settings():
    assert "\"/mir/dashboard\"" in JS
    assert "\"/mir/main\"" in JS
    # factors, settings and question carried over
    for p in ('"f"', '"s"', '"q"'):
        assert p in JS


def test_two_charts_only_and_no_explanatory_text():
    ids = set(re.findall(r'id="(doe-ch-[a-z]+)"', HTML))
    assert ids == {"doe-ch-hrr", "doe-ch-sc"}
    for gone in ("Read this with care", "What NASA's experiments say", "Up and to the left"):
        assert gone not in HTML
    assert '<script src="/static/rail.js" defer></script>' in HTML
