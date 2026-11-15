"""FLEX time series read from the FLEX plot PDFs (rag/flex_series.py) and served by /api/psi/flex/series.

    .venv/bin/python -m pytest -q rag/test_flex_series.py
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from rag import flex_series as F, sim_routes  # noqa: E402

needs_pdfs = pytest.mark.skipif(not (F.FLEX_DIR / "FLEX-030_DropHist.pdf").is_file(), reason="the FLEX PDFs are not on this machine")


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setattr(F, "CACHE", tmp_path / "flex_series")


@needs_pdfs
def test_a_drophist_plot_gives_droplet_flame_and_radiometer():
    r = F.read_plot(F.FLEX_DIR / "FLEX-030_DropHist.pdf")
    s = r["series"]
    assert r["d0_mm"] == pytest.approx(3.256) and set(s) == {"d2", "flame", "rad"}
    assert s["d2"][0][1] == pytest.approx(1.0, abs=0.02) and s["d2"][-1][1] < 0.2   # (D/D0)^2 from 1 down
    assert 10 < s["flame"][len(s["flame"]) // 2][1] < 16                               # flame diameter, mm
    assert s["d2"][-1][0] == pytest.approx(2.0 * 3.256 ** 2, rel=0.03)                 # t/D0^2 = 2 at the axis end, in seconds


@needs_pdfs
def test_series_by_test_id_and_nearest_by_agent():
    s = F.series("192F002_20091024")
    assert s["files"] and s["series"]["d2"] and s["series"]["flame"]
    for agent, key in (("CO2", "co2"), ("He", "he")):
        got = F.nearest(agent, 2)
        assert len(got) == 2 and all(g["test"][key] > 0 and g["series"].get("flame") for g in got)
    assert all(not g["test"]["co2"] and not g["test"]["he"] for g in F.nearest("N2", 1))


@needs_pdfs
def test_the_api_serves_a_test_and_refuses_a_bad_id(monkeypatch):
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(sim_routes.SAMPLE_BUNDLE))
    c = TestClient(sim_routes.make_app())
    j = c.get("/api/psi/flex/series/192F002").json()
    assert j["id"] == "192F002" and j["series"]["flame"]
    assert c.get("/api/psi/flex/series/..%2Fx").status_code in (400, 404)


def test_a_test_without_a_plot_has_no_series(monkeypatch):
    monkeypatch.setattr(F, "pdf_index", lambda: {})
    s = F.series("ZZZ999")
    assert s["series"] == {} and "no plot" in s["note"]


def test_fit_needs_three_ticks_on_a_line():
    assert F._fit([(0, 0), (10, 1)]) is None
    a, b = F._fit([(0, 1.0), (50, 0.5), (100, 0.0)])
    assert a == pytest.approx(-0.01) and b == pytest.approx(1.0)
    assert F._fit([(0, 0), (10, 5), (20, 1)]) is None


@needs_pdfs
def test_a_summary_without_a_radiometer_axis_gives_no_radiometer():
    r = F.read_plot(F.FLEX_DIR / "FLEX-203_Summary.pdf")   # N01M101: the fit line over the droplets is blue too
    assert "rad" not in r["series"] and r["series"]["flame"]
