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
3. The final agent reads the three and writes the one response, in this order on the page: a two-sentence summary,
   the candidates (each placed on the v4.1 grid, rag.sim_candidates.place, and marked on the graph where their setup gives
   a value), the graph, the DAG, the answer agent's long answer formatted for reading (bold, highlights; used only when it
   keeps the content, rag.sim_candidates.check_formatted), the citations. The agents' steps stream as "status" lines. It may drop the graph or the DAG when they do not fit the question, and says so when a question is not
   about fire safety. When it fails, the answer agent's text and cards are used as they are.
"""
import json
import logging
import math
import re
import queue
from functools import lru_cache
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from . import chat, config, goal_a, sim_candidates, sim_routes as SR, tower
from .answer import format_context

log = logging.getLogger("willowisp.sim.pipeline")

CHART_TOOLS = {t["name"] for t in chat.TOOLS if t["name"].startswith("show_")} | {chat.EVIDENCE_TOOL["name"]}
FINAL_TOOL = "final_response"
TIMEOUT_S = 180
SWEEP_VARS = ("agent", "flow_l_s", "position")   # the inputs a candidate sweep may vary, one at a time


def _call(client, model, system, tools, messages, max_tokens=6000, effort="medium"):
    return client.beta.messages.create(model=model, max_tokens=max_tokens, system=system, tools=tools, messages=messages,
                                       tool_choice={"type": "auto"}, output_config={"effort": effort},
                                       betas=["server-side-fallback-2026-07-01"], fallbacks="default", timeout=TIMEOUT_S)


def _excerpts(hits) -> str:
    return f"<excerpts>\n{format_context(hits)}\n</excerpts>" if hits else "(No document excerpts matched.)"


# ---------------------------------------------------------------- the router (first step)

ROUTE_TOOL = "route_question"
ROUTE_SYSTEM = """You are the first step of the assistant on Willowisp's Mir simulation page: a 3D model of the 1997 Mir
Kvant-1 oxygen-candle fire, with a chat that answers from NASA's PSI (Physical Sciences Informatics) combustion data:
flame, droplet, soot and fire-suppression experiments flown in microgravity (FLEX, BASS, BASS-II, ACME, SAFFIRE ...).

Decide what the user's message needs and call route_question exactly once.
- kind "psi": anything about fire, flames, combustion, burning, extinguishers or suppression, the Mir fire, the cabin,
  spacecraft safety, oxygen, the PSI experiments or their data, or where to put a nozzle. When unsure, choose "psi".
