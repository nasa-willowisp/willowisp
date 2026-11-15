"""FLEX (PSI-69) time series, read from the vector plots in the FLEX PDFs, and the FLEX tests nearest a simulated agent.

The PSI archive has no FLEX time series as tables: each test's history is a vector plot in FLEX-NNN_Summary.pdf or
FLEX-NNN_DropHist.pdf. The markers and lines are real vector paths and the axes carry numeric tick labels, so the data
can be read back exactly (to the plot's resolution):

    d2     droplet size (D/D0)^2 over time (red markers, left axis)
    flame  flame diameter Df in mm over time (the highest marker series on the Df axis; the lower ones are Df/Dd)
    rad    radiometer reading in V over time (the blue line, DropHist files only: flame radiation)

Time on the plots is t/D0^2 (s/mm^2); it is returned in seconds (x D0^2). There is no temperature history in FLEX.
A plot whose axes cannot be calibrated (multi-panel pages, scans) gives no series; the reason is returned.

    series(test_id)            {id, files, d0_mm, series: {d2, flame, rad}, note}   cached in data/answer_cache/flex_series/
    nearest(agent, n)          FLEX tests nearest cabin air (21 % O2, 1 atm) with that agent as diluent, that have a plot
"""
import json
import logging
import math
import re
from pathlib import Path

from . import config

log = logging.getLogger("willowisp.flex")
FLEX_DIR = config.PDF_DIR / "PSI-69_FLEX"
CACHE = config.DATA / "answer_cache" / "flex_series"
TESTS = config.ROOT / "graph" / "data" / "psi-69.json"
VERSION = 5                      # bump when the reading changes: cached series of older versions are read again
MAX_POINTS = 240
NUM = re.compile(r"^-?\d+(?:\.\d+)?$")


# ---------------------------------------------------------------- the test table and the PDF index
def tests() -> list:
    try:
        return json.loads(TESTS.read_text())["tests"]
    except (OSError, ValueError, KeyError):
        return []


def _ident(test_id: str) -> str:
    return str(test_id).split("_")[0]


def pdf_index() -> dict:
    """{FLEX identifier: [pdf names]} from the text of every Summary / DropHist PDF; cached by the folder's mtime."""
    if not FLEX_DIR.is_dir():
        return {}
    f = CACHE / "index.json"
    stamp = int(FLEX_DIR.stat().st_mtime)
    try:
        j = json.loads(f.read_text())
        if j.get("stamp") == stamp and j.get("v") == VERSION:
            return j["index"]
    except (OSError, ValueError, KeyError):
        pass
    import pymupdf   # noqa: PLC0415
    idents = {_ident(t["id"]) for t in tests()}
    out = {}
    for p in sorted(FLEX_DIR.glob("*.pdf")):
        if not re.search(r"(Summary|DropHist)\.pdf$", p.name):
            continue
        try:
            with pymupdf.open(p) as d:
                words = set(re.findall(r"[0-9A-Za-z]+", d[0].get_text()))
        except Exception:   # noqa: BLE001  a broken PDF is skipped
            continue
        for i in idents & words:
            out.setdefault(i, []).append(p.name)
    CACHE.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"stamp": stamp, "v": VERSION, "index": out}))
    return out


# ---------------------------------------------------------------- reading one plot
def _fit(pairs):
    """value = a * pixel + b from (pixel, value) tick pairs; None unless at least 3 ticks lie on one line."""
    if len(pairs) < 3:
        return None
    n = len(pairs)
    mx = sum(p for p, _ in pairs) / n
    my = sum(v for _, v in pairs) / n
    sxx = sum((p - mx) ** 2 for p, _ in pairs)
    if sxx == 0:
        return None
    a = sum((p - mx) * (v - my) for p, v in pairs) / sxx
    b = my - a * mx
    span = max(v for _, v in pairs) - min(v for _, v in pairs)
    if span == 0 or max(abs(a * p + b - v) for p, v in pairs) > 0.02 * span:
        return None
    return a, b


def _axes(page):
    """{"x": fit, "left": fit, "right": [fits by x]} from the numeric tick labels, or a reason string."""
    spans = []
    for blk in page.get_text("dict")["blocks"]:
        for ln in blk.get("lines", []):
            if abs(ln["dir"][0] - 1) > 1e-3:
                continue
            for s in ln["spans"]:
                t = s["text"].strip()
                if NUM.match(t):
                    x0, y0, x1, y1 = s["bbox"]
                    spans.append({"v": float(t), "cx": (x0 + x1) / 2, "cy": (y0 + y1) / 2, "x1": x1, "y0": y0})
    def groups(key, tol):   # labels whose key (row top, or column right edge) lies within tol of the group's last one
        out = []
        for sp in sorted(spans, key=key):
            if out and key(sp) - key(out[-1][-1]) <= tol:
                out[-1].append(sp)
            else:
                out.append([sp])
        return out
    def time_axis(r):   # a time axis: 4+ labels rising evenly from left to right
        r = sorted(r, key=lambda sp: sp["cx"])
        return len(r) >= 4 and all(b["v"] > a["v"] for a, b in zip(r, r[1:])) and _fit([(sp["cx"], sp["v"]) for sp in r]) is not None
    rows = [r for r in groups(lambda sp: sp["y0"], 3) if time_axis(r)]
    cols = [c for c in groups(lambda sp: sp["x1"], 10) if len(c) >= 3 and len({round(sp["cy"]) for sp in c}) >= 3]
    if len(rows) != 1:
        return "the page has %d time axes (a multi-panel or unusual layout)" % len(rows)
    x = _fit([(s["cx"], s["v"]) for s in rows[0]])
    cols.sort(key=lambda c: min(s["cx"] for s in c))
    fits = [_fit([(s["cy"], s["v"]) for s in c]) for c in cols]
    if x is None or not fits or fits[0] is None:
        return "the axes could not be calibrated"
    return {"x": x, "left": fits[0], "right": [f for f in fits[1:] if f]}


