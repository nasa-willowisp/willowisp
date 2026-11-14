"""Build the BASS-II gold test table from matrix_raw.jsonl + labels_manual.json.

    .venv/bin/python scripts/bass2/parse_matrix.py   # PDF -> matrix_raw.jsonl (geometry-based, exact text)
    .venv/bin/python scripts/bass2/build_gold.py     # -> gold_tests.jsonl, gold_tests.csv

Raw cell text is kept verbatim; every normalized field is either parsed by a simple rule
below or comes from the hand labels, and quality problems are listed in `flags`.
"""
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "data/extract/bass2"
SOURCE = {"doc": "data/pdfs/PSI-25_BASS-II/BASS-II_Summary_Report.pdf",
          "report": "NASA/TM-20210011385, Appendix A"}

COLUMNS = [  # Table A.1-A.6 column order (identical on every page)
    "date", "time", "as_run", "test", "sample", "material", "igniter", "flow_restrictor",
    "sample_distance", "fan_display", "air_display", "radiometer_gain", "radiometer_display",
    "gn2_pot", "gn2_display", "filter", "release_mode", "exposure_mode", "exposure_comp", "bracket",
    "shutter_speed", "f_stop", "iso", "shutter_hold", "sd_card", "frames",
    "o2_cal_initial", "o2_cal_final", "o2_initial", "o2_final", "co2_initial", "co2_final",
    "co_initial", "co_final", "notes",
]
PI = {"B": "Bhattacharjee", "F": "Ferkul", "P": "Fernandez-Pello", "M": "Miller", "O": "Olson", "T": "T'ien"}
TABLE = {"B": "A.1", "F": "A.2", "P": "A.3", "M": "A.4", "O": "A.5", "T": "A.6"}
ENDS = {"extinguished", "blowoff", "flow_off", "burned_out", "no_extinction_reported", "no_flame", "unknown"}
IGNITIONS = {"sustained", "brief", "none", "unknown"}


def num(s: str):
    """'21.0' -> 21.0, '–1' -> -1.0; anything non-numeric -> None."""
    s = (s or "").replace("–", "-").replace(",", "").strip()
    return float(s) if re.fullmatch(r"-?\d+(\.\d+)?", s) else None


def material(test: str, text: str) -> dict:
    t = text.replace("- ", "-").replace("µm-", "µm ").lower()
    m: dict = {"material_text": text}
    if "nomex" in t:
        m["material"], m["geometry"] = "Nomex III fabric", "fabric"
    elif "sibal" in t or re.search(r"\bsi\b", t):
        m["material"], m["geometry"] = "SIBAL cotton-fiberglass fabric", "fabric"
    elif "wax" in t or "candle" in t:
        m["material"], m["geometry"] = "wax candle", "candle"
    else:
        m["material"] = "PMMA"
        if "pmma" not in t:
            m["material_inferred"] = True
        if "rod" in t:
            m["geometry"] = "rod"
        elif "spherical" in t:
            m["geometry"] = "spherical section"
        elif "slab" in t:
            m["geometry"] = "slab"
        else:
            m["geometry"] = "sheet"
    if (r := re.search(r"([\d.]+)-mm(?:[- ]\w+)? (?:black |clear )?(?:pmma )?rod", t)):
        m["rod_diameter_mm"] = float(r.group(1))
        m["rod_color"] = "black" if "black" in t else "clear" if "clear" in t else None
    if (r := re.search(r"([\d.]+)\s*-?µm", t)):
        m["thickness_mm"] = float(r.group(1)) / 1000
    elif (r := re.search(r"([\d.]+)\s*-?\s*mm[- ](?:thick|pmma)", t)) and "rod" not in t:
        m["thickness_mm"] = float(r.group(1))
    elif (r := re.search(r"pmma,? ([\d.]+) mm thick", t)) or (r := re.search(r"cm, ([\d.]+)-mm, ", t)):
        m["thickness_mm"] = float(r.group(1))
    if (r := re.search(r"([\d.]+)\s*-?\s*cm(?:-wide| wide|,| sibal| si\b| spherical| \d|$)", t)):
        key = "sphere_diameter_cm" if "spherical" in t else "width_cm"
        m[key] = float(r.group(1))
    elif m.get("thickness_mm") and (r := re.search(r"([\d.]+) cm thick", t)):
        m["width_cm"] = float(r.group(1))  # M5: source says "2 cm thick" next to a mm thickness
        m["material_note"] = "source cell says 'cm thick'; read as width"
    if m.get("geometry") == "sheet" and m.get("thickness_mm", 0) >= 1:
        m["geometry"] = "slab"
    for side in ("one-sided", "two-sided", "one- sided", "two- sided"):
        if side in t:
            m["sides"] = side.replace(" ", "")
    return m


def air_speeds(text: str) -> list[float]:
    """Air display -> speeds in cm/s. Drops parentheticals, 'pot' values and '<1'."""
    t = re.sub(r"\([^)]*\)", " ", text)
    t = re.sub(r"pots?\s*[\d.,\s]+", " ", t)
    t = re.sub(r"[\d.]+\s*pot", " ", t)
    t = t.replace("<1", " ")
    return [float(x) for x in re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?![\w.])", t)]


