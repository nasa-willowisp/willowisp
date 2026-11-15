"""The sim Main page's assistant: three agents in parallel, then one final agent that writes the response.

    POST /api/sim/ask (rag/server.py) -> Server-Sent Events:
        status  "Searching PSI datasets…" and one line per step (the page shows these while it waits)
        final   {on_topic, summary, answer, sources, candidates, candidate_question, graph, path, note}
        error   message
        done    {}

1. Retrieval runs once (the PSI document excerpts and test sheets); the excerpts are shared by every agent.
2. In parallel, none of them shown to the user:
     answer agent  rag.chat.stream_with_tools with the Goal A tools (PSI only): the full answer and its setup cards
     DAG agent     picks the PSI studies behind the answer and calls show_answer_path: the Tower diagram
                   (question -> studies -> result) with the evidence map of their tests
     graph agent   finds the PSI dataset that shows the answer best and calls one chart tool (rag.chat TOOLS)
3. The final agent reads the three and writes the one response, in this order on the page: a one- or two-line summary,
   the candidates (each placed on the v4.1 grid, rag.sim_candidates.place), the graph, the DAG, the long answer, the
   citations. It may drop the graph or the DAG when they do not fit the question, and says so when a question is not
   about fire safety. When it fails, the answer agent's text and cards are used as they are.
"""
import json
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor

from . import chat, config, goal_a, sim_candidates, sim_routes as SR, tower
from .answer import format_context

log = logging.getLogger("willowisp.sim.pipeline")

CHART_TOOLS = {t["name"] for t in chat.TOOLS if t["name"].startswith("show_")} | {chat.EVIDENCE_TOOL["name"]}
FINAL_TOOL = "final_response"
TIMEOUT_S = 180


def _call(client, model, system, tools, messages, max_tokens=6000, effort="medium"):
    return client.beta.messages.create(model=model, max_tokens=max_tokens, system=system, tools=tools, messages=messages,
                                       tool_choice={"type": "auto"}, output_config={"effort": effort},
                                       betas=["server-side-fallback-2026-07-01"], fallbacks="default", timeout=TIMEOUT_S)


def _excerpts(hits) -> str:
    return f"<excerpts>\n{format_context(hits)}\n</excerpts>" if hits else "(No document excerpts matched.)"


# ---------------------------------------------------------------- the three agents

def answer_agent(client, model, connect, question, hits, goal, search):
    """-> {"text", "cards", "hits"}: the chat's full answer (not streamed to the page)."""
    con = connect()
    text, cards, all_hits = [], [], list(hits)
    try:
        for ev, data in chat.stream_with_tools(client, con, question, hits, model=model, search=search, goal=goal):
            if ev == "delta":
                text.append(data)
            elif ev == "setup_runs" and data:
                cards = data
            elif ev == "more_sources":
                all_hits = list(data)
    finally:
        if con:
            con.close()
    return {"text": "".join(text).strip(), "cards": cards, "hits": all_hits}


DAG_SYSTEM = """You draw how an answer about NASA microgravity combustion and spacecraft fire safety is built from the PSI
investigations. Read the question and the excerpts, then call show_answer_path once: the investigations that bear on the
question (at most five, most important first), each with its role and a takeaway of at most 20 words for THIS question with
a number when there is one, the test ids you rely on, and a bottom line of at most 28 words. Use only what the excerpts and
the catalog support. If the question is not about fire, combustion or spacecraft safety, do not call the tool.

Catalog of the investigations:
"""


def dag_agent(client, model, connect, question, hits):
    """-> the answer_path spec (WWPath.answerPath) or None."""
    if not tower.available():
        return None
    msg = _call(client, model, DAG_SYSTEM + chat.catalog(), [chat.PATH_TOOL],
                [{"role": "user", "content": f"{_excerpts(hits)}\n\nQuestion: {question}\n\nCall show_answer_path once."}], max_tokens=3000, effort="low")
    use = next((b for b in msg.content if getattr(b, "type", None) == "tool_use" and b.name == chat.PATH_TOOL["name"]), None)
    if use is None:
        return None
    con = connect()
    try:
        _, events = chat.run_tool(con, chat.PATH_TOOL["name"], use.input if isinstance(use.input, dict) else {}, question)
    finally:
        if con:
            con.close()
    return next((d for e, d in events if e == "chart" and d.get("type") == "answer_path"), None)


