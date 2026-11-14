"""data_preprocessed/psi-159_preprocess.csv -> graph/data/psi-159.json (what the /graph page loads).

    .venv/bin/python graph/build_data.py

One record per test point, with short keys and numbers as numbers. Nothing is invented here: every value is a
column of the preprocessed file, renamed. The only derived field is `out`, the three-way outcome used for color:
    ft    a flame that burned until the burner flow was cut        (ignited_raw = yes, end_type_raw = FT)
    se    a flame that went out by itself while the flow was on    (ignited_raw = yes, end_type_raw = SE)
    none  no sustained flame: no ignition, or only a brief flash   (everything else)
For the 5 table rows with no raw sensor file the outcome comes from NASA's table (`outFrom` = "table").
"""
import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data_preprocessed" / "psi-159_preprocess.csv"
ARCHIVES = ROOT / "data" / "video" / "images_PSI-159.json"   # which tests have a camera archive in PSI (rag.clips)
OUT = ROOT / "graph" / "data" / "psi-159.json"


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None   # blanks and spreadsheet errors such as #DIV/0!


def nums(v):
    return [x for x in (num(p) for p in (v or "").split(";")) if x is not None]


def text(v):
    v = (v or "").strip()
    return v if v and v != "-" else None


def main():
    rows = list(csv.DictReader(open(SRC, encoding="utf-8-sig")))
    archives = set(json.loads(ARCHIVES.read_text())) if ARCHIVES.exists() else set()
    out = []
    for r in rows:
        r = {k: (v or "").strip() for k, v in r.items()}
        ign, end = r["ignited_raw"], r["end_type_raw"]
        dur = num(r["flame_duration_s"])
        if ign == "yes" and end in ("SE", "FT"):
            outcome, src = end.lower(), "raw"
        elif ign:
            outcome, src = "none", "raw"
        else:  # no raw sensor file: fall back on NASA's table
            hot, tend, burn = r["Hot ignition"].lower(), r["Self-ext or flow term"].upper(), num(r["burn time (sec)"]) or 0
            outcome = tend.lower() if hot == "yes" and tend in ("SE", "FT") and burn > 5 else "none"
            src = "table"
        fuel = r["Fuel"]
        base = next((b for b in ("ethane", "propane", "butane") if b in fuel.lower()), None)
        cool = r["Cool flame?"].lower().startswith("yes")
        t = {
            "id": r["test_id"], "date": r["date"], "type": "N" if r["Flame Type"].lower() == "normal" else "I",
            "fuel": fuel or None, "base": base, "inTable": r["in_table"] == "yes",
            # conditions set before ignition
            "xa": num(r["X_ambient before"]), "p": num(r["approx p (bar)"]), "xb": num(r["X_burner"]),
            "m": num(r["m_reactant (mg/s)"]), "mhc": num(r["mHC burned (mg/s)"]), "tad": num(r["Tad (K)"]), "zst": num(r["Zst"]),
            # what happened
            "out": outcome, "outFrom": src, "ign": ign or None, "hot": text(r["Hot ignition"]),
            "dur": dur, "burnTable": num(r["burn time (sec)"]), "segs": num(r["n_flame_segments"]),
            "span": num(r["flame_span_s"]), "gaps": nums(r["dark_gaps_s"]),
            "flow": num(r["flow_duration_s"]), "outVsFlow": num(r["flame_out_minus_flow_off_s"]),
            "tPeak": num(r["burner_T_peak_C"]), "tOut": num(r["burner_T_at_flame_out_C"]),
            "xaAfter": num(r["X_ambient after"]), "endDetail": text(r["end_detail"]),
            "color": text(r["Flame color"]), "comment": text(r["Comments"]),
            "cool": text(r["Cool flame?"]) if cool else None,
            "coolN": num(r["paper_n_cool_flames"]), "coolDur": nums(r["paper_cool_flame_duration_s"]),
            "rHot": nums(r["paper_r_hot_flame_mm"]), "rCool": nums(r["paper_r_cool_flame_mm"]), "zCool": nums(r["paper_Z_cf"]),
            "note": text(r["table_vs_raw"]), "rawNote": text(r["raw_notes"]),
            "frames": bool(dur and r["ignition_gmt"] and re.sub(r"\W", "", r["test_id"]).upper() in archives),
        }
        out.append({k: v for k, v in t.items() if not (v is None or v is False or v == [])})   # keep real zeros
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"source": "data_preprocessed/psi-159_preprocess.csv", "investigation": "PSI-159",
                               "tests": out}, ensure_ascii=False, separators=(",", ":")))
    by = {}
    for t in out:
        by[(t["type"], t["out"])] = by.get((t["type"], t["out"]), 0) + 1
    print(f"{len(out)} tests -> {OUT.relative_to(ROOT)} ({OUT.stat().st_size / 1e3:.0f} kB)")
    print("  outcomes:", dict(sorted(by.items())))
    print("  with conditions:", sum("xa" in t for t in out), "· with camera frames:", sum(t.get("frames", False) for t in out),
          "· cool flames:", sum("cool" in t for t in out))


if __name__ == "__main__":
    main()