def _thin(pts):
    pts.sort()
    if len(pts) <= MAX_POINTS:
        return pts
    step = len(pts) / MAX_POINTS
    return [pts[int(i * step)] for i in range(MAX_POINTS)]


def read_plot(path: Path) -> dict:
    """{"d0_mm", "series": {...}, "note"} of one FLEX plot PDF."""
    import pymupdf   # noqa: PLC0415
    with pymupdf.open(path) as d:
        page = d[0]
        text = page.get_text()
        m = re.search(r"D\s*0\s*=\s*([\d.]+)\s*mm", text)
        d0 = float(m.group(1)) if m else None
        ax = _axes(page)
        if isinstance(ax, str) or not d0:
            return {"d0_mm": d0, "series": {}, "note": ax if isinstance(ax, str) else "no D0 on the plot"}
        X = lambda px: (ax["x"][0] * px + ax["x"][1]) * d0 * d0   # noqa: E731  t/D0^2 -> s
        on = lambda f, py: f[0] * py + f[1]   # noqa: E731
        markers, lines = {}, {}
        for dr in page.get_drawings():
            items = dr.get("items") or []
            col = tuple(round(c, 2) for c in (dr.get("color") or dr.get("fill") or (0, 0, 0)))
            if items and all(i[0] == "c" for i in items):
                r = dr["rect"]
                markers.setdefault(col, []).append(((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2))
            elif len(items) >= 50 and all(i[0] == "l" for i in items):
                lines.setdefault(col, []).extend((i[1].x, i[1].y) for i in items)
    out = {}
    red = [c for c in markers if c[0] > .9 and c[1] < .3 and c[2] < .2]
    if red:
        pts = max((markers[c] for c in red), key=len)
        out["d2"] = _thin([[round(X(x), 3), round(on(ax["left"], y), 4)] for x, y in pts if X(x) >= 0])
    if ax["right"]:
        df = ax["right"][0]
        best = None
        for c, pts in markers.items():
            if c in red or len(pts) < 20:
                continue
            vals = sorted(on(df, y) for _, y in pts)
            med = vals[len(vals) // 2]
            if 2 <= med <= 40 and (best is None or med > best[0]):
                best = (med, pts)
        if best:
            out["flame"] = _thin([[round(X(x), 3), round(on(df, y), 3)] for x, y in best[1] if X(x) >= 0])
    if len(ax["right"]) >= 2 and "Radiometer" in text:   # only a plot with a radiometer axis
        blue = [c for c in lines if c[2] > .9 and c[0] < .2 and c[1] < .4]
        if blue:
            rad = ax["right"][1]
            pts = max((lines[c] for c in blue), key=len)
            out["rad"] = _thin([[round(X(x), 3), round(on(rad, y), 4)] for x, y in pts if X(x) >= 0])
    return {"d0_mm": d0, "series": out, "note": "" if out else "no data series found on the plot"}


# ---------------------------------------------------------------- one test, cached
def series(test_id: str) -> dict:
    ident = _ident(test_id)
    if not re.fullmatch(r"[0-9A-Za-z]+", ident):
        raise ValueError("not a FLEX test id")
    f = CACHE / f"{ident}.json"
    try:
        j = json.loads(f.read_text())
        if j.get("v") == VERSION:
            return j
    except (OSError, ValueError):
        pass
    files = pdf_index().get(ident) or []
    out = {"v": VERSION, "id": ident, "files": files, "d0_mm": None, "series": {}, "note": "" if files else "no plot PDF for this test"}
    for name in sorted(files, key=lambda n: "DropHist" not in n):   # the DropHist plot also has the radiometer
        try:
            r = read_plot(FLEX_DIR / name)
        except Exception as e:   # noqa: BLE001
            log.warning("flex: %s: %s", name, e)
            continue
        out["d0_mm"] = out["d0_mm"] or r["d0_mm"]
        for k, v in r["series"].items():
            out["series"].setdefault(k, v)
        if not out["series"]:
            out["note"] = r["note"]
    if out["series"]:
        out["note"] = ""
    CACHE.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out))
    return out


# ---------------------------------------------------------------- tests to show beside a simulated agent
def _matches(t: dict, agent: str) -> bool:
    co2, he = t.get("co2") or 0, t.get("he") or 0
    return {"CO2": co2 > 0 and not he, "He": he > 0 and not co2, "N2": not co2 and not he}.get(agent, False)


def nearest(agent: str, n: int = 2) -> list:
    """Up to n FLEX tests with this agent as diluent, nearest 21 % O2 and 1 atm, each with its time series."""
    idx = pdf_index()
    cands = [t for t in tests() if _matches(t, agent) and _ident(t["id"]) in idx and isinstance(t.get("o2"), (int, float))]
    cands.sort(key=lambda t: (abs(t["o2"] - 21) + 8 * abs((t.get("p") or 1) - 1), -(t.get("co2") or 0) - (t.get("he") or 0)))
    out = []
    for t in cands:
        s = series(t["id"])
        if not (s["series"].get("flame") or s["series"].get("d2")):
            continue
        out.append({"agent": agent, "test": {k: t.get(k) for k in ("id", "fuel", "o2", "co2", "he", "p", "d0", "endMode", "tBurn", "dExt")},
                    "series": s["series"], "d0_mm": s["d0_mm"]})
        if len(out) >= n:
            break
    return out
