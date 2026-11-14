#!/usr/bin/env python3
"""FDS Plot3D snapshots -> compact 3D flow files for the viewer.

    python simulation/mir/analysis/flow3d.py

For each runs/<scenario>/ with Plot3D files (TEMPERATURE, U, V, W, VISIBILITY every DT_PL3D):
  viewer/dist/flow/flow_<scenario>.bin (+ .b64.txt, the same bytes as text for hosts that only serve text)
    [uint32 header length][header JSON][pad to 4][data]
    data = gas-node indices (uint32) | per frame: iso-surface vertices (uint16 x3, quantised over
           the domain box) and triangles (uint32 x3) for each iso level | velocity on gas nodes
           (int8 x3, scaled by header.vel_scale m/s per 127)
Iso levels: smoke visibility 3 m (dense) and 10 m (haze), temperature 60 C and 200 C.
"""
import glob
import json
import os
import re
import struct

import numpy as np
from skimage.measure import marching_cubes

HERE = os.path.dirname(os.path.abspath(__file__))
MIR = os.path.dirname(HERE)
FLOW = os.path.join(MIR, "viewer", "dist", "flow")
ISOS = [  # (name, quantity index, level, unit, ambient fill for solid nodes)
    ("smoke_dense", 4, 3.0, "m visibility", 30.0),
    ("smoke_haze", 4, 10.0, "m visibility", 30.0),
    ("hot_200c", 0, 200.0, "C", None),
    ("warm_60c", 0, 60.0, "C", None),
]
VEL_SCALE = 2.0  # m/s mapped to int8 127


def read_q(path):
    """FDS Plot3D .q: Fortran sequential records: (nx, ny, nz) int32 | 4 float32 | data float32."""
    raw = open(path, "rb").read()
    recs, p = [], 0
    while p < len(raw):
        n = struct.unpack_from("<i", raw, p)[0]
        recs.append(raw[p + 4:p + 4 + n])
        p += 8 + n
    nx, ny, nz = struct.unpack("<3i", recs[0][:12])
    q = np.frombuffer(recs[2], dtype="<f4").reshape(5, nz, ny, nx)   # Fortran order: i fastest
    return q.transpose(0, 3, 2, 1)                                   # -> [quantity, i, j, k]


def plot3d_files(smv):
    """{time: {mesh: file}} from the .smv index."""
    lines = open(smv).read().splitlines()
    out = {}
    for i, line in enumerate(lines):
        if line.startswith("PL3D"):
            parts = line.split()
            t, mesh = float(parts[1]), int(parts[2])
            out.setdefault(round(t, 2), {})[mesh] = lines[i + 1].strip()
    return out


def mesh_boxes(run):
    """[(IJK, XB)] of every &MESH, in input order (the PL3D mesh numbers in the .smv follow it)."""
    fds = glob.glob(os.path.join(run, "*.fds"))
    out = []
    for line in open(fds[0]) if fds else []:
        if line.lstrip().startswith("&MESH"):
            ijk = [int(v) for v in re.search(r"IJK\s*=\s*([\d,\s]+)", line).group(1).replace(",", " ").split()]
            xb = [float(v) for v in re.search(r"XB\s*=\s*([-\d.,\s]+)", line).group(1).replace(",", " ").split()[:6]]
            out.append((ijk, xb))
    return out


def assemble(parts, boxes, origin, dx, shape):
    """Place each mesh's nodes on the screening-grid nodes. Finer meshes (the extinguisher runs' fire
    zone) are subsampled to the screening spacing; shared faces get the same values from both sides."""
    q = np.full((5,) + tuple(shape), np.nan, np.float32)
    for part, (ijk, xb) in zip(parts, boxes):
        s = max(1, round(dx / ((xb[1] - xb[0]) / ijk[0])))
        sub = part[:, ::s, ::s, ::s]
        i0, j0, k0 = (round((xb[2 * a] - origin[a]) / dx) for a in range(3))
        q[:, i0:i0 + sub.shape[1], j0:j0 + sub.shape[2], k0:k0 + sub.shape[3]] = sub
    assert not np.isnan(q).any(), "meshes do not cover the screening grid"
    return q