- kind "chat": greetings, thanks, small talk, jokes, or anything unrelated (food, weather, other topics). Then write
  reply: a natural, warm answer of one to three short sentences that responds to what they said first, then says what
  you can do here. Examples: "Hello" -> "Hello! How can I help? I can answer questions about spacecraft fires from NASA's
  PSI combustion data, or suggest where to put an extinguisher in the Mir cabin." "I like banana" -> "Bananas are great!
  I'm the simulation assistant here, though: ask me about fires in space or how to put out the Mir candle fire."
  Write your own words in that spirit; do not copy the examples. Reply in the user's language. No lists, no headings,
  no citations."""


def _route_tool():
    return {"name": ROUTE_TOOL, "description": "Send the message to the PSI agents, or answer it naturally.",
            "input_schema": {"type": "object", "required": ["kind"],
                             "properties": {"kind": {"type": "string", "enum": ["psi", "chat"]},
                                            "reply": {"type": "string", "description": "kind chat only: the natural reply"}}}}


def route(client, model, question) -> dict:
    """-> {"kind": "psi"} or {"kind": "chat", "reply": str}. Any failure sends the question on to the agents."""
    try:
        msg = _call(client, model, ROUTE_SYSTEM, [_route_tool()], [{"role": "user", "content": question}],
                    max_tokens=1000, effort="low")
        use = next((b for b in msg.content if getattr(b, "type", None) == "tool_use" and b.name == ROUTE_TOOL), None)
        inp = use.input if use is not None and isinstance(use.input, dict) else {}
        reply = " ".join(str(inp.get("reply") or "").split())[:600]
        if inp.get("kind") == "chat" and reply:
            return {"kind": "chat", "reply": reply}
    except Exception as e:   # noqa: BLE001
        log.warning("pipeline: router failed, using the agents: %s: %s", type(e).__name__, e)
    return {"kind": "psi"}


# ---------------------------------------------------------------- the three agents

def answer_agent(client, model, connect, question, hits, goal, search, say=lambda m: None):
    """-> {"text", "cards", "hits"}: the chat's full answer (not streamed to the page).

    It is the plain PSI chat agent (rag.chat): the Goal A guide (rag.goal_a) is not used, so it never stops to ask for
    goals and proposes no setup cards; the final agent picks the candidates from its answer. goal is accepted and ignored."""
    con = connect()
    text, cards, all_hits = [], [], list(hits)
    say("Answer: reading the PSI excerpts…")
    try:
        for ev, data in chat.stream_with_tools(client, con, question, hits, model=model, search=search):   # the PSI chat agent; no Goal A guide
            if ev == "delta":
                text.append(data)
            elif ev == "setup_runs" and data:
                cards = data
                say(f"Answer: proposed {sum(1 for c in data if c.get('accepted'))} setups")
            elif ev == "more_sources":
                say(f"Answer: searched the PSI documents again ({len(data) - len(all_hits)} new excerpts)")
                all_hits = list(data)
            elif ev == "tests" and data:
                say(f"Answer: looked up {len(data)} flight tests")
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


def dag_agent(client, model, connect, question, hits, say=lambda m: None):
    """-> the answer_path spec (WWPath.answerPath) or None."""
    if not tower.available():
        return None
    say("Answer path: choosing the PSI studies behind the answer…")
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
    spec = next((d for e, d in events if e == "chart" and d.get("type") == "answer_path"), None)
    if spec:
        say("Answer path: " + ", ".join(u["acr"] for u in spec.get("studies") or []))
    return spec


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


STEP = {"find_relevant_experiments": lambda a: "finding the experiments that tested near the question",
        "describe_experiment_table": lambda a: f"reading the {a.get('investigation', '')} table",
        "query_experiment_table": lambda a: f"reading tests from {a.get('investigation', '')}",
        "query_all_tests": lambda a: f"reading tests from {a.get('investigation') or 'every study'}"}


def graph_agent(client, model, connect, question, hits, say=lambda m: None):
    """-> the chart spec of the one chart drawn, or None."""
    con = connect()
    if con is None:
        return None
    tools = [t for t in chat.TOOLS if t["name"] not in ("query_tests",)] + [chat.EVIDENCE_TOOL]
    messages = [{"role": "user", "content": f"{_excerpts(hits[:6])}\n\nQuestion: {question}"}]
    spec = None
    try:
        nudged = False
        for _ in range(6):
            msg = _call(client, model, GRAPH_SYSTEM, tools, messages, max_tokens=3000, effort="low")
            uses = [b for b in msg.content if getattr(b, "type", None) == "tool_use"]
            if msg.stop_reason != "tool_use" or not uses:
                if not _full(spec) and not nudged:   # it stopped without a usable chart: one more turn, told to draw
                    nudged = True
                    messages += [{"role": "assistant", "content": msg.content or [{"type": "text", "text": "(no chart)"}]},
                                 {"role": "user", "content": "Draw the chart now: call exactly one chart tool with the best data you found."}]
                    continue
                break
            messages.append({"role": "assistant", "content": msg.content})
            results = []
            for u in uses:
                args = u.input if isinstance(u.input, dict) else {}
                if u.name in STEP:
                    say("Graph: " + STEP[u.name](args) + "…")
                try:
                    text, events = chat.run_tool(con, u.name, args, question)
                    for e, d in events:
                        if e == "chart" and d.get("type") != "answer_path":
                            n = len(d.get("points") or d.get("tests") or d.get("rows") or [])
                            if spec is None or n >= MIN_ITEMS:
                                spec = d
                            say(f"Graph: drew \"{d.get('title') or d.get('type')}\" ({n} tests)")
                            if n < MIN_ITEMS:   # too thin to show anything: ask for a broader chart once more
                                text += f"\nThis chart has only {n} tests; draw a broader one (another experiment or wider filters)."
                    results.append({"type": "tool_result", "tool_use_id": u.id, "content": text[:20000]})
                except Exception as e:   # noqa: BLE001
                    results.append({"type": "tool_result", "tool_use_id": u.id, "content": f"Error: {e}", "is_error": True})
            messages.append({"role": "user", "content": results})
            if spec is not None and len(spec.get("points") or spec.get("tests") or spec.get("rows") or []) >= MIN_ITEMS:
                break
        if not _full(spec) and question_is_on_fire(question):   # still nothing usable: the BASS-II air-speed map, PSI flight tests on flows
            _, events = chat.run_tool(con, "show_flammability_map", {"title": "BASS-II: flame survival by air speed and O2"}, question)
            spec = next((d for e, d in events if e == "chart"), None)
            if spec:
                say(f"Graph: drew the BASS-II air-speed map ({len(spec.get('points') or [])} tests)")
    finally:
        con.close()
    return spec


def _full(spec) -> bool:
    """A chart with enough tests to show something (MIN_ITEMS or more)."""
    return bool(spec) and len(spec.get("points") or spec.get("tests") or spec.get("rows") or []) >= MIN_ITEMS


FIRE_WORDS = re.compile(r"fire|flame|burn|combust|extingu|suppress|oxygen|o2|smoke|ignit|nozzle|co2|nitrogen|helium|candle|fan|flow", re.I)


def question_is_on_fire(q: str) -> bool:
    return bool(FIRE_WORDS.search(q or ""))


# ---------------------------------------------------------------- Lab links on chart points (a click opens the test's replay)

def _norm(t) -> str:
    t = str(t if t is not None else "")
    if re.fullmatch(r"\d+\.0", t):
        t = t[:-2]
    return re.sub(r"\W", "", t).upper()


@lru_cache(maxsize=1)
def lab_index() -> dict:
    """{accession: (lab dataset key, {normalised alias: lab test id})} for the Lab datasets that animate a test (/play)."""
    root = config.ROOT / "graph"
    try:
        js = (root / "datasets.js").read_text(encoding="utf-8")
    except OSError:
        return {}
    starts = [(m.start(), m.group(1)) for m in re.finditer(r'(?:^\s*"|D\[")(psi-\d+|saffire)"', js, re.M)]
    out = {}
    for i, (pos, key) in enumerate(starts):
        blk = js[pos: starts[i + 1][0] if i + 1 < len(starts) else len(js)]
        acc, diag = re.search(r'\bid: "([^"]+)"', blk), re.search(r'diagram: "([a-z_]+)"', blk)
        if not acc or not diag:
            continue
        try:
            ids = [t["id"] for t in json.loads((root / "data" / f"{key}.json").read_text(encoding="utf-8"))["tests"] if t.get("id")]
        except (OSError, ValueError, KeyError):
            continue
        alias = {_norm(t): t for t in ids}
        if key == "psi-69":   # FLEX: the tables number tests FLEX-001 / 1; the Lab uses the run identifier
            import csv
            try:
                with open(config.ROOT / "data_preprocessed" / "psi-69_preprocess.csv", encoding="utf-8-sig", newline="") as f:
                    for r in csv.DictReader(f):
                        if r.get("test_id") in alias.values() and r.get("flex_no"):
                            alias[_norm(r["flex_no"])] = r["test_id"]
                            num = re.sub(r"\D", "", r["flex_no"]).lstrip("0")
                            if num:
                                alias.setdefault(num, r["test_id"])
            except OSError:
                pass
        for a in acc.group(1).replace("PSI-", "").split("/"):
            out[f"PSI-{a}"] = (key, alias)
    return out


def _lab(acc, test):
    hit = lab_index().get(str(acc or ""))
    if not hit:
        return None
    t = hit[1].get(_norm(test))
    return {"d": hit[0], "t": t} if t else None


def add_lab_links(spec):
    """Each point of a chart spec gets "lab": {d, t} (the Lab dataset and test id /play animates) when the Lab has it."""
    if not isinstance(spec, dict):
        return spec
    t = spec.get("type")
    if t == "flammability_map":
        for p in spec.get("points") or []:
            p["lab"] = _lab("PSI-25", p.get("test"))
    elif t == "evidence_map":
        for p in spec.get("points") or []:
            p["lab"] = _lab(p.get("inv"), p.get("test"))
    elif t == "conditions_map":
        for p in spec.get("tests") or []:
            p["lab"] = _lab(p.get("investigation"), p.get("test_id"))
    elif t == "conditions_3d":
        for p in spec.get("points") or []:
            p["lab"] = _lab(spec.get("investigation"), p.get("id"))
    elif t == "answer_path" and spec.get("evidence"):
        add_lab_links(spec["evidence"])
    return spec


# ---------------------------------------------------------------- the final agent

def _final_tool() -> dict:
    point = json.loads(json.dumps(sim_candidates._tool()["input_schema"]["properties"]["candidates"]["items"]))
    point["properties"].update({   # where the candidate sits on the chart, when its setup gives the value
        "graph_x": {"type": ["number", "null"], "description": "The candidate's value on the chart's x axis, in its units; null when its setup does not give it"},
        "graph_y": {"type": ["number", "null"], "description": "The candidate's value on the chart's y axis, in its units; null when unknown"},
        "graph_basis": {"type": "string", "description": "How the graph values follow from the setup, at most 12 words"}})
    base = json.loads(json.dumps(sim_candidates._tool()["input_schema"]["properties"]["candidates"]["items"]))
    spot = {"type": "object", "additionalProperties": False, "required": ["name", "u", "v", "w", "aim"],
            "properties": {k: base["properties"][k] for k in ("name", "u", "v", "w", "aim")}}
    sweep = {"type": "object", "additionalProperties": False, "required": ["base", "vary", "values"],
             "description": "The candidates as a ONE-VARIABLE SWEEP: the reference setup and the values of the one input that changes; "
                            "the server builds one candidate per value with every other input copied from the base",
             "properties": {
                 "base": {**base, "description": "The reference candidate (best first)"},
                 "vary": {"type": "string", "enum": list(SWEEP_VARS), "description": "agent, flow_l_s, or position (the nozzle point and aim)"},
                 "values": {"type": "array", "minItems": 1, "maxItems": sim_candidates.MAX_CANDS - 1,
                            "description": "Values other than the base's: agent names for 'agent', L/s numbers for 'flow_l_s', "
                                           "{name, u, v, w, aim} spots for 'position'",
                            "items": {"anyOf": [{"type": "string", "enum": list(sim_candidates.AGENTS)}, {"type": "number"}, spot]}},
                 "next": {"type": "string", "description": "The next sweep to try, one short sentence (another input, same base)"}}}
    return {"name": FINAL_TOOL, "description": "Write the one response the user sees.",
            "input_schema": {"type": "object", "additionalProperties": False,
                             "required": ["on_topic", "summary", "answer", "candidate_question", "candidates", "show_graph", "show_dag"],
                             "properties": {
                                 "on_topic": {"type": "boolean", "description": "False when the question is not about fire, combustion or spacecraft safety"},
                                 "summary": {"type": "string", "description": "At most TWO short sentences, at most 30 words, one line, positive: e.g. 'No exact match in PSI, but nearby BASS and FLEX tests point to these candidates ...'; may **bold** one key fact"},
                                 "answer": {"type": "string", "description": "The researcher's answer, formatted for reading (same content and citations)"},
                                 "candidate_question": {"type": "boolean"},
                                 "sweep": sweep,
                                 "candidates": {"type": "array", "maxItems": sim_candidates.MAX_CANDS, "items": point,
                                                "description": "Leave empty when you give a sweep (the usual case); otherwise one candidate"},
                                 "show_graph": {"type": "boolean", "description": "Whether the graph helps this answer"},
                                 "show_dag": {"type": "boolean", "description": "Whether the answer-path diagram helps this answer"}}}}


def _final_system(index) -> str:
    c, _ = sim_candidates._frame(index)
    return (
        "You are the fire-safety assistant on a NASA PSI combustion workbench (a 3D simulation of the 1997 Mir Kvant-1 "
        "oxygen-candle fire). You have read every PSI investigation. Three helpers worked on the user's question: a researcher "
        "wrote a full answer from the PSI data, an analyst chose the PSI studies behind it (a diagram), and a data analyst drew "
        f"one chart of PSI test data. Read their work and write the ONE response the user sees, by calling {FINAL_TOOL} once.\n\n"
        "Rules:\n"
        "- If the question is not about fire, combustion, suppression or spacecraft safety, set on_topic false, say in the summary "
        "that this assistant answers from NASA's PSI combustion data, leave everything else empty and show nothing.\n"
        "- Answer from the PSI data only. Never quote simulation results, run ids (R08, ext360 ...), KPIs or preset ids (P1-P7). "
        "When PSI has no number for something, say so.\n"
        "- summary: at most two SHORT sentences (30 words in all, no bullets, no line breaks), positive and useful: lead with what PSI "
        "DOES offer. When no test matches exactly, say so briefly and turn to the nearby evidence, e.g. \"No exact match in PSI, "
        "but nearby BASS and FLEX tests point to these candidates: a gentle CO2 flow beside the candle.\" Never open with a "
        "warning or a list of what is missing. Details go in the answer, not the summary.\n"
        "- answer: the RESEARCHER'S answer, made easy to read, not rewritten: keep every sentence's content, number, caveat and "
        "citation [n] exactly; **bold** the key numbers, gases, places and study names; at most two ==highlights== on the "
        "takeaways; break long paragraphs into short ones or bullets. Add no facts, numbers or citations. It is shown last, "
        "under the summary, candidates, chart and diagram.\n"
        "- candidate_question: true when the user asks how to design, place or aim an extinguisher or suppression system, which "
        "agent or flow to use, or what to try. Never ask the user for goals first: answer and give candidates. The researcher "
        "usually gives no setup cards: choose them yourself from the PSI evidence in the answer (agent and flow from FLEX / "
        "BASS-II, opposed vs co-flow, distance to the flame, crew at the core hatch).\n"
        "- Give the candidates as a ONE-VARIABLE SWEEP in 'sweep' (leave 'candidates' empty), so each run shows the effect of "
        "one input alone and the user never compares two runs that changed two inputs at once: 'base' is the best candidate "
        "(the reference), 'vary' is the ONE input that changes (agent, flow_l_s or position) and 'values' are 2 to 4 other "
        "values of it; the server copies every other input from the base. Vary the input the question is about (which agent "
        "-> agent; how much -> flow_l_s; where / how to aim -> position). When the question names none, vary the one the PSI "
        "evidence says matters most. In 'next' name the next sweep in one short sentence (e.g. 'Next: keep this point and N2, "
        "sweep the flow.'). Never mix: a candidate list that changes two inputs at once is cut "
        "back to the reference and the candidates that change one input. Use only CO2, N2 or He (the agents with FLEX data). Each candidate has a place name (never a preset "
        "id), the point (u, v, w) in metres from the candle face centre (u aft along x, v along the flame jet into the aisle, w "
        f"up; the candle face is at x {c[0]}, y {c[1]}, z {c[2]} m; open aisle about v 0..2.6, w -0.15..1.7), aim, agent, flow "
        "and a reason from PSI.\n"
        "- Every candidate is a FIXED head mounted on structure, never hovering in open air: put it right against a surface "
        "(within 0.2 m) and aim it away from that surface. The surfaces: the floor equipment top at w -0.17, the ceiling near "
        "w 1.7, the side walls at v -0.4 (the candle's wall) and v 2.6 (the opposite wall), and panels along the module. Say in "
        "the place name what it is fixed to (e.g. 'opposite wall, facing the jet'). The server checks every point and moves a "
        "hovering one onto the nearest surface.\n"
        "- show_graph / show_dag: true whenever one was drawn for an on-topic question, even when the candidates cannot be "
        "marked on the chart; false only when it is about a different topic than the question.\n"
        "- When a chart is shown and there are candidates, give each candidate graph_x / graph_y: where it sits on the chart's "
        "axes, so the user can check it against the PSI tests. Use only values that follow from the setup: the nozzle exit speed "
        "is flow x 10 cm/s (a 20 L/s nozzle: 200 cm/s), cabin air at the fire is about 1-2 cm/s, the cabin is 21 % O2 at 101 kPa, "
        "and an agent's share at the flame is unknown (null). Say the basis in graph_basis. Leave both null when nothing follows.")


def graph_axes(g):
    """(x, y) axis names with units of a chart spec, or None when candidates cannot be marked on it."""
    t = (g or {}).get("type")
    if t == "flammability_map":
        return "air speed past the flame, cm/s", "O2, vol %"
    if t in ("evidence_map", "conditions_map"):
        return "O2 around the flame, vol %", "pressure, kPa (log axis)"
    if t == "conditions_3d" and not (g.get("axes") or {}).get("z"):
        ax = g["axes"]
        return (f"{ax['x']['title']}, {ax['x'].get('unit') or ''}".strip(", "), f"{ax['y']['title']}, {ax['y'].get('unit') or ''}".strip(", "))
    return None


def _summarise_specs(graph, path) -> str:
    out = []
    if graph:
        n = len(graph.get("points") or graph.get("tests") or graph.get("rows") or [])
        out.append(f"Chart drawn: {graph.get('type')} \"{graph.get('title') or ''}\" ({graph.get('acronym') or ''} {n} items).")
        ax = graph_axes(graph)
        out.append(f"Chart axes: x = {ax[0]}; y = {ax[1]}." if ax else "Candidates cannot be marked on this chart (leave graph_x / graph_y null).")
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
    cd = "\n".join(f"  - {x['name']}: u {x['u']}, v {x['v']}, w {x['w']}, aim {x['aim']}, {x['agent']} {x['flow_l_s']} L/s; {x['why']}" for x in cards) or "  (none: choose the candidates yourself)"
    src = "\n".join(f"  [{s['n']}] {s['title']}" + (f", p. {s['page']}" if s.get("page") is not None else "") for s in sources)
    user = (f"Question: {question}\n\nResearcher's answer:\n{ans['text'] or '(no answer)'}\n\nResearcher's setup cards:\n{cd}\n\n"
            f"{_summarise_specs(graph, path)}\n\nNumbered sources:\n{src or '  (none)'}\n\nCall {FINAL_TOOL} once.")
    messages = [{"role": "user", "content": user}]
    for attempt in range(2):   # a reply in plain text (no tool call) is sent back once with a reminder
        msg = _call(client, model, _final_system(index), [_final_tool()], messages, max_tokens=8000)
        use = next((b for b in msg.content if getattr(b, "type", None) == "tool_use" and b.name == FINAL_TOOL), None)
        if use is not None and isinstance(use.input, dict):
            return use.input
        log.warning("pipeline: final agent replied without %s (attempt %d, stop_reason %s)", FINAL_TOOL, attempt + 1,
                    getattr(msg, "stop_reason", None))
        if attempt == 0:
            text = "".join(getattr(b, "text", "") or "" for b in msg.content if getattr(b, "type", None) == "text").strip()
            messages = messages + [{"role": "assistant", "content": text or "(no reply)"},
                                   {"role": "user", "content": f"You did not call {FINAL_TOOL}. Call it now, once, with the whole "
                                                               "response (summary, answer, the candidates as a sweep); write no other text."}]
    raise ValueError(f"no final response (stop_reason {getattr(msg, 'stop_reason', None)})")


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
        gp = c.get("graph")
        out.append(dict(pl, id=f"C{len(out) + 1}", name=c["name"], why=c["why"], agent=c["agent"], flow_l_s=flow, graph=gp))
    return out


# ---------------------------------------------------------------- one-variable sweeps

def _sweep_txt(vary: str, v) -> str:
    if vary == "flow_l_s":
        return f"{float(v):g} L/s"
    if vary == "position":
        return str(v.get("name") or "spot")
    return str(v)


def expand_sweep(sw) -> tuple[list, dict] | None:
    """final_response 'sweep' -> (raw candidates, reference first, every other input copied from the base; sweep info).
    None when there is no usable sweep (the plain candidates are used then)."""
    if isinstance(sw, str):
        try:
            sw = json.loads(sw)
        except ValueError:
            return None
    if not isinstance(sw, dict) or sw.get("vary") not in SWEEP_VARS or not isinstance(sw.get("base"), dict):
        return None
    base, vary, values = dict(sw["base"]), sw["vary"], sw.get("values")
    if isinstance(values, str):
        try:
            values = json.loads(values)
        except ValueError:
            values = None
    if not isinstance(values, list):
        return None
    ok = {"agent": lambda v: isinstance(v, str),
          "flow_l_s": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v <= 500,
          "position": lambda v: isinstance(v, dict) and all(isinstance(v.get(k), (int, float)) for k in ("u", "v", "w"))}[vary]
    ref = {k: base.get(k) for k in ("u", "v", "w", "aim", "name")} if vary == "position" else base.get(vary)
    name = " ".join(str(base.get("name") or "spot").split())
    out = [dict(base, name=f"{name} · {_sweep_txt(vary, ref)}" if vary != "position" else name)]
    seen = [ref]
    for v in values:
        if not ok(v) or v in seen or len(out) >= sim_candidates.MAX_CANDS:
            continue
        seen.append(v)
        if vary == "position":
            out.append(dict(base, **{k: v[k] for k in ("u", "v", "w")}, aim=v.get("aim") or base.get("aim"),
                            name=" ".join(str(v.get("name") or "spot").split())))
        else:
            out.append(dict(base, **{vary: v}, name=f"{name} · {_sweep_txt(vary, v)}"))
            if vary == "flow_l_s":   # the base's chart point does not hold at another flow: the server works it out
                for k in ("graph_x", "graph_y", "graph_basis"):
                    out[-1].pop(k, None)
    if len(out) < 2:
        return None
    return out, {"vary": vary, "next": " ".join(str(sw.get("next") or "").split())[:160]}


def _changed(a: dict, b: dict) -> list:
    """The inputs that differ between two placed candidates: position (cell or aim), agent, flow_l_s."""
    out = []
    if tuple(a["cell"]) != tuple(b["cell"]) or a["aim"] != b["aim"]:
        out.append("position")
    if a["agent"] != b["agent"]:
        out.append("agent")
    if float(a["flow_l_s"]) != float(b["flow_l_s"]):
        out.append("flow_l_s")
    return out


def one_variable(cands: list, vary: str | None = None) -> tuple[list, dict | None]:
    """Placed candidates -> (the reference and the ones that change exactly one input from it, renumbered C1..; the sweep
    {vary} when every kept one changes the same input). With vary given, only candidates that change that input are kept."""
    if len(cands) < 2:
        return cands, ({"vary": vary} if vary and cands else None)
    ref, keep = cands[0], [cands[0]]
    for c in cands[1:]:
        ch = _changed(c, ref)
        if len(ch) == 1 and (vary is None or ch[0] == vary):
            keep.append(c)
        else:
            log.info("pipeline: candidate %r dropped: changes %s from the reference", c.get("name"), ch or "nothing")
    vs = {_changed(c, ref)[0] for c in keep[1:]}
    v = vary or (vs.pop() if len(vs) == 1 else None)
    for n, c in enumerate(keep, 1):
        c["id"] = f"C{n}"
        c["sweep_role"] = "reference" if n == 1 else "variant"
    return keep, ({"vary": v} if v else None)


def _graph_points(raw: list) -> list:
    """The final agent's graph_x / graph_y for each candidate (by order), finite numbers only."""
    out = []
    for c in raw or []:
        gx, gy = (c.get("graph_x"), c.get("graph_y")) if isinstance(c, dict) else (None, None)
        ok = all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in (gx, gy))
        out.append({"x": gx, "y": gy, "basis": str(c.get("graph_basis") or "")[:120]} if ok else None)
    return out