GRAPH_SYSTEM = """You pick the one chart of NASA PSI flight-test data that shows the answer to the question best, and draw it.
You have the per-test database: first find the experiments that tested near the question's conditions
(find_relevant_experiments, describe_experiment_table), then call exactly ONE chart tool: show_conditions_chart (one
experiment's tests on two axes, with the asked-about condition marked; preferred when one experiment fits), show_evidence_map
(tests from several experiments on oxygen and pressure), show_flammability_map or show_o2_limits (BASS-II solids), or
show_conditions_map. Choose axes the question is about. Write no prose.
There is almost always a useful chart; do not give up after one search. Good defaults:
- extinguishers, suppressants, agents, inert gas, CO2 / N2 / He: FLEX (PSI-69) droplet tests, show_conditions_chart with the
  diluent fraction (CO2, He or N2 column) against the oxygen fraction, coloured by how the flame ended;
- air flow, fans, ventilation, blow-off, flame spread: BASS-II solids, show_flammability_map (air speed against O2);
- oxygen-enriched or low-pressure atmospheres (Moon base, rover): show_evidence_map or show_conditions_chart on ACME (PSI-159).
The "candle" in the Mir questions is a TGK chemical oxygen generator that burned as a jet fire, not a wax candle: do not
search for wax candles. Prefer a chart with many tests (20 or more).
Call no chart tool only when the question is not about fire, combustion or spacecraft safety."""
MIN_ITEMS = 10


def graph_agent(client, model, connect, question, hits):
    """-> the chart spec of the one chart drawn, or None."""
    con = connect()
    if con is None:
        return None
    tools = [t for t in chat.TOOLS if t["name"] not in ("query_tests",)] + [chat.EVIDENCE_TOOL]
    messages = [{"role": "user", "content": f"{_excerpts(hits[:6])}\n\nQuestion: {question}"}]
    spec = None
    try:
        for _ in range(5):
            msg = _call(client, model, GRAPH_SYSTEM, tools, messages, max_tokens=3000, effort="low")
            uses = [b for b in msg.content if getattr(b, "type", None) == "tool_use"]
            if msg.stop_reason != "tool_use" or not uses:
                break
            messages.append({"role": "assistant", "content": msg.content})
            results = []
            for u in uses:
                try:
                    text, events = chat.run_tool(con, u.name, u.input if isinstance(u.input, dict) else {}, question)
                    for e, d in events:
                        if e == "chart" and d.get("type") != "answer_path":
                            n = len(d.get("points") or d.get("tests") or d.get("rows") or [])
                            if spec is None or n >= MIN_ITEMS:
                                spec = d
                            if n < MIN_ITEMS:   # too thin to show anything: ask for a broader chart once more
                                text += f"\nThis chart has only {n} tests; draw a broader one (another experiment or wider filters)."
                    results.append({"type": "tool_result", "tool_use_id": u.id, "content": text[:20000]})
                except Exception as e:   # noqa: BLE001
                    results.append({"type": "tool_result", "tool_use_id": u.id, "content": f"Error: {e}", "is_error": True})
            messages.append({"role": "user", "content": results})
            if spec is not None and len(spec.get("points") or spec.get("tests") or spec.get("rows") or []) >= MIN_ITEMS:
                break
    finally:
        con.close()
    return spec


# ---------------------------------------------------------------- the final agent

def _final_tool() -> dict:
    point = sim_candidates._tool()["input_schema"]["properties"]["candidates"]["items"]
    return {"name": FINAL_TOOL, "description": "Write the one response the user sees.",
            "input_schema": {"type": "object", "additionalProperties": False,
                             "required": ["on_topic", "summary", "answer", "candidate_question", "candidates", "show_graph", "show_dag"],
                             "properties": {
                                 "on_topic": {"type": "boolean", "description": "False when the question is not about fire, combustion or spacecraft safety"},
                                 "summary": {"type": "string", "description": "The answer in one or two sentences; markdown, may **bold** a key number and ==highlight== the takeaway"},
                                 "answer": {"type": "string", "description": "The full answer in markdown, cited as [3] to the numbered sources"},
                                 "candidate_question": {"type": "boolean"},
                                 "candidates": {"type": "array", "maxItems": sim_candidates.MAX_CANDS, "items": point},
                                 "show_graph": {"type": "boolean", "description": "Whether the graph helps this answer"},
                                 "show_dag": {"type": "boolean", "description": "Whether the answer-path diagram helps this answer"}}}}


