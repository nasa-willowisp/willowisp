"""Web app for the PSI combustion RAG: question -> retrieval -> streamed, cited Claude answer.

    python -m rag.server --host 127.0.0.1 --port 8080   # production (systemd unit willowisp.service, behind Cloudflare Tunnel)
    python -m rag.server                                # no flags: this machine's Tailscale IP, port 8000

Endpoints
  GET  /                      the start screen (rag/static/start.html); /ask is the question page (index.html)
  GET  /api/investigations    investigations for the filter dropdown
  POST /api/ask               {question, inv?, include_tests?, model?} -> Server-Sent Events:
                                event: sources  data: [ {n, title, page, ...}, ... ]
                                event: delta    data: "text"
                                event: error    data: "message"
                                event: done     data: {}
                                event: chart    data: {type, title, points|rows, ...} (drawn from the DB)
                                event: tests    data: [{id, test, page, ...}] (tests Claude looked at)
  GET  /explore               interactive charts over the per-test database (rag/static/explore.html)
  GET  /investigations, /gaps Claude summaries / mission ranking / knowledge gaps (data/summaries.json, rag.summarize)
  GET  /api/summaries         that data;  GET /api/answer-eval  answer-quality evaluation (rag.eval_answers)
  Answers are cached in data/answer_cache (replayed for free); live questions are rate-limited per visitor.
  GET  /api/db/facets         filter values;  GET /api/db/observations, /api/db/tests, /api/db/limits
  GET  /api/db/eval           extraction-eval summary (Claude API vs hand-checked gold)
  GET  /api/page.png          ?path=data/pdfs/...&page=N -> that PDF page rendered as PNG
  GET  /pdf/<path>            the raw PDF (inline)
  GET  /api/db/all-tests(.csv) every test in the shared schema;  GET /api/db/exp-row  one experiment-table row
  GET  /psi-table/<acc>/<file> an official PSI experimental table as text
"""
import argparse
import csv
import hashlib
import io
import json
import re
import os
import subprocess
import threading
import time
import uuid
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from functools import lru_cache
from pathlib import Path

import anthropic
import pymupdf
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from . import config, mir_routes, testdb
from .answer import stream_answer
from .chat import stream_with_tools
from .retrieve import Retriever

STATIC = Path(__file__).resolve().parent / "static"
MODELS = {"claude-sonnet-5-5": "Sonnet 5.5", "claude-opus-5-5": "Opus 5.5"}

state: dict = {}
_search_lock = threading.Lock()  # the embedder / Chroma client are shared; keep searches serial

# --- demo safety: answer cache + rate limits ------------------------------------------------
# Answers are cached by (question, scope, model): repeated / rehearsed demo questions replay
# instantly and cost nothing. Live (uncached) questions are rate-limited per visitor and per day,
# so a public link cannot run up the API bill.
CACHE_DIR = config.DATA / "answer_cache"
PIN_DIR = config.DATA / "pins"   # pinned answers for the demo video (git-ignored data/), replayed with replay mode on
RECENT: dict = {}                 # turn id -> the recorded answer (question, context, timed events), the last 50
REPLAY = {"on": os.environ.get("WILLOWISP_REPLAY", "") not in ("", "0", "false")}
LIMIT_PER_IP_HOUR = int(os.environ.get("WW_LIMIT_PER_IP_HOUR", "15"))
LIMIT_PER_DAY = int(os.environ.get("WW_LIMIT_PER_DAY", "250"))
_rate_lock = threading.Lock()
_ip_hits: dict[str, deque] = defaultdict(deque)
_day_hits: deque = deque()


def _cache_key(req) -> str:
    q = " ".join(req.question.lower().split()).rstrip("?.! ")
    key = [q, req.inv or "", req.include_tests, req.model, state.get("cache_ver", ""), req.context or ""]
    if req.goal:   # only Goal A questions carry it, so the saved answers of every other question keep their keys
        key.append(req.goal.model_dump())
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:24]


# Bump when the shape of chart specs sent to the browser changes, so saved answers with old specs are not replayed.
CHART_SPEC_VERSION = "3"


def _cache_version() -> str:
    """Changes whenever the instructions, tools, embedder, search index or test database change:
    answers saved before such a change are not replayed (their files stay on disk, unused)."""
    from . import answer, chat
    parts = [CHART_SPEC_VERSION, answer.SYSTEM, answer.HIGHLIGHT, chat.SYSTEM, chat.EVIDENCE_GUIDE, json.dumps(chat.EVIDENCE_TOOL), chat.PATH_GUIDE, json.dumps(chat.PATH_TOOL), chat.GEOMETRY_GUIDE, json.dumps(chat.GEOMETRY_TOOL), chat.SEARCH_GUIDE, chat.catalog(), json.dumps(chat.SEARCH_TOOL), json.dumps(chat.TOOLS, sort_keys=True), config.EMBEDDER, config.RETRIEVAL_MODE]
    for f in (config.CHUNKS, testdb.DB_PATH):
        parts.append(str(int(f.stat().st_mtime)) if f.exists() else "-")
    return hashlib.sha256("\x00".join(parts).encode()).hexdigest()[:12]


def _client_ip(request) -> str:
    # Behind Cloudflare Tunnel, CF-Connecting-IP is set by Cloudflare and cannot be spoofed by the
    # visitor (the first X-Forwarded-For entry can be). Fall back to X-Forwarded-For for Tailscale Funnel.
    cf = request.headers.get("cf-connecting-ip", "").strip()
    if cf:
        return cf
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "?")


def _allow_live(ip: str) -> str | None:
    """None if a live question is allowed, else a message saying why not."""
    now = time.time()
    with _rate_lock:
        dq = _ip_hits[ip]
        while dq and now - dq[0] > 3600:
            dq.popleft()
        while _day_hits and now - _day_hits[0] > 86400:
            _day_hits.popleft()
        if len(dq) >= LIMIT_PER_IP_HOUR:
            return f"Live question limit reached ({LIMIT_PER_IP_HOUR} per hour per visitor). Example questions still work."
        if len(_day_hits) >= LIMIT_PER_DAY:
            return "The demo's daily live-question budget is used up. Example questions still work."
        dq.append(now); _day_hits.append(now)
    return None


