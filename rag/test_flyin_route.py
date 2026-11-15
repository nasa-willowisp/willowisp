"""Tests for /mir/flyin: the station fly-in page, or a redirect to Main when it is not configured.

    .venv/bin/python -m pytest rag/test_flyin_route.py -q
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from rag import sim_routes  # noqa: E402

PAGE = "<!doctype html><title>flyin</title>"


@pytest.fixture
def env(tmp_path, monkeypatch):
    """No fly-in anywhere: no setting, default path absent, bundle without flyin.html."""
    monkeypatch.delenv("WILLOWISP_FLYIN", raising=False)
    monkeypatch.setenv("WILLOWISP_SIM_DIR", str(tmp_path / "no_bundle"))
    monkeypatch.setattr(sim_routes, "DEFAULT_FLYIN", tmp_path / "no_default" / "flyin.html")
    return tmp_path, monkeypatch


def _client():
    return TestClient(sim_routes.make_app())


def test_setting_serves_page(env):
    tmp, mp = env
    f = tmp / "outside_git" / "mir_fire_flyin.html"
    f.parent.mkdir()
    f.write_text(PAGE)
    mp.setenv("WILLOWISP_FLYIN", str(f))
    r = _client().get("/mir/flyin?next=/mir/main", follow_redirects=False)
    assert r.status_code == 200 and "flyin" in r.text
    assert r.headers["content-type"].startswith("text/html")
    assert r.headers["cache-control"] == "no-cache"


def test_default_path_serves_page(env):
    tmp, mp = env
    sim_routes.DEFAULT_FLYIN.parent.mkdir()
    sim_routes.DEFAULT_FLYIN.write_text(PAGE)
    r = _client().get("/mir/flyin", follow_redirects=False)
    assert r.status_code == 200 and "flyin" in r.text


def test_bundle_copy_serves_page(env):
    tmp, mp = env
    (tmp / "no_bundle").mkdir()
    (tmp / "no_bundle" / "flyin.html").write_text(PAGE)
    r = _client().get("/mir/flyin", follow_redirects=False)
    assert r.status_code == 200 and "flyin" in r.text


def test_no_file_redirects_to_main(env):
    r = _client().get("/mir/flyin", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mir/main"


def test_setting_to_missing_file_redirects_to_main(env):
    tmp, mp = env
    sim_routes.DEFAULT_FLYIN.parent.mkdir()
    sim_routes.DEFAULT_FLYIN.write_text(PAGE)   # ignored: the setting wins
    mp.setenv("WILLOWISP_FLYIN", str(tmp / "missing.html"))
    r = _client().get("/mir/flyin?next=/mir/main", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mir/main"


def test_no_file_keeps_settings_in_next(env):
    r = _client().get("/mir/flyin", params={"next": "/mir/main?s=eyJhIjoxfQ"}, follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mir/main?s=eyJhIjoxfQ"


@pytest.mark.parametrize("nxt", ["https://evil.example/", "//evil.example/x", "/\\evil.example",
                                 "/\t/evil.example", "javascript:alert(1)", "mir/main", ""])
def test_no_file_rejects_offsite_next(env, nxt):
    r = _client().get("/mir/flyin", params={"next": nxt}, follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mir/main"


def test_start_card_goes_to_flyin():
    html = (ROOT / "rag" / "static" / "start.html").read_text()   # the start screen at / (the question page moved to /ask)
    assert 'id="enter" href="/mir/flyin"' in html
    assert 'href="/simulation"' not in html


def test_mir_goes_to_the_sim_main():
    """/mir (rag/mir_routes.py, mounted by the full server) sends visitors to the simulation team's Main."""
    from fastapi import FastAPI
    from rag import mir_routes
    app = FastAPI()
    app.include_router(mir_routes.router)
    c = TestClient(app)
    r = c.get("/mir?q=how%20to", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mir/main?q=how%20to"
    assert c.get("/mir", follow_redirects=False).headers["location"] == "/mir/main"


def test_flyin_fallback_carries_the_question_to_main(env):
    r = _client().get("/mir/flyin?autoplay=1&clean=1&next=%2Fmir%2Fmain%3Fq%3Dhow%2520to", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mir/main?q=how%20to"


def test_tile_url_with_autoplay_serves_or_falls_back(env):
    tmp, mp = env
    url = "/mir/flyin?autoplay=1&clean=1&next=/mir/main"
    r = _client().get(url, follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mir/main"
    f = tmp / "mir_fire_flyin.html"
    f.write_text(PAGE)
    mp.setenv("WILLOWISP_FLYIN", str(f))
    r = _client().get(url, follow_redirects=False)
    assert r.status_code == 200 and "flyin" in r.text


def test_flyin_fallback_carries_q_beside_next(env):
    r = _client().get("/mir/flyin?autoplay=1&clean=1&next=/mir/main&q=fire%20in%20Kvant", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mir/main?q=fire%20in%20Kvant"


def test_flyin_q_beside_next_joins_existing_query(env):
    r = _client().get("/mir/flyin", params={"next": "/mir/main?s=abc", "q": "a&b"}, follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mir/main?s=abc&q=a%26b"


def test_flyin_q_inside_next_wins_over_q_beside_it(env):
    r = _client().get("/mir/flyin", params={"next": "/mir/main?q=one", "q": "two"}, follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mir/main?q=one"


def test_flyin_page_gets_q_inside_next(env):
    tmp, mp = env
    f = tmp / "mir_fire_flyin.html"
    f.write_text(PAGE)
    mp.setenv("WILLOWISP_FLYIN", str(f))
    r = _client().get("/mir/flyin?autoplay=1&clean=1&next=/mir/main&q=fire", follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"] == "/mir/flyin?autoplay=1&clean=1&next=%2Fmir%2Fmain%3Fq%3Dfire"


def test_flyin_empty_q_is_ignored(env):
    r = _client().get("/mir/flyin?next=/mir/main&q=%20", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mir/main"


def test_empty_setting_turns_the_flyin_off(env):
    tmp, mp = env
    f = tmp / "default.html"
    f.write_text(PAGE)
    mp.setattr(sim_routes, "DEFAULT_FLYIN", f)
    assert _client().get("/mir/flyin?next=/mir/main", follow_redirects=False).status_code == 200
    mp.setenv("WILLOWISP_FLYIN", "")
    r = _client().get("/mir/flyin?next=/mir/main", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/mir/main"


def test_sim_pages_keep_a_clean_address_bar():
    """SimState reads a link's ?s= / ?q= once and drops them; the setup lives in sessionStorage, not the URL."""
    src = (ROOT / "rag" / "static" / "sim_state.js").read_text()
    assert 'u.searchParams.set("s"' not in src and 'u.searchParams.delete("s")' in src and '"sim-state"' in src


def test_embedded_viewer_hides_presets_and_draws_the_agents_candidates():
    tpl = (ROOT / "simulation" / "mir" / "geometry_v41" / "viewer_template.html").read_text()
    assert "if (EMBED && new URLSearchParams(location.search).get('presets') !== '1') extMarks.visible = false;" in tpl
    assert "'mir:setCandidates'" in tpl and "mir:pickCandidate" in tpl
    bridge = (ROOT / "rag" / "static" / "sim_viewer.js").read_text()
    assert "setCandidates(list, active)" in bridge and '"mir:pickCandidate": "pickCandidate"' in bridge
    ga = (ROOT / "rag" / "static" / "mir_goal_a.js").read_text()
    assert "onCards" in ga and "applyId" in ga
    main = (ROOT / "rag" / "static" / "mir_main.js").read_text()
    assert "window.MirGoalA.onCards(() => viewer.setCandidates(null))" in main and "viewer.setCandidates(one.length ? one : null, id)" in main
    from rag import goal_a
    assert goal_a.propose_tool()["input_schema"]["properties"]["cards"]["maxItems"] == 6


def test_chat_starts_empty_and_searches_psi():
    qa = (ROOT / "rag" / "static" / "mir_qa.js").read_text()
    assert "sessionStorage.removeItem(key);" in qa and "saved = [];" in qa and "Searching PSI datasets…" in qa
    cfg = (ROOT / "rag" / "static" / "sim_config.js").read_text()
    # no P1-P7 chips: "none" or "on" (the real point, else the last one, else the default point), and Place in 3D
    assert 'return [null, onKey(SimState.get().devices) || "pt"];' in cfg and "ptLine(" in cfg and "Place in 3D" in cfg


# ------------------------------------------------------------------ the model as its own cached file

def _page_with_glb(marked: bool) -> str:
    import base64
    glb = base64.b64encode(b"glTF" + bytes(range(60))).decode()
    mark = '<meta name="flyin-glb" content="external">' if marked else ""
    return (f'<!doctype html><title>flyin</title>{mark}'
            f'<script id="glb" type="application/octet-stream">{glb}</script><p>rest</p>')


def test_marked_page_is_served_without_the_inline_model(env):
    tmp, mp = env
    f = tmp / "flyin.html"
    f.write_text(_page_with_glb(True))
    mp.setenv("WILLOWISP_FLYIN", str(f))
    c = _client()
    r = c.get("/mir/flyin?next=/mir/main")
    assert r.status_code == 200 and "Z2xURg" not in r.text and "<p>rest</p>" in r.text
    import re
    url = re.search(r'<script id="glb"[^>]*data-src="([^"]+)"', r.text).group(1)
    assert f'<link rel="preload" href="{url}" as="fetch" crossorigin>' in r.text
    g = c.get(url)
    assert g.status_code == 200 and g.content == b"glTF" + bytes(range(60))
    assert g.headers["content-type"] == "model/gltf-binary"
    assert "immutable" in g.headers["cache-control"]
    assert c.get("/mir/flyin.glb?v=old").headers["cache-control"] == "no-cache"   # an old version is not kept


def test_repeat_visit_gets_304(env):
    tmp, mp = env
    f = tmp / "flyin.html"
    f.write_text(_page_with_glb(True))
    mp.setenv("WILLOWISP_FLYIN", str(f))
    c = _client()
    r = c.get("/mir/flyin?next=/mir/main")
    assert r.headers["cache-control"] == "no-cache" and r.headers["etag"]
    again = c.get("/mir/flyin?next=/mir/main", headers={"If-None-Match": r.headers["etag"]})
    assert again.status_code == 304 and not again.content


def test_unmarked_page_keeps_its_inline_model(env):
    tmp, mp = env
    f = tmp / "flyin.html"
    f.write_text(_page_with_glb(False))
    mp.setenv("WILLOWISP_FLYIN", str(f))
    c = _client()
    assert c.get("/mir/flyin?next=/mir/main").text == _page_with_glb(False)
    assert c.get("/mir/flyin.glb").status_code == 404


def test_start_screen_waits_for_the_user_and_warms_the_flyin():
    html = (sim_routes.STATIC_DIR / "start.html").read_text(encoding="utf-8")
    assert "setTimeout(function(){if(se.scrollTop" not in html and "Moving on in a moment" not in html
    assert "/mir/flyin?autoplay=1&clean=1&next=%2Fmir%2Fmain" in html   # what the Mir card lands on, prefetched
