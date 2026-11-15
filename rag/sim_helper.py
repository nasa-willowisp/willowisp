"""The helper AI of the Mir simulation (Main page): candidates worth simulating, reasoned from the PSI data.

The library cannot hold every nozzle position, agent and flow, so the helper reads the PSI evidence the app
already carries (the Lab files under graph/data/) and proposes what to simulate, with the reason for each
candidate cited to the tests behind it, and the tests drawn beside the words. When the runs are done it reads
their numbers and writes a brief summary next to the same evidence.

Mounted by rag/sim_routes.mount (so the standalone sim server has it too).

Routes
  POST /api/sim/helper/plan     {"question"?: str, "settings"?: {devices: {fan_on, hrr_kw, ext}}}
                                -> {"source": "claude"|"rules", "question", "bottom_line",
                                    "sections": [{"id": "agent"|"position"|"flow", "title", "pick", "candidates",
                                                  "rationale" (with [n] cites), "cites": [n], "chart": {...}}],
                                    "evidence": [{"n", "id", "study", "label", "lab", "doc", "doc_name"}],
                                    "runs": [{"ext_position", "ext_agent", "ext_flow_l_s", "cached": bool, "run": id|null}],
                                    "fixed": {...}, "levels": {...}, "speeds": {...}, "note", "mock"}
  POST /api/sim/helper/summary  {"run_ids": [ids], "question"?: str}
                                -> {"source", "summary", "best", "ranking", "rows", "flex_limits", "thresholds", "mock"}
  GET  /api/sim/helper/evidence the evidence packs alone (what the plan's charts are drawn from)

Every number the charts show comes from the Lab files or the run library; Claude only writes the words and
chooses among the levels the library knows. Without an API key, over the per-visitor limit, or on any error
the plan and the summary come from built-in rules and say so in "note".
"""
import csv
import json
import logging
import math
import os
import re
import threading
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Body, HTTPException, Request

from . import sim_routes as SR

log = logging.getLogger("willowisp.sim.helper")
router = APIRouter()

ROOT = SR.ROOT
GRAPH = ROOT / "graph" / "data"
FLEX_CSV = ROOT / "data_preprocessed" / "psi-69_preprocess.csv"
PDF_DIR = ROOT / "data" / "pdfs"
TABLES = ROOT / "data" / "psi_tables"

AGENTS = ("CO2", "N2", "He")
FLOWS = (2, 6, 20, 60)                       # L/s, the case's flow levels (conditions.json)
AGENT_REACHED, AGENT_PARTIAL = 0.20, 0.05    # the outcome badge (desk decision D3)
SECTIONS = ("agent", "position", "flow")
TITLES = {"agent": "Agent", "position": "Nozzle position", "flow": "Discharge flow"}
MAX_RUNS = 8
MAX_WORDS = 70
STUDY = {"psi-69": ("PSI-69", "FLEX"), "psi-26": ("PSI-26", "BASS"), "saffire": ("PSI-98", "Saffire")}
_lock = threading.Lock()


# ---------------------------------------------------------------- Lab files (the evidence)

def _lab(name: str) -> list:
    p = GRAPH / f"{name}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("tests") or []
    except (OSError, ValueError):
        return []


