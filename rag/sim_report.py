"""The Final report of the Mir Main page: the user's finished runs compared with the PSI (FLEX) data, written by Claude.

    POST /api/sim/report        {runs: [{id, name}], question?}  (rag/server.py: the Claude client and the live limit)
                                -> {id}; the report is saved in data/answer_cache/reports/<id>.json
    GET  /api/sim/report/{id}   the saved report
    GET  /mir/report?id=...     the page (rag/static/mir_report.html), opened as a tab in Main

A report holds: the runs (setup, metrics, heat release over time), the no-extinguisher control run when the library has
one, the FLEX tests (oxygen, agent fraction, how the flame ended), for each agent the runs use the FLEX tests nearest cabin
air with their time series (rag/flex_series.py), FLEX statistics near cabin oxygen, and the story: title, headline,
summary, findings, the PSI-vs-simulation comparison, the next run to try and the caveats. Claude writes the story from
those numbers only (write_report tool); when Claude cannot be reached the story is written from the numbers by rules
and the report says so ("writer": "numbers").
"""
import hashlib
import json
import logging
import re
import time

from fastapi import APIRouter, HTTPException, Request

from . import config, flex_series, sim_result, sim_routes as SR

log = logging.getLogger("willowisp.sim.report")
router = APIRouter()
REPORTS = config.DATA / "answer_cache" / "reports"
MAX_RUNS = 12
TOOL = "write_report"
AG = {"CO2": "CO2", "N2": "N2", "He": "He", "Ar": "Ar", "SF6": "SF6"}


# ---------------------------------------------------------------- the data
def _all_runs() -> dict:
    index, _ = SR.load_index()
    runs = {r.get("id"): r for r in index.get("runs") or []}
    try:   # finished FDS jobs of this server are runs too (rag/sim_jobs.py)
        from . import sim_jobs   # noqa: PLC0415
        runs.update({r.get("id"): r for r in sim_jobs.job_runs()})
    except Exception as e:   # noqa: BLE001
        log.info("report: no FDS jobs: %s", e)
    return {"runs": runs, "control": index.get("control"), "caveat": index.get("caveat") or ""}


def _outcome(t: dict) -> str | None:
    m = (t.get("endMode") or "").lower()
    return "out" if "extinction" in m else "disrupted" if "disruption" in m else "burned" if "completion" in m else None


def flex_points() -> list:
    """[[o2 %, agent %, agent, outcome, fuel, id], ...] for every FLEX test with an outcome: outcome "out" = the flame went
    out before the fuel was used up, "burned" = the droplet burned away, "disrupted" = the droplet broke up."""
    out = []
    for t in flex_series.tests():
        o = _outcome(t)
        if o is None or not isinstance(t.get("o2"), (int, float)):
            continue
        co2, he = t.get("co2") or 0, t.get("he") or 0
        agent, pct = ("CO2", co2) if co2 and not he else ("He", he) if he and not co2 else ("N2", 0) if not co2 and not he else ("mix", co2 + he)
        out.append([t["o2"], pct, agent, o, t.get("fuel"), t.get("id")])
    return out


def flex_stats(points: list, agent: str) -> dict:
    """FLEX tests with this agent near cabin oxygen (19-23 % O2): how many, how they ended, and the agent levels."""
    near = [p for p in points if p[2] == agent and 19 <= p[0] <= 23]
    burned = [p[1] for p in near if p[3] == "burned"]
    return {"agent": agent, "tests": len(near), "flame_went_out_before_fuel_used": sum(p[3] == "out" for p in near), "droplet_burned_away_flame_alive": len(burned),
            "disrupted": sum(p[3] == "disrupted" for p in near), "agent_levels_pct": sorted({p[1] for p in near}),
            "max_agent_pct_still_burned_out": max(burned) if burned else None}