def _final_system(index) -> str:
    c, _ = sim_candidates._frame(index)
    return (
        "You are the fire-safety assistant on a NASA PSI combustion workbench (a 3D simulation of the 1997 Mir Kvant-1 "
        "oxygen-candle fire). You have read every PSI investigation. Three helpers worked on the user's question: a researcher "
        "wrote a full answer with setup cards, an analyst chose the PSI studies behind it (a diagram), and a data analyst drew "
        f"one chart of PSI test data. Read their work and write the ONE response the user sees, by calling {FINAL_TOOL} once.\n\n"
        "Rules:\n"
        "- If the question is not about fire, combustion, suppression or spacecraft safety, set on_topic false, say in the summary "
        "that this assistant answers from NASA's PSI combustion data, leave everything else empty and show nothing.\n"
        "- Answer from the PSI data only. Never quote simulation results, run ids (R08, ext360 ...), KPIs or preset ids (P1-P7). "
        "When PSI has no number for something, say so.\n"
        "- summary: one or two sentences that answer the question directly.\n"
        "- answer: the full answer for an engineer, in markdown: short paragraphs and bullets, **bold** key numbers and studies, "
        "at most two ==highlights==. Keep the researcher's facts and citations [n] (use only the source numbers listed). Do not "
        "repeat the summary. Refer to the chart and the diagram in one sentence each when they are shown.\n"
        "- candidate_question: true when the user asks where to put an extinguisher or what to try, or the researcher proposed "
        "setups. Then list up to 6 candidates, best first, from the researcher's cards and answer: a place name (never a preset "
        "id), the point (u, v, w) in metres from the candle face centre (u aft along x, v along the flame jet into the aisle, w "
        f"up; the candle face is at x {c[0]}, y {c[1]}, z {c[2]} m; open aisle about v 0..2.6, w -0.15..1.7), aim, agent, flow "
        "and a reason from PSI.\n"
        "- show_graph / show_dag: true when they help this question; false when they are off the point.")


def _summarise_specs(graph, path) -> str:
    out = []
    if graph:
        n = len(graph.get("points") or graph.get("tests") or graph.get("rows") or [])
        out.append(f"Chart drawn: {graph.get('type')} \"{graph.get('title') or ''}\" ({graph.get('acronym') or ''} {n} items).")
    else:
        out.append("Chart: none drawn.")
    if path:
        out.append("Diagram: " + "; ".join(f"{s['acr']} ({s['role']}): {s['takeaway']}" for s in path.get("studies") or [])
                   + f". Bottom line: {path.get('bottom_line')}")
    else:
        out.append("Diagram: none drawn.")
    return "\n".join(out)


def final_agent(client, model, question, ans, graph, path, sources, index):
    cards = sim_candidates._cards_in(ans["cards"], index)
    cd = "\n".join(f"  - {x['name']}: u {x['u']}, v {x['v']}, w {x['w']}, aim {x['aim']}, {x['agent']} {x['flow_l_s']} L/s; {x['why']}" for x in cards) or "  (none)"
    src = "\n".join(f"  [{s['n']}] {s['title']}" + (f", p. {s['page']}" if s.get("page") is not None else "") for s in sources)
    user = (f"Question: {question}\n\nResearcher's answer:\n{ans['text'] or '(no answer)'}\n\nResearcher's setup cards:\n{cd}\n\n"
            f"{_summarise_specs(graph, path)}\n\nNumbered sources:\n{src or '  (none)'}\n\nCall {FINAL_TOOL} once.")
    msg = _call(client, model, _final_system(index), [_final_tool()], [{"role": "user", "content": user}], max_tokens=8000)
    use = next((b for b in msg.content if getattr(b, "type", None) == "tool_use" and b.name == FINAL_TOOL), None)
    if use is None or not isinstance(use.input, dict):
        raise ValueError(f"no final response (stop_reason {getattr(msg, 'stop_reason', None)})")
    return use.input