def main():
    g = np.load(os.path.join(MIR, "simulation", "inputs", "fds_grid.npz"))
    fluid = g["fluid"].transpose(2, 1, 0)        # stored [k, j, i] -> [i, j, k] cells
    origin, dx = g["origin"], float(g["dx"])
    ncx, ncy, ncz = fluid.shape
    # node is gas if any of its (up to 8) neighbouring cells is gas
    pad = np.pad(fluid, 1)
    gas_node = np.zeros((ncx + 1, ncy + 1, ncz + 1), bool)
    for a in (0, 1):
        for b in (0, 1):
            for c in (0, 1):
                gas_node |= pad[a:a + ncx + 1, b:b + ncy + 1, c:c + ncz + 1]
    gidx = np.flatnonzero(gas_node.ravel(order="C")).astype("<u4")
    extent = np.array([ncx, ncy, ncz]) * dx
    os.makedirs(FLOW, exist_ok=True)
    index = {}
    for run in sorted(glob.glob(os.path.join(MIR, "runs", "*"))):
        name = os.path.basename(run)
        smv = glob.glob(os.path.join(run, "*.smv"))
        if not smv:
            continue
        files = plot3d_files(smv[0])
        if not files:
            print(name, "no Plot3D output (old run)")
            continue
        frames, blobs = [], []
        off = 0

        def put(arr):
            nonlocal off
            b = arr.tobytes()
            blobs.append(b)
            o = off
            off += len(b)
            pad4 = (-len(b)) % 4
            if pad4:
                blobs.append(b"\0" * pad4)
                off += pad4
            return o

        gas_off = put(gidx)
        boxes = mesh_boxes(run)
        for t in sorted(files):
            meshes = files[t]
            parts = [read_q(os.path.join(run, meshes[m])) for m in sorted(meshes)]
            base = 0 if 0 in meshes else 1                   # .smv mesh numbers are 1-based
            q = assemble(parts, [boxes[m - base] for m in sorted(meshes)], origin, dx, gas_node.shape)
            fr = {"t": t, "iso": []}
            for iname, qi, level, unit, amb in ISOS:
                f = q[qi].copy()
                f[~gas_node] = amb if amb is not None else float(np.median(q[qi][gas_node]))
                f = np.pad(f, 1, constant_values=amb if amb is not None else float(np.median(q[qi][gas_node])))
                lo, hi = f.min(), f.max()
                if not (lo < level < hi):
                    fr["iso"].append(None)
                    continue
                verts, faces, _, _ = marching_cubes(f, level=level)
                xyz = (verts - 1) * dx                       # undo pad, node units -> m from origin
                qv = np.clip(np.round(xyz / extent * 65535), 0, 65535).astype("<u2")
                fr["iso"].append({"v": put(qv), "nv": len(qv), "f": put(faces.astype("<u4")), "nf": len(faces)})
            vel = np.stack([q[1], q[2], q[3]], -1).reshape(-1, 3)[gidx]
            fr["vel"] = put(np.clip(np.round(vel / VEL_SCALE * 127), -127, 127).astype("i1"))
            fr["vmax"] = round(float(np.abs(vel).max()), 2)
            frames.append(fr)
        header = {"scenario": name, "origin": origin.tolist(), "dx": dx,
                  "nodes": list(gas_node.shape), "extent": extent.tolist(), "vel_scale": VEL_SCALE,
                  "gas_nodes": {"off": gas_off, "n": int(len(gidx))},
                  "isos": [{"name": n, "level": l, "unit": u} for n, _, l, u, _ in ISOS], "frames": frames}
        hb = json.dumps(header, separators=(",", ":")).encode()
        hb += b" " * ((-len(hb)) % 4)
        path = os.path.join(FLOW, f"flow_{name}.bin")
        with open(path, "wb") as fh:
            fh.write(struct.pack("<I", len(hb)))
            fh.write(hb)
            for b in blobs:
                fh.write(b)
        # artifacts serve text, not raw binary: also write the same bytes as base64 text
        import base64
        open(path[:-4] + ".b64.txt", "w").write(base64.b64encode(open(path, "rb").read()).decode())
        index[name] = {"file": f"flow/flow_{name}.b64.txt", "frames": len(frames), "bytes": os.path.getsize(path)}
        print(name, len(frames), "frames,", os.path.getsize(path) // 1024, "KB")
    json.dump(index, open(os.path.join(FLOW, "index.json"), "w"))


if __name__ == "__main__":
    main()
