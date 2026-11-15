"""CAD outlines on the field map's cuts (simulation/mir/library/field_outlines.py).

    python -m pytest simulation/mir/tests/test_field_outlines.py
"""
import importlib.util
import json
import os

MIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("field_outlines", os.path.join(MIR, "library", "field_outlines.py"))
FO = importlib.util.module_from_spec(spec)
spec.loader.exec_module(FO)
META = os.path.join(MIR, "sample_bundle", "fields", "meta.json")


def _cube():
    """Unit cube [0, 1]^3 as 12 triangles."""
    v = [(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return [[v[a], v[b], v[c]] for q in quads for a, b, c in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))]


def _area(loop):
    return abs(sum(loop[i - 1][0] * p[1] - p[0] * loop[i - 1][1] for i, p in enumerate(loop))) / 2


def test_a_cube_cut_through_the_middle_is_one_unit_square():
    loops = FO.section(_cube(), "z", 0.5, ["x", "y"])
    assert len(loops) == 1 and len(loops[0]) == 4
    assert abs(_area(loops[0]) - 1.0) < 1e-9


def test_cut_position_from_the_subtitle():
    assert FO.cut_at("z", {"sub": "z = −0.7 m, seen from above"}) == -0.7
    assert FO.cut_at("x", {"sub": "x = 2.7 m, looking aft"}) == 2.7
    assert FO.cut_at("y", {"at": 0.1, "sub": "nothing"}) == 0.1


def _inside(loops, u, v):
    c = False
    for L in loops:
        for i in range(len(L)):
            (x1, y1), (x2, y2) = L[i - 1], L[i]
            if (y1 > v) != (y2 > v) and u < x1 + (v - y1) * (x2 - x1) / (y2 - y1):
                c = not c
    return c


def test_sample_bundle_outlines_hold_every_gas_cell():
    """Each cut has an outline, and every gas cell FDS solved sits inside it (the outline only smooths the walls)."""
    m = json.load(open(META, encoding="utf-8"))
    cm = m["cell_m"]
    for plane, p in m["planes"].items():
        assert p.get("outline"), plane
        assert isinstance(p.get("at"), float), plane
        w, h = p["shape"]
        e = p["ext"]
        for r in range(h):
            for i in range(w):
                if not p["solid"][r * w + i]:
                    assert _inside(p["outline"], e[0] + (i + 0.5) * cm, e[3] - (r + 0.5) * cm), (plane, i, r)
