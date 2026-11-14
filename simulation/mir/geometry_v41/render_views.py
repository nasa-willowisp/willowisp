#!/usr/bin/env python
"""Static review renders of the Mir CFD geometry (pyvista, off-screen).
Usage: uv run --with pyvista --with numpy python render_views.py [out_dir]
"""
import json, sys, os
import numpy as np
import pyvista as pv

pv.OFF_SCREEN = True
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "../../agent_notes/mir_geometry/v4_review/")
OUT = os.path.abspath(OUT)
os.makedirs(OUT, exist_ok=True)
SIZE = (1600, 900)

COL = {  # name -> (colour, hull opacity override)
    "KV_HULL": "#6f8fb5", "CORE_PRK_HULL": "#6fa58f", "SOYUZ_OM_HULL": "#a78fc4",
    "EQ_FLOOR": "#d9d2c8", "EQ_CEIL": "#cfc7bb", "EQ_LEFT": "#e4ddd3", "EQ_RIGHT": "#c4bcb0",
    "PK_AIRLOCK": "#b8b8bd",
    "TGK_HOUSING": "#4a2c14", "TGK_CARTRIDGE": "#7a3b12",
    "IMV_HOSE_END": "#1f6fe0",
    "SOYUZ_DM_UPPER": "#d2b48c", "SOYUZ_DM_COUCHES": "#c19a6b",
    "SOYUZ_BO_DIVAN": "#e0c9a0", "SOYUZ_BO_SERVANT": "#b08850",
    "EXTINGUISHER": "#d02020",
}
rep = json.load(open(os.path.join(HERE, "3_assembly/report.json")))
roles = {k: v.get("role") for k, v in rep["parts"].items()}
roles.setdefault("EXTINGUISHER", "display")
names = list(COL)
meshes = {}
for n in names:
    p = os.path.join(HERE, "2_cad", n + ".stl")
    if os.path.exists(p):
        meshes[n] = pv.read(p)
present = [n for n in names if n in meshes]
SOYUZ = [n for n in present if n.startswith("SOYUZ")]
KV = ["KV_HULL", "EQ_FLOOR", "EQ_CEIL", "EQ_LEFT", "EQ_RIGHT", "TGK_HOUSING", "TGK_CARTRIDGE"]
KV = [n for n in KV if n in meshes]
shell = lambda n: roles.get(n) == "shell"
vent = "IMV_HOSE_END"


def clip(m, axis, keep_positive=True, origin=0.0):
    o = [0, 0, 0]; o["xyz".index(axis)] = origin
    nrm = [0, 0, 0]; nrm["xyz".index(axis)] = 1
    return m.clip(normal=nrm, origin=o, invert=not keep_positive)


def new_plotter(title, names_in_legend):
    pl = pv.Plotter(off_screen=True, window_size=SIZE)
    pl.set_background("white")
    pl.add_text(title, position="upper_edge", font_size=14, color="black")
    return pl


LEGENDS = {}


def add_legend(pl, nm):
    """Legend is drawn with PIL after the screenshot (see save()); the scene is shifted right to make room."""
    LEGENDS[id(pl)] = list(nm)
    pl.camera.SetWindowCenter(-0.15, 0)


def add_part(pl, n, mesh, hull_opacity=0.25):
    if mesh.n_points == 0:
        return
    if shell(n):
        pl.add_mesh(mesh, color=COL[n], opacity=hull_opacity, smooth_shading=False)
    else:
        pl.add_mesh(mesh, color=COL[n], opacity=1.0, smooth_shading=False)


def ruler(pl, xs, zs, y0, x0, z0):
    """1 m grid ticks and labels in the y = y0 plane (side view)."""
    pts = []; lines = []
    def seg(a, b):
        pts.extend([a, b]); lines.append([2, len(pts) - 2, len(pts) - 1])
    for x in xs: seg((x, y0, zs[0]), (x, y0, zs[-1]))
    for z in zs: seg((xs[0], y0, z), (xs[-1], y0, z))
    poly = pv.PolyData(np.array(pts), lines=np.hstack(lines))
    pl.add_mesh(poly, color="#bbbbbb", line_width=1)
    pl.add_point_labels(np.array([(x, y0, z0) for x in xs]), [f"{x:g}" for x in xs], font_size=11,
                        text_color="black", shape=None, show_points=False, always_visible=True)
    pl.add_point_labels(np.array([(x0, y0, z) for z in zs]), [f"{z:g}" for z in zs], font_size=11,
                        text_color="black", shape=None, show_points=False, always_visible=True)


def save(pl, name):
    from PIL import Image, ImageDraw, ImageFont
    path = os.path.join(OUT, name)
    nm = LEGENDS.pop(id(pl), [])
    pl.screenshot(path)
    pl.close()
    im = Image.open(path).convert("RGB")
    d = ImageDraw.Draw(im)
    try:
        f = ImageFont.load_default(size=17)
    except TypeError:
        f = ImageFont.load_default()
    y = 60
    for n in nm:
        d.rectangle([16, y, 36, y + 18], fill=COL[n], outline="black")
        d.text((46, y), n, fill="black", font=f)
        y += 27
    im.save(path)
    print("wrote", name)


# 1 overview
pl = new_plotter("Mir geometry - overview (hulls translucent)", None)
for n in present: add_part(pl, n, meshes[n])
add_legend(pl, present)
pl.camera_position = "iso"; pl.camera.azimuth = 200; pl.camera.elevation = 10
pl.reset_camera(); pl.camera.zoom(1.45)
save(pl, "01_overview.png")

