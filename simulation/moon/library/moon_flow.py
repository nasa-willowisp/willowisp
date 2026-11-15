"""Plot3D snapshots of one moon run -> the 3-D flow file of the Mir "flow3d" format (the viewer's iso-surfaces and
particles), as <out>/flow_<run id>.b64.txt. Same format as simulation/mir/analysis/flow3d.py; this version takes the run folder and the run id, so a live run can
be exported under its own id (header "scenario" = the run id). Needs scikit-image (marching cubes); without it
build_flow returns None.

    [uint32 header length][header JSON][pad to 4][data]
    data = gas-node indices (uint32) | per frame: iso-surface vertices (uint16 x3, quantised over the domain box) and
           triangles (uint32 x3) for each iso level | velocity on gas nodes (int8 x3, header.vel_scale m/s per 127)
Iso levels: smoke visibility 3 m and 10 m, temperature 200 C and 60 C. Every `every`-th Plot3D snapshot is kept.
"""
import base64
import glob
import json
import os
import re
import struct

import numpy as np

ISOS = [("smoke_dense", 4, 3.0, "m visibility", 30.0), ("smoke_haze", 4, 10.0, "m visibility", 30.0),
        ("hot_200c", 0, 200.0, "C", None), ("warm_60c", 0, 60.0, "C", None)]
VEL_SCALE = 2.0


def have_skimage():
    try:
        import skimage.measure  # noqa: F401
        return True
    except ImportError:
        return False


def read_q(path):
    """FDS Plot3D .q: Fortran sequential records: (nx, ny, nz) int32 | 4 float32 | data float32 -> [quantity, i, j, k]."""
    raw = open(path, "rb").read()
    recs, p = [], 0
    while p < len(raw):
        n = struct.unpack_from("<i", raw, p)[0]
        recs.append(raw[p + 4:p + 4 + n])
        p += 8 + n
    nx, ny, nz = struct.unpack("<3i", recs[0][:12])
    return np.frombuffer(recs[2], dtype="<f4").reshape(5, nz, ny, nx).transpose(0, 3, 2, 1)


def plot3d_files(smv):
    lines = open(smv).read().splitlines()
    out = {}
    for i, line in enumerate(lines):
        if line.startswith("PL3D"):
            parts = line.split()
            out.setdefault(round(float(parts[1]), 2), {})[int(parts[2])] = lines[i + 1].strip()
    return out


def mesh_boxes(fds):
    out = []
    for line in open(fds):
        if line.lstrip().startswith("&MESH"):
            ijk = [int(v) for v in re.search(r"IJK\s*=\s*([\d,\s]+)", line).group(1).replace(",", " ").split()]
            xb = [float(v) for v in re.search(r"XB\s*=\s*([-\d.,\s]+)", line).group(1).replace(",", " ").split()[:6]]
            out.append((ijk, xb))
    return out


def _assemble(parts, boxes, origin, dx, shape):
    q = np.full((5,) + tuple(shape), np.nan, np.float32)
    for part, (ijk, xb) in zip(parts, boxes):
        s = max(1, round(dx / ((xb[1] - xb[0]) / ijk[0])))
        sub = part[:, ::s, ::s, ::s]
        i0, j0, k0 = (round((xb[2 * a] - origin[a]) / dx) for a in range(3))
        q[:, i0:i0 + sub.shape[1], j0:j0 + sub.shape[2], k0:k0 + sub.shape[3]] = sub
    assert not np.isnan(q).any(), "meshes do not cover the screening grid"
    return q


def build_flow(run_dir, chid, run_id, out_dir, fluid_ijk, origin, dx, every=2):
    """Write <out_dir>/flow_<run_id>.b64.txt; returns {"file": "flow/flow_<id>.b64.txt", "frames", "bytes"} or None
    (no scikit-image, or the run has no Plot3D output). fluid_ijk = gas cells [i, j, k] of the grid."""
    if not have_skimage():
        print("  flow: scikit-image is not installed, flow file skipped")
        return None
    from skimage.measure import marching_cubes
    files = plot3d_files(os.path.join(run_dir, chid + ".smv"))
    files = {t: files[t] for n, t in enumerate(sorted(files)) if n % every == 0}
    if not files:
        print("  flow: no Plot3D output in", run_dir)
        return None
    ncx, ncy, ncz = fluid_ijk.shape
    pad = np.pad(fluid_ijk, 1)
    gas_node = np.zeros((ncx + 1, ncy + 1, ncz + 1), bool)
    for a in (0, 1):
        for b in (0, 1):
            for c in (0, 1):
                gas_node |= pad[a:a + ncx + 1, b:b + ncy + 1, c:c + ncz + 1]
    gidx = np.flatnonzero(gas_node.ravel(order="C")).astype("<u4")
    extent = np.array([ncx, ncy, ncz]) * dx
    blobs, off, frames = [], 0, []

    def put(arr):
        nonlocal off
        b = arr.tobytes()
        o = off
        blobs.append(b)
        off += len(b)
        pad4 = (-len(b)) % 4
        if pad4:
            blobs.append(b"\0" * pad4)
            off += pad4
        return o

    gas_off = put(gidx)
    boxes = mesh_boxes(os.path.join(run_dir, chid + ".fds"))
    for t in sorted(files):
        meshes = files[t]
        parts = [read_q(os.path.join(run_dir, meshes[m])) for m in sorted(meshes)]
        base = 0 if 0 in meshes else 1
        q = _assemble(parts, [boxes[m - base] for m in sorted(meshes)], origin, dx, gas_node.shape)
        fr = {"t": t, "iso": []}
        for _, qi, level, _, amb in ISOS:
            fill = amb if amb is not None else float(np.median(q[qi][gas_node]))
            f = q[qi].copy()
            f[~gas_node] = fill
            f = np.pad(f, 1, constant_values=fill)
            if not (f.min() < level < f.max()):
                fr["iso"].append(None)
                continue
            verts, faces, _, _ = marching_cubes(f, level=level)
            qv = np.clip(np.round((verts - 1) * dx / extent * 65535), 0, 65535).astype("<u2")
            fr["iso"].append({"v": put(qv), "nv": len(qv), "f": put(faces.astype("<u4")), "nf": len(faces)})
        vel = np.stack([q[1], q[2], q[3]], -1).reshape(-1, 3)[gidx]
        fr["vel"] = put(np.clip(np.round(vel / VEL_SCALE * 127), -127, 127).astype("i1"))
        fr["vmax"] = round(float(np.abs(vel).max()), 2)
        frames.append(fr)
    header = {"scenario": run_id, "origin": [float(v) for v in origin], "dx": float(dx),
              "nodes": list(gas_node.shape), "extent": extent.tolist(), "vel_scale": VEL_SCALE,
              "gas_nodes": {"off": gas_off, "n": int(len(gidx))},
              "isos": [{"name": n, "level": l, "unit": u} for n, _, l, u, _ in ISOS], "frames": frames}
    hb = json.dumps(header, separators=(",", ":")).encode()
    hb += b" " * ((-len(hb)) % 4)
    blob = struct.pack("<I", len(hb)) + hb + b"".join(blobs)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, f"flow_{run_id}.b64.txt"), "w") as fh:
        fh.write(base64.b64encode(blob).decode())
    return {"file": f"flow/flow_{run_id}.b64.txt", "frames": len(frames), "bytes": len(blob)}
