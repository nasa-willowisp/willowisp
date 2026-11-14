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
TESTS = json.load(open(ROOT / "data/psi-159.json"))["tests"]
CARBON = {"ethane": 2, "propane": 3, "butane": 4}
FEATURES = ["xa", "ln p", "xb", "m", "carbon"]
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


def main():
    out = {"features": FEATURES, "carbon": CARBON, "types": {}}
    for ty in "NI":
        rows = [t for t in TESTS if t["type"] == ty and "xa" in t and t.get("base")]
        X = np.array([[t["xa"], np.log(t["p"]), t["xb"], t["m"], CARBON[t["base"]]] for t in rows])
        y3 = np.array([t["out"] for t in rows]); lit = (y3 != "none").astype(int); se = (y3[lit == 1] == "se").astype(int)
        loo = LeaveOneOut()
        ph = cross_val_predict(forest(), X, lit, cv=loo, method="predict_proba")[:, 1]
        ps_lit = cross_val_predict(forest(), X[lit == 1], se, cv=loo, method="predict_proba")[:, 1]
        # three-way call for every test, entirely out of sample: the "self" forest for test i must not have seen i either
        ps = np.empty(len(rows)); ps[lit == 1] = ps_lit
        full_self = forest().fit(X[lit == 1], se); ps[lit == 0] = full_self.predict_proba(X[lit == 0])[:, 1]   # these were never in its training set
        probs = np.c_[ph * (1 - ps), ph * ps, 1 - ph]; call = np.array(["ft", "se", "none"])[probs.argmax(1)]
        conf = probs.max(1)
        bands = []
        for lo, hi in ((0.34, 0.6), (0.6, 0.8), (0.8, 1.01)):
            m = (conf >= lo) & (conf < hi)
            if m.sum(): bands.append({"from": lo, "to": min(hi, 1), "n": int(m.sum()), "right": round(float((call[m] == y3[m]).mean()), 3)})
        acc = {"n": len(rows), "hold": round(float(((ph > 0.5) == lit).mean()), 3), "hold_base": round(float(max(lit.mean(), 1 - lit.mean())), 3),
               "self": round(float(((ps_lit > 0.5) == se).mean()), 3), "self_base": round(float(max(se.mean(), 1 - se.mean())), 3), "n_flames": int(lit.sum()),
               "three_way": round(float((call == y3).mean()), 3), "three_way_base": round(float(max((y3 == c).mean() for c in set(y3))), 3), "by_confidence": bands}
        hold = forest().fit(X, lit)
        out["types"][ty] = {"accuracy": acc, "hold": export(hold), "self": export(full_self),
                            "importance": {"hold": dict(zip(FEATURES, [round(float(v), 3) for v in hold.feature_importances_])),
                                           "self": dict(zip(FEATURES, [round(float(v), 3) for v in full_self.feature_importances_]))}}
        print(ty, json.dumps(acc)); print("   importance", out["types"][ty]["importance"])
    p = ROOT / "data/psi-159-model.json"
    p.write_text(json.dumps(out, separators=(",", ":")))
    print(f"-> {p.relative_to(ROOT.parent)} ({p.stat().st_size / 1e3:.0f} kB)")


if __name__ == "__main__":
    main()