# 2 side section: keep y>0 (TGK side), camera at -y
pl = new_plotter("Side section at y = 0 (y > 0 kept, TGK side); axes in m", None)
for n in present:
    add_part(pl, n, clip(meshes[n], "y", True), 0.3)
ruler(pl, np.arange(-4, 12), np.arange(-2, 3), 0.0, -4.3, -2.2)
xs = np.arange(-4, 12); zs = np.arange(-2, 3)
pl.add_point_labels(np.array([[3.5, 0, -2.4]]), ["x [m]"], font_size=13, text_color="black", shape=None, show_points=False)
pl.add_point_labels(np.array([[-4.6, 0, 2.3]]), ["z [m]"], font_size=13, text_color="black", shape=None, show_points=False)
add_legend(pl, present)
pl.camera.parallel_projection = True
pl.camera.focal_point = (3.35, 0, 0); pl.camera.position = (3.35, -40, 0); pl.camera.up = (0, 0, 1)
pl.camera.parallel_scale = 5.2
save(pl, "02_side_section.png")

# 3 cross-section x = 2.8
pl = new_plotter("Cross-section at x = 2.8 m (through TGK); view from +x, y right, z up", None)
for n in present:
    s = meshes[n].slice(normal=(1, 0, 0), origin=(2.8, 0, 0))
    if s.n_points == 0: continue
    pl.add_mesh(s, color=COL[n], line_width=3, render_lines_as_tubes=False)
pts = []; lines = []
for y in np.arange(-2, 2.01, 0.5):
    pts += [(2.8, y, -1.6), (2.8, y, 1.6)]; lines.append([2, len(pts) - 2, len(pts) - 1])
for z in np.arange(-1.5, 1.51, 0.5):
    pts += [(2.8, -2, z), (2.8, 2, z)]; lines.append([2, len(pts) - 2, len(pts) - 1])
pl.add_mesh(pv.PolyData(np.array(pts), lines=np.hstack(lines)), color="#dddddd", line_width=1)
pl.add_point_labels(np.array([(2.8, y, -1.75) for y in np.arange(-2, 2.01, 1)]), [f"y={y:g}" for y in np.arange(-2, 2.01, 1)],
                    font_size=11, text_color="black", shape=None, show_points=False)
pl.add_point_labels(np.array([(2.8, -2.35, z) for z in np.arange(-1.5, 1.51, 0.5)]), [f"z={z:g}" for z in np.arange(-1.5, 1.51, 0.5)],
                    font_size=11, text_color="black", shape=None, show_points=False)
for z, lab in [(-0.873, "floor z = -0.873"), (1.075, "ceiling z = 1.075")]:
    pl.add_mesh(pv.Line((2.7, -1.8, z), (2.7, 1.8, z)), color="red", line_width=1)
    pl.add_point_labels(np.array([(2.8, 1.95, z)]), [lab], font_size=12, text_color="red", shape=None, show_points=False)
add_legend(pl, [n for n in present if meshes[n].slice(normal=(1, 0, 0), origin=(2.8, 0, 0)).n_points])
pl.camera.parallel_projection = True
pl.camera.focal_point = (2.8, 0, -0.1); pl.camera.position = (40, 0, -0.1); pl.camera.up = (0, 0, 1)
pl.camera.parallel_scale = 2.5
save(pl, "04x_tmp.png") if False else save(pl, "03_cross_section_x2p8.png")


def closeup(title, parts, fname, hull=0.3, scale=1.0, view_dir=(0.55, -1.0, 0.55)):
    pl = new_plotter(title, None)
    b = np.array([meshes[n].bounds for n in parts])
    lo = b[:, [0, 2, 4]].min(0); hi = b[:, [1, 3, 5]].max(0)
    c = (lo + hi) / 2; d = np.linalg.norm(hi - lo)
    for n in parts: add_part(pl, n, clip(meshes[n], "y", True, c[1]), hull)
    others = [n for n in present if n not in parts and n != vent]
    add_legend(pl, parts)
    v = np.array(view_dir) / np.linalg.norm(view_dir)
    pl.camera.focal_point = c; pl.camera.position = c + v * d * 2.2; pl.camera.up = (0, 0, 1)
    pl.camera.zoom(scale)
    save(pl, fname)


kv = KV + [n for n in ("PK_AIRLOCK", vent) if n in meshes]
closeup("Kvant-1 cutaway (y < 0 half removed), TGK on +y wall", kv, "04_kvant1_closeup.png", scale=2.0)
soy = [n for n in present if n.startswith("SOYUZ")]
closeup("Soyuz orbital + descent modules cutaway (y < 0 half removed)", soy, "05_soyuz_closeup.png", scale=2.0)

caps = {
 "01_overview.png": "Whole station, iso view; hulls translucent, equipment light grey, TGK brown, Soyuz interior tan, vent blue.",
 "02_side_section.png": "Side section at y = 0 (y > 0 half kept, view from -y), 1 m grid, x -4.3..11 m, z -2.2..2.2 m.",
 "03_cross_section_x2p8.png": "Cross-section at x = 2.8 m through the TGK; floor z = -0.873 m and ceiling z = 1.075 m marked.",
 "04_kvant1_closeup.png": "Kvant-1 interior cutaway (near y < 0 half removed) with equipment banks, TGK and vent.",
 "05_soyuz_closeup.png": "Soyuz orbital and descent module cutaway with interior parts.",
}
with open(os.path.join(OUT, "index.md"), "w") as f:
    f.write("# Mir geometry review renders\n\nParts shown: " + ", ".join(present) + "\n\n")
    for k, v in caps.items(): f.write(f"- `{k}` - {v}\n")