def describe_place(xyz, aim) -> dict:
    """Where a nozzle sits, in words: what it is fixed to and its offset from the candle face (sim_candidates frame)."""
    out = {"xyz": xyz, "aim": aim, "mount": "", "text": ""}
    if not (isinstance(xyz, list) and len(xyz) == 3):
        return out
    try:
        from . import sim_candidates as SC   # noqa: PLC0415
        index, _ = SR.load_index()
        g = index.get("geometry") or {}
        u, v, w = SC.world_to_uvw(index, xyz)
        sides = SC.mount_sides(g, SR._require_library()._cell(g, xyz)) if g.get("fluid_b64") else []
        back = ("-" if str(aim or "+")[0] == "+" else "+") + str(aim or "+x")[-1]
        side = back if back in sides else (sides[0] if sides else None)
        out["mount"] = SC.MOUNT_LABEL.get(side, "in open air")
        aims = {"+x": "aimed aft", "-x": "aimed forward", "+y": "aimed across the aisle (+y)", "-y": "aimed across the aisle (-y)", "+z": "aimed up", "-z": "aimed down"}
        part = lambda d, pos, neg: f"{abs(d):.1f} m {pos if d >= 0 else neg}"   # noqa: E731
        out.update(uvw=[u, v, w], text=f"{out['mount']} · {part(v, 'along the flame jet', 'behind the candle face')}, "
                                       f"{part(w, 'up', 'down')}, {part(u, 'aft', 'forward')} of the candle · {aims.get(aim, 'aim ' + str(aim))}")
    except Exception as e:   # noqa: BLE001  the words are a convenience
        log.info("report: place words: %s", e)
    return out


def best_of(runs: list) -> dict | None:
    """The best place among the runs. Runs that put the fire out come first and, among them, the safest crew air at the
    core hatch (least CO2, then most O2), then the fastest; a faster put-out that floods the crew does not win. Without
    one, the least mean heat release after discharge, then the coolest crew position (core-hatch peak temperature).
    Also the coolest run when it is another one; "why" says when the crew air is unsafe (CO2 over 3 %, O2 under 19.5 %)."""
    if not runs:
        return None
    m = lambda r, k, d=1e9: r["metrics"].get(k) if r["metrics"].get(k) is not None else d   # noqa: E731
    out = lambda r: r["metrics"].get("t_out_after_discharge_s") is not None   # noqa: E731
    key = lambda r: ((0, round(m(r, "core_hatch_max_co2"), 3), -round(m(r, "core_hatch_min_o2", 0), 3), m(r, "t_out_after_discharge_s"))   # noqa: E731
                     if out(r) else (1, round(m(r, "mean_hrr_after_discharge_kw"), 1), m(r, "core_hatch_max_temp_c")))
    best = min(runs, key=key)
    cool = min(runs, key=lambda r: m(r, "core_hatch_max_temp_c"))
    bm = best["metrics"]
    if out(best):
        n_out = sum(out(r) for r in runs)
        why = f"put the fire out {bm['t_out_after_discharge_s']:g} s after discharge" + (" with the safest crew air of the runs that did" if n_out > 1 else "")
    else:
        why = "left the least fire after discharge" + (" and the coolest crew position" if cool is best else "")
    co2, o2 = bm.get("core_hatch_max_co2"), bm.get("core_hatch_min_o2")
    bad = [f"CO2 {100 * co2:.1f} %" for _ in [0] if co2 is not None and co2 > 0.03] + [f"O2 {100 * o2:.1f} %" for _ in [0] if o2 is not None and o2 < 0.195]
    if bad:
        why += ", but the crew air at the core hatch is unsafe (" + ", ".join(bad) + ")"
    return {"short": best["short"], "id": best["id"], "agent": best["agent"], "flow_l_s": best["flow_l_s"], "why": why, "crew_unsafe": bool(bad),
            "place": describe_place(best["xyz"], best["aim"]),
            "coolest": None if cool is best else {"short": cool["short"], "id": cool["id"], "core_hatch_max_temp_c": cool["metrics"].get("core_hatch_max_temp_c")}}


