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


MOLAR = {"ethylene": 28.05, "propane": 44.10, "oxygen": 32.00, "nitrogen": 28.01}


def flame_design():
    """PSI-10 (ACME Flame Design): same burner, chamber and record layout as CFI-G, so the same keys.
    Pressure is given in atm (converted to bar). 68 tests ramped the flow: NASA's table prints RAMP there, so the
    flow is the measured value at flame start and the burner mole fraction is computed from the two measured flows
    (`rampFilled`); their computed Tad and Zst stay empty."""
    rows = list(csv.DictReader(open(ROOT / "data_preprocessed" / "psi-10_preprocess.csv", encoding="utf-8-sig")))
    out = []
    for r in rows:
        r = {k: (v or "").strip() for k, v in r.items()}
        N = r["Flame Type"].lower() == "normal"
        base = "propane" if "C3H8" in r["Fuel"] else "ethylene"
        ign, end, dur = r["ignited_raw"], r["end_type_raw"], num(r["flame_duration_s"])
        outcome = end.lower() if ign == "yes" and end in ("SE", "FT") else "none"
        p_atm = num(r["pmean (atm)"]) or num(r["pinit (atm)"])
        xb, m, filled = num(r["X_burner"]), num(r["m_reactant (mg/s)"]), False
        m0, n0 = num(r["m_reactant_start_mg_s"]), num(r["m_N2_start_mg_s"])
        if m is None and m0 is not None:
            m, filled = m0, True
        if xb is None and m0 and n0 is not None:
            mol = m0 / MOLAR[base if N else "oxygen"]
            xb, filled = mol / (mol + n0 / MOLAR["nitrogen"]), True
        t = {
            "id": r["test_id"], "date": r["date"], "type": "N" if N else "I", "fuel": base, "base": base, "inTable": r["in_table"] == "yes",
            "xa": num(r["X_ambient (init)"]), "p": None if p_atm is None else round(p_atm * 1.01325, 4), "xb": None if xb is None else round(xb, 4),
            "m": m, "tad": num(r["Tad (K)"]), "zst": num(r["mean Zst"]), "rampFilled": filled, "ramped": r["flow_profile"] == "ramped",
            "out": outcome, "outFrom": "raw" if ign else "none", "ign": ign or None, "dur": dur, "segs": num(r["n_flame_segments"]),
            "span": num(r["flame_span_s"]), "gaps": nums(r["dark_gaps_s"]), "flow": num(r["flow_duration_s"]),
            "outVsFlow": num(r["flame_out_minus_flow_off_s"]), "tPeak": num(r["burner_T_peak_C"]), "tOut": num(r["burner_T_at_flame_out_C"]),
            "xaAfter": num(r["X_ambient (final)"]), "endDetail": text(r["end_detail"]), "rawNote": text(r["raw_notes"]),
            "mOut": num(r["m_reactant_at_out_mg_s"]), "frames": bool(dur and r["ignition_gmt"]),
        }
        if not ign:   # no raw sensor file and NASA's table has no outcome column: nothing to colour by, so it is left out of the chart
            t["xa"] = None
        out.append({k: v for k, v in t.items() if not (v is None or v is False or v == [])})
    return out


GEOMETRY = {"thin film": "thin film", "thick slab": "thick slab", "rod": "rod", "fabric sheet": "fabric"}


def bass2():
    """PSI-25 (BASS-II): solid samples burned in a small flow duct. One record per burn; `type` is the flow direction
    (O opposed, C concurrent, S stagnation). Outcome: ft = lit and burned to the end of the sample, the flow being
    turned off, or the crew ending it; se = lit, then went out or was blown off while it could have gone on; none = brief or no ignition."""
    rows = list(csv.DictReader(open(ROOT / "data_preprocessed" / "psi-25_preprocess.csv", encoding="utf-8-sig")))
    out = []
    for r in rows:
        r = {k: (v or "").strip() for k, v in r.items()}
        ign, end = r["ignition"], r["end_mode"]
        outcome = "none" if ign in ("brief", "no") else "se" if end in ("self_extinguished", "blowoff") else "ft" if ign == "yes" else None
        size = num(r["thickness_mm"]) or num(r["rod_diameter_mm"])
        speeds = nums(r["air_cm_s_sequence"])
        t = {
            "id": r["test_id"], "date": r["date"], "type": {"Opposed": "O", "Concurrent": "C", "Stagnation": "S"}.get(r["flow_config"]),
            "fuel": r["tbl Fuel Sample Material"] or r["fuel"], "base": GEOMETRY.get(r["geometry"], "other"), "material": r["fuel"], "geometry": r["geometry"],
            "o2": num(r["O2_init_pct"]), "air": num(r["air_cm_s_first"]), "airMax": max(speeds) if speeds else None, "airSeq": speeds,
            "size": size, "sizeIs": "rod diameter" if num(r["rod_diameter_mm"]) else "thickness" if size else None, "width": num(r["width_cm"]),
            "out": outcome, "ign": ign or None, "endMode": text(end.replace("_", " ")), "blowoff": text(r["blowoff_attempt"]),
            "dO2": num(r["dO2_consumed_pct"]), "dCO2": num(r["dCO2_pct"]), "dCO": num(r["dCO_ppm"]), "o2After": num(r["O2_final_pct"]),
            "spread": nums(r["rep_spread_rate_mm_s"]), "burnMin": num(r["rep_burn_time_min"]) or num(r["obs_burn_time_min"]),
            "comment": text(r["appx_observations"]), "note": text(r["table_vs_report"]), "rawNote": text(r["notes"]), "pi": r["tbl PI"],
        }
        if outcome is None or t["type"] is None:
            t["o2"] = None if outcome is None else t["o2"]
        out.append({k: v for k, v in t.items() if not (v is None or v is False or v == [])})
    return out


def write(name, src, inv, tests, need):
    p = ROOT / "graph" / "data" / f"{name}.json"
    p.write_text(json.dumps({"source": src, "investigation": inv, "tests": tests}, ensure_ascii=False, separators=(",", ":")))
    by = {}
    for t in tests:
        if all(k in t for k in need):
            by[(t.get("type"), t["out"])] = by.get((t.get("type"), t["out"]), 0) + 1
    print(f"{len(tests)} tests -> graph/data/{name}.json ({p.stat().st_size / 1e3:.0f} kB); placeable by type and outcome: {dict(sorted(by.items(), key=str))}")


if __name__ == "__main__":
    main()
    write("psi-10", "data_preprocessed/psi-10_preprocess.csv", "PSI-10", flame_design(), ("xa", "p", "xb", "m", "type"))
    write("psi-25", "data_preprocessed/psi-25_preprocess.csv", "PSI-25", bass2(), ("o2", "air", "type"))
