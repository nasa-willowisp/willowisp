#!/usr/bin/env python3
"""Display-only layer: the detailed Soyuz descent-module interior for the viewer.

Source: "Interior of a Soyuz Capsule / Descent Module" by Ulysse Cambier, Sketchfab, CC-BY 4.0,
https://sketchfab.com/3d-models/interior-of-a-soyuz-capsule-descent-module-63255122c44442a4ae614df56d53dce4
(copy in ../soyuz_interior/source_model/). CREDIT THE AUTHOR wherever this is shown.

Uses the SAME mesh selection and transform as the v3g CFD parts (soyuz_interior/scan_pipeline/
occ_station.py, scale 0.92, hatch top at x = 9082 mm), so the detail lines up with SOYUZ_DM_UPPER /
SOYUZ_DM_COUCHES. Never enters the FDS model.

    uv run --with numpy --with fast-simplification python -I make_soyuz_detail.py [target_faces]

Writes viewer/detail/soyuz_dm.bin (float32 xyz in m, then uint32 face indices) + soyuz_dm.json.
"""
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "soyuz_interior")
sys.path.insert(0, os.path.join(SRC, "scan_pipeline"))
from glb_load import load  # noqa: E402

GLB = os.path.join(SRC, "source_model", "interior_of_a_soyuz_capsule__descent_module.glb")
DROP = {28, 43, 48, 30, 4, 60, 64}   # hull skins and the closed hatch lid (as in occ_station.py)
S, X_TOP = 0.92, 9082.0               # occ_station.py arguments used for v3g


def main():
    target = int(sys.argv[1]) if len(sys.argv) > 1 else 150000
    import fast_simplification
    T, N = load(GLB)
    keep = ~np.isin(N, list(DROP))
    T = T[keep] * 25.4                                     # inches -> mm, model frame
    P = T.reshape(-1, 3)
    Q = np.c_[X_TOP - S * (P[:, 1] - 2151.0), S * P[:, 0], S * P[:, 2]] / 1000.0   # station frame, m
    # keep only triangles inside the v3g descent-module envelope (+60 mm): the source file also
    # holds objects outside the capsule, which the CFD trace ignores the same way
    prof = json.load(open(os.path.join(HERE, "1_parts", "parameters.json")))["parameters"]["soyuz_gas_profile"]["value"]
    prof = [p for p in prof if p[0] >= X_TOP]
    px, pr = np.array([p[0] for p in prof]) / 1000, np.array([p[1] for p in prof]) / 1000
    ok = (Q[:, 0] >= px[0] - 0.01) & (np.hypot(Q[:, 1], Q[:, 2]) <= np.interp(Q[:, 0], px, pr, right=0) + 0.06)
    inside = ok.reshape(-1, 3).all(1)          # every corner inside (a few huge triangles span outside)
    Q = Q.reshape(-1, 3, 3)[inside].reshape(-1, 3)
    # weld the triangle soup (0.5 mm) so the simplifier sees a connected mesh
    key = np.round(Q * 2000).astype(np.int64)
    uniq, inv = np.unique(key, axis=0, return_inverse=True)
    verts = np.zeros((len(uniq), 3))
    np.add.at(verts, inv.ravel(), Q)
    verts /= np.bincount(inv.ravel())[:, None]
    faces = inv.reshape(-1, 3)
    faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])]
    red = max(0.0, 1 - target / len(faces))
    v2, f2 = fast_simplification.simplify(verts.astype(np.float32), faces.astype(np.int32), target_reduction=red)
    # edge collapse can throw a stray vertex outside the capsule: drop faces that use one
    vin = (v2[:, 0] >= px[0] - 0.01) & (np.hypot(v2[:, 1], v2[:, 2]) <= np.interp(v2[:, 0], px, pr, right=0) + 0.06)
    f2 = f2[vin[f2].all(1)]
    used, f2 = np.unique(f2, return_inverse=True)
    v2, f2 = v2[used], f2.reshape(-1, 3)
    out = os.path.join(HERE, "viewer", "detail")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "soyuz_dm.bin"), "wb") as fh:
        fh.write(np.asarray(v2, np.float32).tobytes())
        fh.write(np.asarray(f2, np.uint32).tobytes())
    import base64   # artifacts serve text, not raw binary: same bytes as base64
    open(os.path.join(out, "soyuz_dm.b64.txt"), "w").write(
        base64.b64encode(open(os.path.join(out, "soyuz_dm.bin"), "rb").read()).decode())
    meta = {"vertices": int(len(v2)), "faces": int(len(f2)), "source_faces": int(len(faces)),
            "bbox_m": [np.round(v2.min(0), 3).tolist(), np.round(v2.max(0), 3).tolist()],
            "credit": "Soyuz descent-module interior: Ulysse Cambier, Sketchfab, CC-BY 4.0",
            "url": "https://sketchfab.com/3d-models/interior-of-a-soyuz-capsule-descent-module-63255122c44442a4ae614df56d53dce4",
            "transform": "occ_station.py: scale 0.92, hatch top at x = 9082 mm (same as the v3g CFD parts)",
            "display_only": True}
    json.dump(meta, open(os.path.join(out, "soyuz_dm.json"), "w"), indent=1)
    print(json.dumps(meta, indent=1))


if __name__ == "__main__":
    main()