def short_summary(text: str, words: int = 32) -> str:
    """Two short lines at most: one paragraph (no bullets or line breaks), two sentences, about `words` words."""
    flat = re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", str(text or ""), flags=re.M)   # list markers
    flat = re.sub(r"\s+", " ", flat).strip()
    parts = re.split(r"(?<=[.!?])\s+|(?<=[.!?]\*\*)\s+|(?<=[.!?]==)\s+", flat)   # a sentence may end inside **bold** or ==mark==
    out = " ".join(parts[:2])
    w = out.split()
    return out if len(w) <= words + 5 else " ".join(w[:words]).rstrip(",;:") + "…"


# ---------------------------------------------------------------- the run

def run(client, model, question, hits, goal, search, connect, source_card):
    """Yields (event, data). hits: the retrieval for the question; connect(): a test-database connection or None."""
    r = route(client, model, question)
    if r["kind"] == "chat":   # not a PSI question: a natural reply, no agents, no extras
        yield "status", "Answered directly (not a PSI question)"
        yield "final", {"on_topic": False, "chat": True, "summary": r["reply"], "answer": "", "graph": None, "path": None,
                        "candidates": [], "candidate_question": False, "sources": [], "note": "", "mock": False}
        return
    yield "status", "Searching PSI datasets… " + (f"{len(hits)} excerpts found" if hits else "no excerpts matched")
    index, mock = SR.load_index()
    done = {}
    steps = queue.Queue()
    say = steps.put
    labels = {"answer": "the answer", "dag": "the answer path (PSI studies)", "graph": "the PSI-dataset graph"}
    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = {pool.submit(answer_agent, client, model, connect, question, hits, goal, search, say): "answer",
                pool.submit(dag_agent, client, model, connect, question, hits, say): "dag",
                pool.submit(graph_agent, client, model, connect, question, hits, say): "graph"}
        yield "status", "Three agents at work: the answer, the answer path and the graph"
        pending = set(futs)
        while pending:
            finished, pending = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
            while not steps.empty():   # what the agents report while they work
                yield "status", steps.get_nowait()
            for f in finished:
                name = futs[f]
                try:
                    res = f.result()
                except Exception as e:   # noqa: BLE001  one agent failing leaves the others
                    log.warning("pipeline: %s agent failed: %s: %s", name, type(e).__name__, e)
                    res = None
                done[name] = res
                yield "status", f"Done: {labels[name]}" + ("" if res else " (nothing to show)")
        while not steps.empty():
            yield "status", steps.get_nowait()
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
        swept = expand_sweep(fin.get("sweep"))
        raw, sweep_info = swept if swept else (fin.get("candidates") or [], None)
        picked = sim_candidates._clean({"candidate_question": bool(fin.get("candidate_question")), "candidates": raw,
                                        "formatted": ""})[1] if on_topic and fin.get("candidate_question") else []
        rawd = [c for c in raw if isinstance(c, dict)]
        by_name = {" ".join(str(c.get("name") or "").split())[:60]: gp for c, gp in zip(rawd, _graph_points(rawd))}
        for c in picked:   # matched by name: _clean drops invalid candidates
            c["graph"] = by_name.get(c["name"]) if graph and graph_axes(graph) else None
            if c["graph"] is None and graph and graph.get("type") == "flammability_map":   # what the setup itself gives
                c["graph"] = {"x": round(float(c["flow_l_s"]) * 10, 1), "y": 21.0,
                              "basis": f"nozzle exit speed: {c['flow_l_s']:g} L/s x 10 cm/s; cabin air 21 % O2"}
        pretty = sim_candidates.check_formatted(ans["text"], str(fin.get("answer") or ""))   # same content, or the original
        # one input at a time: the reference first, then only candidates that change one input from it
        cands, sw = one_variable(_place_all(index, picked), sweep_info["vary"] if sweep_info else None)
        if sw and sweep_info and sweep_info.get("next"):
            sw["next"] = sweep_info["next"]
        out = {"on_topic": on_topic, "summary": short_summary(_clean_text(fin.get("summary"), valid)),
               "answer": _clean_text(pretty or ans["text"], valid) if on_topic else "",
               "graph": graph if on_topic and fin.get("show_graph") else None, "path": path if on_topic and fin.get("show_dag") else None,
               "candidates": cands, "sweep": sw if len(cands) > 1 else None}
    except Exception as e:   # noqa: BLE001  the answer agent's work, as it is
        log.warning("pipeline: final agent failed, using the answer: %s: %s", type(e).__name__, e)
        note = "The final step could not run; this is the researcher's answer as written."
        out = {"on_topic": True, "summary": (path or {}).get("bottom_line") or "", "answer": ans["text"], "graph": graph, "path": path,
               "candidates": _place_all(index, sim_candidates._cards_in(ans["cards"], index))}
    add_lab_links(out["graph"]); add_lab_links(out["path"])
    out.update(candidate_question=bool(out["candidates"]), sources=sources if out["on_topic"] else [], note=note, mock=mock)
    yield "final", out
