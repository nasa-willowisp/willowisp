"""Random-forest outcome model for the /graph page -> graph/data/psi-159-model.json

    .venv/bin/python graph/build_model.py

Per flame type, two small forests on the conditions set before ignition (chamber gas fraction, ln pressure,
burner gas fraction, flow in mg/s, fuel carbon number 2/3/4):
    hold   did a flame hold?                         (all tests)
    self   given a flame, did it go out by itself?    (tests with a flame)
The page combines them:  P(no flame) = 1 - hold,  P(went out) = hold * self,  P(burned until flow cut) = hold * (1 - self).
Accuracy is measured leave-one-out (each test predicted by forests that never saw it) and written into the file,
so the page states the measured figure. The exported forests are fit on all tests.
"""
import json
from pathlib import Path
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import LeaveOneOut, cross_val_predict

ROOT = Path(__file__).resolve().parent
# Per dataset: the conditions the model takes (key in the data file, multiplier to the unit the page shows) and the
# code for each fuel / sample group. The page feeds the same numbers in the same order (graph/datasets.js: set, base).
DATASETS = {
    "psi-159": {"types": "NI", "set": [("xa", 100), ("p", 1), ("xb", 100), ("m", 1)], "base": {"ethane": 2, "propane": 3, "butane": 4}},
    "psi-10": {"types": "NI", "set": [("xa", 100), ("p", 1), ("xb", 100), ("m", 1)], "base": {"ethylene": 2, "propane": 3}},
    "psi-25": {"types": "OCS", "set": [("o2", 1), ("air", 1)], "base": {"thin film": 1, "fabric": 2, "thick slab": 3, "rod": 4, "other": 5}},
}
forest = lambda: RandomForestClassifier(n_estimators=120, min_samples_leaf=2, random_state=0)


def export(rf):
    trees = []
    for est in rf.estimators_:
        t = est.tree_
        p1 = t.value[:, 0, 1] / t.value[:, 0, :].sum(axis=1)
        trees.append({"f": [int(x) for x in t.feature], "t": [round(float(x), 5) for x in t.threshold],
                      "l": [int(x) for x in t.children_left], "r": [int(x) for x in t.children_right],
                      "v": [round(float(x), 3) for x in p1]})
    return trees


def build(name, cfg):
    tests = json.load(open(ROOT / f"data/{name}.json"))["tests"]
    keys = [k for k, _ in cfg["set"]]
    out = {"features": keys + ["base"], "base": cfg["base"], "types": {}}
    for ty in cfg["types"]:
        rows = [t for t in tests if t.get("type") == ty and all(k in t for k in keys) and t.get("base") in cfg["base"]]
        X = np.array([[t[k] * mul for k, mul in cfg["set"]] + [cfg["base"][t["base"]]] for t in rows])
        y3 = np.array([t["out"] for t in rows]); lit = (y3 != "none").astype(int); se = (y3[lit == 1] == "se").astype(int)
        if len(rows) < 25 or min(lit.sum(), len(se) - se.sum(), se.sum()) < 3:
            print(f"{name} {ty}: {len(rows)} tests, too few of some outcome to model"); continue
        loo = LeaveOneOut()
        both = len(set(lit)) > 1   # some groups always lit: then "hold" is a constant, not a forest
        ph = cross_val_predict(forest(), X, lit, cv=loo, method="predict_proba")[:, 1] if both and min(lit.sum(), len(lit) - lit.sum()) >= 3 else np.full(len(rows), lit.mean())
        ps_lit = cross_val_predict(forest(), X[lit == 1], se, cv=loo, method="predict_proba")[:, 1]
        ps = np.empty(len(rows)); ps[lit == 1] = ps_lit
        full_self = forest().fit(X[lit == 1], se)
        if (lit == 0).any(): ps[lit == 0] = full_self.predict_proba(X[lit == 0])[:, 1]
        probs = np.c_[ph * (1 - ps), ph * ps, 1 - ph]; call = np.array(["ft", "se", "none"])[probs.argmax(1)]; conf = probs.max(1)
        bands = []
        for lo, hi in ((0.34, 0.6), (0.6, 0.8), (0.8, 1.01)):
            m = (conf >= lo) & (conf < hi)
            if m.sum(): bands.append({"from": lo, "to": min(hi, 1), "n": int(m.sum()), "right": round(float((call[m] == y3[m]).mean()), 3)})
        acc = {"n": len(rows), "three_way": round(float((call == y3).mean()), 3), "three_way_base": round(float(max((y3 == c).mean() for c in set(y3))), 3), "by_confidence": bands}
        hold = forest().fit(X, lit) if both else None
        out["types"][ty] = {"accuracy": acc, "hold": export(hold) if hold else None, "hold_const": None if hold else float(lit.mean()), "self": export(full_self)}
        print(name, ty, json.dumps(acc))
    p = ROOT / f"data/{name}-model.json"
    p.write_text(json.dumps(out, separators=(",", ":")))
    print(f"-> {p.relative_to(ROOT.parent)} ({p.stat().st_size / 1e3:.0f} kB)")


def main():
    for name, cfg in DATASETS.items():
        build(name, cfg)


if __name__ == "__main__":
    main()
