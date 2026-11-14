"""Automatic test-matrix extraction with the Claude API, for scoring against the gold set.

    .venv/bin/python scripts/bass2/extract_api.py --model claude-opus-5-5 --variant image
    .venv/bin/python scripts/bass2/extract_api.py --model claude-sonnet-5-5 --variant image+text

Each Appendix A page is sent as one image (2550 px wide). Variant "image+text" also sends the
page's plain PDF text layer (what a generic pipeline would have; it scrambles some tables).
Output: data/extract/bass2/runs/<run_id>.json (rows + token usage); score with score.py.
"""
import argparse
import base64
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import anthropic
import pymupdf

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from rag import config  # noqa: E402  (loads .env -> ANTHROPIC_API_KEY)

PDF = ROOT / "data/pdfs/PSI-25_BASS-II/BASS-II_Summary_Report.pdf"
RUNS = ROOT / "data/extract/bass2/runs"
PAGES = list(range(111, 122))

SYSTEM = """You extract structured test records from scanned tables of NASA microgravity combustion experiments, for a database used by fire-safety researchers. Accuracy matters more than completeness: a wrong number is worse than a null.

The page is part of Appendix A of the BASS-II Summary Report (NASA/TM-20210011385): per-test matrices of solid-fuel flame tests in a small flow duct on the ISS. Columns include as-run number, test number (e.g. B10, P13a, O8b, T21), sample number, material, igniter, flow restrictor count, "sample distance" (actually the flow direction: Opposed / Concurrent / Stagnation), fan display (fan voltage or potentiometer "pot" settings), air display (anemometer air speed in cm/s), camera settings (ignore), calibrated initial/final O2 vol%, raw initial/final O2, initial/final CO2 vol%, initial/final CO ppm, and free-text observations.

Return one record per test row on the page. Rules:
- Copy printed cell values exactly as strings (keep signs, decimals, dashes like "-----" and "NA"); use "" only for an empty cell. For the numeric interpreted fields (thickness_mm, ext_cm_s, ...) use null when not stated or not readable with confidence. Do not repair values that look physically wrong (e.g. a calibrated O2 of 40%); copy them and describe the problem in `issues`.
- `air_speeds_cm_s`: air speeds in cm/s that the test was run at, in order, from the Air display cell (and from the notes when they state "N cm/s"). Exclude potentiometer/fan settings ("pot 0.4", fan voltages like 48, 62) and "<1". If the fan and air cells look swapped, read them by meaning.
- `ignition`: "sustained" (a flame established itself and burned away from the igniter), "brief" (only a flash, or flame only while the igniter was on), "none" (did not ignite), "unknown" (not stated).
- `end`: "extinguished" (went out at a finite flow, usually as flow was lowered or on its own), "blowoff" (blown out by high flow), "flow_off" (still burning until the crew turned the flow to 0 / off), "burned_out" (consumed the sample), "no_extinction_reported", "no_flame" (when ignition is brief or none), "unknown".
- `ext_cm_s`: air speed in cm/s at extinction or blowoff when stated in cm/s; `ext_pot`: fan pot setting at extinction or blowoff when stated as a pot value. Otherwise null.
- `no_blowoff_cm_s`: highest speed reached in a blowoff attempt that failed, else null.
- Material: PMMA unless the cell says otherwise (black/clear rods and films in these tables are PMMA). Geometry: "sheet" (<1 mm), "slab" (>=1 mm), "rod", "spherical section", "fabric", "candle". Thickness in mm (convert µm), width in cm, rod diameter in mm."""

