"""Export a Claude API extraction run (runs/*.json) to a flat CSV you can open in a spreadsheet.

    .venv/bin/python scripts/bass2/run_to_csv.py                 # best-scoring run
    .venv/bin/python scripts/bass2/run_to_csv.py runs/<run>.json

Output: data/extract/bass2/bass2_tests_claude.csv, one row per BASS-II test, plus:
  gold_disagrees  fields where Claude's value differs from the hand-checked gold set
  issues          problems Claude itself flagged while reading the page
"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "data/extract/bass2"

COLUMNS = [
    "test", "pdf_page", "as_run", "sample", "material", "geometry", "material_text",
    "thickness_mm", "width_cm", "rod_diameter_mm", "rod_color",
    "flow_direction", "flow_restrictors", "fan_display", "air_display", "air_speeds_cm_s",
    "o2_cal_initial", "o2_cal_final", "o2_initial", "o2_final",
    "co2_initial", "co2_final", "co_initial", "co_final",
    "ignition", "end", "ext_cm_s", "ext_pot", "no_blowoff_cm_s",
    "notes", "issues", "gold_disagrees",
]


def cell(v):
    if v is None:
        return ""
    if isinstance(v, list):
        return "; ".join(str(x) for x in v)
    return v


def main(path=None):
    runs = sorted((OUT_DIR / "runs").glob("*.json"))
    if path:
        run = json.loads(Path(path).read_text())
    else:
        run = max((json.loads(p.read_text()) for p in runs),
                  key=lambda r: r["scores"]["interpretation_acc"])
    misses: dict[str, list[str]] = {}
    for test, field, got, gold in run["scores"]["misses"]:
        misses.setdefault(test, []).append(f"{field}: claude={got!r} gold={gold!r}")

    out = OUT_DIR / "bass2_tests_claude.csv"
    with open(out, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig: Excel shows µ/₂ correctly
        w = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        w.writeheader()
        for row in run["rows"]:
            w.writerow({**{k: cell(row.get(k)) for k in COLUMNS},
                        "gold_disagrees": " | ".join(misses.get(row["test"], []))})
    s = run["scores"]
    print(f"{run['model']} / {run['variant']}: {len(run['rows'])} tests, "
          f"transcription {s['transcription_acc']:.1%}, interpretation {s['interpretation_acc']:.1%}")
    print(f"rows disagreeing with gold: {len(misses)}  ->  {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
