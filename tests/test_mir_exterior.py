"""The station exterior for the 3D view: served as a GLB, from the local scene file or the fly-in page that embeds it."""
import base64

from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag import mir_routes


def _client():
    app = FastAPI()
    app.include_router(mir_routes.router)
    return TestClient(app)


def test_exterior_from_the_flyin_page(tmp_path, monkeypatch):
    glb = b"glTF" + b"\x02\x00\x00\x00" + b"x" * 40
    page = tmp_path / "flyin.html"
    page.write_bytes(b'<html><script id="glb" type="application/octet-stream">' + base64.b64encode(glb) + b"</script></html>")
    monkeypatch.setattr(mir_routes, "_exterior_source", lambda: page)
    r = _client().get("/api/mir/exterior.glb")
    assert r.status_code == 200
    assert r.headers["content-type"] == "model/gltf-binary"
    assert r.content == glb


def test_exterior_missing_is_404(tmp_path, monkeypatch):
    page = tmp_path / "flyin.html"
    page.write_text("<html>no model</html>")
    monkeypatch.setattr(mir_routes, "_exterior_source", lambda: page)
    assert _client().get("/api/mir/exterior.glb").status_code == 404
    monkeypatch.setattr(mir_routes, "_exterior_source", lambda: None)
    assert _client().get("/api/mir/exterior.glb").status_code == 404


def test_exterior_from_the_committed_bundle():
    r = _client().get("/api/mir/exterior.glb")
    if r.status_code == 404:   # a checkout without the bundle's fly-in page
        return
    assert r.content[:4] == b"glTF" and len(r.content) > 1_000_000