def gather(items: list) -> dict:
    lib = _all_runs()
    runs, missing, seen = [], [], set()
    for it in items[:MAX_RUNS]:
        rid = str(it.get("id") or "")
        r = lib["runs"].get(rid)
        if not r or r.get("status") != "done" or rid in seen:
            missing.append(rid)
            continue
        seen.add(rid)
        name = " ".join(str(it.get("name") or "").split())[:40] or r.get("label") or rid
        runs.append(sim_result.run_entry(r, name))
    ctl = lib["runs"].get(lib["control"]) if lib["control"] else None
    control = sim_result.run_entry(ctl, "No extinguisher", ref=True) if ctl and ctl.get("status") == "done" else None
    points = flex_points()
    agents = list(dict.fromkeys(r["agent"] for r in runs if r["agent"]))
    series = []
    for a in agents:
        try:
            series += flex_series.nearest(a, 3)
        except Exception as e:   # noqa: BLE001
            log.warning("report: FLEX series for %s: %s", a, e)
    return {"runs": runs, "missing": missing, "control": control, "caveat": lib["caveat"], "flex": points, "best": best_of(runs),
            "flex_stats": [flex_stats(points, a) for a in agents], "flex_series": series}


def _pct(v):
    return None if v is None else round(100 * v, 1)


def facts(data: dict) -> dict:
    """The numbers the story may use, compact."""
    def run(r):
        m = r["metrics"]
        return {"name": r["short"], "agent": r["agent"], "flow_l_s": r["flow_l_s"], "discharge_start_s": r.get("start_s"),
                "nozzle_xyz_m": r["xyz"], "aim": r["aim"], "fan_on": r.get("fan_on"),
                "mean_hrr_after_discharge_kw": m.get("mean_hrr_after_discharge_kw"), "min_hrr_after_discharge_kw": m.get("min_hrr_after_discharge_kw"),
                "peak_hrr_kw": m.get("peak_hrr_kw"), "fire_out_after_discharge_s": m.get("t_out_after_discharge_s"),
                "peak_agent_at_flame_base_pct": _pct(m.get("flame_base_max_agent")), "agent_used_kg": m.get("agent_kg"),
                "crew_co2_max_pct": _pct(m.get("core_hatch_max_co2")), "crew_o2_min_pct": _pct(m.get("core_hatch_min_o2")),
                "module_centre_o2_min_pct": _pct(m.get("module_center_min_o2")), "library_outcome": m.get("outcome"),
                "crew_hatch_max_temp_c": m.get("core_hatch_max_temp_c"), "module_centre_max_temp_c": m.get("module_center_max_temp_c")}
    ser = [{"agent": s["agent"], "test": s["test"]["id"].split("_")[0], "fuel": s["test"]["fuel"], "o2_pct": s["test"]["o2"],
            "co2_pct": s["test"]["co2"], "he_pct": s["test"]["he"], "end": s["test"]["endMode"], "burn_time_s": s["test"]["tBurn"],
            "flame_seen_until_s": (s["series"].get("flame") or [[None]])[-1][0]} for s in data["flex_series"]]
    return {"fire": "20 kW TGK oxygen candle, Mir Kvant-1 cabin, 21 % O2, 101.3 kPa, 360 s runs",
            "runs": [run(r) for r in data["runs"]], "control": run(data["control"]) if data["control"] else None,
            "flex_near_cabin_o2": data["flex_stats"], "flex_tests_shown": ser, "library_caveat": data["caveat"],
            "best_place": data["best"] and {"run": data["best"]["short"], "why": data["best"]["why"], "where": data["best"]["place"]["text"],
                                            "coolest_other_run": data["best"]["coolest"]}}


# ---------------------------------------------------------------- the story
STORY_FIELDS = ("title", "headline", "verdict", "summary", "findings", "comparison", "recommendation", "caveats")


