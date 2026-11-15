"""POST /api/mir/check_nozzle (rag/mir_routes.py): a hand-placed nozzle point gets the chat agent's check_nozzle_point.

    .venv/bin/python -m pytest -q tests/test_mir_check_nozzle.py
"""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag import mir_routes


def _client():
    app = FastAPI()
    app.include_router(mir_routes.router)
    return TestClient(app)


def test_open_air_point_resolves_auto_aim_toward_the_flame():
    r = _client().post("/api/mir/check_nozzle", json={"xyz": [3.3, 1.1, -0.7], "aim": "auto"})
    assert r.status_code == 200
    j = r.json()
    assert j["aim"] in ("+x", "-x", "+y", "-y", "+z", "-z")
    assert j["aim"] == j["flame"]["main_axis_to_flame"]
    assert len(j["xyz"]) == 3 and "status" in j


def test_point_outside_the_cabin_is_not_usable_when_the_grid_is_checked():
    j = _client().post("/api/mir/check_nozzle", json={"xyz": [3.0, 9.0, 9.0]}).json()
    if j.get("checked"):
        assert not j["in_air"] and j["status"].startswith("not usable")


def test_bad_input_is_rejected():
    c = _client()
    assert c.post("/api/mir/check_nozzle", json={"xyz": [1, 2]}).status_code == 422
    assert c.post("/api/mir/check_nozzle", json={"xyz": [1, 2, 3], "aim": "up"}).status_code == 422