@asynccontextmanager
async def lifespan(app: FastAPI):
    print(f"loading retriever ({config.EMBEDDER}, {config.RETRIEVAL_MODE}) ...", flush=True)
    try:
        state["retriever"] = Retriever()
    except Exception as e:  # noqa: BLE001 - local prototyping without data/ (chroma, bm25, chunks)
        print(f"retriever unavailable ({type(e).__name__}: {e}); answers get no excerpts", flush=True)
        state["retriever"] = _NoRetriever()
    if os.environ.get("WILLOWISP_LLM") == "cli" or not os.environ.get("ANTHROPIC_API_KEY"):
        from .cli_llm import CLIClient
        state["client"] = CLIClient()
    else:
        state["client"] = anthropic.Anthropic()
    print(f"LLM client: {state['client']!r}", flush=True)
    state["db"] = testdb.DB_PATH.exists()  # connections are opened per request (sqlite + threads)
    state["cache_ver"] = _cache_version()
    invs = json.load(open(config.INVESTIGATIONS)) if config.INVESTIGATIONS.exists() else []
    state["investigations"], state["corpus"] = _corpus_stats(invs)
    print("ready", flush=True)
    yield


class _NoRetriever:
    """Stand-in when data/ is missing (local prototyping): every search finds nothing."""

    def search(self, *a, **k):
        return []


app = FastAPI(title="PSI Combustion RAG", lifespan=lifespan)


def _year(date: str) -> str:
    return date.strip()[-4:] if date and date.strip()[-4:].isdigit() else ""


def _corpus_stats(invs):
    """Per-investigation and total counts of documents, pages and indexed passages (for the UI)."""
    docs, pages, chunks = {}, {}, {}
    all_docs, all_pages, n_chunks = set(), set(), 0
    for line in (open(config.CHUNKS) if config.CHUNKS.exists() else []):
        m = json.loads(line)["meta"]
        n_chunks += 1
        if m["doc_type"] == "profile":
            continue
        all_docs.add(m["doc_id"]); all_pages.add((m["doc_id"], m["page"]))
        for acc in m["accessions"]:
            docs.setdefault(acc, set()).add(m["doc_id"])
            pages.setdefault(acc, set()).add((m["doc_id"], m["page"]))
            chunks[acc] = chunks.get(acc, 0) + 1
    out = []
    for i in invs:
        acc = i["Accession"]
        start, end = _year(i.get("Investigation Start Date", "")), _year(i.get("Investigation End Date", ""))
        out.append({"accession": acc, "acronym": i.get("Acronym") or "", "title": i["Title"].strip(),
                    "subarea": (i.get("SubResearch Area") or "").strip(),
                    "platform": (i.get("Flight Platform") or "").strip(),
                    "years": f"{start}–{end}" if start and end and start != end else start or end,
                    "n_docs": len(docs.get(acc, ())), "n_pages": len(pages.get(acc, ())),
                    "n_passages": chunks.get(acc, 0)})
    out.sort(key=lambda r: -r["n_pages"])
    n_tests, n_all = 0, (0, 0)
    if testdb.DB_PATH.exists():
        con = testdb.connect()
        n_tests = con.execute("SELECT COUNT(*) FROM tests").fetchone()[0]
        try:
            n_all = con.execute("SELECT COUNT(*), COUNT(DISTINCT investigation), "
                                "COALESCE(SUM(source_kind = 'psi_table'), 0) FROM all_tests").fetchone()
        except Exception:  # noqa: BLE001 - older database without the table
            n_all = (0, 0, 0)
        con.close()
    else:
        n_all = (0, 0, 0)
    corpus = {"investigations": len(invs), "documents": len(all_docs), "pages": len(all_pages),
              "passages": n_chunks, "flight_tests": n_tests, "all_tests": n_all[0], "all_tests_investigations": n_all[1],
              "official_tests": n_all[2],
              "embedder": config.EMBEDDERS[config.EMBEDDER]["hf"].split("/")[-1],
              "retrieval": config.RETRIEVAL_MODE, "top_k_docs": config.TOP_K_DOCS, "top_k_tests": config.TOP_K_TESTS}
    return out, corpus


class GoalContext(BaseModel):
    """Goal A on the Mir page: the user's KPI targets and the page's current setup (S.setup). The server adds every
    library run with all KPI fields and its pass / fail (rag.goal_a.context_text), so the page does not have to."""
    goal: str = Field("A", pattern="^A$")
    targets: dict | None = None
    setup: dict | None = None
    history: list[dict] | None = Field(None, max_length=20)   # recent conversation turns {role, text}: goals stated earlier


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    inv: str | None = None
    include_tests: bool = True
    model: str = config.LLM_MODEL
    context: str | None = Field(None, max_length=600)   # what the asker is looking at (the Mir Main page's setup or run), for the model only
    goal: GoalContext | None = None                      # the Mir page's Goal A panel: the agent can then propose setup cards


def _sse(event: str, data) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


def _source_card(n: int, h) -> dict:
    m = h.meta
    body = h.text.partition("\n")[2] if m["doc_type"] != "profile" else h.text
    return {
        "n": n,
        "accessions": m["accessions"],
        "acronyms": m["acronyms"],
        "title": m["title"],
        "doc_type": m["doc_type"],
        "path": m["path"],
        "page": m["page"],
        "sim": round(h.sim, 3) if h.sim is not None else None,
        "snippet": " ".join(body.split())[:420],
        "text": body,
    }



_ASSET = re.compile(r"(/static/[\w.-]+\.(?:js|css))(?=[\"'])")


def _page(name: str) -> Response:
    """An HTML page with every /static/ asset URL stamped with that file's modification time.
    Cloudflare tells browsers to keep JS/CSS for hours whatever we send, so a new deploy must change the URL."""
    html = (STATIC / name).read_text(encoding="utf-8")
    stamp = lambda m: f"{m.group(1)}?v={int((STATIC / m.group(1).rsplit('/', 1)[1]).stat().st_mtime)}"  # noqa: E731
    return Response(_ASSET.sub(stamp, html), media_type="text/html; charset=utf-8",
                    headers={"Cache-Control": "no-cache"})


