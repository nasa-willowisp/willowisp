#!/usr/bin/env python3
"""Embed the built scene, parameters, conditions and report into the v4.1 viewer.

    python3 make_viewer.py              # artifact fragment -> viewer/kvant1_viewer.html
    python3 make_viewer.py --out DIR    # full page -> DIR/index.html (served by rag/sim_routes.py)
"""
import argparse, ast, base64, json, os, struct, zipfile
H = os.path.dirname(os.path.abspath(__file__))
def j(p):
    if not os.path.exists(os.path.join(H, p)):
        return "{}"
    return json.dumps(json.load(open(os.path.join(H, p), encoding="utf-8")), separators=(",", ":")).replace("</", "<\\/")

def npy(zf, name):
    """Parse one .npy member of an npz with the stdlib: returns (shape, descr, fortran_order, raw bytes)."""
    b = zf.read(name)
    assert b[:6] == b"\x93NUMPY"
    major = b[6]
    hl, off = (struct.unpack("<H", b[8:10])[0], 10) if major == 1 else (struct.unpack("<I", b[8:12])[0], 12)
    hdr = ast.literal_eval(b[off:off + hl].decode("latin1"))
    return tuple(hdr["shape"]), hdr["descr"], hdr["fortran_order"], b[off + hl:]

def grid_json():
    """fds_grid.npz -> {shape [nz,ny,nx], origin, dx, fluid_b64 (bit-packed, C order, LSB first)}."""
    path = os.path.join(H, "4_conditions/fds_grid.npz")
    if not os.path.exists(path):
        return "{}"
    with zipfile.ZipFile(path) as zf:
        shape, descr, fortran, raw = npy(zf, "fluid.npy")
        assert descr == "|b1", descr
        o_shape, o_descr, _, o_raw = npy(zf, "origin.npy")
        _, d_descr, _, d_raw = npy(zf, "dx.npy")
    nz, ny, nx = shape
    cells = bytearray(raw)
    if fortran:  # reorder to C order
        cells = bytearray(cells[a + nz * (b + ny * c)] for a in range(nz) for b in range(ny) for c in range(nx))
    packed = bytearray((len(cells) + 7) // 8)
    for n, v in enumerate(cells):
        if v:
            packed[n >> 3] |= 1 << (n & 7)
    origin = list(struct.unpack("<%dd" % (len(o_raw) // 8), o_raw))
    dx = struct.unpack("<d", d_raw[:8])[0]
    return json.dumps({"shape": [nz, ny, nx], "origin": origin, "dx": dx,
                       "fluid_b64": base64.b64encode(bytes(packed)).decode()}, separators=(",", ":"))
PAGE_HEAD = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
             '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
             '<style>body{margin:0}[hidden]{display:none!important}</style></head><body>')
PAGE_TAIL = "</body></html>"
def assemble() -> str:
    """The viewer as an artifact fragment: the template with the committed inputs pasted in."""
    with open(os.path.join(H, "viewer_template.html"), encoding="utf-8") as f:
        html = f.read()
    for key, path in (("__SCENE__", "3_assembly/scene.json"), ("__PARAMS__", "1_parts/parameters.json"),
                      ("__COND__", "4_conditions/conditions.json"), ("__REPORT__", "3_assembly/report.json"),
                      ("__RESULTS__", "4_conditions/results.json")):
        html = html.replace(key, j(path))
    return html.replace("__GRID__", grid_json())


def page(html: str) -> str:
    """A fragment wrapped as a full page (the sim server serves this when no build exists)."""
    return PAGE_HEAD + html + PAGE_TAIL


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", metavar="DIR", help="write a full page to DIR/index.html instead of the fragment")
    args = ap.parse_args()
    html = assemble()
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        out = os.path.join(args.out, "index.html")
        html = page(html)
    else:
        os.makedirs(os.path.join(H, "viewer"), exist_ok=True)
        out = os.path.join(H, "viewer", "kvant1_viewer.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(html)
    print(out, len(html) // 1024, "KB")


if __name__ == "__main__":
    main()
