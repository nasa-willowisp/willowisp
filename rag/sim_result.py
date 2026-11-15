"""The Result window of the Mir Main page: the assistant's saved answer to the demo question beside the FDS runs of its
candidates, and the PSI (FLEX) tests the answer's graph drew.

    GET /mir/result        the page (rag/static/mir_result.html), opened in Main's "Result" tab or on its own
    GET /api/sim/result    {question, saved, summary, candidates, studies, sources, flex, runs, flex_series, caveat, missing}
    GET /api/psi/flex/series/{test id}   one FLEX test's time series read from its plot PDF (rag/flex_series.py)

    flex  [[o2 %, co2 %, test end, tests at the point, tip], ...]  (the FLEX graph of the saved answer)
    runs  [{id, short, label, agent, flow_l_s, xyz, aim, ref, metrics, hrr: [[t s, kW], ...]}]  (index order of RUNS)
    flex_series  [{agent, test, series: {d2, flame, rad}, d0_mm}]  picked automatically: for each agent the runs use,
                 the FLEX tests with that diluent nearest cabin air (rag.flex_series.nearest)

Everything comes from files in the repository: rag/demo_answers/ (the recorded answer) and the run library
(sim_routes.load_index: the committed sample bundle unless WILLOWISP_SIM_DIR points elsewhere). A run the library lacks
is listed in "missing" and left out.
"""
import json
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from . import flex_series, sim_routes as SR

router = APIRouter()
DEMO = Path(__file__).resolve().parent / "demo_answers" / "how_should_i_design_my_fire_extinguisher.json"
# the candidates' runs, the engineer's variant of C1, and the earlier preset run as a reference
RUNS = (("ext360_C1_CO2q5", "C1"), ("ext360_C2_CO2q3", "C2"), ("ext360_C3_N2q4", "C3"), ("ext360_C4_Heq3", "C4"),
        ("ext360_C1mod_N2q15", "C1 mod"), ("ext360_P5", "P5 ref"))


def build() -> dict:
    try:
        demo = json.loads(DEMO.read_text())
    except (OSError, ValueError) as e:
        raise HTTPException(404, f"the saved answer is missing: {DEMO.name}") from e
    final = next((d for e, d in demo.get("events") or [] if e == "final"), None) or {}
    graph = final.get("graph") or {}
    index, _ = SR.load_index()
    by_id = {r.get("id"): r for r in index.get("runs") or []}
    runs, missing = [], []
    for rid, short in RUNS:
        r = by_id.get(rid)
        if not r or r.get("status") != "done":
            missing.append(rid)
            continue
        runs.append(run_entry(r, short, ref=rid == "ext360_P5"))
    return {"question": demo.get("question"), "saved": demo.get("saved"), "summary": final.get("summary") or "",
            "candidates": [{k: c.get(k) for k in ("id", "name", "agent", "flow_l_s", "aim", "xyz", "why", "mount_label")}
                           for c in final.get("candidates") or []],
            "studies": [{k: s.get(k) for k in ("acr", "id", "role", "takeaway")} for s in (final.get("path") or {}).get("studies") or []],
            "sources": [{"n": s.get("n"), "title": s.get("title"), "page": s.get("page")} for s in final.get("sources") or []],
            "flex": [[p.get("x"), p.get("y"), p.get("c"), p.get("n", 1), p.get("tip", "")] for p in graph.get("points") or []
                     if isinstance(p.get("x"), (int, float)) and isinstance(p.get("y"), (int, float))],
            "flex_title": graph.get("title") or "", "runs": runs, "missing": missing, "caveat": index.get("caveat") or "",
            "flex_series": _flex_series(runs)}


def run_entry(r: dict, short: str, ref: bool = False) -> dict:
    """One library run as the Result and report pages draw it."""
    p = r.get("params") or {}
    x = p.get("ext") or {}
    return {"id": r.get("id"), "short": short, "label": r.get("label") or r.get("id"), "agent": x.get("agent"), "flow_l_s": x.get("flow_l_s"),
            "start_s": x.get("start_s"), "xyz": x.get("xyz"), "aim": x.get("aim"), "fan_on": p.get("fan_on"), "ref": ref,
            "metrics": r.get("metrics") or {}, "hrr": (r.get("series") or {}).get("hrr") or []}


def _flex_series(runs: list) -> list:
    """The FLEX tests to draw beside the runs: up to three per agent the candidates use, in the runs' order."""
    out = []
    for agent in dict.fromkeys(r["agent"] for r in runs if not r["ref"] and r["agent"]):
        try:
            out += flex_series.nearest(agent, 3)
        except Exception as e:   # noqa: BLE001  the result still shows without them
            SR.log.warning("result: FLEX series for %s: %s", agent, e)
    return out


@router.get("/api/sim/result")
def sim_result():
    return SR.SimJSON(build(), headers=SR.NO_CACHE)


@router.get("/api/psi/flex/series/{test_id}")
def flex_test_series(test_id: str):
    try:
        return SR.SimJSON(flex_series.series(test_id), headers=SR.NO_CACHE)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/mir/result")
def mir_result(request: Request):
    return SR._page_or_404(request, "mir_result.html")