# The Mir pages the demo walks through (/mir Main with the Goal A agent, /mir/flyin, /api/mir/*: rag/mir_routes.py) register
# first, so they win the two paths the simulation team's router also defines; its library, viewer and pages (/api/sim/*,
# /mir/main, /mir/doe, /mir/dashboard, /mir/viewer/) come next.
mir_routes.state = state
mir_routes.allow_live = _allow_live
mir_routes.client_ip = _client_ip
app.include_router(mir_routes.router)
from .sim_routes import mount as mount_sim  # noqa: E402  Mir simulation library, viewer and pages (/api/sim, /mir/main)
mount_sim(app, page=_page)


@app.get("/")
def index():
    return _page("start.html")          # the start screen: hero, then the environment cards (Mir 1997 -> /mir/flyin)


@app.get("/ask")
def ask_page():
    return _page("index.html")          # the question page: history sidebar, question bar, answers (the old start page)


@app.get("/static/start/{name}")
def start_image(name: str):
    p = (STATIC / "start" / name).resolve()
    if not p.is_relative_to(STATIC / "start") or not p.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(p, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/investigations")
def investigations():
    return {"investigations": state["investigations"], "corpus": state["corpus"],
            "models": [{"id": k, "label": v} for k, v in MODELS.items()],
            "default_model": config.LLM_MODEL}


@app.post("/api/ask")
def ask(req: AskRequest, request: Request):
    if req.model not in MODELS:
        raise HTTPException(400, f"unknown model {req.model}")
    known = {i["accession"] for i in state["investigations"]}
    inv = req.inv or None
    if inv and inv not in known:
        raise HTTPException(400, f"unknown investigation {inv}")

    pkey = pin_key(req)
    pin = PIN_DIR / f"{pkey}.json"
    if REPLAY["on"] and not pin.is_file():
        pin = _pin_by_question(req)
    if REPLAY["on"] and pin:   # replay mode: the recording at its original pace, no LLM or Voyage call
        rec = json.loads(pin.read_text())
        def replay_pin():
            yield _sse("turn", {"id": "t_" + uuid.uuid4().hex[:8], "key": rec["key"], "pinned": True, "replayed": True})
            t0 = time.monotonic()
            for t, ev, data in rec["events"]:
                wait = t - (time.monotonic() - t0)
                if wait > 0:
                    time.sleep(min(wait, 5.0))
                yield _sse(ev, data)
            yield _sse("done", {})
        return StreamingResponse(replay_pin(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
    key = _cache_key(req)
    cached = CACHE_DIR / f"{key}.json"
    # Goal A answers depend on the live run library and the KPI targets: never replayed from or written to the cache
    if cached.exists() and not req.goal:
        def replay():
            yield _sse("cached", {"saved": json.loads(cached.read_text()).get("saved")})
            for ev, data in json.loads(cached.read_text())["events"]:
                if ev == "delta":  # stream it back at a readable pace
                    for i in range(0, len(data), 24):
                        yield _sse("delta", data[i:i + 24]); time.sleep(0.012)
                else:
                    yield _sse(ev, data)
            yield _sse("done", {})
        return StreamingResponse(replay(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
    local = not request.headers.get("x-forwarded-for") and request.client and \
        request.client.host in ("127.0.0.1", "::1", state.get("host"))
    why = None if local else _allow_live(_client_ip(request))  # this machine (evals, cache warm-up) is not limited
    if why:
        raise HTTPException(429, why)

    def events():
        log, ok = [], True
        tid, t0, timed = "t_" + uuid.uuid4().hex[:8], time.monotonic(), []
        _remember(tid, req, pkey, timed)
        yield _sse("turn", {"id": tid, "key": pkey, "pinned": (PIN_DIR / f"{pkey}.json").is_file(), "replayed": False})
        for ev, data in _live_events(req, inv):
            log.append((ev, data)); ok = ok and ev != "error"
            timed.append((round(time.monotonic() - t0, 3), ev, data))
            yield _sse(ev, data)
        if ok and not req.goal and any(ev == "delta" for ev, _ in log):
            CACHE_DIR.mkdir(exist_ok=True)
            merged = []
            for ev, data in log:  # store deltas merged: smaller files, same replay
                if ev == "delta" and merged and merged[-1][0] == "delta":
                    merged[-1][1] += data
                else:
                    merged.append([ev, data])
            cached.write_text(json.dumps({"question": req.question, "inv": req.inv, "include_tests": req.include_tests,
                                          "model": req.model, "saved": time.strftime("%Y-%m-%d %H:%M"), "events": merged}))
        yield _sse("done", {})

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# Demo questions whose sim-assistant answer is kept: computed live the first time, then replayed (status log included).
# Each states a goal: without one the answer agent only asks for it (goal_a.guide), which is not worth replaying.
SIM_CACHED_QUESTIONS = ("How should I design my fire extinguisher to halve the heat release while keeping crew CO2 under 3%?",
                        "How should I design my fire extinguisher?")
SIM_CACHE_DIR = config.DATA / "answer_cache" / "sim"
# Committed demo answers (same {question, saved, events} format as the cache): replayed for their question on every machine,
# the deployed site included, and ahead of any recorded answer. The file is found by the question's _sim_qkey.
SIM_DEMO_DIR = Path(__file__).resolve().parent / "demo_answers"


def _sim_qkey(q: str) -> str:
    """The question as typed: the page's " [Context: ...]" suffix (the current setup, ask_client.js withContext) is
    dropped, and case, spaces and punctuation do not matter."""
    q = re.sub(r"\s*\[Context:[^\]]*\]\s*$", "", q or "")
    return re.sub(r"[^a-z0-9]+", " ", q.lower()).strip()


def _sim_demo_file(q: str):
    """The committed demo answer for this question (rag/demo_answers/*.json, matched by the question inside), or None."""
    k = _sim_qkey(q)
    if not k or not SIM_DEMO_DIR.is_dir():
        return None
    for f in sorted(SIM_DEMO_DIR.glob("*.json")):
        try:
            if _sim_qkey(json.loads(f.read_text()).get("question", "")) == k:
                return f
        except (OSError, ValueError):
            continue
    return None


def _sim_cache_file(q: str):
    k = _sim_qkey(q)
    if k not in {_sim_qkey(x) for x in SIM_CACHED_QUESTIONS}:
        return None
    return SIM_CACHE_DIR / (hashlib.sha256(k.encode()).hexdigest()[:24] + ".json")


def _dev_replay_file():
    """WILLOWISP_DEV_SIM_REPLAY=<path to a recorded answer> (e.g. dev/sim_ask_replay.json): for development without an AI
    model, every /api/sim/ask from this machine replays that answer whatever the question. Unset (the default, and on the
    deployed site) it does nothing. See dev/README.md."""
    p = os.environ.get("WILLOWISP_DEV_SIM_REPLAY", "").strip()
    if not p:
        return None
    f = Path(p) if Path(p).is_absolute() else config.ROOT / p
    return f if f.is_file() else None


class ReportRequest(BaseModel):
    runs: list[dict] = Field(..., max_length=12)   # [{id: library run id, name: the job's name}]
    question: str = Field("", max_length=2000)
    model: str = config.LLM_MODEL
    fresh: bool = False


@app.post("/api/sim/report")
def sim_report_create(req: ReportRequest, request: Request):
    """Main's Final report button: the finished runs compared with the PSI (FLEX) data, written by Claude (rag/sim_report.py).
    Counts as one live question; when none is allowed, or Claude fails, the story is written from the numbers."""
    from . import sim_report   # noqa: PLC0415
    if req.model not in MODELS:
        raise HTTPException(400, f"unknown model {req.model}")
    local = request.client and request.client.host in ("127.0.0.1", "::1") and not request.headers.get("cf-connecting-ip")
    why = None if local else _allow_live(_client_ip(request))
    r = sim_report.create(state.get("client"), req.model, req.runs, req.question, live_ok=why, fresh=req.fresh)
    return {"id": r["id"], "writer": r["writer"], "note": r["note"], "url": f"/mir/report?id={r['id']}"}


@app.post("/api/sim/ask")
def sim_ask(req: AskRequest, request: Request):
    """The sim Main page's assistant (rag/sim_pipeline.py): retrieval once, then the answer, answer-path and graph agents in
    parallel, then a final agent that writes one response. Streams status lines, then one "final" event.
    A question in SIM_CACHED_QUESTIONS is answered live once, then replayed from data/answer_cache/sim/.
    A question with a committed demo answer (rag/demo_answers/) always replays that, with no model call."""
    if req.model not in MODELS:
        raise HTTPException(400, f"unknown model {req.model}")
    local = request.client and request.client.host in ("127.0.0.1", "::1") and not request.headers.get("cf-connecting-ip")
    cache = _sim_cache_file(req.question)
    dev = _dev_replay_file() if local else None   # dev only: never for a remote visitor
    if dev is not None:
        cache = dev
    elif _sim_demo_file(req.question) is not None:
        cache = _sim_demo_file(req.question)   # the committed demo answer wins over a recorded one
    if cache is not None and cache.is_file():
        def replay():
            for ev, data in json.loads(cache.read_text())["events"]:
                if ev == "status":
                    time.sleep(0.35)   # the step log plays back as if it were working
                yield _sse(ev, data)
            yield _sse("done", {})
        return StreamingResponse(replay(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    def events():
        kept = []
        for chunk in _sim_events():
            yield chunk
            kept.append(chunk)
        if cache is not None:   # keep a complete answer (a "final" event, no error) for the next time
            evs = [(m.group(1), json.loads(m.group(2))) for m in (re.match(rb"event: (\w+)\ndata: (.*)\n\n", c, re.S) for c in kept) if m]
            evs = [(e.decode(), d) for e, d in evs]
            fin = next((d for e, d in evs if e == "final"), None)
            # only a full answer: the final agent ran (no fallback note) and it placed candidates
            if fin and fin.get("candidates") and not fin.get("note") and not any(e == "error" for e, _ in evs):
                SIM_CACHE_DIR.mkdir(parents=True, exist_ok=True)
                cache.write_text(json.dumps({"question": req.question, "saved": time.strftime("%Y-%m-%d %H:%M"),
                                             "events": [[e, d] for e, d in evs if e != "done"]}, ensure_ascii=False))

    def _sim_events():
        why = None if local else _allow_live(_client_ip(request))
        if why:
            yield _sse("error", why)
            yield _sse("done", {})
            return
        try:
            with _search_lock:
                hits = state["retriever"].search(req.question, k_tests=config.TOP_K_TESTS if req.include_tests else 0)
        except Exception as e:  # noqa: BLE001
            yield _sse("error", f"Retrieval failed: {e}")
            yield _sse("done", {})
            return
        from . import goal_a, sim_pipeline
        goal = None
        if req.goal:
            ctx = mir_routes.goal_a_ctx(req.goal.targets)
            page = goal_a.run_setup({"setup": req.goal.setup, "timing": goal_a.TIMING}, ctx["presets"]) if req.goal.setup else None
            goal = {"ctx": ctx, "text": goal_a.context_text(ctx["lib"], ctx["presets"], req.goal.targets, page)}

        def search(query, acc):
            with _search_lock:
                return state["retriever"].search(query, accession=acc, k_docs=6, k_tests=2 if req.include_tests else 0)

        def connect():
            try:
                return testdb.connect() if state["db"] and testdb.DB_PATH.exists() else None
            except Exception:  # noqa: BLE001
                return None
        try:
            for ev, data in sim_pipeline.run(state["client"], req.model, _with_context(req), hits, goal, search, connect, _source_card):
                yield _sse(ev, data)
        except anthropic.APIError as e:
            yield _sse("error", f"Anthropic API error: {getattr(e, 'message', e)}")
        except Exception as e:  # noqa: BLE001
            log_msg = f"{type(e).__name__}: {e}"
            print("sim ask failed:", log_msg, flush=True)
            yield _sse("error", "The assistant failed on this question. Try again.")
        yield _sse("done", {})

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _with_context(req) -> str:
    """The question as the model sees it: retrieval uses the question alone, the model also gets what is on screen."""
    if not req.context:
        return req.question
    return (f"{req.question}\n\n(The asker is on the Mir Kvant-1 fire simulation page, looking at: {req.context}. "
            "Answer about that setup where it applies, from the PSI evidence; say plainly when the tests do not cover it.)")


def _retrieval_trace(hits) -> dict:
    by: dict = {}
    for h in hits:
        for a in (h.meta.get("acronyms") or h.meta.get("accessions") or ["?"])[:1]:
            by[a] = by.get(a, 0) + 1
    mode = {"hybrid": "hybrid (BM25 + Voyage embeddings)", "bm25": "keyword (BM25)", "dense": "Voyage embeddings"}.get(
        getattr(state.get("retriever"), "mode", config.RETRIEVAL_MODE), config.RETRIEVAL_MODE)
    return {"kind": "retrieval", "label": f"Retrieved {len(hits)} excerpts", "ok": bool(hits),
            "detail": mode + (" · " + ", ".join(f"{a} {n}" for a, n in sorted(by.items(), key=lambda x: -x[1])[:6]) if by else "")}


def _norm_q(q: str) -> str:
    return " ".join(re.sub(r"[^\w\s%.]", " ", (q or "").lower()).split())


def pin_key(req) -> str:
    """A pin is keyed by the normalised question and the page's goal context (the setup, not the conversation)."""
    g = req.goal
    ctx = None
    if g:
        s = dict(g.setup or {})
        nz = s.get("nozzle") or {}
        ctx = {"targets": g.targets, "nozzle": [round(float(v), 2) for v in nz.get("xyz") or []], "aim": nz.get("aim"),
               **{k: s.get(k) for k in ("agent", "flow", "start_s", "fan", "hatch", "mode")}}
    raw = json.dumps({"q": _norm_q(req.question), "inv": req.inv, "goal": ctx}, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def _pin_by_question(req):
    """Replay fallback: the one pin with the same normalised question when the page context differs slightly."""
    if not PIN_DIR.is_dir():
        return None
    q = _norm_q(req.question)
    hits = [p for p in PIN_DIR.glob("*.json") if _norm_q(json.loads(p.read_text()).get("question", "")) == q]
    return hits[0] if len(hits) == 1 else None


def _remember(tid, req, pkey, timed):
    RECENT[tid] = {"key": pkey, "question": req.question, "inv": req.inv, "context": req.context,
                   "goal": req.goal.model_dump() if req.goal else None, "events": timed}
    while len(RECENT) > 50:
        RECENT.pop(next(iter(RECENT)))


def _local_only(request: Request):
    local = not request.headers.get("x-forwarded-for") and request.client and \
        request.client.host in ("127.0.0.1", "::1", "testclient", state.get("host"))
    if not local:
        raise HTTPException(403, "pins and replay are for this machine only")


class PinReq(BaseModel):
    turn: str = Field(min_length=1, max_length=40)


class ReplayReq(BaseModel):
    on: bool


@app.post("/api/pins")
def api_pin(req: PinReq, request: Request):
    _local_only(request)
    rec = RECENT.get(req.turn)
    if not rec or not rec["events"]:
        raise HTTPException(404, "that answer is no longer in memory (or never finished): ask it again, then pin it")
    if any(ev == "error" for _, ev, _ in rec["events"]):
        raise HTTPException(400, "that answer ended with an error: it cannot be pinned")
    PIN_DIR.mkdir(parents=True, exist_ok=True)
    out = {**rec, "saved": time.strftime("%Y-%m-%d %H:%M:%S")}
    (PIN_DIR / f"{rec['key']}.json").write_text(json.dumps(out, ensure_ascii=False, default=str))
    return {"key": rec["key"], "question": rec["question"], "saved": out["saved"]}


@app.get("/api/pins")
def api_pins(request: Request):
    _local_only(request)
    pins = []
    for p in sorted(PIN_DIR.glob("*.json")) if PIN_DIR.is_dir() else []:
        try:
            r = json.loads(p.read_text())
        except ValueError:
            continue
        ev = r.get("events") or []
        pins.append({"key": r.get("key", p.stem), "question": r.get("question"), "context": r.get("context"), "saved": r.get("saved"),
                     "events": len(ev), "seconds": round(ev[-1][0], 1) if ev else 0})
    pins.sort(key=lambda r: r["saved"] or "")
    return {"replay": REPLAY["on"], "pins": pins}


@app.delete("/api/pins/{key}")
def api_unpin(key: str, request: Request):
    _local_only(request)
    p = PIN_DIR / f"{re.sub(r'[^0-9a-f]', '', key)}.json"
    if not p.is_file():
        raise HTTPException(404, "no such pin")
    p.unlink()
    return {"deleted": key}


@app.post("/api/replay")
def api_replay(req: ReplayReq, request: Request):
    _local_only(request)
    REPLAY["on"] = req.on
    return {"replay": REPLAY["on"]}


def _live_events(req, inv):
    """(event, data) pairs for one live question: sources, then streamed answer / charts / tests."""
    try:
        with _search_lock:
            hits = state["retriever"].search(
                req.question, accession=inv, k_tests=config.TOP_K_TESTS if req.include_tests else 0)
    except Exception as e:  # noqa: BLE001
        yield ("error", f"Retrieval failed: {e}")
        return
    yield ("sources", [_source_card(n, h) for n, h in enumerate(hits, 1)])
    yield ("trace", _retrieval_trace(hits))
    try:
        con = testdb.connect() if state["db"] and testdb.DB_PATH.exists() else None
    except Exception:  # noqa: BLE001 - the database moved or is being replaced (data/ sync): answer without it
        con = None
    try:
        if req.goal:   # Goal A on the Mir page: the tool loop runs with or without the test database
            from . import goal_a
            ctx = mir_routes.goal_a_ctx(req.goal.targets)
            page = goal_a.run_setup({"setup": req.goal.setup, "timing": goal_a.TIMING}, ctx["presets"]) if req.goal.setup else None
            goal = {"ctx": ctx, "text": goal_a.context_text(ctx["lib"], ctx["presets"], req.goal.targets, page, req.goal.history)}
            def search(query, acc):
                with _search_lock:
                    return state["retriever"].search(query, accession=inv or acc, k_docs=6, k_tests=2 if req.include_tests else 0)
            gen = stream_with_tools(state["client"], con, _with_context(req), hits, model=req.model, search=search, goal=goal)
        elif con:
            def search(query, acc):   # the model's own follow-up searches; a scope chosen by the visitor stays in force
                with _search_lock:
                    return state["retriever"].search(query, accession=inv or acc, k_docs=6,
                                                     k_tests=2 if req.include_tests else 0)
            gen = stream_with_tools(state["client"], con, _with_context(req), hits, model=req.model, search=search)
        elif hits or isinstance(state["retriever"], _NoRetriever):
            gen = (("delta", t) for t in stream_answer(state["client"], _with_context(req), hits, model=req.model))
        else:
            yield ("error", "No matching excerpts found.")
            return
        for event, data in gen:
            if event == "more_sources":   # the full, renumbered source list after a follow-up search
                data = [_source_card(n, h) for n, h in enumerate(data, 1)]
            yield (event, data)
    except anthropic.AuthenticationError:
        yield ("error", "No valid Anthropic credentials on the server (ANTHROPIC_API_KEY).")
    except anthropic.RateLimitError:
        yield ("error", "Rate limited by the Anthropic API; try again shortly.")
    except anthropic.APIStatusError as e:
        if "credit balance" in str(e.message).lower():
            yield ("error", "Live answers are paused right now (the demo's API budget is used up). "
                            "The example questions on the start page still work.")
        else:
            yield ("error", f"Anthropic API error {e.status_code}: {e.message}")
    except anthropic.APIConnectionError:
        yield ("error", "Could not reach the Anthropic API.")
    except RuntimeError as e:  # rag.cli_llm: the local CLI failed
        yield ("error", f"Local LLM CLI failed: {e}")
    finally:
        if con:
            con.close()


@app.get("/explore")
def explore():
    return _page("explore.html")


@app.get("/investigations")
def investigations_page():
    return _page("investigations.html")


@app.get("/gaps")
def gaps_page():
    return _page("gaps.html")


@app.get("/tower/{acc}")
def tower_teardown(acc: str):
    """A study's data teardown page: a saved copy of the team's claude.ai artifact (tower/artifacts)."""
    from . import tower
    p = tower.teardown_file(acc)
    if not p:
        raise HTTPException(404, "no teardown for this study")
    return FileResponse(p, media_type="text/html; charset=utf-8", headers={"Cache-Control": "max-age=3600"})


# The data-visualization page lives in its own folder (<repo>/graph), apart from the RAG pages in rag/static.
GRAPH = config.ROOT / "graph"


_GRAPH_ASSET = re.compile(r"/graph/([\w./-]+\.(?:js|css|json))(?=[\"'])")


@app.get("/lab")
@app.get("/graph")
def graph_page():
    """The page, with each of its own asset URLs stamped with that file's modification time (see _page)."""
    def stamp(m):
        f = GRAPH / m.group(1)
        return f"{m.group(0)}?v={int(f.stat().st_mtime)}" if f.is_file() else m.group(0)
    html = (GRAPH / "index.html").read_text(encoding="utf-8")
    html = _ASSET.sub(lambda m: f"{m.group(1)}?v={int((STATIC / m.group(1).rsplit('/', 1)[1]).stat().st_mtime)}", html)
    return Response(_GRAPH_ASSET.sub(stamp, html), media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


SIM = config.ROOT / "simulation" / "mir"


@app.get("/simulation")
@app.get("/simulation/view")
def simulation_page():
    """The simulation team's 3D viewer of the Mir Kvant-1 fire. Their built page is served when it exists
    (viewer/dist, made by simulation/mir/run.py); otherwise it is assembled here the way viewer/build.py does,
    from the committed geometry and conditions, without results."""
    built = SIM / "viewer" / "dist" / "index.html"
    if built.is_file():
        return FileResponse(built, headers={"Cache-Control": "no-cache"})
    template = SIM / "viewer" / "template.html"
    if not template.is_file():
        raise HTTPException(404, "no simulation viewer")
    html = template.read_text(encoding="utf-8")
    for key, rel in (("__SCENE__", "geometry/cad/scene.json"), ("__PARAMS__", "geometry/parts.json"), ("__COND__", "simulation/conditions.json"),
                     ("__REPORT__", "geometry/cad/report.json"), ("__RESULTS__", "analysis/out/results.json")):
        f = SIM / rel
        html = html.replace(key, json.dumps(json.loads(f.read_text()), separators=(",", ":")).replace("</", "<\\/") if f.is_file() else "{}")
    page = ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            "<title>Willowisp · Simulation</title><style>body{margin:0}[hidden]{display:none!important}</style></head><body>" + html + "</body></html>")
    return Response(page, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


@app.get("/flow/{path:path}")
@app.get("/simulation/flow/{path:path}")
def simulation_flow(path: str):
    """3D flow snapshots the viewer fetches relative to its page (viewer/dist/flow/)."""
    root = (SIM / "viewer" / "dist" / "flow").resolve()
    p = (root / path).resolve()
    if not p.is_relative_to(root) or not p.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(p)


@app.get("/play")
def play_page():
    """One test's animated diagram by itself (the Ask page shows it when a dot is clicked): /play?d=psi-159&t=21088A1.
    Loads whatever dataset and diagram scripts the graph page loads, so a new diagram there works here too."""
    srcs = [s for s in re.findall(r'<script src="(/graph/[\w./-]+\.js)"', (GRAPH / "index.html").read_text(encoding="utf-8"))
            if not s.endswith("/graph.js")]
    tags = "\n".join(f'<script src="{s}"></script>' for s in srcs)
    html = (STATIC / "play.html").read_text(encoding="utf-8").replace("<!--GRAPH-SCRIPTS-->", tags)
    def stamp(m):
        f = GRAPH / m.group(1)
        return f"{m.group(0)}?v={int(f.stat().st_mtime)}" if f.is_file() else m.group(0)
    return Response(_GRAPH_ASSET.sub(stamp, html), media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})


@app.get("/graph/{path:path}")
def graph_file(path: str):
    p = (GRAPH / path).resolve()
    if not p.is_relative_to(GRAPH.resolve()) or not p.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(p, headers={"Cache-Control": "no-cache"})


@app.get("/api/db/all-tests")
def db_all_tests(investigation: str | None = None):
    """Per-test records for every investigation: official PSI experimental tables, hand-verified BASS-II,
    and Claude-extracted rows for tests the tables don't list."""
    con = _db()
    try:
        return {"tests": testdb.query_all_tests(con, investigation), "summary": testdb.all_tests_summary(con)}
    finally:
        con.close()


@app.get("/api/db/all-tests.csv")
def db_all_tests_csv():
    """The merged per-test table (what the Explore page shows), as CSV."""
    con = _db()
    try:
        rows = testdb.query_all_tests(con)
    finally:
        con.close()
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=testdb.ALL_COLUMNS, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({**r, "measurements": "; ".join(f"{m.get('name')}={m.get('value')}"
                                                   + (f" {m['unit']}" if m.get("unit") else "") for m in r["measurements"])})
    return Response("﻿" + buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="willowisp_all_tests.csv"'})


@app.get("/api/clips")
def api_clips(investigation: str, tests: str = Query(..., max_length=400)):
    """Stop-motion frames for up to 3 of the given tests (comma-separated ids, nearest first): those with a recorded
    flame and a science-camera image archive in PSI. Missing ones are queued for preparation (rag.clips)."""
    from . import clips, exptables
    con = _db()
    try:
        t = exptables.resolve(con, investigation)
        if not t:
            raise HTTPException(404, "no such experiment")
        cols = {c["column_name"] for c in exptables.columns(con, t["table_name"])}
        if not {"test_id", "flame_duration_s", "ignition_gmt"} <= cols:
            return {"clips": [], "note": "no per-test flame timing for this experiment"}
        pick = lambda c: c if c in cols else "NULL"  # noqa: E731
        out = []
        for raw in [x for x in tests.split(",") if x.strip()][:12]:
            r = con.execute(f"SELECT test_id, ignition_gmt, flame_duration_s, {pick('fuel')} AS fuel, {pick('outcome_raw')} AS outcome "
                            f"FROM {t['table_name']} WHERE test_id = ?", (clips.norm(raw),)).fetchone()
            if not r or not r["flame_duration_s"]:
                continue   # no flame in this test: nothing to watch
            st = clips.request(t["investigation"], r["test_id"], r["ignition_gmt"], r["flame_duration_s"])
            if st["status"] == "unavailable" and "busy" not in st.get("detail", ""):
                continue
            out.append({k: v for k, v in st.items() if k not in ("source_file", "camera", "t0_is", "frames_in_archive", "bytes", "took_s")}
                       | {"fuel": r["fuel"], "outcome": r["outcome"], "flame_s": r["flame_duration_s"]})
            if len(out) == 3:
                break
        return {"investigation": t["investigation"], "acronym": t["acronym"], "clips": out}
    finally:
        con.close()


@app.get("/frame/{acc}/{test}/{name}")
def frame_file(acc: str, test: str, name: str):
    from . import clips
    p = (clips.FRAMES / acc / test / name).resolve()
    if not p.is_relative_to(clips.FRAMES.resolve()) or p.suffix != ".jpg" or not p.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


@app.get("/api/db/exp-tables")
def db_exp_tables():
    """Experiments with a detail table, and whether each has enough numeric columns for the 3D chart."""
    from . import exptables
    con = _db()
    try:
        out = []
        for t in exptables.list_tables(con):
            c = exptables.chart_columns(con, t["investigation"])
            out.append({"investigation": t["investigation"], "acronym": t["acronym"], "rows": t["n_rows"],
                        "columns": t["n_cols"], "chartable": bool(c and c["chartable"])})
        return {"tables": out}
    finally:
        con.close()


@app.get("/api/db/exp-columns")
def db_exp_columns(investigation: str):
    from . import exptables
    con = _db()
    try:
        d = exptables.chart_columns(con, investigation)
    finally:
        con.close()
    if not d:
        raise HTTPException(404, "no such experiment table")
    return d


@app.get("/api/db/exp-points")
def db_exp_points(investigation: str, x: str, y: str, z: str | None = None, color: str | None = None,
                  filters: str | None = Query(None, max_length=2000), q: str | None = Query(None, max_length=500),
                  label: str = Query("", max_length=80), title: str = Query("", max_length=120)):
    """Chart data for any three numeric columns of an experiment table (the chart's axis pickers).
    q: JSON {column: value} of the asked-about condition in column units; filters: JSON list as in the chat tool."""
    from . import exptables
    con = _db()
    try:
        flt = json.loads(filters) if filters else None
        known = json.loads(q) if q else {}
        if (flt is not None and not isinstance(flt, list)) or not isinstance(known, dict):
            raise ValueError("filters must be a list and q an object")
        qp = {a: known.get(c) for a, c in zip("xyz", (x, y, z)) if c}
        spec, _, _, _ = exptables.points_3d(con, investigation, x, y, z or None, color or None, flt, qp, label)
        spec["query_raw"] = {k: v for k, v in known.items() if isinstance(v, (int, float))}  # keep values for axes not shown now
    except (ValueError, json.JSONDecodeError) as e:
        raise HTTPException(400, str(e)) from None
    finally:
        con.close()
    spec["title"] = title
    return spec


@app.get("/api/db/exp-row")
def db_exp_row(investigation: str, row: int = Query(..., ge=1)):
    """One row of an experiment's detail table (all native columns), for a clicked chart point."""
    from . import exptables
    con = _db()
    try:
        d = exptables.row_detail(con, investigation, row)
    finally:
        con.close()
    if not d:
        raise HTTPException(404, "no such row")
    return d


@app.get("/psi-table/{acc}/{name}")
def psi_table(acc: str, name: str):
    """An official PSI experimental table, shown as plain text in the browser."""
    from .psi_tables import TABLES
    p = (TABLES / acc / name).resolve()
    if not p.is_relative_to(TABLES.resolve()) or p.suffix.lower() != ".csv" or not p.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(p, media_type="text/plain; charset=utf-8", content_disposition_type="inline", filename=p.name)


@app.get("/api/answer-eval")
def answer_eval():
    """Headline numbers from the retrieval eval (rag.evaluate) and answer-quality eval (rag.eval_answers)."""
    out = {}
    f = config.EVAL_DIR / "answers.json"
    if f.exists():
        out["answers"] = json.loads(f.read_text())["summary"]
    f = config.EVAL_DIR / "results.json"
    if f.exists():
        r = json.loads(f.read_text())
        key = f"{config.EMBEDDER} {config.RETRIEVAL_MODE}"
        if key in r:
            out["retrieval"] = {k: v for k, v in r[key].items() if k != "per_question"} | {"config": key, "questions": len(r[key]["per_question"])}
    return out


@app.get("/api/summaries")
def summaries():
    """Stored Claude summaries / rankings / coverage (made by rag.summarize), plus corpus counts."""
    f = config.DATA / "summaries.json"
    if not f.exists():
        raise HTTPException(404, "summaries not generated yet: python -m rag.summarize")
    data = json.loads(f.read_text())
    counts = {i["accession"]: i for i in state["investigations"]}
    for acc, s in data["investigations"].items():
        c = counts.get(acc, {})
        s.update({k: c.get(k) for k in ("n_docs", "n_pages", "years")})
        s.pop("usage", None)
    return data


@app.get("/static/{name}")
def static_file(name: str):
    p = (STATIC / name).resolve()
    if not p.is_relative_to(STATIC) or not p.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(p, headers={"Cache-Control": "no-cache"})


def _db():
    if not testdb.DB_PATH.exists():
        raise HTTPException(503, "test database not built (python -m rag.testdb)")
    return testdb.connect()


def _filters(sample_group, flow_direction, o2_min, o2_max) -> dict:
    return {"sample_group": sample_group, "flow_direction": flow_direction, "o2_min": o2_min, "o2_max": o2_max}


@app.get("/api/db/facets")
def db_facets():
    return testdb.facets(_db()) | {"states": testdb.STATES, "state_labels": testdb.STATE_LABEL}


@app.get("/api/db/observations")
def db_observations(sample_group: str | None = None, flow_direction: str | None = None,
                    o2_min: float | None = None, o2_max: float | None = None):
    f = _filters(sample_group, flow_direction, o2_min, o2_max)
    return {"points": testdb.query_observations(_db(), f)}


@app.get("/api/db/tests")
def db_tests(sample_group: str | None = None, flow_direction: str | None = None,
             o2_min: float | None = None, o2_max: float | None = None):
    con = _db()
    rows = testdb.query_tests(con, _filters(sample_group, flow_direction, o2_min, o2_max), limit=1000)
    plotted = {r[0] for r in con.execute("SELECT DISTINCT test_id FROM observations")}
    return {"tests": [r | {"plotted": r["id"] in plotted} for r in rows]}


@app.get("/api/db/limits")
def db_limits(flow_direction: str | None = None, o2_min: float | None = None, o2_max: float | None = None):
    return {"rows": testdb.limits_by_group(_db(), _filters(None, flow_direction, o2_min, o2_max))}


@app.get("/api/db/eval")
def db_eval():
    rows = _db().execute("SELECT run_id, model, variant, input_tokens, output_tokens, scores FROM extraction_runs "
                         "ORDER BY run_id").fetchall()
    out = []
    for r in rows:
        sc = json.loads(r["scores"]) if r["scores"] else None
        if sc:
            sc = {k: v for k, v in sc.items() if k != "misses"} | {"n_misses": len(sc.get("misses", []))}
        out.append({"run_id": r["run_id"], "model": r["model"], "variant": r["variant"],
                    "input_tokens": r["input_tokens"], "output_tokens": r["output_tokens"], "scores": sc})
    return {"runs": out}


def _safe_pdf(path: str) -> Path:
    p = (config.ROOT / path).resolve()
    if not p.is_relative_to(config.PDF_DIR.resolve()) or p.suffix.lower() != ".pdf" or not p.is_file():
        raise HTTPException(404, "not found")
    return p


@lru_cache(maxsize=256)
def _render(path: Path, page: int) -> bytes:
    with pymupdf.open(path) as doc:
        if not 1 <= page <= len(doc):
            raise HTTPException(404, "no such page")
        return doc[page - 1].get_pixmap(dpi=120).tobytes("png")


@lru_cache(maxsize=512)
def _render_row(path: Path, page: int, test: str) -> bytes:
    """Crop a test-matrix page to the table header + the row whose test-number cell is `test`."""
    with pymupdf.open(path) as doc:
        if not 1 <= page <= len(doc):
            raise HTTPException(404, "no such page")
        pg = doc[page - 1]
        W = pg.rect.width
        hits = [w for w in pg.get_text("words") if w[4] == test and w[0] < W * 0.25]
        if not hits:
            raise HTTPException(404, "row not found")
        y0 = hits[0][1]
        tabs = pg.find_tables().tables
        x0, x1 = (tabs[0].bbox[0], tabs[0].bbox[2]) if tabs else (0, W)
        # next row starts at the next test-number word below this one (or the table bottom)
        below = sorted(w[1] for w in pg.get_text("words") if w[1] > y0 + 4 and w[0] < W * 0.25
                       and abs(w[0] - hits[0][0]) < 6)
        y1 = min(below[0] - 2 if below else y0 + 80, y0 + 110, tabs[0].bbox[3] if tabs else pg.rect.height)
        clip = pymupdf.Rect(x0 - 2, y0 - 4, x1 + 2, y1)
        return pg.get_pixmap(dpi=130, clip=clip).tobytes("png")


@app.get("/api/page.png")
def page_png(path: str = Query(...), page: int = Query(..., ge=1), row: str | None = Query(None, max_length=12)):
    pdf = _safe_pdf(path)
    img = _render_row(pdf, page, row) if row else _render(pdf, page)
    return Response(img, media_type="image/png", headers={"Cache-Control": "max-age=86400"})


@app.get("/pdf/{path:path}")
def pdf(path: str):
    p = _safe_pdf(path)
    return FileResponse(p, media_type="application/pdf", content_disposition_type="inline", filename=p.name)


def tailscale_ip() -> str | None:
    try:
        out = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=5)
        return out.stdout.split()[0] if out.returncode == 0 and out.stdout.strip() else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def main():
    import uvicorn
    ap = argparse.ArgumentParser(description="Serve the PSI combustion RAG web app.")
    ap.add_argument("--host", help="default: this machine's Tailscale IP (else 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    host = a.host or tailscale_ip() or "127.0.0.1"
    state["host"] = host
    print(f"serving on http://{host}:{a.port}", flush=True)
    uvicorn.run(app, host=host, port=a.port, log_level="info")


if __name__ == "__main__":
    main()
