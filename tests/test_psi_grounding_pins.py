"""Goal A answers are grounded in PSI (send-back, then a no_psi badge), and pinned answers replay without the LLM."""
import json
from types import SimpleNamespace

import pytest

from rag import chat, goal_a, mir_routes


class _Stream:
    def __init__(self, text):
        self.text = text
        self.text_stream = iter([text])

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=self.text)])


class _Client:
    """A model that never cites and never calls a tool; records how often it was asked."""
    def __init__(self, texts):
        self.texts, self.calls = list(texts), 0
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self.stream))

    def stream(self, **kw):
        self.calls += 1
        return _Stream(self.texts.pop(0) if self.texts else "still nothing")


def _goal():
    ctx = mir_routes.goal_a_ctx(None)
    return {"ctx": ctx, "text": goal_a.context_text(ctx["lib"], ctx["presets"], None, None)}


def test_uncited_answer_is_sent_back_once_then_badged():
    c = _Client(["Banana bread needs ripe bananas.", "Use three bananas."])
    ev = list(chat.stream_with_tools(c, None, "banana bread?", [], model="m", goal=_goal()))
    kinds = [e for e, _ in ev]
    assert c.calls == 2 and kinds.count("sendback") == 1 and kinds.count("no_psi") == 1
    assert any(e == "trace" and d["kind"] == "sendback" for e, d in ev)


def test_cited_answer_is_not_sent_back():
    c = _Client(["FLEX shows CO2 is strongest per mole [2] (test C07M201)."])
    ev = list(chat.stream_with_tools(c, None, "which agent?", [], model="m", goal=_goal()))
    assert c.calls == 1 and not any(e in ("sendback", "no_psi") for e, _ in ev)
    assert any(e == "trace" and d["label"] == "Grounded in PSI" for e, d in ev)


def test_trace_line_for_goal_tools():
    t = chat.trace_line("propose_setup_runs", {}, json.dumps({"cards": [{"accepted": True, "library": "exists"}, {"accepted": False, "reason": "in a wall"}]}))
    assert t["kind"] == "cards" and "1 accepted (1 reuse" in t["detail"] and t["ok"] is False


def test_pin_and_replay(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    from rag import server
    monkeypatch.setattr(server, "PIN_DIR", tmp_path)
    monkeypatch.setitem(server.state, "investigations", [])
    req = SimpleNamespace(question="Which agent?", inv=None, context=None, goal=None)
    key = server.pin_key(req)
    server.RECENT.clear()
    server._remember("t_test", req, key, [(0.0, "sources", []), (0.01, "delta", "Hello [1]")])
    cl = TestClient(server.app)
    r = cl.post("/api/pins", json={"turn": "t_test"})
    assert r.status_code == 200 and r.json()["key"] == key
    assert cl.get("/api/pins").json()["pins"][0]["question"] == "Which agent?"
    assert cl.post("/api/replay", json={"on": True}).json()["replay"] is True
    def boom(*a, **k):
        raise AssertionError("replay must not call the LLM or retrieval")
    monkeypatch.setattr(server, "_live_events", boom)
    body = cl.post("/api/ask", json={"question": "which  agent?"}).text
    assert '"replayed": true' in body and "Hello [1]" in body
    cl.post("/api/replay", json={"on": False})
    assert cl.delete(f"/api/pins/{key}").status_code == 200 and cl.get("/api/pins").json()["pins"] == []
