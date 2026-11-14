#!/usr/bin/env python3
"""Centre-plane trace of the NASA 'Kvant 1 Astrophysics Module' cutaway -> Kvant-1 walkway profile.

Input : nasa_kvant1_cutaway.png (532 x 450 px, NASA line art; same drawing as on
        rdataspace.github.io/station_mir/mir-tech-kvant-1.html and NASA SP-4225)
Output: trace.json            pixel points, calibration and the (x, z) mm polygons
        trace_overlay.svg     the traced outline drawn over the image (check by eye)

Run:    python3 trace_kvant1.py      (no dependencies)

Drawing orientation: forward docking probe (core side, our x = 0) on the RIGHT, aft drogue
(Soyuz side) on the LEFT, crew up = image up. The drawing is a side cut, so it gives x and z
only; widths across the module (y) are not in it.

Calibration (all ESTIMATED, about +-7 %):
  x: two known stations. Cone start (x = 1710 mm, where the cone meets the lab compartment LO)
     is at image x 366.7; LO aft bulkhead (x = 4290 mm) at image x 215.0
     -> 17.01 mm/px, x = 1710 + (366.7 - X) * 17.01
  z: hull extremes. Outer hull bottom (R 2075, NASA 4.15 m) at image y 380.0 and the top of the
     raised gyrodyne bay (R 2175, the 4.35 m envelope) at image y 118.3
     -> 16.23 mm/px, axis at image y 252.0, z = (252.0 - Y) * 16.23
  The 5 % x/z mismatch is inside the error of an unscaled illustration.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
IMG_W, IMG_H = 532, 450

X_CONE, X_AFT = 366.67, 215.0          # image x of x = 1710 and x = 4290 mm
Y_BOT, Y_TOP = 380.0, 118.33           # image y of z = -2075 and z = +2175 mm
SX = (4290 - 1710) / (X_CONE - X_AFT)  # mm per px along the module
SZ = (2175 + 2075) / (Y_BOT - Y_TOP)   # mm per px vertically
Y_AXIS = Y_BOT - 2075 / SZ


def to_mm(X, Y):
    return [round(1710 + (X_CONE - X) * SX), round((Y_AXIS - Y) * SZ)]


# Walkway (open air) outline at the centre plane, image px, what each point is
WALKWAY_PX = [
    (430.0, 290.0, "neck/cone joint, bottom: inner edge of the docking frame"),
    (406.7, 308.3, "lower forward cone: top of the Kvant Control Station desk"),
    (353.3, 306.0, "deck line meets the desk"),
    (215.0, 306.0, "deck line at the LO aft bulkhead"),
    (215.0, 186.0, "ceiling panel line at the LO aft bulkhead"),
    (366.7, 186.7, "ceiling panel line at the cone start (underside of the gyrodyne bay)"),
    (430.0, 208.3, "neck/cone joint, top: ceiling panels follow the upper cone"),
]
# Work pit under the deck (photo-measuring system, seated cosmonaut)
PIT_PX = [
    (336.7, 306.0, "pit forward edge at the deck"),
    (336.7, 371.7, "pit floor, forward (behind the instrument box)"),
    (260.0, 371.7, "pit floor, aft (feet of the instrument stand)"),
    (260.0, 306.0, "pit aft edge at the deck (curved cover drawn from here down)"),
]
# Landmarks used only to check the calibration
CHECK_PX = {
    "seated cosmonaut head": (283.0, 285.0),
    "seated cosmonaut feet": (283.0, 365.0),
    "docking probe axis": (500.0, 251.0),
}


def main():
    walk = [to_mm(X, Y) for X, Y, _ in WALKWAY_PX]
    pit = [to_mm(X, Y) for X, Y, _ in PIT_PX]
    out = {
        "image": "nasa_kvant1_cutaway.png",
        "calibration": {"mm_per_px_x": round(SX, 3), "mm_per_px_z": round(SZ, 3),
                        "x_of_px": f"1710 + ({X_CONE} - X) * {SX:.3f}",
                        "z_of_px": f"({Y_AXIS:.2f} - Y) * {SZ:.3f}"},
        "walkway_px": [[X, Y, note] for X, Y, note in WALKWAY_PX],
        "walkway_xz_mm": walk,
        "pit_px": [[X, Y, note] for X, Y, note in PIT_PX],
        "pit_xz_mm": pit,
        "checks_mm": {k: to_mm(*v) for k, v in CHECK_PX.items()},
    }
    json.dump(out, open(os.path.join(HERE, "trace.json"), "w"), indent=1)

    def poly(pts, color):
        p = " ".join(f"{X},{Y}" for X, Y, _ in pts)
        return f'<polygon points="{p}" fill="{color}" fill-opacity="0.18" stroke="{color}" stroke-width="1.6"/>'

    marks = "".join(f'<circle cx="{X}" cy="{Y}" r="2.2" fill="#d33"/>' for X, Y, _ in WALKWAY_PX + PIT_PX)
    cal = (f'<line x1="{X_CONE}" y1="60" x2="{X_CONE}" y2="420" stroke="#1a7" stroke-dasharray="4 3"/>'
           f'<line x1="{X_AFT}" y1="60" x2="{X_AFT}" y2="420" stroke="#1a7" stroke-dasharray="4 3"/>'
           f'<line x1="100" y1="{Y_AXIS}" x2="520" y2="{Y_AXIS}" stroke="#1a7" stroke-dasharray="2 3"/>'
           f'<text x="{X_CONE + 3}" y="72" font-size="9" fill="#1a7">x 1710</text>'
           f'<text x="{X_AFT + 3}" y="72" font-size="9" fill="#1a7">x 4290</text>'
           f'<text x="104" y="{Y_AXIS - 3}" font-size="9" fill="#1a7">z 0</text>')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
           f'viewBox="0 0 {IMG_W} {IMG_H}" width="{IMG_W * 2}" height="{IMG_H * 2}">'
           f'<image href="nasa_kvant1_cutaway.png" xlink:href="nasa_kvant1_cutaway.png" width="{IMG_W}" height="{IMG_H}"/>'
           f'{cal}{poly(WALKWAY_PX, "#1f6fd1")}{poly(PIT_PX, "#e07b00")}{marks}</svg>')
    open(os.path.join(HERE, "trace_overlay.svg"), "w").write(svg)
    print(json.dumps({k: out[k] for k in ("calibration", "walkway_xz_mm", "pit_xz_mm", "checks_mm")}, indent=1))


if __name__ == "__main__":
    main()
