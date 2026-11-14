"""Do learned axes separate the outcomes better than the physical ones? (PSI-159, per flame type and fuel)

    .venv/bin/python graph/experiments/embed_eval.py

For each group, the four set conditions (chamber gas, log pressure, burner gas, flow; optionally + computed Tad, Zst)
are embedded in 2D by several methods. Score = leave-one-out accuracy of a 5-nearest-neighbour vote on the outcome
(burned until flow cut / went out by itself / no sustained flame) in that 2D picture: "if I only had this picture,
how often would a point's neighbours tell me its outcome?". Unsupervised methods (PCA, kernel PCA, spectral, Isomap)
never see the outcome. LDA and NCA do, so they are refit inside every leave-one-out fold.
"""
import json, warnings
from pathlib import Path
import numpy as np
from sklearn.decomposition import PCA, KernelPCA
from sklearn.manifold import SpectralEmbedding, Isomap
from sklearn.discriminant_analysis import LinearDiscriminantAnalysis as LDA
from sklearn.neighbors import KNeighborsClassifier, NeighborhoodComponentsAnalysis as NCA
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.model_selection import LeaveOneOut, cross_val_predict
warnings.filterwarnings("ignore")
T = json.load(open(Path(__file__).resolve().parents[1] / "data/psi-159.json"))["tests"]
knn = lambda: KNeighborsClassifier(5)
loo = lambda X, y, est: (cross_val_predict(est, X, y, cv=LeaveOneOut()) == y).mean()

def group(type_, base=None, extra=False):
    rows = [t for t in T if t["type"] == type_ and "xa" in t and (base is None or t.get("base") == base) and (not extra or ("tad" in t and "zst" in t))]
    X = np.array([[t["xa"], np.log(t["p"]), t["xb"], t["m"]] + ([t["tad"], t["zst"]] if extra else []) for t in rows])
    return StandardScaler().fit_transform(X), np.array([t["out"] for t in rows])

def evaluate(X, y):
    out = {"majority": max(np.mean(y == c) for c in set(y)), "all dims kNN": loo(X, y, knn())}
    best2 = max(loo(X[:, [i, j]], y, knn()) for i in range(X.shape[1]) for j in range(i))
    out["best 2 physical axes"] = best2
    out["PCA"] = loo(PCA(2).fit_transform(X), y, knn())
    out["kernel PCA (rbf)"] = max(loo(KernelPCA(2, kernel="rbf", gamma=g).fit_transform(X), y, knn()) for g in (0.05, 0.2, 0.5, 1, 2))
    nn = min(12, len(y) - 2)
    try: out["spectral"] = max(loo(SpectralEmbedding(2, n_neighbors=k, random_state=0).fit_transform(X), y, knn()) for k in (6, nn))
    except Exception: out["spectral"] = float("nan")
    try: out["Isomap"] = loo(Isomap(n_neighbors=nn, n_components=2).fit_transform(X), y, knn())
    except Exception: out["Isomap"] = float("nan")
    nc = min(2, len(set(y)) - 1)
    out["LDA (supervised)"] = loo(X, y, make_pipeline(LDA(), knn()))
    out["NCA (supervised)"] = loo(X, y, make_pipeline(NCA(2, random_state=0, max_iter=300), knn()))
    return out

for extra in (False, True):
    print(f"\n=== features: 4 set conditions{' + Tad, Zst' if extra else ''} ===")
    cols = None
    for type_ in ("N", "I"):
        for base in (None, "ethane", "propane", "butane"):
            X, y = group(type_, base, extra)
            r = evaluate(X, y)
            if cols is None:
                cols = list(r); print(f"{'group':18}{'n':>4}  " + "  ".join(f"{c[:13]:>13}" for c in cols))
            print(f"{type_ + ' ' + (base or 'all fuels'):18}{len(y):4}  " + "  ".join(f"{r[c]:13.2f}" for c in cols))