def _clean_text(text: str, valid: set) -> str:
    """Drop citation numbers that are not sources."""
    def sub(m):
        ns = [n for n in re.split(r"\s*,\s*", m.group(1)) if n.strip().isdigit() and int(n) in valid]
        return f"[{', '.join(ns)}]" if ns else ""
    return re.sub(r"\[(\d+(?:\s*,\s*\d+)*)\]", sub, str(text or "")).strip()


def _place_all(index, items) -> list:
    out, seen = [], set()
    for c in items:
        try:
            pl = sim_candidates.place(index, c["u"], c["v"], c["w"], c["aim"])
        except (ValueError, KeyError, TypeError):
            continue
        key = (tuple(pl["cell"]), pl["aim"], c["agent"], c["flow_l_s"])
        if key in seen:
            continue
        seen.add(key)
        flow = int(c["flow_l_s"]) if float(c["flow_l_s"]).is_integer() else c["flow_l_s"]
        out.append(dict(pl, id=f"C{len(out) + 1}", name=c["name"], why=c["why"], agent=c["agent"], flow_l_s=flow))
    return out


# ---------------------------------------------------------------- the run

def run(client, model, question, hits, goal, search, connect, source_card):
    """Yields (event, data). hits: the retrieval for the question; connect(): a test-database connection or None."""
    yield "status", "Searching PSI datasets… " + (f"{len(hits)} excerpts found" if hits else "no excerpts matched")
    index, mock = SR.load_index()
    done = {}
    lock = threading.Lock()
    labels = {"answer": "the answer", "dag": "the answer path", "graph": "the graph"}
    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = {pool.submit(answer_agent, client, model, connect, question, hits, goal, search): "answer",
                pool.submit(dag_agent, client, model, connect, question, hits): "dag",
                pool.submit(graph_agent, client, model, connect, question, hits): "graph"}
        yield "status", "Three agents at work: the answer, the answer path and the graph…"
        from concurrent.futures import as_completed
        for f in as_completed(futs):
            name = futs[f]
            try:
                res = f.result()
            except Exception as e:   # noqa: BLE001  one agent failing leaves the others
                log.warning("pipeline: %s agent failed: %s: %s", name, type(e).__name__, e)
                res = None
            with lock:
                done[name] = res
            yield "status", f"Done: {labels[name]}" + ("" if res else " (nothing to show)")
    ans = done.get("answer") or {"text": "", "cards": [], "hits": hits}
    if not ans["text"] and not done.get("dag") and not done.get("graph"):
        yield "error", "The assistant could not answer just now. Try again in a moment."
        return
    sources = [source_card(n, h) for n, h in enumerate(ans["hits"], 1)]
    valid = {s["n"] for s in sources}
    graph, path = done.get("graph"), done.get("dag")
    yield "status", "Writing the final answer…"
    note = ""
    try:
        fin = final_agent(client, model, question, ans, graph, path, sources, index)
        on_topic = fin.get("on_topic") is not False
        picked = sim_candidates._clean({"candidate_question": bool(fin.get("candidate_question")), "candidates": fin.get("candidates") or [],
                                        "formatted": ""})[1] if on_topic and fin.get("candidate_question") else []
        out = {"on_topic": on_topic, "summary": _clean_text(fin.get("summary"), valid), "answer": _clean_text(fin.get("answer"), valid) if on_topic else "",
               "graph": graph if on_topic and fin.get("show_graph") else None, "path": path if on_topic and fin.get("show_dag") else None,
               "candidates": _place_all(index, picked)}
    except Exception as e:   # noqa: BLE001  the answer agent's work, as it is
        log.warning("pipeline: final agent failed, using the answer: %s: %s", type(e).__name__, e)
        note = "The final step could not run; this is the researcher's answer as written."
        out = {"on_topic": True, "summary": (path or {}).get("bottom_line") or "", "answer": ans["text"], "graph": graph, "path": path,
               "candidates": _place_all(index, sim_candidates._cards_in(ans["cards"], index))}
    out.update(candidate_question=bool(out["candidates"]), sources=sources if out["on_topic"] else [], note=note, mock=mock)
    yield "final", out