def _tool() -> dict:
    return {"name": TOOL, "description": "Write the final report of these simulation runs against the PSI data.",
            "input_schema": {"type": "object", "required": list(STORY_FIELDS), "properties": {
                "title": {"type": "string", "description": "2-6 words, a name for this report"},
                "headline": {"type": "string", "description": "one sentence, at most 16 words: the result"},
                "verdict": {"type": "string", "enum": ["out", "partial", "burning"], "description": "out: a run put the fire out; partial: a run cut it clearly; burning: none did"},
                "summary": {"type": "string", "description": "2-3 short sentences for an engineer who reads nothing else"},
                "findings": {"type": "array", "minItems": 3, "maxItems": 5, "items": {"type": "object", "required": ["title", "text"],
                             "properties": {"title": {"type": "string", "description": "at most 8 words"},
                                            "text": {"type": "string", "description": "1-2 sentences with the numbers"}}}},
                "comparison": {"type": "string", "description": "3-4 sentences: what the PSI (FLEX) data and the simulation say together, where they agree and where they cannot be compared"},
                "recommendation": {"type": "object", "required": ["title", "text"], "properties": {
                    "title": {"type": "string", "description": "the next run, at most 10 words"},
                    "text": {"type": "string", "description": "1-2 sentences: the setting and why"}}},
                "caveats": {"type": "array", "maxItems": 4, "items": {"type": "string"}}}}}


SYSTEM = """You write the final report of a fire-suppression study on Willowisp's Mir page: FDS simulations of the 1997
Kvant-1 oxygen-candle fire with fixed extinguisher heads, compared with NASA PSI flight data (FLEX droplet-flame tests).
Use ONLY the numbers given; never invent a number, test or study. Quote values with units. A run "put the fire out" only
if fire_out_after_discharge_s is a number. Crew limits for reference: CO2 above 3 % is a hazard, O2 below 19.5 % is low.
FLEX burned single droplets in a filled chamber, so its agent levels are a reference for how much agent a flame
tolerates, not a threshold for this fire. In FLEX a flame "went out" before its fuel was used up for its own reasons
(radiative or diffusive extinction), often with no agent at all, so do not call those tests suppression; the telling
number is the agent level at which droplets still burned away. FLEX "N2" tests are air-like N2-balance atmospheres with
no added agent. best_place is the best place found among the runs (ranked: fire put out with the safest crew air, else the
least heat release left, then the coolest crew position); name it in the summary and build the recommendation from it.
When its crew air is unsafe, say so plainly and make the recommendation about keeping the put-out while sparing the crew. Write plain words, never field names from the JSON. Plain, direct sentences; no hype.
Call write_report exactly once."""


def _problems(st: dict) -> list:
    """What is wrong with a write_report input ([] when it is complete)."""
    bad = [k for k in ("title", "headline", "summary", "comparison") if not isinstance(st.get(k), str) or not st[k].strip()]
    if st.get("verdict") not in ("out", "partial", "burning"):
        bad.append("verdict")
    fs = st.get("findings")
    if not isinstance(fs, list) or not 3 <= len(fs) <= 5 or not all(isinstance(x, dict) and x.get("title") and x.get("text") for x in fs):
        bad.append("findings (3-5 objects with title and text)")
    rec = st.get("recommendation")
    if not isinstance(rec, dict) or not rec.get("title") or not rec.get("text"):
        bad.append("recommendation (object with title and text)")
    if not isinstance(st.get("caveats", []), list):
        bad.append("caveats (a list of strings)")
    return bad


def story_ai(client, model: str, f: dict, question: str) -> dict:
    """The story from Claude: one retry when the tool input is incomplete; fields still wrong after it come from the rules."""
    from .sim_pipeline import _call   # noqa: PLC0415  tool_choice auto, server-side fallback, the pipeline's timeout
    user = (f"The engineer's question: {question or '(none given: report on the runs)'}\n\nNumbers (JSON):\n"
            f"{json.dumps(f, ensure_ascii=False)}\n\nCall {TOOL} once, with every field filled.")
    messages = [{"role": "user", "content": user}]
    st, problems = None, ["no call"]
    for _ in range(2):
        msg = _call(client, model, SYSTEM, [_tool()], messages, max_tokens=4000, effort="medium")
        use = next((b for b in msg.content if getattr(b, "type", None) == "tool_use" and b.name == TOOL), None)
        st = use.input if use is not None and isinstance(use.input, dict) else {}
        problems = _problems(st)
        if not problems:
            break
        if use is None:
            messages += [{"role": "assistant", "content": msg.content}, {"role": "user", "content": f"Call {TOOL} now, with every field filled."}]
        else:
            messages += [{"role": "assistant", "content": msg.content},
                         {"role": "user", "content": [{"type": "tool_result", "tool_use_id": use.id, "is_error": True,
                                                       "content": "Incomplete: " + "; ".join(problems) + f". Call {TOOL} again with every field filled."}]}]
    if not st or not isinstance(st.get("headline"), str):
        raise ValueError("no usable report: " + "; ".join(problems))
    if problems:
        fill = story_numbers(f)
        log.warning("report: fields from the rules after a retry: %s", problems)
        for k in STORY_FIELDS:
            if any(p.startswith(k) for p in problems):
                st[k] = fill[k]
    return {k: st.get(k) for k in STORY_FIELDS}


