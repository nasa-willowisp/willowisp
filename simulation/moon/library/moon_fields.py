"""FDS slice files of one moon run -> the field files of the app's bundle (fields/meta.json, <id>.bin, <id>.v.bin,
<id>.series.json), in the format of simulation/mir/sample_bundle/fields (agent_notes/sim-app/design/fields-contract.md,
reader: rag/static/sim_fields.js). Adapted from the Mir field-board extractor (extract.py + build_bundle_fields.py).

Differences from the Mir extractor, all forced by what the moon run saves:
- The run has 2-D slices (&SLCF PBX/PBY/PBZ) on grid planes, not 3-D slices, so each cut is the average of the four
  corner nodes of a cell on that plane (Mir: eight nodes of a cell layer). Nodes inside solid (no gas cell around)
  are left out of the average. A cell is solid when both cell layers either side of the plane are solid.
  `meta.layers` is the 0.4 m band (the two cell layers) around the plane, so `depthOf` gives the plane position.
- Fields: only what the slices hold: T (TEMPERATURE), speed (from U/V/W-VELOCITY), vis (SOOT VISIBILITY). No species.
- One cut per axis (z, y, x), as the format has. Plan = z 1.2 m, Side = y -0.6 m (FDS snaps the asked -0.7 to the
  nearest grid line), Section = x 0.0 m. z 3.6 m is in the run but the format has no second layer.
- Fixed value ranges (T 20-1200 C sqrt, speed 0-1.5 m/s sqrt, vis 0-30 m lin) so runs share one colour scale and
  one run can be added without re-coding the others. Frames every 10 s from 0 to t_end.
"""
import glob
import json
import os
import re
import struct

import numpy as np

X, Y, Z = 0, 1, 2
# the cut asked for on each axis (m): z 1.2 = plan, y -0.7 (snaps to -0.6) = side, x 0.0 = section
TARGET = {"z": 1.2, "y": -0.7, "x": 0.0}
AXI = {"x": 0, "y": 1, "z": 2}
ORDER = ["z", "y", "x"]
INPLANE = {"z": (0, 1), "y": (0, 2), "x": (1, 2)}       # components of (U, V, W) that lie in each cut
HORIZ = {"z": ("x", "y"), "y": ("x", "z"), "x": ("y", "z")}   # horizontal, vertical axis of each cut
VMAX = 1.5                                              # m/s that int8 127 stands for in <id>.v.bin
STEP_S = 10.0
AMBIENT = {"T": 22.0, "vis": 30.0, "speed": 0.0}
# (key, name, label, unit, scale, lo, hi)
FIELDS = [("T", "TEMPERATURE", "Temperature", "°C", "sqrt", 20.0, 1200.0),
          ("speed", "SPEED", "Air speed", "m/s", "sqrt", 0.0, 1.5),
          ("vis", "VISIBILITY", "Visibility", "m", "lin", 0.0, 30.0)]
SUB = {"z": "z = {at:.1f} m, seen from above", "y": "y = {at:.1f} m, seen from the side",
       "x": "x = {at:.1f} m, looking toward the airlock"}
LABEL = {"z": "Plan, lower deck", "y": "Along the rack", "x": "Across the habitat"}


# ---------------------------------------------------------------- FDS file readers
def _records(path):
    b = open(path, "rb").read()
    o = 0
    while o < len(b):
        n = struct.unpack_from("<i", b, o)[0]
        yield b[o + 4:o + 4 + n]
        o += 8 + n


def read_sf(path):
    """(times, data[nt, ni, nj, nk]) of one slice file (node values)."""
    rec = _records(path)
    for _ in range(3):
        next(rec)
    i1, i2, j1, j2, k1, k2 = struct.unpack("<6i", next(rec))
    shape = (i2 - i1 + 1, j2 - j1 + 1, k2 - k1 + 1)
    ts, fr = [], []
    for r in rec:
        ts.append(struct.unpack("<f", r[:4])[0])
        fr.append(np.frombuffer(next(rec), "<f4").reshape(shape, order="F"))
    return np.array(ts), np.array(fr)