def build_row(raw: dict, labels: dict) -> dict:
    c = dict(zip(COLUMNS, raw["cells"].values()))
    test = c["test"]
    lab = labels[test]
    flags = []
    row = {"id": f"BASS-II/{test}", "investigation": "PSI-25", "acronym": "BASS-II",
           "test": test, "as_run": int(c["as_run"]), "pi": PI[test[0]], "table": TABLE[test[0]],
           "sample": c["sample"], "date": c["date"].split(" GMT")[0]}
    row |= material(test, c["material"])

    direction = c["sample_distance"].strip().lower()
    if lab.get("dir"):
        row["flow_direction"] = lab["dir"]
        if lab["dir"] != direction:
            flags.append(f"flow_direction from label (source cell: {c['sample_distance']!r})")
    elif direction in ("opposed", "concurrent", "stagnation"):
        row["flow_direction"] = direction
    else:
        row["flow_direction"] = "unknown"
        flags.append(f"flow_direction unreadable ({c['sample_distance']!r})")

    row["flow_restrictors"] = int(c["flow_restrictor"]) if c["flow_restrictor"].isdigit() else None
    auto_v = air_speeds(c["air_display"])
    row["air_speeds_cm_s"] = lab["v"] if "v" in lab else auto_v
    if "v" in lab and lab["v"] != auto_v:
        flags.append(f"air speeds from label (auto-parse gave {auto_v})")
    if lab.get("below_1_cm_s"):
        row["also_below_1_cm_s"] = True
    v = row["air_speeds_cm_s"]
    row["air_speed_max_cm_s"] = max(v) if v else None
    row["air_speed_min_cm_s"] = min(v) if v else None

    # O2: the calibrated column is the authority, raw sensor values kept alongside.
    o2i, o2f = num(c["o2_cal_initial"]), num(c["o2_cal_final"])
    for name, val, raw_val in (("o2_initial_pct", o2i, c["o2_initial"]), ("o2_final_pct", o2f, c["o2_final"])):
        if val is not None and not (8 <= val <= 25):
            flags.append(f"{name} {val} outside physical range (raw sensor cell {raw_val!r}) -> dropped")
            val = None
        row[name] = val
    row["o2_sensor_initial_pct"], row["o2_sensor_final_pct"] = num(c["o2_initial"]), num(c["o2_final"])
    row["co2_initial_pct"], row["co2_final_pct"] = num(c["co2_initial"]), num(c["co2_final"])
    row["co_initial_ppm"], row["co_final_ppm"] = num(c["co_initial"]), num(c["co_final"])
    row["pressure_kpa"] = None  # not in the matrix; report gives 99.2-99.5 kPa (~1 atm) cabin pressure

    assert lab["ignition"] in IGNITIONS and lab["end"] in ENDS, test
    row["ignition"], row["end"] = lab["ignition"], lab["end"]
    for k in ("ext_cm_s", "ext_pot", "no_blowoff_cm_s"):
        row[k] = lab.get(k)
    row["label_confidence"], row["label_note"] = lab["conf"], lab.get("note")
    row["fan_display"], row["air_display"], row["igniter"], row["notes"] = \
        c["fan_display"], c["air_display"], c["igniter"], c["notes"]
    row["source"] = SOURCE | {"pdf_page": raw["pdf_page"], "report_page": raw["pdf_page"] - 8, "table_row": raw["row"]}
    row["flags"] = flags
    return row


def main():
    raws = [json.loads(l) for l in open(DIR / "matrix_raw.jsonl")]
    labels = {k: v for k, v in json.load(open(DIR / "labels_manual.json")).items() if not k.startswith("_")}
    tests = [dict(zip(COLUMNS, r["cells"].values()))["test"] for r in raws]
    missing, extra = set(tests) - set(labels), set(labels) - set(tests)
    dup = {t for t in tests if tests.count(t) > 1}
    if missing or extra or dup:
        sys.exit(f"label mismatch: missing={sorted(missing)} extra={sorted(extra)} duplicate={sorted(dup)}")

    rows = [build_row(r, labels) for r in raws]
    order = {k: i for i, k in enumerate("BFPMOT")}
    rows.sort(key=lambda r: (order[r["test"][0]], int(re.sub(r"\D", "", r["test"])), r["test"]))
    with open(DIR / "gold_tests.jsonl", "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    keys = [k for k in rows[0] if k not in ("source", "flags")] + ["pdf_page", "flags"]
    allk = list(dict.fromkeys(keys + [k for r in rows for k in r if k not in ("source", "flags")]))
    with open(DIR / "gold_tests.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=allk)
        w.writeheader()
        for r in rows:
            w.writerow({k: (json.dumps(r[k]) if isinstance(r.get(k), list) else r.get(k))
                        for k in allk if k not in ("pdf_page", "flags")}
                       | {"pdf_page": r["source"]["pdf_page"], "flags": " | ".join(r["flags"])})
    print(f"{len(rows)} tests -> {(DIR / 'gold_tests.jsonl').relative_to(ROOT)} (+ .csv)")


if __name__ == "__main__":
    main()