def story_numbers(f: dict) -> dict:
    """The story by rules, from the same numbers (used when Claude cannot be reached)."""
    runs = f["runs"]
    if not runs:
        return {"title": "No runs to report", "headline": "No finished run was sent.", "verdict": "burning", "summary": "Run a setting on Main first.",
                "findings": [], "comparison": "", "recommendation": {"title": "", "text": ""}, "caveats": []}
    hrr = lambda r: r["mean_hrr_after_discharge_kw"] if r["mean_hrr_after_discharge_kw"] is not None else 1e9   # noqa: E731
    out = [r for r in runs if r["fire_out_after_discharge_s"] is not None]
    best = min(runs, key=hrr)
    reach = max(runs, key=lambda r: r["peak_agent_at_flame_base_pct"] or 0)
    ctl = f.get("control")
    base = ctl["mean_hrr_after_discharge_kw"] if ctl else 20.0
    cut = None if best["mean_hrr_after_discharge_kw"] is None or not ctl else round(100 * (1 - best["mean_hrr_after_discharge_kw"] / base))
    verdict = "out" if out else "partial" if cut is not None and cut >= 25 else "burning"
    head = (f"{out[0]['name']} put the fire out {out[0]['fire_out_after_discharge_s']:g} s after discharge." if out
            else f"No run put the fire out; the best cut it by about {max(cut, 0)} % against no extinguisher." if cut is not None
            else f"No run put the fire out; heat release stayed near {best['mean_hrr_after_discharge_kw']:.0f} kW or more.")
    co2_bad = [r for r in runs if (r["crew_co2_max_pct"] or 0) > 3]
    o2_low = [r for r in runs if r["crew_o2_min_pct"] is not None and r["crew_o2_min_pct"] < 18]
    findings = [{"title": "Best heat-release result", "text": f"{best['name']} ({best['agent']} {best['flow_l_s']:g} L/s) left a mean of {best['mean_hrr_after_discharge_kw']} kW after discharge, against {base:g} kW {'with no extinguisher' if ctl else 'for the design fire'}."},
                {"title": "Agent reaching the flame", "text": f"{reach['name']} brought the most agent to the flame base: a peak of {reach['peak_agent_at_flame_base_pct']} %."}]
    if co2_bad or o2_low:
        findings.append({"title": "Crew air at the core hatch", "text": "; ".join([f"{r['name']} raised CO2 to {r['crew_co2_max_pct']} %" for r in co2_bad]
                                                                                   + [f"{r['name']} lowered O2 to {r['crew_o2_min_pct']} %" for r in o2_low]) + "."})
    comp = []
    for s in f["flex_near_cabin_o2"]:
        if s["tests"]:
            run_peak = max((r["peak_agent_at_flame_base_pct"] or 0) for r in runs if r["agent"] == s["agent"])
            t = f"FLEX ran {s['tests']} {s['agent']} tests near cabin oxygen: in {s['droplet_burned_away_flame_alive']} the droplet burned away with the flame alive"
            if s["max_agent_pct_still_burned_out"]:
                t += f", some with {s['max_agent_pct_still_burned_out']:g} % {s['agent']} in the chamber"
            comp.append(t + f". The {s['agent']} runs here peaked at {run_peak} % at the flame base.")
    findings.append({"title": "PSI flames tolerate more agent", "text": comp[0]} if comp else {"title": "No matching FLEX tests", "text": "FLEX has no tests with these agents near cabin oxygen."})
    return {"title": "Final report", "headline": head, "verdict": verdict,
            "summary": f"{len(runs)} run{'s' if len(runs) > 1 else ''} compared with FLEX flight data. "
                       + (f"The best place so far is {f['best_place']['run']} ({f['best_place']['where'].split(' · ')[0]}): it {f['best_place']['why']}. " if f.get("best_place") else "")
                       + findings[0]["text"],
            "findings": findings[:5], "comparison": " ".join(comp) + (" FLEX burned single droplets, so its agent levels are a reference, not a threshold for this fire." if comp else ""),
            "recommendation": ({"title": f"Build on {f['best_place']['run']}: {f['best_place']['where'].split(' · ')[0]}",
                                "text": f"It {f['best_place']['why']}. Try it at a higher flow and check the crew CO2 and O2 at the core hatch as the flow rises."}
                               if f.get("best_place") else
                               {"title": f"Try {reach['agent']} from {reach['name']}'s place at a higher flow",
                                "text": "It brought the most agent to the flame base; check the crew CO2 and O2 at the core hatch as the flow rises."}),
            "caveats": [f["library_caveat"]] if f.get("library_caveat") else []}