def smv_slices(smv):
    """{(quantity, axis, node index): file name} of the 2-D slices in a .smv (single-mesh runs)."""
    out = {}
    lines = open(smv).read().splitlines()
    for n, l in enumerate(lines):
        if not l.startswith("SLCF"):
            continue
        if int(l.split()[1]) != 1:
            raise ValueError("only single-mesh runs are supported (slice on mesh %s)" % l.split()[1])
        i1, i2, j1, j2, k1, k2 = [int(s) for s in l.split("&")[1].split("!")[0].split()]
        flat = [(a, lo) for a, (lo, hi) in zip("xyz", ((i1, i2), (j1, j2), (k1, k2))) if lo == hi]
        if len(flat) != 1:
            continue
        out[(lines[n + 2].strip(), flat[0][0], flat[0][1])] = lines[n + 1].strip()
    return out


def read_csv(path):
    import csv
    rows = list(csv.reader(open(path, encoding="utf-8", errors="replace")))
    if len(rows) < 3:
        return [], [], np.zeros((0, 0))
    data = []
    for r in rows[2:]:
        if r and r[0].strip():
            try:
                data.append([float(x) for x in r])
            except ValueError:
                break   # a row FDS is still writing
    return [h.strip() for h in rows[1]], [u.strip() for u in rows[0]], np.array(data)


def solid_from_fds(fds, origin, dx, shape):
    """Solid cells [i, j, k] as the solver saw them: the union of the &OBST boxes (cell centre strictly inside)."""
    m = np.zeros(shape, bool)
    c = [origin[a] + dx * (np.arange(shape[a]) + 0.5) for a in range(3)]
    for line in open(fds):
        if line.startswith("&OBST"):
            v = [float(s) for s in re.search(r"XB=([^ /]+)", line).group(1).rstrip(",").split(",")]
            m[np.ix_(*[(c[a] > v[2 * a]) & (c[a] < v[2 * a + 1]) for a in range(3)])] = True
    return m


def read_geo(fds):
    """{"vents": [{surf, xb, comment}], "probes": {id: [x, y, z]}, "nozzle": None} from the &VENT/&SURF/&DEVC lines."""
    surf, vents, probes = {}, [], {}
    cmt = re.compile(r"\s/(?:\s+|$)(.*)$")
    for line in open(fds):
        if line.startswith("&SURF"):
            m = cmt.search(line)
            surf[re.search(r"ID='([^']+)'", line).group(1)] = m.group(1).strip() if m else ""
        elif line.startswith("&VENT"):
            m = cmt.search(line)
            vents.append({"surf": re.search(r"SURF_ID='([^']+)'", line).group(1),
                          "xb": [float(v) for v in re.search(r"XB=([^ /]+)", line).group(1).rstrip(",").split(",")],
                          "comment": m.group(1).strip() if m else ""})
        elif line.startswith("&DEVC") and "_temperature'" in line:
            pid = re.search(r"ID='([a-z_0-9]+)_temperature'", line).group(1)
            probes[pid] = [float(v) for v in re.search(r"XYZ=([^ /]+)", line).group(1).rstrip(",").split(",")]
    for v in vents:
        v["comment"] = surf.get(v["surf"]) or v["comment"]
    return {"vents": vents, "probes": probes, "nozzle": None}


# ---------------------------------------------------------------- cuts
def gas_nodes(solid):
    """Nodes with at least one gas cell around them, [ni+1, nj+1, nk+1]."""
    gas = np.pad(~solid, 1)
    n = np.zeros(tuple(s + 1 for s in solid.shape), bool)
    for a in (0, 1):
        for b in (0, 1):
            for c in (0, 1):
                n |= gas[a:a + n.shape[0], b:b + n.shape[1], c:c + n.shape[2]]
    return n


