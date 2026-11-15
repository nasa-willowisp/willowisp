"""The second pass over a chat answer on the sim Main page: the answer made easy to read, and its candidates placed in the
geometry.

After the chat (rag/chat.py with the Goal A context) has answered, the page sends the question, the answer text and the
answer's Goal A cards here. A short Claude call decides whether this is a candidate question (where to put the
extinguisher, which setup to run) and, if it is, lists the candidates the answer proposes as structured data. Every
candidate is placed on its 0.2 m cell of the v4.1 grid with the run library's own rules (open air, the cell it blows
into open, not the candle cell); a point that is not open air is moved to the nearest open cell and says how far. The
page draws them as the first row of the answer, each with a button that puts it in the geometry. The same call returns
the answer reformatted (a short lead, ==highlighted== takeaway, bold key numbers, bullets); it is used only when it adds
no number or citation the original lacks (check_formatted).

  POST /api/sim/candidates  {"question": str, "answer": str, "cards"?: [Goal A cards], "setup"?: {...}}
  -> {"candidate_question": bool, "source": "claude"|"cards", "formatted": the answer made easy to read ("" = keep the original),
      "candidates": [{id, name, why, u, v, w, aim_asked, aim, xyz,
      moved_m, mount, mount_label, agent, flow_l_s, preset, cached, at_flame, outcome}], "dropped": [{name, reason}], "note", "mock"}

Without a Claude key, over the per-visitor limit or on any error, the answer's Goal A cards are used as they are (a
question with no cards is then not a candidate question).
"""
import json
import logging
import math
import os
import re

from fastapi import APIRouter, Body, Request

from . import sim_routes as SR

log = logging.getLogger("willowisp.sim.candidates")
router = APIRouter()

MAX_CANDS = 6
AGENTS = ("CO2", "N2", "He", "Ar", "SF6")           # the Goal A agent catalogue
AIMS = ("auto", "jet", "+x", "-x", "+y", "-y", "+z", "-z")
U_LIM, V_LIM, W_LIM = (-4.0, 3.0), (-0.4, 3.0), (-1.0, 1.8)   # the viewer's clamp
TOOL = "list_candidates"
TIMEOUT_S = 60
FIXED = {"atmosphere": "cabin", "fan_on": True, "hrr_kw": 20, "burn_s": 300, "dm_hatch": "open", "discharge_start_s": 60}


# ---------------------------------------------------------------- frames
def _frame(index: dict):
    g = index.get("geometry") or {}
    c = g.get("candle_xyz") or [2.8, 1.1, -0.7]
    js = 1 if g.get("jet_axis") == "+y" else -1
    return c, js


def world_to_uvw(index: dict, xyz) -> tuple:
    """FDS metres -> (u, v, w), metres from the candle face centre (u aft, v along the jet, w up)."""
    c, js = _frame(index)
    return round(xyz[0] - c[0], 3) + 0.0, round(js * (xyz[1] - c[1]), 3) + 0.0, round(xyz[2] - c[2], 3) + 0.0


# ---------------------------------------------------------------- placing a point
MOUNT_LABEL = {"-z": "on the floor equipment", "+z": "on the ceiling", "-x": "on a fore panel", "+x": "on an aft panel",
               "-y": "on a side wall", "+y": "on a side wall"}
SEARCH_CELLS = 4          # how far place() looks for an open, mounted cell (cells of dx, each way)


def mount_sides(g: dict, cell) -> list:
    """Sides ("+x" ... "-z") on which the cell touches solid structure inside the grid (wall, panel, equipment).
    The candle's own TGK box does not count: a head is not fixed to the burning candle. [] when there is no mask."""
    is_open = SR._require_library()._fluid(g)
    if is_open is None:
        return []
    cc = g.get("candle_cell")
    out = []
    for ax in range(3):
        for sgn in (-1, 1):
            n = list(cell)
            n[ax] += sgn
            if not 0 <= n[ax] < g["shape"][ax] or is_open(tuple(n)):
                continue
            if cc and max(abs(n[a] - cc[a]) for a in range(3)) <= 1:
                continue
            out.append(("+" if sgn > 0 else "-") + "xyz"[ax])
    return out