NUM = {"anyOf": [{"type": "number"}, {"type": "null"}]}
CELL = {"type": "string"}  # copied verbatim from the table; "" when blank
ROW = {
    "type": "object",
    "properties": {
        "test": {"type": "string"}, "as_run": CELL, "sample": CELL, "material_text": CELL,
        "material": {"type": "string", "enum": ["PMMA", "SIBAL cotton-fiberglass fabric", "Nomex III fabric", "wax candle", "other"]},
        "geometry": {"type": "string", "enum": ["sheet", "slab", "rod", "spherical section", "fabric", "candle", "other"]},
        "thickness_mm": NUM, "width_cm": NUM, "rod_diameter_mm": NUM,
        "rod_color": {"type": "string", "enum": ["black", "clear", "not stated"]},
        "flow_direction": {"type": "string", "enum": ["opposed", "concurrent", "stagnation", "unknown"]},
        "flow_restrictors": CELL, "fan_display": CELL, "air_display": CELL,
        "air_speeds_cm_s": {"type": "array", "items": {"type": "number"}},
        "o2_cal_initial": CELL, "o2_cal_final": CELL, "o2_initial": CELL, "o2_final": CELL,
        "co2_initial": CELL, "co2_final": CELL, "co_initial": CELL, "co_final": CELL, "notes": CELL,
        "ignition": {"type": "string", "enum": ["sustained", "brief", "none", "unknown"]},
        "end": {"type": "string", "enum": ["extinguished", "blowoff", "flow_off", "burned_out",
                                           "no_extinction_reported", "no_flame", "unknown"]},
        "ext_cm_s": NUM, "ext_pot": NUM, "no_blowoff_cm_s": NUM,
        "issues": {"type": "array", "items": {"type": "string"}},
    },
    "additionalProperties": False,
}
ROW["required"] = list(ROW["properties"])
SCHEMA = {"type": "object", "properties": {"rows": {"type": "array", "items": ROW}},
          "required": ["rows"], "additionalProperties": False}


def page_png(doc, pno: int, width_px: int = 2550) -> bytes:
    page = doc[pno - 1]
    zoom = width_px / page.rect.width
    return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")


def extract_page(client, model: str, variant: str, pno: int) -> dict:
    doc = pymupdf.open(PDF)
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                            "data": base64.standard_b64encode(page_png(doc, pno)).decode()}}]
    if variant == "image+text":
        content.append({"type": "text", "text": "PDF text layer of the same page (reading order and decimals "
                        "may be scrambled; trust the image when they disagree):\n<text_layer>\n"
                        + doc[pno - 1].get_text("text") + "\n</text_layer>"})
    content.append({"type": "text", "text": f"Extract every test row on this page (PDF page {pno})."})
    t0 = time.time()
    with client.beta.messages.stream(
        model=model, max_tokens=64000, system=SYSTEM,
        messages=[{"role": "user", "content": content}],
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
    ) as stream:
        final = stream.get_final_message()
    if final.stop_reason in ("refusal", "max_tokens"):
        raise RuntimeError(f"page {pno}: stop_reason={final.stop_reason}")
    text = next(b.text for b in final.content if b.type == "text")
    rows = json.loads(text)["rows"]
    for r in rows:
        r["pdf_page"] = pno
    u = final.usage
    print(f"  p{pno}: {len(rows)} rows, {u.input_tokens} in / {u.output_tokens} out, {time.time() - t0:.0f}s", flush=True)
    return {"rows": rows, "input_tokens": u.input_tokens, "output_tokens": u.output_tokens, "model": final.model}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="claude-opus-5-5")
    ap.add_argument("--variant", default="image", choices=["image", "image+text"])
    ap.add_argument("--pages", type=int, nargs="*", default=PAGES)
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    run_id = f"{datetime.now():%Y%m%d-%H%M%S}_{a.model}_{a.variant.replace('+', '-')}"
    print(f"run {run_id}: {len(a.pages)} pages", flush=True)
    client = anthropic.Anthropic(max_retries=4)
    results, errors = {}, {}
    with ThreadPoolExecutor(a.workers) as ex:
        futs = {p: ex.submit(extract_page, client, a.model, a.variant, p) for p in a.pages}
        for p, f in futs.items():
            try:
                results[p] = f.result()
            except Exception as e:  # noqa: BLE001 - record and continue with other pages
                errors[p] = f"{type(e).__name__}: {e}"
                print(f"  p{p}: FAILED {errors[p]}", flush=True)
    run = {"run_id": run_id, "model": a.model, "variant": a.variant,
           "started": datetime.now(timezone.utc).isoformat(), "pages": a.pages, "errors": errors,
           "served_by": sorted({r["model"] for r in results.values()}),
           "usage": {"input_tokens": sum(r["input_tokens"] for r in results.values()),
                     "output_tokens": sum(r["output_tokens"] for r in results.values())},
           "rows": [row for p in sorted(results) for row in results[p]["rows"]]}
    RUNS.mkdir(parents=True, exist_ok=True)
    (RUNS / f"{run_id}.json").write_text(json.dumps(run, indent=1, ensure_ascii=False))
    print(f"saved {len(run['rows'])} rows -> {(RUNS / (run_id + '.json')).relative_to(ROOT)}; "
          f"usage {run['usage']}; errors {len(errors)}", flush=True)


if __name__ == "__main__":
    main()