def _take(arr, axis, idx):
    return np.take(arr, idx, axis=axis)


def nodes_to_cells(a, w):
    """a[nt, nu+1, nv+1] node values, w[nu+1, nv+1] bool (node is usable) -> cells[nt, nu, nv]: mean of the usable
    corners, None where a cell has no usable corner."""
    wf = w.astype(float)
    num = (a[:, :-1, :-1] * wf[:-1, :-1] + a[:, 1:, :-1] * wf[1:, :-1] + a[:, :-1, 1:] * wf[:-1, 1:] + a[:, 1:, 1:] * wf[1:, 1:])
    den = wf[:-1, :-1] + wf[1:, :-1] + wf[:-1, 1:] + wf[1:, 1:]
    return num / np.maximum(den, 1.0), den > 0


def pick_planes(smv):
    """{axis: node index} of the slice plane nearest TARGET on each axis (needs a TEMPERATURE slice there)."""
    sl = smv_slices(smv)
    return sl, {a: min((n for (q, ax, n) in sl if q == "TEMPERATURE" and ax == a), key=lambda n: abs(n - TARGET[a])) for a in "zyx"}


def build_cuts(run_dir, chid, origin, dx, solid, times):
    """The cuts of one run: ({plane: {key: [nt, nu, nv] cells}}, {plane: [nt, 2, nu, nv] in-plane velocity}, plane info)."""
    smv = os.path.join(run_dir, chid + ".smv")
    sl, idx = pick_planes(smv)
    gn = gas_nodes(solid)
    shape = solid.shape
    vals, vel, info = {}, {}, {}
    for p in ORDER:
        ax = AXI[p]
        node = idx[p]
        pos = origin[ax] + dx * node
        h, v = HORIZ[p]
        # solid cell in the cut: both cell layers either side of the plane are solid
        lo, hi = max(node - 1, 0), min(node, shape[ax] - 1)
        gas_cell = ~(_take(solid, ax, lo) & _take(solid, ax, hi))
        wnode = _take(gn, ax, node)
        data = {}
        for q in ("TEMPERATURE", "SOOT VISIBILITY", "U-VELOCITY", "V-VELOCITY", "W-VELOCITY"):
            ts, fr = read_sf(os.path.join(run_dir, sl[(q, p, node)]))
            data[q] = np.squeeze(fr, axis=1 + ax)                       # [nt, nu+1, nv+1]
        pick = np.abs(ts[None, :] - np.asarray(times)[:, None]).argmin(axis=1)   # nearest saved frame, like Mir
        d = {k: v_[pick] for k, v_ in data.items()}
        sp = np.sqrt(d["U-VELOCITY"] ** 2 + d["V-VELOCITY"] ** 2 + d["W-VELOCITY"] ** 2)
        cells = {}
        for key, node_vals in (("T", d["TEMPERATURE"]), ("vis", d["SOOT VISIBILITY"]), ("speed", sp)):
            c, ok = nodes_to_cells(node_vals, wnode)
            cells[key] = np.where(ok, c, AMBIENT[key])
        comps = [d[n] for n in ("U-VELOCITY", "V-VELOCITY", "W-VELOCITY")]
        a, b = INPLANE[p]
        vv = np.stack([nodes_to_cells(comps[a], wnode)[0], nodes_to_cells(comps[b], wnode)[0]], axis=1)
        vals[p], vel[p] = cells, vv
        info[p] = {"at": round(float(pos), 4), "solid": ~gas_cell, "ax": [h, v]}
    return vals, vel, info


# ---------------------------------------------------------------- encoding
def _encode(a, f):
    """a[nt, nu, nv] -> uint8 [nt, rows, cols]: 1..255 = lo..hi (sqrt-coded when f scale is sqrt), top row first."""
    s = (np.clip(a, f["lo"], f["hi"]) - f["lo"]) / (f["hi"] - f["lo"])
    if f["scale"] == "sqrt":
        s = np.sqrt(s)
    b = np.round(s * 254).astype(np.uint8) + 1
    return np.transpose(b, (0, 2, 1))[:, ::-1, :]


