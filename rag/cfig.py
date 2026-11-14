"""The CFI-G explorer tool: hands a condition to the interactive /graph page and tells the model what it will show.

The page (graph/) holds every PSI-159 test point, a random-forest outcome model and a "your point" marker. When a
question is about a gas flame at some atmosphere, the chat tool show_cfig_explorer calls explore(): it returns
  * a spec for the browser, which embeds /graph with the asked-about condition already marked, and
  * a short result for the model: the forest's predicted outcome and the nearest real tests,
so the written answer can be two or three sentences and the page does the showing.
The numbers come from the same files the page loads (graph/data/psi-159.json, psi-159-model.json).
"""
import json
import math
from functools import lru_cache
from urllib.parse import urlencode

from . import config

DATA = config.ROOT / "graph" / "data"
LABEL = {"ft": "burned until the gas flow was cut", "se": "went out by itself", "none": "no sustained flame"}
# axis ranges of the page, used to scale "nearness" the same way it does: (lo, hi, log?)
RANGE = {"N": {"xa": (16, 42, False), "p": (0.4, 4.4, True), "xb": (0, 100, False), "m": (0, 3.5, False)},
         "I": {"xa": (0, 45, False), "p": (0.4, 4.4, True), "xb": (0, 90, False), "m": (0, 10, False)}}
START = {"N": {"xb": 30.0, "m": 1.0}, "I": {"xb": 85.0, "m": 5.5}}


@lru_cache(maxsize=1)
def _load():
    return json.loads((DATA / "psi-159.json").read_text())["tests"], json.loads((DATA / "psi-159-model.json").read_text())


def available() -> bool:
    return (DATA / "psi-159.json").exists() and (DATA / "psi-159-model.json").exists()


def _forest(trees, x):
    s = 0.0
    for t in trees:
        n = 0
        while t["f"][n] >= 0:
            n = t["l"][n] if x[t["f"][n]] <= t["t"][n] else t["r"][n]
        s += t["v"][n]
    return s / len(trees)


def _norm(ty, k, v):
    lo, hi, log = RANGE[ty][k]
    f = (math.log(v) - math.log(lo)) / (math.log(hi) - math.log(lo)) if log else (v - lo) / (hi - lo)
    return 2 * f - 1


def explore(args: dict):
    """-> (result for the model, chart spec for the browser)"""
    tests, model = _load()
    ty = "I" if str(args.get("flame_type") or "").lower().startswith("inv") else "N"
    fuel = str(args.get("fuel") or "propane").lower()
    fuel = fuel if fuel in model["carbon"] else "propane"
    num = lambda k: float(args[k]) if isinstance(args.get(k), (int, float)) else None   # noqa: E731
    xa, p = num("chamber_pct"), num("pressure_bar")
    if xa is None or p is None:
        raise ValueError("chamber_pct and pressure_bar are required")
    assumed = [k for k in ("burner_pct", "flow_mg_s") if num(k) is None]
    xb = num("burner_pct") if num("burner_pct") is not None else START[ty]["xb"]
    m = num("flow_mg_s") if num("flow_mg_s") is not None else START[ty]["m"]
    clamp = lambda k, v: min(max(v, RANGE[ty][k][0]), RANGE[ty][k][1])   # noqa: E731
    asked = {"xa": xa, "p": p, "xb": xb, "m": m}
    val = {k: clamp(k, v) for k, v in asked.items()}
    moved = [k for k in val if abs(val[k] - asked[k]) > 1e-9]

    M = model["types"][ty]
    x = [val["xa"] / 100, math.log(val["p"]), val["xb"] / 100, val["m"], model["carbon"][fuel]]
    hold, self_ = _forest(M["hold"], x), _forest(M["self"], x)
    pred = {"ft": hold * (1 - self_), "se": hold * self_, "none": 1 - hold}
    top = max(pred, key=pred.get)
    band = next((b for b in M["accuracy"]["by_confidence"] if b["from"] <= pred[top] < b["to"] + 1e-9), None)

    pool = [t for t in tests if t["type"] == ty and "xa" in t]
    same = [t for t in pool if t.get("base") == fuel]
    pool = same if len(same) >= 8 else pool
    u = {k: _norm(ty, k, val[k]) for k in val}
    def dist(t):
        raw = {"xa": t["xa"] * 100, "p": t["p"], "xb": t["xb"] * 100, "m": t["m"]}
        return math.sqrt(sum((_norm(ty, k, raw[k]) - u[k]) ** 2 for k in u))
    near = sorted(pool, key=dist)[:8]
    counts = {}
    for t in near:
        counts[LABEL[t["out"]]] = counts.get(LABEL[t["out"]], 0) + 1

    chamber, burner = ("O2", fuel) if ty == "N" else (fuel, "O2")
    url = "/graph?" + urlencode({"embed": 1, "type": ty, "fuel": fuel, "xa": round(val["xa"], 2), "p": round(val["p"], 3),
                                 "xb": round(val["xb"], 1), "m": round(val["m"], 2)})
    spec = {"type": "cfig_explorer", "title": str(args.get("title") or "ACME CFI-G: your condition among the real tests")[:120],
            "url": url, "label": str(args.get("label") or "")[:80]}
    result = {
        "shown_to_reader": "The interactive CFI-G page, opened on this condition: a white diamond among all real test points, the "
                           "model's prediction shading, an animated diagram of the setup and the nearest tests. Do not repeat its contents.",
        "condition_marked": {f"chamber {chamber} %": round(val["xa"], 1), "pressure bar": round(val["p"], 3),
                             f"burner gas {burner} %": round(val["xb"], 1), f"{'fuel' if ty == 'N' else 'O2'} flow mg/s": round(val["m"], 2),
                             "flame type": "normal" if ty == "N" else "inverse", "fuel": fuel},
        "assumed_because_not_asked": assumed, "moved_into_the_tested_range": moved,
        "model_prediction_pct": {LABEL[k]: round(100 * v) for k, v in pred.items()},
        "model_track_record": None if not band else f"when this sure, right {round(100 * band['right'])}% of the time on tests it had not seen",
        "nearest_tests_did": counts, "nearest_test_distance": round(dist(near[0]), 2),
        "far_from_any_test": dist(near[0]) > 0.3,
        "nearest_tests": [{"test": t["id"], f"chamber {chamber} %": round(t["xa"] * 100, 1), "bar": round(t["p"], 2),
                           "outcome": LABEL[t["out"]], "flame_s": t.get("dur")} for t in near[:4]],
        "how_to_answer": "Three short sentences, 60 words at most: the likely outcome and how sure; that it comes from ACME CFI-G and what "
                         "the nearest real tests did; one limit (far_from_any_test, or that it is a model's estimate). The page shows everything else.",
    }
    return result, spec