def place(index: dict, u: float, v: float, w: float, aim: str) -> dict:
    """A fixed head: the point's cell when it is open air AND touches structure (a wall, panel, the floor equipment or
    the ceiling), else the nearest such cell within SEARCH_CELLS (same aim, else aimed at the candle). A point that
    hovers in the open is moved onto the nearest surface.
    -> {u, v, w, aim_asked, aim, xyz, cell, moved_m, mount, mount_label}; ValueError when nothing mounted is near."""
    lib = SR._require_library()
    g = index.get("geometry") or {}
    masked = bool(g.get("fluid_b64"))
    clamp = lambda x, lim: min(lim[1], max(lim[0], float(x)))   # noqa: E731
    u, v, w = clamp(u, U_LIM), clamp(v, V_LIM), clamp(w, W_LIM)

    def at(p, a):
        r = lib.resolve_position(index, {"u": p[0], "v": p[1], "w": p[2], "aim": a})
        sides = mount_sides(g, r["cell"]) if masked else []
        if masked and not sides:
            raise ValueError("ext_position: the nozzle hovers in open air; a fixed head needs a wall, panel or equipment beside it")
        back = ("-" if r["aim"][0] == "+" else "+") + r["aim"][1]   # the surface behind the head, when it faces away from one
        side = (back if back in sides else sides[0]) if sides else None
        return {"u": p[0], "v": p[1], "w": p[2], "aim_asked": a, "aim": r["aim"], "xyz": r["xyz"], "cell": list(r["cell"]),
                "moved_m": round(math.dist(p, (u, v, w)), 2), "mount": side, "mount_label": MOUNT_LABEL.get(side, "")}
    try:
        return at((u, v, w), aim)
    except ValueError as first:
        dx = g.get("dx") or 0.2
        r = range(-SEARCH_CELLS, SEARCH_CELLS + 1)
        steps = sorted({(a, b, c) for a in r for b in r for c in r} - {(0, 0, 0)},
                       key=lambda d: (d[0] ** 2 + d[1] ** 2 + d[2] ** 2, d))
        for d in steps:
            p = (round(u + d[0] * dx, 4), round(v + d[1] * dx, 4), round(w + d[2] * dx, 4))
            for a in ((aim, "auto") if aim != "auto" else ("auto",)):
                try:
                    return at(p, a)
                except ValueError:
                    continue
        raise first


def _library(index: dict, pl: dict, agent: str, flow) -> dict:
    """The preset on the same cell with the same aim, and the done library run of exactly this setting."""
    lib = SR._library_or_none()
    preset = None
    for pid, p in sorted((index.get("positions") or {}).items()):
        if p.get("xyz") and lib is not None and lib._cell(index["geometry"], p["xyz"]) == tuple(pl["cell"]) and (p.get("aim") or p.get("dir")) == pl["aim"]:
            preset = pid
    out = {"preset": preset, "cached": None, "at_flame": None, "outcome": None}
    if lib is None:
        return out
    pos = preset or json.dumps({"u": pl["u"], "v": pl["v"], "w": pl["w"], "aim": pl["aim_asked"]}, separators=(",", ":"))
    try:
        f = lib.nearest(index, dict(FIXED, ext_position=pos, ext_agent=agent, ext_flow_l_s=flow))
    except (ValueError, KeyError, TypeError):
        return out
    run = f.get("run")
    if f.get("match") == "exact" and run and run.get("status") == "done":
        m = run.get("metrics") or {}
        out.update(cached=run["id"], at_flame=m.get("flame_base_max_agent"), outcome=m.get("outcome"))
    return out


# ---------------------------------------------------------------- the inputs
def _cards_in(cards, index: dict) -> list:
    """The answer's accepted Goal A cards with a nozzle, as candidates in (u, v, w)."""
    out = []
    for c in (cards if isinstance(cards, list) else [])[:12]:
        if not isinstance(c, dict) or not c.get("accepted") or not isinstance(c.get("nozzle_xyz"), list) or len(c["nozzle_xyz"]) != 3:
            continue
        try:
            xyz = [float(x) for x in c["nozzle_xyz"]]
        except (TypeError, ValueError):
            continue
        a = c.get("apply") if isinstance(c.get("apply"), dict) else {}
        u, v, w = world_to_uvw(index, xyz)
        out.append({"name": " ".join(str(c.get("name") or "").split())[:60] or "card", "u": u, "v": v, "w": w,
                    "aim": c.get("nozzle_aim") if c.get("nozzle_aim") in AIMS else "auto",
                    "agent": a.get("agent") if a.get("agent") in AGENTS else "CO2",
                    "flow_l_s": a.get("flow") if isinstance(a.get("flow"), (int, float)) and a.get("flow") > 0 else 20,
                    "why": " ".join(str(c.get("why") or "").split())[:240]})
    return out