# ---------------------------------------------------------------- create, keep, read
def _rid(items: list, question: str) -> str:
    key = json.dumps([sorted((str(i.get("id")), str(i.get("name") or "")) for i in items), question or ""])
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def path(rid: str):
    if not re.fullmatch(r"[0-9a-f]{16}", rid or ""):
        raise HTTPException(400, "bad report id")
    return REPORTS / f"{rid}.json"


def create(client, model: str, items: list, question: str = "", live_ok: str | None = None, fresh: bool = False) -> dict:
    """live_ok: None when a Claude call is allowed, else the reason it is not (the story is then written by rules)."""
    if not isinstance(items, list) or not items:
        raise HTTPException(400, "send at least one finished run")
    rid = _rid(items, question)
    f = path(rid)
    if f.is_file() and not fresh:
        old = json.loads(f.read_text())
        if old.get("writer") == "ai" or live_ok:   # an AI report is kept; a rules report is redone once Claude can be used
            return old
    data = gather(items)
    if not data["runs"]:
        raise HTTPException(404, "none of these runs are finished runs in the library")
    nums = facts(data)
    note, writer = "", "numbers"
    story = None
    if client is not None and not live_ok:
        try:
            story, writer = story_ai(client, model, nums, question), "ai"
        except Exception as e:   # noqa: BLE001
            msg = str(e)
            note = ("Written from the numbers: the AI could not be reached"
                    + (" (the API credit is used up)" if "credit balance" in msg else "") + ".")
            log.warning("report: story by rules: %s: %s", type(e).__name__, msg[:200])
    else:
        note = "Written from the numbers" + (f": {live_ok}" if live_ok else ": no AI on this server") + "."
    story = story or story_numbers(nums)
    report = {"id": rid, "created": time.strftime("%Y-%m-%d %H:%M"), "question": question, "writer": writer, "note": note,
              **{k: story.get(k) for k in STORY_FIELDS}, **data}
    REPORTS.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(report, ensure_ascii=False))
    return report


@router.get("/api/sim/reports")
def list_reports(limit: int = 20):
    """The saved reports, newest first: {id, created, title, headline, verdict, runs, writer}."""
    out = []
    for f in sorted(REPORTS.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:max(1, min(limit, 100))]:
        try:
            r = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        out.append({"id": r.get("id"), "created": r.get("created"), "title": r.get("title"), "headline": r.get("headline"),
                    "verdict": r.get("verdict"), "runs": len(r.get("runs") or []), "writer": r.get("writer")})
    return SR.SimJSON({"reports": out}, headers=SR.NO_CACHE)


@router.get("/api/sim/report/{rid}")
def get_report(rid: str):
    f = path(rid)
    if not f.is_file():
        raise HTTPException(404, "no such report")
    return SR.SimJSON(json.loads(f.read_text()), headers=SR.NO_CACHE)


@router.get("/mir/report")
def mir_report(request: Request):
    return SR._page_or_404(request, "mir_report.html")
