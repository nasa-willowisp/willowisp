"""Rebuild BASS-II Appendix A test-matrix tables (Summary Report pp.111-122) from the PDF
geometry: column bounds from vertical rules, row bounds from horizontal rules, cell text from
word positions. Output: raw cells per row (data/extract/bass2/matrix_raw.jsonl).

The text layer scrambles decimals ("22.2" -> "222 ."), so numeric cells keep only their digit
sequence here; decimal placement is fixed in the reviewed gold file."""
import json
import sys
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[2]
PDF = ROOT / "data/pdfs/PSI-25_BASS-II/BASS-II_Summary_Report.pdf"
OUT = ROOT / "data/extract/bass2/matrix_raw.jsonl"


def rules(page, bbox):
    """Table rules are drawn as many short thin rectangles; group them by position."""
    from collections import defaultdict
    x0, y0, x1, y1 = bbox
    hw, vh = defaultdict(float), defaultdict(float)
    for d in page.get_drawings():
        for it in d["items"]:
            if it[0] == "re":
                r = it[1]
                if r.height < 1.5 and r.width > 0:
                    hw[round(r.y0)] += r.width
                elif r.width < 1.5 and r.height > 0:
                    vh[round(r.x0)] += r.height
            elif it[0] == "l":
                a, b = it[1], it[2]
                if abs(a.y - b.y) < 0.6:
                    hw[round(a.y)] += abs(b.x - a.x)
                elif abs(a.x - b.x) < 0.6:
                    vh[round(a.x)] += abs(b.y - a.y)
    def merge(d, need):
        out = []
        for k in sorted(k for k, v in d.items() if v >= need):
            if not out or k - out[-1] > 2:
                out.append(k)
        return out
    return merge(hw, (x1 - x0) * 0.5), merge(vh, (y1 - y0) * 0.5)


def main():
    doc = pymupdf.open(PDF)
    rows_out = []
    for pno in range(111, 123):
        page = doc[pno - 1]
        tabs = page.find_tables().tables
        if not tabs:
            continue
        bbox = tabs[0].bbox
        hs, vs = rules(page, bbox)
        hs = [y for y in hs if bbox[1] - 2 <= y <= bbox[3] + 2]
        vs = [x for x in vs if bbox[0] - 2 <= x <= bbox[2] + 2]
        words = page.get_text("words")
        def cell(x0, y0, x1, y1):
            ws = [w for w in words if x0 - 1 <= (w[0] + w[2]) / 2 <= x1 + 1 and y0 - 1 <= (w[1] + w[3]) / 2 <= y1 + 1]
            ws.sort(key=lambda w: (round(w[1] / 3), w[0]))
            return " ".join(w[4] for w in ws).strip()
        # header = first band; header text is rotated, so take it from the "dict" spans per column
        cols = list(zip(vs[:-1], vs[1:]))
        header = [cell(a, hs[0], b, hs[1]) for a, b in cols]
        for r, (y0, y1) in enumerate(zip(hs[1:-1], hs[2:]), 1):
            vals = [cell(a, y0, b, y1) for a, b in cols]
            if not any(vals):
                continue
            rows_out.append({"pdf_page": pno, "row": r, "cells": dict(zip([f"c{i:02d}" for i in range(len(cols))], vals)),
                             "header": header if r == 1 else None})
        print(f"p{pno}: {len(cols)} cols, {len(hs) - 2} rows", file=sys.stderr)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w") as f:
        for r in rows_out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"{len(rows_out)} rows -> {OUT.relative_to(ROOT)}", file=sys.stderr)


if __name__ == "__main__":
    main()