def _tool() -> dict:
    point = {"type": "object", "additionalProperties": False, "required": ["name", "u", "v", "w", "aim", "agent", "flow_l_s", "why"], "properties": {
        "name": {"type": "string", "description": "A short name for the spot, at most 5 words, e.g. 'aisle, upstream of the jet'"},
        "u": {"type": "number", "description": f"m along +x (aft, toward Soyuz) from the candle face centre, {U_LIM[0]} to {U_LIM[1]}"},
        "v": {"type": "number", "description": f"m along the flame jet (out from the TGK wall across the aisle), {V_LIM[0]} to {V_LIM[1]}"},
        "w": {"type": "number", "description": f"m up from the candle face centre, {W_LIM[0]} to {W_LIM[1]}"},
        "aim": {"type": "string", "enum": list(AIMS), "description": "auto = toward the candle, jet = along the flame, or an axis"},
        "agent": {"type": "string", "enum": list(AGENTS)},
        "flow_l_s": {"type": "number", "description": "Discharge flow, L/s"},
        "why": {"type": "string", "description": "Why, at most 20 words, from the answer"}}}
    return {"name": TOOL, "description": "Format the answer, say whether it proposes extinguisher candidates, and list them.",
            "input_schema": {"type": "object", "additionalProperties": False, "required": ["candidate_question", "candidates", "formatted"], "properties": {
                "formatted": {"type": "string", "description": "The same answer, made easy to read (see the rules); markdown"},
                "candidate_question": {"type": "boolean", "description": "True when the question asks where to put an extinguisher, which setup or runs to try, "
                                       "or the answer proposes nozzle positions; false for a question about facts, data or results"},
                "candidates": {"type": "array", "maxItems": MAX_CANDS, "items": point, "description": "Empty when candidate_question is false; best first"}}}}


def _system(index: dict, cards: list) -> str:
    c, _ = _frame(index)
    cd = "\n".join(f"  - {x['name']}: u {x['u']}, v {x['v']}, w {x['w']}, aim {x['aim']}, {x['agent']} {x['flow_l_s']} L/s; {x['why']}" for x in cards) or "  (none)"
    return ("You read one answer from a fire-safety assistant on a simulation page of the 1997 Mir Kvant-1 oxygen-candle fire and turn "
            f"it into data. Call {TOOL} once.\n\n"
            "First decide: is this a candidate question? It is when the user asks where to put an extinguisher, what to simulate or "
            "which setup to try, or when the answer proposes nozzle positions to run. It is not when the user asks about facts, test "
            "data or a result already on screen.\n\n"
            "Second, rewrite the answer so it is easy to read at a glance (formatted), in markdown: open with the answer in one or two "
            "sentences; put the single most important takeaway in ==double equals== (shown highlighted, at most two highlights); "
            "**bold** the key numbers, gases, places and study names; use short bullets for lists of reasons or options; keep "
            "paragraphs to two or three sentences. Keep every fact, number, caveat and citation marker like [3] exactly as written, "
            "and add nothing: no new facts, numbers or citations. Do not drop the limits of the evidence. No headings.\n\n"
            "Third, if it is a candidate question, list the candidates the answer proposes (at most 6, best first): the run cards below when there are any, plus "
            "any other spot the answer clearly recommends. Do not invent spots the answer does not support. Copy the reason from the answer.\n\n"
            "Coordinates: (u, v, w) in metres from the candle face centre: u along +x (aft, toward the Soyuz hatch at x = 5.8 m; the core "
            f"hatch and the fan are at x = 0), v along the flame jet (out from the left wall across the aisle, toward -y), w up. The candle "
            f"face is at x = {c[0]}, y = {c[1]}, z = {c[2]} m. The open aisle is about v 0..2.6, w -0.15..1.7; the floor equipment top is at "
            "w = -0.17, side walls at v = -0.4 and v = 2.6. Each point is snapped to a 0.2 m cell in open air.\n"
            "Every candidate is a FIXED head mounted on structure, never hovering in the open: put it right against a side wall, a "
            "panel, the floor equipment or the ceiling (within 0.2 m of the surface), aimed away from it. The server moves a "
            "hovering point onto the nearest surface.\n"
            "Name each candidate by where it is (e.g. 'aisle, upstream of the jet'), never by a preset id like P1-P7, and take its "
            "reason from the PSI evidence in the answer, not from any simulation result.\n\n"
            f"Run cards of this answer:\n{cd}")


