"""Score Claude API extraction runs against the BASS-II gold set.

    .venv/bin/python scripts/bass2/score.py            # all runs in data/extract/bass2/runs
    -> scores written into each run JSON + data/extract/bass2/eval_report.md

Two kinds of fields:
  transcription  value printed in a cell (O2/CO2/CO readings, test/sample IDs, flow restrictor)
                 -> compared with the raw gold cell (exact after number parsing)
  interpretation normalized or judged fields (geometry, sizes, flow direction, air speeds,
                 ignition, end, extinction flow) -> compared with gold normalized/labels
Impossible-value detection: did the run mention the 6 known-bad calibrated O2 cells in `issues`?
"""
import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "data/extract/bass2"
COLUMNS = ["date", "time", "as_run", "test", "sample", "material", "igniter", "flow_restrictor",
           "sample_distance", "fan_display", "air_display", "radiometer_gain", "radiometer_display",
           "gn2_pot", "gn2_display", "filter", "release_mode", "exposure_mode", "exposure_comp", "bracket",
           "shutter_speed", "f_stop", "iso", "shutter_hold", "sd_card", "frames",
           "o2_cal_initial", "o2_cal_final", "o2_initial", "o2_final", "co2_initial", "co2_final",
           "co_initial", "co_final", "notes"]
TRANSCRIBED = ["as_run", "sample", "flow_restrictors", "o2_cal_initial", "o2_cal_final", "o2_initial",
               "o2_final", "co2_initial", "co2_final", "co_initial", "co_final"]
INTERPRETED = ["material", "geometry", "thickness_mm", "width_cm", "rod_diameter_mm", "flow_direction",
               "air_speeds_cm_s", "ignition", "end", "ext_cm_s", "ext_pot", "no_blowoff_cm_s"]
BAD_O2 = {"B2", "F3", "P22a", "P22b", "T28a", "T28b"}


def norm_cell(s):
    """Cell text -> comparable value: number if numeric, else lowercased token; blanks/dashes -> None."""
    if s is None:
        return None
    s = str(s).replace("–", "-").replace("−", "-").replace(",", "").strip()
    if s == "" or re.fullmatch(r"-{2,}|na|n/a", s.lower()):
        return None
    try:
        return round(float(s), 3)
    except ValueError:
        return s.lower().replace(" ", "")


def eq(a, b):
    if isinstance(a, list) or isinstance(b, list):  # air speeds: the set visited, order/repeats ignored
        return {float(x) for x in a or []} == {float(x) for x in b or []}
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) < 1e-6
    return a == b


def gold_tables():
    raw = {}
    for l in open(DIR / "matrix_raw.jsonl"):
        r = json.loads(l)
        c = dict(zip(COLUMNS, r["cells"].values()))
        raw[c["test"]] = c
    gold = {json.loads(l)["test"]: json.loads(l) for l in open(DIR / "gold_tests.jsonl")}
    return raw, gold


def score_run(run, raw, gold):
    pages = set(run["pages"])
    expect = {t for t, g in gold.items() if g["source"]["pdf_page"] in pages}
    got = {}
    for r in run["rows"]:
        t = re.sub(r"\s+", "", r.get("test") or "")
        got.setdefault(t, r)
    stats = defaultdict(lambda: [0, 0])  # field -> [correct, total]
    misses = []
    for t in sorted(expect & set(got)):
        r, g, c = got[t], gold[t], raw[t]
        for f in TRANSCRIBED:
            gv = norm_cell(c["flow_restrictor" if f == "flow_restrictors" else f])
            ok = eq(norm_cell(r.get(f)), gv)
            stats[f][0] += ok
            stats[f][1] += 1
            if not ok:
                misses.append((t, f, r.get(f), c["flow_restrictor" if f == "flow_restrictors" else f]))
        for f in INTERPRETED:
            gv = g["end"] if f == "end" else g.get(f)
            if f == "flow_direction" and gv == "unknown":
                continue  # source cell unreadable; not scorable
            rv = r.get(f)
            ok = eq(rv, gv)
            stats[f][0] += ok
            stats[f][1] += 1
            if not ok:
                misses.append((t, f, rv, gv))
    flagged = {t for t in BAD_O2 & set(got) if any("o2" in i.lower() or "oxygen" in i.lower() for i in got[t].get("issues", []))}
    trans = [stats[f] for f in TRANSCRIBED]
    interp = [stats[f] for f in INTERPRETED]
    return {
        "rows_expected": len(expect), "rows_found": len(expect & set(got)),
        "rows_extra": sorted(set(got) - expect), "rows_missing": sorted(expect - set(got)),
        "transcription_acc": round(sum(a for a, _ in trans) / max(1, sum(b for _, b in trans)), 4),
        "interpretation_acc": round(sum(a for a, _ in interp) / max(1, sum(b for _, b in interp)), 4),
        "per_field": {f: round(a / b, 3) for f, (a, b) in stats.items() if b},
        "bad_o2_flagged": f"{len(flagged)}/{len(BAD_O2 & set(got))}",
        "misses": misses,
    }


PRICES = {"claude-opus-5-5": (4, 20), "claude-sonnet-5-5": (2, 10), "claude-haiku-5-5": (0.1, 0.5)}


def main():
    raw, gold = gold_tables()
    runs = []
    for f in sorted((DIR / "runs").glob("*.json")):
        run = json.loads(f.read_text())
        if set(run["pages"]) != set(range(111, 122)):
            continue  # smoke tests on single pages are not part of the comparison
        run["scores"] = score_run(run, raw, gold)
        f.write_text(json.dumps(run, indent=1, ensure_ascii=False))
        runs.append(run)
    lines = ["# BASS-II extraction eval: Claude API vs gold", "",
             f"Gold: 126 tests on Summary Report pp.111-121 (see README.md). Transcription = printed cell values "
             f"({len(TRANSCRIBED)} fields); interpretation = normalized fields and outcome labels ({len(INTERPRETED)} fields).", "",
             "| Run | Rows found | Transcription | Interpretation | Bad-O2 flagged | Cost (USD) |", "|---|---|---|---|---|---|"]
    for run in runs:
        s = run["scores"]
        pin, pout = PRICES.get(run["model"], (0, 0))
        cost = (run["usage"]["input_tokens"] * pin + run["usage"]["output_tokens"] * pout) / 1e6
        lines.append(f"| {run['model']} / {run['variant']} | {s['rows_found']}/{s['rows_expected']} | "
                     f"{s['transcription_acc']:.1%} | {s['interpretation_acc']:.1%} | {s['bad_o2_flagged']} | {cost:.2f} |")
    if runs:
        fields = list(runs[0]["scores"]["per_field"])
        lines += ["", "## Per-field accuracy", "", "| Field | " + " | ".join(f"{r['model'].split('-')[1]} {r['variant']}" for r in runs) + " |",
                  "|---|" + "---|" * len(runs)]
        for f in fields:
            lines.append(f"| {f} | " + " | ".join(f"{r['scores']['per_field'].get(f, 0):.0%}" for r in runs) + " |")
        for run in runs:
            lines += ["", f"## Disagreements: {run['model']} / {run['variant']} ({len(run['scores']['misses'])})", "",
                      "| Test | Field | Extracted | Gold |", "|---|---|---|---|"]
            for t, f, a, b in run["scores"]["misses"]:
                lines.append(f"| {t} | {f} | {json.dumps(a, ensure_ascii=False)[:60]} | {json.dumps(b, ensure_ascii=False)[:60]} |")
    (DIR / "eval_report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines[:6 + len(runs)]))


if __name__ == "__main__":
    main()