def make_meta(origin, dx, shape, times, info, fields):
    """meta.json without run entries: times, planes, fields (with offsets), order, vmax, layers, layout, cell_m."""
    meta = {"times": list(times), "runs": [], "planes": {}, "fields": [dict(f) for f in fields], "order": list(ORDER)}
    for p in ORDER:
        h, v = info[p]["ax"]
        ah, av = AXI[h], AXI[v]
        sol = info[p]["solid"].astype(np.uint8)
        meta["planes"][p] = {
            "shape": [int(shape[ah]), int(shape[av])],
            "solid": sol.T[::-1].ravel().astype(int).tolist(),
            "label": LABEL[p], "sub": SUB[p].format(at=info[p]["at"] + 0.0).replace("-", "\u2212"),
            "ext": [round(float(origin[ah]), 4), round(float(origin[ah] + dx * shape[ah]), 4),
                    round(float(origin[av]), 4), round(float(origin[av] + dx * shape[av]), 4)],
            "ax": [h, v], "at": info[p]["at"]}
    nt = len(times)
    sizes = {p: nt * meta["planes"][p]["shape"][0] * meta["planes"][p]["shape"][1] for p in ORDER}
    offs, o = {}, 0
    for p in ORDER:
        offs[p] = o
        o += sizes[p]
    block = o
    for i, f in enumerate(meta["fields"]):
        f["offset"] = i * block
    meta["layout"] = {"bytes_per_run": block * len(meta["fields"]), "plane_offsets": offs, "field_bytes": block}
    voffs, o = {}, 0
    for p in ORDER:
        voffs[p] = o
        o += 2 * sizes[p]
    meta["layout"].update(vel_bytes_per_run=o, vel_plane_offsets=voffs)
    meta["cell_m"] = dx
    meta["vmax"] = VMAX
    meta["layers"] = {p: [round(info[p]["at"] - dx, 4), round(info[p]["at"] + dx, 4)] for p in ORDER}
    meta["geo"], meta["files"] = {}, {}
    return meta


def encode_run(meta, vals, vel):
    """(bytes of <id>.bin, bytes of <id>.v.bin)."""
    buf = bytearray()
    for f in meta["fields"]:
        for p in meta["order"]:
            buf += _encode(vals[p][f["key"]], f).tobytes()
    vb = bytearray()
    for p in meta["order"]:
        b = np.clip(np.round(vel[p] / meta["vmax"] * 127), -127, 127).astype(np.int8)   # [nt, 2, nu, nv]
        vb += np.transpose(b, (0, 1, 3, 2))[:, :, ::-1, :].tobytes()
    assert len(buf) == meta["layout"]["bytes_per_run"], (len(buf), meta["layout"])
    assert len(vb) == meta["layout"]["vel_bytes_per_run"], (len(vb), meta["layout"])
    return bytes(buf), bytes(vb)


def series_doc(run_dir, chid):
    """series.json: hrr and devc as {cols, units, data} (every second row kept when more than 200; no mass file)."""
    out = {}
    for kind in ("hrr", "devc"):
        path = os.path.join(run_dir, f"{chid}_{kind}.csv")
        if not os.path.exists(path):
            continue
        h, u, a = read_csv(path)
        if not h:
            continue
        keep = a[::2] if len(a) > 200 else a
        out[kind] = {"cols": h, "units": u, "data": np.round(keep, 6).tolist()}
    return out


def find_chid(run_dir):
    smv = sorted(glob.glob(os.path.join(run_dir, "*.smv")))
    if not smv:
        raise FileNotFoundError("no .smv in %s" % run_dir)
    return os.path.basename(smv[0])[:-4]