def _ask(system: str, user: str):
    import anthropic   # noqa: PLC0415  only when Claude is used
    client = anthropic.Anthropic(timeout=TIMEOUT_S, max_retries=0)
    msg = client.beta.messages.create(model=SR.RECOMMEND_MODEL, max_tokens=8000, system=system, tools=[_tool()],
                                      tool_choice={"type": "auto", "disable_parallel_tool_use": True},   # forced tool choice: 400 on Sonnet 5.5
                                      messages=[{"role": "user", "content": user + f"\n\nCall {TOOL} exactly once."}],
                                      output_config={"effort": "low"}, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    if getattr(msg, "stop_reason", None) == "refusal":
        raise ValueError("the model declined")
    for b in msg.content:
        if getattr(b, "type", None) == "tool_use" and getattr(b, "name", "") == TOOL:
            return b.input
    raise ValueError(f"no tool call (stop_reason {getattr(msg, 'stop_reason', None)})")


NUM = re.compile(r"\d+(?:[.,]\d+)?")
CITE = re.compile(r"\[(\d+(?:\s*[,\u2013-]\s*\d+)*)\]")


def _cite_set(text: str) -> set:
    out = set()
    for m in CITE.finditer(text or ""):
        for part in re.split(r"\s*,\s*", m.group(1)):
            r = [int(x) for x in re.split(r"\s*[\u2013-]\s*", part) if x.strip().isdigit()]
            out.update(range(r[0], r[-1] + 1) if len(r) == 2 and 0 <= r[1] - r[0] < 20 else r)
    return out


def check_formatted(original: str, formatted: str) -> str:
    """The formatted answer when it keeps to the original: no number or citation that the original lacks, every
    citation kept, and a length within 60-160 % of the original. Else ""."""
    f = (formatted or "").strip()
    if not f or not original.strip():
        return ""
    if not (0.6 <= len(f) / max(1, len(original)) <= 1.6):
        return ""
    if _cite_set(f) != _cite_set(original):
        return ""
    plain = lambda t: CITE.sub(" ", t)   # noqa: E731  citation numbers are checked above
    have = set(NUM.findall(plain(original)))
    if any(n not in have for n in NUM.findall(plain(f))):
        return ""
    return f


def _clean(raw) -> tuple:
    if not isinstance(raw, dict) or not isinstance(raw.get("candidate_question"), bool):
        raise ValueError("no decision")
    out = []
    for c in (raw.get("candidates") or [])[:MAX_CANDS] if raw["candidate_question"] else []:
        if not isinstance(c, dict):
            continue
        try:
            u, v, w = (float(c.get(k)) for k in ("u", "v", "w"))
        except (TypeError, ValueError):
            continue
        if not all(math.isfinite(x) for x in (u, v, w)):
            continue
        flow = c.get("flow_l_s")
        out.append({"name": " ".join(str(c.get("name") or "").split())[:60] or "spot", "u": u, "v": v, "w": w,
                    "aim": c.get("aim") if c.get("aim") in AIMS else "auto", "agent": c.get("agent") if c.get("agent") in AGENTS else "CO2",
                    "flow_l_s": float(flow) if isinstance(flow, (int, float)) and 0 < flow <= 500 else 20,
                    "why": " ".join(str(c.get("why") or "").split())[:240]})
    return raw["candidate_question"], out, str(raw.get("formatted") or "")


@router.post("/api/sim/candidates")
def sim_candidates(request: Request, body=Body(...)):
    if not isinstance(body, dict):
        SR._bad('body must be {"question": str, "answer": str, "cards"?: [...]}')
    question, answer = body.get("question") or "", body.get("answer") or ""
    if not isinstance(question, str) or not isinstance(answer, str) or len(question) > 4000 or len(answer) > 40000:
        SR._bad("question and answer must be text (question at most 4000, answer at most 40000 characters)")
    index, mock = SR.load_index()
    cards = _cards_in(body.get("cards"), index)
    note, source, formatted = "", "cards", ""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        note = "Taken from the answer's run cards (no Claude key on this server)."
    elif not SR._allow_claude(SR._client_ip(request)):
        note = "Taken from the answer's run cards (Claude limit reached)."
    if not note:
        try:
            is_q, picked, formatted = _clean(_ask(_system(index, cards), f"Question: {question[:2000]}\n\nAnswer:\n{answer[:12000]}"))
            formatted = check_formatted(answer, formatted)
            source = "claude"
        except Exception as e:   # noqa: BLE001
            log.warning("candidates: Claude unavailable, using the cards: %s: %s", type(e).__name__, e)
            note, is_q, picked = "Taken from the answer's run cards (Claude could not be used just now).", bool(cards), cards
    else:
        is_q, picked = bool(cards), cards
    placed, dropped, seen = [], [], set()
    for c in picked:
        try:
            pl = place(index, c["u"], c["v"], c["w"], c["aim"])
        except ValueError as e:
            dropped.append({"name": c["name"], "reason": str(e)})
            continue
        key = (tuple(pl["cell"]), pl["aim"], c["agent"], c["flow_l_s"])
        if key in seen:
            continue
        seen.add(key)
        flow = int(c["flow_l_s"]) if float(c["flow_l_s"]).is_integer() else c["flow_l_s"]
        placed.append(dict(pl, id=f"C{len(placed) + 1}", name=c["name"], why=c["why"], agent=c["agent"], flow_l_s=flow,
                           **_library(index, pl, c["agent"], flow)))
    return SR.SimJSON({"candidate_question": bool(is_q and placed), "source": source, "formatted": formatted, "candidates": placed, "dropped": dropped,
                       "note": note, "mock": mock}, headers=SR._mock_headers(mock))