@lru_cache(maxsize=1)
def _flex_sheets() -> dict:
    """Lab test id -> (FLEX number, summary PDF path for /pdf/) from the team's preprocessed FLEX table."""
    out = {}
    if not FLEX_CSV.is_file():
        return out
    with open(FLEX_CSV, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            pdf = (r.get("summary_pdf") or "").strip()
            path = PDF_DIR / "PSI-69_FLEX" / pdf if pdf else None
            out[r["test_id"]] = (r.get("flex_no") or "", f"data/pdfs/PSI-69_FLEX/{pdf}" if path and path.is_file() else "")
    return out


def _table_href(acc: str) -> str:
    d = TABLES / acc
    if d.is_dir():
        for p in sorted(d.glob("*.csv")):
            return f"/psi-table/{quote(acc)}/{quote(p.name)}"
    return ""


def _lab_href(key: str, test_id: str) -> str:
    return f"/lab?d={key}#{quote(str(test_id), safe='')}"


def _ev(key: str, test_id: str, label: str, doc: str = "", doc_name: str = "") -> dict:
    acc, acr = STUDY[key]
    return {"id": str(test_id), "study": acc, "acronym": acr, "label": label, "lab": _lab_href(key, test_id),
            "doc": doc, "doc_name": doc_name}


def _flex_doc(test_id: str) -> tuple[str, str]:
    no, path = _flex_sheets().get(test_id, ("", ""))
    if path:
        return f"/pdf/{path}", f"{no} summary sheet"
    t = _table_href("PSI-69")
    return t, "PSI-69 experimental table" if t else ""


OUT_TEXT = {"se": "went out by itself", "ft": "burned until the flow was cut", "none": "no sustained flame"}


def flex_pack() -> dict:
    """FLEX (PSI-69) droplet tests at 1 atm with a scored outcome: points per agent (x = agent % in the
    atmosphere, y = O2 %), and per agent and fuel the lowest-O2 test that still burned (the limit)."""
    pts, limits = [], {}
    for t in _lab("psi-69"):
        p, out = t.get("p"), t.get("out")
        if not isinstance(p, (int, float)) or not (0.9 <= p <= 1.1) or out not in OUT_TEXT or not isinstance(t.get("o2"), (int, float)):
            continue
        base = str(t.get("base") or "")
        if t.get("co2"):
            agent, x = "CO2", float(t["co2"])
        elif t.get("he"):
            agent, x = "He", float(t["he"])
        elif base == "N2":
            agent, x = "N2", round(100.0 - float(t["o2"]), 1)
        else:
            continue
        rec = {"id": t["id"], "agent": agent, "fuel": t.get("fuel") or "", "o2": float(t["o2"]), "x": x, "out": out,
               "end": t.get("endMode") or "", "lab": _lab_href("psi-69", t["id"])}
        pts.append(rec)
        if out in ("se", "ft"):
            k = (agent, rec["fuel"])
            if k not in limits or rec["o2"] < limits[k]["o2"] or (rec["o2"] == limits[k]["o2"] and rec["x"] > limits[k]["x"]):
                limits[k] = rec
    lim = [{"agent": a, "fuel": f, "o2": r["o2"], "agent_pct": r["x"], "id": r["id"], "lab": r["lab"]}
           for (a, f), r in sorted(limits.items())]
    return {"points": pts, "limits": lim}


def _bass_result(text: str) -> str:
    s = str(text or "").lower()
    return "out" if s.startswith("extinguished") else "partial" if s.startswith("partial") else "not"


BASS_END = {"flow off": "out: air stopped", "low flow": "out: air lowered", "n2": "out: N2 jet", "self extinguished": "went out by itself",
            "burnout": "burned out", "burnout or low flow": "burned out", "not ignited": "no flame", "not sustained": "no flame"}


def bass_pack() -> dict:
    """BASS (PSI-26): the 18 nitrogen-jet attempts and every burn's air speed with how it ended."""
    jets, burns = [], []
    for t in _lab("psi-26"):
        air, o2 = t.get("air"), t.get("o2")
        if t.get("n2"):
            jets.append({"id": t["id"], "fuel": t.get("fuel") or "", "air": air, "o2": o2, "result": _bass_result(t["n2"]),
                         "text": str(t["n2"])[:140], "lab": _lab_href("psi-26", t["id"])})
        end = t.get("endMode")
        if isinstance(air, (int, float)) and isinstance(o2, (int, float)) and end in BASS_END:
            burns.append({"id": t["id"], "fuel": t.get("fuel") or "", "air": float(air), "o2": float(o2), "end": BASS_END[end],
                          "dir": t.get("dir") or "", "lab": _lab_href("psi-26", t["id"])})
    tally = {k: sum(1 for j in jets if j["result"] == k) for k in ("out", "partial", "not")}
    return {"jets": jets, "jet_tally": tally, "burns": burns}


def saffire_pack() -> list:
    out = []
    for t in _lab("saffire"):
        if not isinstance(t.get("air"), (int, float)):
            continue
        out.append({"id": t["id"], "mission": t.get("mission") or "", "fuel": t.get("fuel") or "", "dir": t.get("dir") or "",
                    "air": float(t["air"]), "o2": t.get("o2"), "out": t.get("out") or "", "end": str(t.get("endDetail") or "")[:120],
                    "lab": _lab_href("saffire", t["id"])})
    return out


def speeds(index: dict) -> dict:
    """Air and jet speeds the simulation implies, cm/s: the fan's mean cabin air speed at the fire (fan flow over the
    open cross-section there, from the index geometry) and the nozzle face speed of each flow level (one 0.2 m cell)."""
    g = index.get("geometry") or {}
    dx = g.get("dx") or 0.2
    fan = 0.065
    for r in index.get("runs", []):
        v = (r.get("params") or {}).get("fan_flow_m3_s")
        if isinstance(v, (int, float)) and v > 0:
            fan = float(v)
            break
    cabin = None
    lib = SR._library_or_none()
    is_open = lib._fluid(g) if lib is not None and hasattr(lib, "_fluid") and g.get("fluid_b64") else None
    if is_open and g.get("candle_cell") and g.get("shape"):
        i = g["candle_cell"][0]
        n = sum(1 for j in range(g["shape"][1]) for k in range(g["shape"][2]) if is_open((i, j, k)))
        if n:
            cabin = round(fan / (n * dx * dx) * 100, 1)
    jet = {str(q): round(q / 1000.0 / (dx * dx) * 100, 1) for q in FLOWS}
    return {"cabin_air_cm_s": cabin, "fan_m3_s": fan, "jet_cm_s": jet, "nozzle_cell_m": dx}


def evidence_packs(index: dict) -> dict:
    return {"flex": flex_pack(), "bass": bass_pack(), "saffire": saffire_pack(), "speeds": speeds(index)}


# ---------------------------------------------------------------- the numbered evidence list

def _agent_text(a: str) -> str:
    return {"CO2": "CO₂", "N2": "N₂", "He": "He"}.get(a, a)


def evidence_list(packs: dict) -> list:
    """The numbered items a plan may cite: FLEX limits per agent and fuel, the BASS jet attempts (as one item plus the
    two that put the flame out), BASS low-flow extinctions, and the Saffire burns that ended with the fan."""
    items = []
    for lm in packs["flex"]["limits"]:
        what = (f"N₂ only: {lm['fuel']} still burned at {lm['o2']:g} % O₂" if lm["agent"] == "N2"
                else f"{lm['fuel']} still burned at {lm['o2']:g} % O₂ with {lm['agent_pct']:g} % {_agent_text(lm['agent'])}")
        doc, name = _flex_doc(lm["id"])
        items.append(dict(_ev("psi-69", lm["id"], "FLEX " + what, doc, name), agent=lm["agent"], fuel=lm["fuel"]))
    b = packs["bass"]
    t = b["jet_tally"]
    bass_doc = _table_href("PSI-26")
    if b["jets"]:
        items.append(dict(_ev("psi-26", "jets", f"BASS: {len(b['jets'])} N₂-jet attempts at a flame: {t['out']} put out, "
                              f"{t['partial']} partly, {t['not']} not", bass_doc, "PSI-26 experimental table" if bass_doc else ""),
                          lab="/lab?d=psi-26", kind="jet"))
        for j in b["jets"]:
            if j["result"] == "out":
                items.append(dict(_ev("psi-26", j["id"], f"BASS {j['fuel']} at {j['air']:g} cm/s air: N₂ jet put it out", bass_doc,
                                      "PSI-26 experimental table" if bass_doc else ""), kind="jet"))
    low = [x for x in b["burns"] if x["end"] in ("out: air lowered", "out: air stopped")]
    if low:
        slow = [x for x in low if x["end"] == "out: air lowered" and x["air"] > 0] or low
        lo = min(slow, key=lambda x: x["air"])
        items.append(dict(_ev("psi-26", lo["id"], f"BASS: {len(low)} burns went out when the air flow was lowered or stopped "
                              f"({lo['fuel']} at {lo['air']:g} cm/s, for one)", bass_doc, "PSI-26 experimental table" if bass_doc else ""), kind="flow"))
    sdoc = _table_href("PSI-98")
    for s in packs["saffire"]:
        if "fan" in s["end"].lower() and s["out"] == "ft":
            items.append(dict(_ev("saffire", s["id"], f"{s['mission']} {s['fuel']} ({s['dir']}, {s['air']:g} cm/s) burned until the fan stopped",
                                  sdoc, "PSI-98 experimental table" if sdoc else ""), kind="flow"))
    for n, it in enumerate(items, 1):
        it["n"] = n
    return items


# ---------------------------------------------------------------- the library side

def _levels(index: dict) -> dict:
    pos = [v for v in (index.get("factors") or {}).get("ext_position") or [] if v is None or isinstance(v, str)]
    if not pos:
        pos = [None] + sorted(index.get("positions") or {})
    agents = list(AGENTS) + [a for a in (index.get("factors") or {}).get("ext_agent") or [] if isinstance(a, str) and a not in AGENTS]
    flows = sorted({float(q) for q in FLOWS} | {float(q) for q in (index.get("factors") or {}).get("ext_flow_l_s") or [] if isinstance(q, (int, float))})
    return {"ext_position": ["none" if v is None else v for v in pos], "ext_agent": agents,
            "ext_flow_l_s": [int(q) if q.is_integer() else q for q in flows]}


def _positions(index: dict) -> list:
    done = {}
    for r in index.get("runs", []):
        ext = (r.get("params") or {}).get("ext")
        if r.get("status") == "done" and ext and isinstance(ext.get("position"), str):
            done.setdefault(ext["position"], r)
    out = []
    for pid, p in sorted((index.get("positions") or {}).items()):
        r = done.get(pid)
        m = (r or {}).get("metrics") or {}
        out.append({"id": pid, "label": p.get("label", pid), "about": p.get("about", ""), "aim": p.get("aim") or p.get("dir") or "",
                    "cached": r is not None, "agent_at_flame": m.get("flame_base_max_agent"), "outcome": m.get("outcome")})
    return out


def _canon_settings(settings) -> dict:
    s = settings if isinstance(settings, dict) else {}
    if isinstance(s.get("devices"), dict):
        s = dict(s, **s["devices"])
    ext = s.get("ext") if isinstance(s.get("ext"), dict) else None
    return {"fan_on": s.get("fan_on") is not False, "hrr_kw": s.get("hrr_kw") if SR._is_num(s.get("hrr_kw")) else 20,
            "burn_s": s.get("burn_s") if SR._is_num(s.get("burn_s")) else 300,
            "dm_hatch": "closed" if s.get("dm_hatch") == "closed" else "open", "ext": ext}


def _fixed(settings: dict) -> dict:
    return {"atmosphere": "cabin", "fan_on": settings["fan_on"], "hrr_kw": settings["hrr_kw"], "burn_s": settings["burn_s"],
            "dm_hatch": settings["dm_hatch"], "discharge_start_s": 60}


def _mark_cached(index: dict, runs: list, fixed: dict) -> list:
    """Each candidate run with the id of the done library run that is exactly it, or null."""
    lib = SR._library_or_none()
    out = []
    for r in runs:
        q = dict(fixed, ext_position=r["ext_position"])
        if r["ext_position"] != "none":
            q.update(ext_agent=r["ext_agent"], ext_flow_l_s=r["ext_flow_l_s"])
        else:
            q.pop("discharge_start_s", None)   # a discharge factor would ask for an extinguisher
        hit = None
        if lib is not None:
            try:
                f = lib.nearest(index, q)
                if f.get("match") == "exact" and f.get("run") and f["run"].get("status") == "done":
                    hit = f["run"]["id"]
            except (ValueError, KeyError, TypeError):
                hit = None
        out.append(dict(r, cached=hit is not None, run=hit))
    return out


def _match(levels: list, v):
    """SR._level_match, also taking a number written as text ("20", "20 L/s", "6.0")."""
    m = SR._level_match(levels, v)
    if m is not SR._NO or not isinstance(v, str):
        return m
    num = re.match(r"\s*([-+]?\d+(?:\.\d+)?)", v)
    return SR._level_match(levels, float(num.group(1))) if num else SR._NO


def _run_key(r: dict) -> tuple:
    return (r["ext_position"], r["ext_agent"] if r["ext_position"] != "none" else None, r["ext_flow_l_s"] if r["ext_position"] != "none" else None)


def _norm_run(r, levels: dict, default_agent: str, default_flow) -> dict | None:
    if not isinstance(r, dict):
        return None
    pos = r.get("ext_position")
    pos = "none" if pos is None or str(pos).strip().lower() in SR.NONE_WORDS else str(pos).strip().upper()
    if pos not in levels["ext_position"]:
        return None
    agent = _match(levels["ext_agent"], r.get("ext_agent") if r.get("ext_agent") is not None else default_agent)
    flow = _match(levels["ext_flow_l_s"], r.get("ext_flow_l_s") if r.get("ext_flow_l_s") is not None else default_flow)
    if agent is SR._NO or flow is SR._NO:
        return None
    return {"ext_position": pos, "ext_agent": agent, "ext_flow_l_s": flow}


# ---------------------------------------------------------------- charts (data only; drawn in the browser)

def _charts(packs: dict, pick: dict, speeds_: dict, positions: list) -> dict:
    fx = packs["flex"]
    return {
        "agent": {"type": "flex_agents", "points": fx["points"], "limits": fx["limits"], "reached_pct": AGENT_REACHED * 100,
                  "partial_pct": AGENT_PARTIAL * 100, "pick": pick.get("agent"), "lab": "/lab?d=psi-69"},
        "position": {"type": "bass_jets", "jets": packs["bass"]["jets"], "tally": packs["bass"]["jet_tally"], "positions": positions,
                     "pick": pick.get("position"), "lab": "/lab?d=psi-26"},
        "flow": {"type": "air_speeds", "burns": packs["bass"]["burns"], "saffire": packs["saffire"], "cabin_air_cm_s": speeds_["cabin_air_cm_s"],
                 "jet_cm_s": speeds_["jet_cm_s"], "pick": pick.get("flow"), "lab": "/lab?d=psi-26"},
    }


# ---------------------------------------------------------------- rules (the fallback plan)

def _cites(items: list, pred) -> list:
    return [it["n"] for it in items if pred(it)]


def rules_plan(question: str, settings: dict, levels: dict, items: list, positions: list, speeds_: dict) -> dict:
    cur = settings["ext"] or {}
    agent = cur.get("agent") if cur.get("agent") in levels["ext_agent"] else "CO2"
    flow = SR._level_match(levels["ext_flow_l_s"], cur.get("flow_l_s")) if cur.get("flow_l_s") is not None else SR._NO
    if flow is SR._NO:
        flow = 20 if 20 in levels["ext_flow_l_s"] else levels["ext_flow_l_s"][-1]
    co2 = _cites(items, lambda it: it.get("agent") == "CO2")
    n2 = _cites(items, lambda it: it.get("agent") == "N2")
    he = _cites(items, lambda it: it.get("agent") == "He")
    jets = _cites(items, lambda it: it.get("kind") == "jet")
    flows = _cites(items, lambda it: it.get("kind") == "flow")
    c = lambda ns: " ".join(f"[{n}]" for n in ns)   # noqa: E731
    jetlike = [p["id"] for p in positions if p["aim"] and p["id"] != "P6"]
    pos_c = [p for p in ["P4", "P5", "P1"] if p in levels["ext_position"]] or jetlike[:3]
    cand_pos = ["none"] + pos_c
    for p in positions:
        if p["cached"] and p["id"] not in cand_pos and len(cand_pos) < MAX_RUNS:
            cand_pos.append(p["id"])
    sections = [
        {"id": "agent", "pick": agent, "candidates": [a for a in ("CO2", "N2", "He") if a in levels["ext_agent"]],
         "rationale": (f"CO₂ is the strongest diluent per mole: FLEX droplets stopped burning at a higher oxygen level with CO₂ than with "
                       f"nitrogen or helium {c(co2)}. Nitrogen needs the most gas {c(n2)}; helium wins per kilogram but needs a large "
                       f"volume fraction {c(he)}. The library has CO₂ runs; N₂ and He are candidates to simulate next.")},
        {"id": "position", "pick": pos_c[0] if pos_c else "none", "candidates": cand_pos,
         "rationale": (f"A gas jet must reach the flame base: BASS N₂ jets aimed at a flame mostly failed or only blew off part of it "
                       f"{c(jets)}. Try the spots that blow into or along the jet ({', '.join(pos_c)}) and the control with no "
                       f"extinguisher; the flooding spot at the hatch puts CO₂ at the crew, not the flame.")},
        {"id": "flow", "pick": flow, "candidates": [q for q in levels["ext_flow_l_s"]],
         "rationale": (f"Flames in orbit die when the flow around them drops {c(flows)}, but a discharge is its own flow: "
                       f"{flow:g} L/s through one nozzle cell is {speeds_['jet_cm_s'].get(str(int(flow)), '?')} cm/s, far above the "
                       f"{speeds_['cabin_air_cm_s'] or '?'} cm/s cabin air at the fire, so it can entrain air as well as dilute. "
                       f"20 L/s is three times the flame's own air intake; 2 and 6 L/s are the gentle alternatives.")},
    ]
    runs = [{"ext_position": p, "ext_agent": agent, "ext_flow_l_s": flow} for p in cand_pos[:MAX_RUNS]]
    bottom = "Start with CO₂ at 20 L/s from the spots that blow at the flame, against a no-extinguisher control."
    return {"sections": sections, "runs": runs, "bottom_line": bottom}


# ---------------------------------------------------------------- Claude

PLAN_TOOL_NAME = "propose_plan"


def _plan_tool(levels: dict) -> dict:
    sec = {"type": "object", "additionalProperties": False, "required": ["id", "pick", "candidates", "rationale"], "properties": {
        "id": {"type": "string", "enum": list(SECTIONS)},
        "pick": {"type": ["string", "number"], "description": "The level you recommend first (a value from that factor's levels)"},
        "candidates": {"type": "array", "minItems": 1, "maxItems": 8, "items": {"type": ["string", "number"]},
                       "description": "Levels worth simulating, best first, from that factor's levels only"},
        "rationale": {"type": "string", "description": f"At most {MAX_WORDS} words, plain language, citing evidence items as [E3]"}}}
    return {"name": PLAN_TOOL_NAME,
            "description": "Propose what to simulate next for an extinguisher in the Kvant-1 fire: one section per factor, and the runs.",
            "input_schema": {"type": "object", "additionalProperties": False, "required": ["sections", "runs", "bottom_line"], "properties": {
                "bottom_line": {"type": "string", "description": "The plan in one sentence, at most 30 words"},
                "sections": {"type": "array", "minItems": 3, "maxItems": 3, "items": sec},
                "runs": {"type": "array", "minItems": 1, "maxItems": MAX_RUNS, "items": {"type": "object", "additionalProperties": False,
                         "required": ["ext_position"], "properties": {
                             "ext_position": {"type": "string", "enum": levels["ext_position"]},
                             "ext_agent": {"type": "string", "enum": levels["ext_agent"]},
                             "ext_flow_l_s": {"type": "number", "enum": levels["ext_flow_l_s"]}}}}}}}


def _plan_system(index: dict, levels: dict, items: list, positions: list, speeds_: dict, fixed: dict) -> str:
    ev = "\n".join(f"  E{it['n']}: {it['label']} ({it['study']})" for it in items)
    pos = "\n".join(f"  {p['id']}: {p['label']} - {p['about']}; blows {p['aim'] or '?'}"
                    + ("; simulated" + (f", CO2 at the flame {p['agent_at_flame'] * 100:.0f} %" if isinstance(p.get("agent_at_flame"), (int, float)) else "")
                       if p["cached"] else "; not simulated yet") for p in positions)
    lv = "\n".join(f"  {f}: {json.dumps(v)}" for f, v in levels.items())
    jets = ", ".join(f"{q} L/s = {v} cm/s" for q, v in speeds_["jet_cm_s"].items())
    return (
        "You are the planning helper of a fire-simulation workbench for the 1997 Mir Kvant-1 oxygen-candle fire (NIST FDS, "
        "a 20 kW jet flame from the candle, cabin fan on). The user wants to know where to put an inert-gas extinguisher, "
        "which gas, and at what flow. Not every setting can be simulated, so you propose candidates worth running, reasoned "
        "from NASA PSI flight tests. Call propose_plan once.\n\n"
        "Rules: one section each for agent, position and flow. Pick and candidates must be levels from the lists below. "
        f"Every rationale is at most {MAX_WORDS} words of plain language and cites the evidence items as [E1], [E2] ... "
        "Use only the items listed; do not invent tests or numbers. Say plainly what the evidence does not cover "
        "(FLEX burned droplets, BASS and Saffire burned solids; none is a candle jet). "
        f"Runs: at most {MAX_RUNS}, each a position (\"none\" = no extinguisher, the control) with agent and flow; prefer settings "
        "the library has simulated when the question does not need others, and include the control.\n\n"
        f"Pinned: {', '.join(f'{k}={json.dumps(v)}' for k, v in fixed.items())}. Discharge lasts 20 s.\n\n"
        f"Levels:\n{lv}\n\nNozzle positions (the library's presets):\n{pos}\n\n"
        f"Speeds: cabin air at the fire about {speeds_['cabin_air_cm_s']} cm/s (fan {speeds_['fan_m3_s']} m3/s); "
        f"nozzle face speed per flow: {jets}. The flame's own air intake is about 5.8 L/s.\n\n"
        f"Evidence items:\n{ev}\n\n"
        "Known from the simulations so far: the candle's hot oxygen jet re-lights what a short CO2 burst knocks down; "
        "the candle oxygen is a tracer, so every result is a best case for the extinguisher; the outcome badge is the CO2 "
        f"fraction reaching the flame base (reached at {AGENT_REACHED:.0%}, the FLEX CO2 level)."
    )


def _validate_plan(out, levels: dict, items: list) -> dict:
    if not isinstance(out, dict) or not isinstance(out.get("sections"), list) or not isinstance(out.get("runs"), list):
        raise ValueError("no sections or runs")
    ns = {it["n"] for it in items}
    secs = {}
    for s in out["sections"]:
        if not isinstance(s, dict) or s.get("id") not in SECTIONS:
            raise ValueError("bad section")
        f = {"agent": "ext_agent", "position": "ext_position", "flow": "ext_flow_l_s"}[s["id"]]
        lv = levels[f]
        cands = []
        for v in s.get("candidates") or []:
            m = _match(lv, "none" if v is None else v)
            if m is SR._NO:
                raise ValueError(f"level {v!r} is not in the library for {f}")
            if m not in cands:
                cands.append(m)
        pick = _match(lv, s.get("pick"))
        if pick is SR._NO or not cands:
            raise ValueError(f"bad pick or candidates for {s['id']}")
        if pick not in cands:
            cands.insert(0, pick)
        text = str(s.get("rationale") or "").strip()
        if not text:
            raise ValueError("empty rationale")
        cites = []

        def sub(m):
            n = int(m.group(1))
            if n not in ns:
                return ""
            if n not in cites:
                cites.append(n)
            return f"[{n}]"
        text = re.sub(r"\[E(\d+)\]", sub, text)
        text = re.sub(r"\s{2,}", " ", text).strip()
        secs[s["id"]] = {"id": s["id"], "pick": pick, "candidates": cands, "rationale": text[:600], "cites": cites}
    if set(secs) != set(SECTIONS):
        raise ValueError("a section is missing")
    agent, flow = secs["agent"]["pick"], secs["flow"]["pick"]
    runs, seen = [], set()
    for r in out["runs"][:MAX_RUNS]:
        n = _norm_run(r, levels, agent, flow)
        if n is None:
            raise ValueError("a run is not in the library's levels")
        if _run_key(n) not in seen:
            seen.add(_run_key(n))
            runs.append(n)
    if not runs:
        raise ValueError("no runs")
    bottom = str(out.get("bottom_line") or "").strip()
    if not bottom:
        raise ValueError("no bottom line")
    return {"sections": [secs[k] for k in SECTIONS], "runs": runs, "bottom_line": " ".join(bottom.split())[:240]}


def _ask_claude(system: str, tool: dict, user: str):
    import anthropic   # noqa: PLC0415  imported here so the module stays light without the package
    client = anthropic.Anthropic(timeout=SR.RECOMMEND_TIMEOUT_S, max_retries=0)
    # Forced tool choice ("tool" / "any") is a 400 on Claude Sonnet 5.5 and Opus 5.5: ask with "auto" and say so in the
    # prompt; a reply without the call is an error the caller turns into the rules answer. The server-side fallback
    # re-runs a refused request on another model inside the same call.
    msg = client.beta.messages.create(model=SR.RECOMMEND_MODEL, max_tokens=2048, system=system, tools=[tool],
                                      tool_choice={"type": "auto", "disable_parallel_tool_use": True},
                                      messages=[{"role": "user", "content": user + f"\n\nReply by calling {tool['name']} exactly once."}],
                                      betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    if getattr(msg, "stop_reason", None) == "refusal":
        raise ValueError("the model declined")
    for block in msg.content:
        if getattr(block, "type", None) == "tool_use" and getattr(block, "name", "") == tool["name"]:
            return block.input
    raise ValueError("no tool call in the reply")


def _claude_or_note(request: Request):
    """"" when Claude may be asked now, else the note saying why the rules answer instead."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return "Written by built-in rules (no Claude key on this server)."
    if not SR._allow_claude(SR._client_ip(request)):
        return f"Written by built-in rules (limit of {SR.RECOMMEND_PER_HOUR} Claude calls per hour reached)."
    return ""


# ---------------------------------------------------------------- routes

def _finish_plan(plan: dict, levels: dict, items: list, packs: dict, positions: list, speeds_: dict, fixed: dict, index: dict,
                 question: str, source: str, note: str, mock: bool) -> dict:
    pick = {s["id"]: s["pick"] for s in plan["sections"]}
    charts = _charts(packs, pick, speeds_, positions)
    sections = []
    for s in plan["sections"]:
        if "cites" not in s:   # rules text already carries [n]
            s["cites"] = [int(n) for n in re.findall(r"\[(\d+)\]", s["rationale"])]
        sections.append(dict(s, title=TITLES[s["id"]], chart=charts[s["id"]]))
    return {"source": source, "question": question, "bottom_line": plan["bottom_line"], "sections": sections, "evidence": items,
            "runs": _mark_cached(index, plan["runs"], fixed), "fixed": fixed, "levels": levels, "speeds": speeds_,
            "positions": positions, "note": note, "mock": mock}


@router.post("/api/sim/helper/plan")
def helper_plan(request: Request, body=Body(...)):
    if not isinstance(body, dict):
        SR._bad('body must be {"question": str, "settings": {...}}')
    question = body.get("question") or ""
    if not isinstance(question, str) or len(question.strip()) > 2000:
        SR._bad("question must be a string of at most 2000 characters")
    question = " ".join(question.split())
    if body.get("settings") is not None and not isinstance(body["settings"], dict):
        SR._bad("settings must be an object")
    settings = _canon_settings(body.get("settings"))
    index, mock = SR.load_index()
    levels = _levels(index)
    packs = evidence_packs(index)
    items = evidence_list(packs)
    positions = _positions(index)
    fixed = _fixed(settings)
    note = _claude_or_note(request)
    if not note:
        try:
            cur = settings["ext"] or {}
            user = (f"Question: {question or '(none: the user just pressed Run in recommended mode)'}\n"
                    f"Current setting: " + (f"extinguisher at {cur.get('position')}, {cur.get('agent', 'CO2')} {cur.get('flow_l_s', 20)} L/s"
                                            if cur.get("position") else "no extinguisher"))
            raw = _ask_claude(_plan_system(index, levels, items, positions, packs["speeds"], fixed), _plan_tool(levels), user)
            plan = _validate_plan(raw, levels, items)
            return SR.SimJSON(_finish_plan(plan, levels, items, packs, positions, packs["speeds"], fixed, index, question, "claude", "", mock),
                              headers=SR._mock_headers(mock))
        except Exception as e:   # noqa: BLE001  no package, timeout, API error or an unusable answer: the rules answer
            log.warning("helper plan: Claude unavailable, using rules: %s: %s", type(e).__name__, e)
            note = "Written by built-in rules (Claude could not be used just now)."
    plan = rules_plan(question, settings, levels, items, positions, packs["speeds"])
    return SR.SimJSON(_finish_plan(plan, levels, items, packs, positions, packs["speeds"], fixed, index, question, "rules", note, mock),
                      headers=SR._mock_headers(mock))


@router.get("/api/sim/helper/evidence")
def helper_evidence():
    index, mock = SR.load_index()
    packs = evidence_packs(index)
    return SR.SimJSON(dict(packs, items=evidence_list(packs), mock=mock), headers=SR._mock_headers(mock))


# ---------------------------------------------------------------- the summary of a batch of runs

SUMMARY_TOOL = {
    "name": "write_summary",
    "description": "Write the brief summary of a batch of simulation runs for the reader.",
    "input_schema": {"type": "object", "additionalProperties": False, "required": ["summary", "best", "ranking"], "properties": {
        "summary": {"type": "string", "description": "At most 120 words, plain language, citing evidence items as [E1]"},
        "best": {"type": "string", "description": "Run id of the run to recommend"},
        "ranking": {"type": "array", "items": {"type": "string"}, "description": "Every run id, best first"}}}}
ROW_KEYS = ("flame_base_max_agent", "outcome", "knockdown_pct", "min_hrr_after_discharge_kw", "crew_co2_excess", "core_hatch_max_co2",
            "core_hatch_min_o2", "module_center_max_temp_c", "soyuz_hatch_min_vis_m", "peak_hrr_kw", "agent_kg")


def _rows(index: dict, ids: list) -> list:
    lib = SR._library_or_none()
    rows = []
    for rid in ids:
        run = lib.get_run(index, rid) if lib is not None and hasattr(lib, "get_run") else next((r for r in index.get("runs", []) if r.get("id") == rid), None)
        if run is None:
            raise HTTPException(404, f"unknown run id {rid!r}")
        p, ext, m = run.get("params") or {}, (run.get("params") or {}).get("ext"), run.get("metrics") or {}
        rows.append({"id": rid, "label": run.get("label") or rid, "status": run.get("status"), "control": not ext,
                     "position": ext.get("position") if ext else "none", "agent": ext.get("agent") if ext else None,
                     "flow_l_s": ext.get("flow_l_s") if ext else None, "fan_on": p.get("fan_on"),
                     **{k: m.get(k) for k in ROW_KEYS}})
    return rows


def _rank(rows: list) -> list:
    num = lambda v: isinstance(v, (int, float)) and math.isfinite(v)   # noqa: E731
    done = [r for r in rows if r["status"] == "done" and not r["control"]]
    done.sort(key=lambda r: (-(r["flame_base_max_agent"] if num(r["flame_base_max_agent"]) else -1),
                             r["crew_co2_excess"] if num(r["crew_co2_excess"]) else 9))
    return [r["id"] for r in done] + [r["id"] for r in rows if r["status"] == "done" and r["control"]] + [r["id"] for r in rows if r["status"] != "done"]


def rules_summary(rows: list, limits: list, items: list) -> dict:
    ranking = _rank(rows)
    by = {r["id"]: r for r in rows}
    best = next((i for i in ranking if not by[i]["control"] and by[i]["status"] == "done"), None)
    done = [by[i] for i in ranking if by[i]["status"] == "done" and not by[i]["control"]]
    pct = lambda v: f"{v * 100:.0f} %" if isinstance(v, (int, float)) else "–"   # noqa: E731
    co2 = [it["n"] for it in items if it.get("agent") == "CO2"]
    c = " ".join(f"[{n}]" for n in co2)
    if not done:
        text = "None of these runs has finished, so there is nothing to compare yet."
    else:
        b = by[best]
        reached = [r for r in done if r["outcome"] == "reached"]
        text = (f"{b['position']} put the most CO₂ at the flame base, {pct(b['flame_base_max_agent'])}, "
                + (f"above the {limits[0]['agent_pct']:g} % that stopped a FLEX heptane droplet {c}. " if limits and co2 else ". ")
                + (f"{len(reached)} of {len(done)} runs reached that level; " if done else "")
                + "no run put the fire out, because the candle's oxygen jet re-lights the flame once the burst passes. "
                + (f"Crew-side CO₂ at the core hatch rose most for {max(done, key=lambda r: r['crew_co2_excess'] if isinstance(r['crew_co2_excess'], (int, float)) else -1)['position']}. "
                   if any(isinstance(r["crew_co2_excess"], (int, float)) for r in done) else "")
                + "Read the ranking, not the seconds: the grid is coarse and the candle oxygen is a tracer.")
    return {"summary": text, "best": best, "ranking": ranking}


def _summary_system(rows: list, limits: list, items: list, speeds_: dict) -> str:
    tbl = json.dumps(rows, ensure_ascii=False)
    lim = "\n".join(f"  E{it['n']}: {it['label']}" for it in items if it.get("agent"))
    return ("You summarise a batch of FDS runs of the 1997 Mir Kvant-1 oxygen-candle fire for an engineer. Call write_summary once. "
            "At most 120 words, plain language, no headings. Say which run put the most agent at the flame, how the runs compare with "
            "the FLEX limits below (cite them as [E1] ...), what it cost the crew (CO2 at the core hatch), and the caveats: no run "
            "puts the fire out because the candle's oxygen jet re-lights it, the candle oxygen is a tracer so results are a best "
            "case, and the 0.2 m grid gives a ranking, not seconds. Use only the numbers given.\n\n"
            f"Runs (metrics are fractions unless named otherwise; outcome from the CO2 at the flame base: reached >= {AGENT_REACHED}, "
            f"partial >= {AGENT_PARTIAL}):\n{tbl}\n\nFLEX limits:\n{lim}\n\nCabin air at the fire: {speeds_['cabin_air_cm_s']} cm/s.")


def _validate_summary(out, rows: list, items: list) -> dict:
    if not isinstance(out, dict) or not isinstance(out.get("summary"), str) or not out["summary"].strip():
        raise ValueError("no summary")
    ids = [r["id"] for r in rows]
    ns = {it["n"] for it in items}
    text = re.sub(r"\[E(\d+)\]", lambda m: f"[{m.group(1)}]" if int(m.group(1)) in ns else "", out["summary"])
    text = " ".join(text.split())[:1200]
    best = out.get("best") if out.get("best") in ids else None
    ranking = [i for i in (out.get("ranking") or []) if i in ids]
    ranking += [i for i in _rank(rows) if i not in ranking]
    return {"summary": text, "best": best, "ranking": ranking}


@router.post("/api/sim/helper/summary")
def helper_summary(request: Request, body=Body(...)):
    if not isinstance(body, dict) or not isinstance(body.get("run_ids"), list) or not body["run_ids"]:
        SR._bad('body must be {"run_ids": [run ids]}')
    ids = []
    for rid in body["run_ids"][:16]:
        if not isinstance(rid, str) or not SR.RUN_ID.match(rid):
            SR._bad("run ids may only contain letters, digits, '_', '.', '+' and '-' (1-128 characters)")
        if rid not in ids:
            ids.append(rid)
    index, mock = SR.load_index()
    rows = _rows(index, ids)
    packs = evidence_packs(index)
    items = evidence_list(packs)
    limits = [lm for lm in packs["flex"]["limits"] if lm["agent"] == "CO2"]
    note = _claude_or_note(request)
    source = "rules"
    if not note:
        try:
            res = _validate_summary(_ask_claude(_summary_system(rows, limits, items, packs["speeds"]), SUMMARY_TOOL,
                                                f"Question: {str(body.get('question') or '')[:500] or '(none)'}"), rows, items)
            source = "claude"
        except Exception as e:   # noqa: BLE001
            log.warning("helper summary: Claude unavailable, using rules: %s: %s", type(e).__name__, e)
            note = "Written by built-in rules (Claude could not be used just now)."
            res = rules_summary(rows, limits, items)
    else:
        res = rules_summary(rows, limits, items)
    return SR.SimJSON(dict(res, source=source, rows=rows, flex_limits=packs["flex"]["limits"],
                           evidence=[it for it in items if it.get("agent")],
                           thresholds={"reached": AGENT_REACHED, "partial": AGENT_PARTIAL}, note=note, mock=mock),
                      headers=SR._mock_headers(mock))


# ---------------------------------------------------------------- ask: the answer and one coordinate, placed in the geometry
#   POST /api/sim/helper/ask  {"question": str, "settings"?: {devices}}
#   -> {"source", "question", "answer" (with [n] cites), "evidence", "place": {u, v, w, aim, xyz, cell, preset, nearest, label, why},
#       "agent", "flow_l_s", "cached": run id | null, "note", "mock"}
# The model answers the question in words, cited to the evidence items, and names ONE nozzle point (u, v, w, aim) in metres
# from the candle face. The server places it on its 0.2 m cell with the library's own rules (open air, the cell it blows into
# open, not the candle cell); a point that fails is sent back once with the reason, then the rules place it.

ASK_TOOL_NAME = "answer_and_place"
U_LIM, V_LIM, W_LIM = (-4.0, 3.0), (-0.4, 3.0), (-1.0, 1.8)   # the viewer's clamp (geometry_v41/viewer_template.html)


def _ask_tool(levels: dict) -> dict:
    return {"name": ASK_TOOL_NAME,
            "description": "Answer the user's question and place one extinguisher nozzle in the Kvant-1 geometry.",
            "input_schema": {"type": "object", "additionalProperties": False, "required": ["answer", "position", "agent", "flow_l_s", "label", "why"],
                             "properties": {
                                 "answer": {"type": "string", "description": "The answer to the question, at most 180 words, plain language, citing evidence items as [E3]"},
                                 "position": {"type": "object", "additionalProperties": False, "required": ["u", "v", "w", "aim"], "properties": {
                                     "u": {"type": "number", "description": f"m along +x (aft, toward Soyuz) from the candle face centre, {U_LIM[0]} to {U_LIM[1]}"},
                                     "v": {"type": "number", "description": f"m along the flame jet (out from the TGK wall across the aisle), {V_LIM[0]} to {V_LIM[1]}"},
                                     "w": {"type": "number", "description": f"m up from the candle face centre, {W_LIM[0]} to {W_LIM[1]}"},
                                     "aim": {"type": "string", "enum": ["auto", "jet", "+x", "-x", "+y", "-y", "+z", "-z"],
                                             "description": "Direction the nozzle blows: auto = toward the candle, jet = along the flame jet, or an axis"}}},
                                 "agent": {"type": "string", "enum": levels["ext_agent"]},
                                 "flow_l_s": {"type": "number", "enum": levels["ext_flow_l_s"]},
                                 "label": {"type": "string", "description": "A name for the spot in at most 5 words, e.g. 'aisle, upstream of the jet'"},
                                 "why": {"type": "string", "description": "Why this spot, at most 30 words"}}}}


def _ask_system(index: dict, levels: dict, items: list, positions: list, speeds_: dict, fixed: dict) -> str:
    g = index.get("geometry") or {}
    ev = "\n".join(f"  E{it['n']}: {it['label']} ({it['study']})" for it in items)
    pos = "\n".join(f"  {p['id']} {p['label']}: uvw {json.dumps((index.get('positions') or {}).get(p['id'], {}).get('uvw'))}, blows {p['aim']}; {p['about']}"
                    + (f"; simulated: CO2 at the flame {p['agent_at_flame'] * 100:.0f} %" if isinstance(p.get("agent_at_flame"), (int, float)) else "; not simulated yet")
                    for p in positions)
    jets = ", ".join(f"{q} L/s = {v} cm/s" for q, v in speeds_["jet_cm_s"].items())
    return (
        "You are the helper of a fire-simulation workbench for the 1997 Mir Kvant-1 oxygen-candle fire (NIST FDS, geometry v4.1). "
        "Answer the user's question in plain words and place ONE extinguisher nozzle. Call answer_and_place once.\n\n"
        "The scene. Kvant-1 is a cylinder along x: the core-module hatch at x = 0 (the fan blows in there, +x, toward the aft), "
        "the Soyuz hatch at x = 5.8 m, lab compartment about 3.8 m across with equipment banks on the floor (top at z = -0.87 m), "
        "ceiling (from z = +1.0 m) and both side walls (from |y| = 1.5 m); the open aisle is roughly |y| < 1.4, -0.85 < z < 1.0. "
        f"The TGK candle is a 0.19 m box on the left wall at x = {g.get('candle_xyz', [2.8, 1.1, -0.7])[0]} m, its room-facing end at "
        f"y = {g.get('candle_xyz', [2.8, 1.1, -0.7])[1]} m, z = {g.get('candle_xyz', [2.8, 1.1, -0.7])[2]} m; the flame jets toward -y, about 1 m long.\n"
        "Nozzle coordinates are (u, v, w) in metres from the candle face centre: u along +x (aft), v along the jet (-y, into the aisle), "
        f"w up. Ranges u {U_LIM[0]}..{U_LIM[1]}, v {V_LIM[0]}..{V_LIM[1]}, w {W_LIM[0]}..{W_LIM[1]}. The point is snapped to a 0.2 m "
        "cell that must be open air (not inside the TGK box, the walls or the equipment), and so must the cell it blows into. "
        "aim is the direction the gas leaves: auto = toward the candle (snapped to an axis), jet = along the flame (-y), or an axis.\n\n"
        f"Preset spots already in the library (a point in the same cell with the same aim IS that run):\n{pos}\n\n"
        f"Levels: agent {json.dumps(levels['ext_agent'])}, flow L/s {json.dumps(levels['ext_flow_l_s'])}. "
        f"Pinned: {', '.join(f'{k}={json.dumps(v)}' for k, v in fixed.items())}; the burst lasts 20 s.\n"
        f"Speeds: cabin air at the fire about {speeds_['cabin_air_cm_s']} cm/s; nozzle face speed per flow: {jets}; "
        "the flame's own air intake is about 5.8 L/s.\n\n"
        f"Evidence items (cite as [E1]; use only these, invent no numbers):\n{ev}\n\n"
        "Known from the simulations: the candle's hot oxygen jet re-lights what a short CO2 burst knocks down; the candle oxygen is "
        f"a tracer, so every result is a best case; the outcome badge is the CO2 fraction at the flame base (reached at {AGENT_REACHED:.0%}). "
        "Say plainly what the evidence does not cover: FLEX burned droplets, BASS and Saffire burned solids; none is a candle jet."
    )


def _place(index: dict, pos: dict) -> dict:
    """The point on its cell: xyz (cell centre), aim, cell, the preset in the same cell with the same aim (or null) and the
    nearest preset with its distance. ValueError when the library rejects the point."""
    lib = SR._require_library()
    r = lib.resolve_position(index, pos)
    same, near = None, None
    for pid, p in sorted((index.get("positions") or {}).items()):
        if not p.get("xyz"):
            continue
        d = math.dist(p["xyz"], r["xyz"])
        if near is None or d < near["distance_m"]:
            near = {"id": pid, "label": p.get("label", pid), "distance_m": round(d, 2)}
        if lib._cell(index["geometry"], p["xyz"]) == tuple(r["cell"]) and (p.get("aim") or p.get("dir")) == r["aim"]:
            same = pid
    return {"u": pos["u"], "v": pos["v"], "w": pos["w"], "aim_asked": pos["aim"], "aim": r["aim"], "xyz": r["xyz"], "cell": list(r["cell"]),
            "preset": same, "nearest": near}


def _cached_for(index: dict, position, agent: str, flow, fixed: dict):
    """Id of the done library run that is exactly this setting, or null."""
    lib = SR._library_or_none()
    if lib is None:
        return None
    q = dict(fixed, ext_position=position, ext_agent=agent, ext_flow_l_s=flow)
    try:
        f = lib.nearest(index, q)
    except (ValueError, KeyError, TypeError):
        return None
    run = f.get("run")
    return run["id"] if f.get("match") == "exact" and run and run.get("status") == "done" else None


def _validate_ask(out, levels: dict, items: list, index: dict) -> dict:
    if not isinstance(out, dict) or not isinstance(out.get("answer"), str) or not out["answer"].strip():
        raise ValueError("no answer")
    pos = out.get("position")
    if not isinstance(pos, dict):
        raise ValueError("no position")
    lib = SR._require_library()
    p = lib.normalize("ext_position", {k: pos.get(k) for k in ("u", "v", "w", "aim")})   # ValueError on a bad point
    for k, lim in (("u", U_LIM), ("v", V_LIM), ("w", W_LIM)):
        if not (lim[0] <= p[k] <= lim[1]):
            raise ValueError(f"ext_position {k} = {p[k]} is outside {lim[0]}..{lim[1]} m")
    place = _place(index, p)   # ValueError when the cell is not open air
    agent = _match(levels["ext_agent"], out.get("agent"))
    flow = _match(levels["ext_flow_l_s"], out.get("flow_l_s"))
    if agent is SR._NO or flow is SR._NO:
        raise ValueError("agent or flow is not a library level")
    ns = {it["n"] for it in items}
    cites = []

    def sub(m):
        n = int(m.group(1))
        if n not in ns:
            return ""
        if n not in cites:
            cites.append(n)
        return f"[{n}]"
    answer = re.sub(r"\s{2,}", " ", re.sub(r"\[E(\d+)\]", sub, out["answer"])).strip()[:2000]
    place["label"] = " ".join(str(out.get("label") or "").split())[:60] or "proposed spot"
    place["why"] = " ".join(str(out.get("why") or "").split())[:240]
    return {"answer": answer, "cites": cites, "place": place, "agent": agent, "flow_l_s": flow}


def rules_ask(question: str, settings: dict, levels: dict, items: list, positions: list, index: dict) -> dict:
    """Without Claude: the preset that put the most CO2 at the flame (else P5), the current agent and flow."""
    cur = settings["ext"] or {}
    agent = cur.get("agent") if cur.get("agent") in levels["ext_agent"] else "CO2"
    flow = _match(levels["ext_flow_l_s"], cur.get("flow_l_s")) if cur.get("flow_l_s") is not None else SR._NO
    if flow is SR._NO:
        flow = 20 if 20 in levels["ext_flow_l_s"] else levels["ext_flow_l_s"][-1]
    done = [p for p in positions if isinstance(p.get("agent_at_flame"), (int, float))]
    best = max(done, key=lambda p: p["agent_at_flame"]) if done else next((p for p in positions if p["id"] == "P5"), positions[0] if positions else None)
    if best is None:
        raise HTTPException(503, "the library has no nozzle positions")
    uvw = (index.get("positions") or {}).get(best["id"], {}).get("uvw") or [0.0, 2.6, 0.0]
    aim_spec = (index.get("positions") or {}).get(best["id"], {}).get("aim_spec") or "auto"
    pos = {"u": float(uvw[0]), "v": float(uvw[1]), "w": float(uvw[2]), "aim": aim_spec}
    place = _place(index, pos)
    place["label"] = best["label"]
    place["why"] = best["about"]
    co2 = [it["n"] for it in items if it.get("agent") == "CO2"]
    jets = [it["n"] for it in items if it.get("kind") == "jet"]
    c = lambda ns: " ".join(f"[{n}]" for n in ns)   # noqa: E731
    shown = f"it put {best['agent_at_flame'] * 100:.0f} % CO₂ at the flame base in the library's run" if done else "it blows straight into the jet"
    answer = (f"Put the nozzle at {best['id']} ({best['label']}): {shown}. The spot must put the agent where the flame base is: "
              f"BASS nitrogen jets aimed at burning samples mostly failed or only blew off part of the flame {c(jets)}, so a jet that reaches "
              f"the base matters more than its force. CO₂ is the strongest diluent per mole in the FLEX droplet tests {c(co2)}. "
              f"None of these tests burned a candle jet, and the candle's own oxygen re-lights the flame after the burst, so read this as a ranking.")
    return {"answer": answer, "cites": sorted(set(jets + co2)), "place": place, "agent": agent, "flow_l_s": flow}


@router.post("/api/sim/helper/ask")
def helper_ask(request: Request, body=Body(...)):
    if not isinstance(body, dict):
        SR._bad('body must be {"question": str, "settings": {...}}')
    question = body.get("question") or ""
    if not isinstance(question, str) or len(question.strip()) > 2000:
        SR._bad("question must be a string of at most 2000 characters")
    question = " ".join(question.split()) or "Where should the fire extinguisher go, and which gas at what flow?"
    if body.get("settings") is not None and not isinstance(body["settings"], dict):
        SR._bad("settings must be an object")
    settings = _canon_settings(body.get("settings"))
    index, mock = SR.load_index()
    if not (index.get("geometry") or {}).get("fluid_b64"):
        log.warning("helper ask: the index has no open-air mask; points are placed without the open-air check")
    levels = _levels(index)
    packs = evidence_packs(index)
    items = evidence_list(packs)
    positions = _positions(index)
    fixed = _fixed(settings)
    note = _claude_or_note(request)
    source = "rules"
    res = None
    if not note:
        cur = settings["ext"] or {}
        user = (f"Question: {question}\nCurrent setting: " + (f"extinguisher at {cur.get('position')}, {cur.get('agent', 'CO2')} {cur.get('flow_l_s', 20)} L/s"
                                                           if cur.get("position") else "no extinguisher"))
        system, tool = _ask_system(index, levels, items, positions, packs["speeds"], fixed), _ask_tool(levels)
        try:
            for attempt in range(2):
                try:
                    res = _validate_ask(_ask_claude(system, tool, user), levels, items, index)
                    source = "claude"
                    break
                except ValueError as e:
                    msg = str(e)
                    if attempt == 0 and msg.startswith("ext_position"):   # the point was not open air or out of range: one more try
                        user += f"\n\nYour previous point was rejected: {msg}. Choose another point in the open aisle."
                        continue
                    raise
        except Exception as e:   # noqa: BLE001  no package, timeout, API error, refusal or an unusable answer: the rules answer
            log.warning("helper ask: Claude unavailable, using rules: %s: %s", type(e).__name__, e)
            note = "Written by built-in rules (Claude could not be used just now)."
            res = None
    if res is None:
        res = rules_ask(question, settings, levels, items, positions, index)
    pl = res["place"]
    position = pl["preset"] or json.dumps({"u": pl["u"], "v": pl["v"], "w": pl["w"], "aim": pl["aim_asked"]}, separators=(",", ":"))
    cached = _cached_for(index, position, res["agent"], res["flow_l_s"], fixed)
    ev = [it for it in items if it["n"] in set(res["cites"])]
    return SR.SimJSON({"source": source, "question": question, "answer": res["answer"], "evidence": ev, "place": pl, "position": position,
                       "agent": res["agent"], "flow_l_s": res["flow_l_s"], "cached": cached, "fixed": fixed, "note": note, "mock": mock},
                      headers=SR._mock_headers(mock))
