"""The Result window (rag/sim_result.py): the saved answer's candidates, their FDS runs and the FLEX tests on one page.

    .venv/bin/python -m pytest -q rag/test_sim_result.py
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from rag import sim_result, sim_routes  # noqa: E402

STATIC = ROOT / "rag" / "static"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(sim_routes.SAMPLE_BUNDLE))   # the committed sample bundle
    return TestClient(sim_routes.make_app())


def test_result_data_has_the_runs_the_candidates_and_flex(client):
    j = client.get("/api/sim/result").json()
    assert j["question"] == "How should I design my fire extinguisher?" and j["summary"]
    assert [c["id"] for c in j["candidates"]] == ["C1", "C2", "C3", "C4"]
    assert [r["short"] for r in j["runs"]] == ["C1", "C2", "C3", "C4", "C1 mod", "P5 ref"] and j["missing"] == []
    for r in j["runs"]:
        assert r["hrr"] and r["metrics"]["flame_base_max_agent"] is not None and r["agent"] in ("CO2", "N2", "He")
    assert len(j["flex"]) > 200 and all(len(p) == 5 for p in j["flex"])
    assert {s["acr"] for s in j["studies"]} >= {"BASS", "FLEX"} and j["sources"]
    assert isinstance(j["flex_series"], list)   # FLEX histories when the PDFs are on the machine (rag/test_flex_series.py)


def test_a_run_the_library_lacks_is_listed_as_missing(client, monkeypatch):
    monkeypatch.setattr(sim_result, "RUNS", sim_result.RUNS + (("ext360_nope", "X"),))
    j = client.get("/api/sim/result").json()
    assert j["missing"] == ["ext360_nope"] and "X" not in [r["short"] for r in j["runs"]]


def test_the_page_is_served_and_draws_both_kinds_of_data(client):
    r = client.get("/mir/result")
    assert r.status_code == 200 and "/api/sim/result" in r.text
    assert 'id="ts"' in r.text and "/api/psi/flex/series" in r.text
    assert 'id="mix"' in r.text and "FLEX" in r.text and "FDS runs" in r.text and 'id="reading"' in r.text


def test_main_opens_the_result_as_a_tab():
    m = (STATIC / "mir_main.js").read_text()
    assert 'RESULT = "page:result", RESULT_SRC = "/mir/result"' in m and "◆ Result" in m
    assert "id === RESULT ? RESULT_SRC" in m   # framed in the Lab tabs' host
