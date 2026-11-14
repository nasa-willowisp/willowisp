"""Per-test records for every PSI combustion investigation, extracted with the Claude API.

    python -m rag.extract_tests --plan                 # show what would be read (pages, calls), no API calls
    python -m rag.extract_tests --pilot                # 2 calls per source kind, to check quality / cost
    python -m rag.extract_tests                        # everything (resumable: finished calls are cached)
    python -m rag.extract_tests PSI-69 PSI-98          # only these investigations

Sources, per investigation:
  sheet_image  scanned per-test forms (ACME *_test_sheets.pdf, handwritten): one test per page, read from the image
  sheet_text   per-test summary sheets with a text layer (FLEX / CFI *_Summary.pdf): read as text, 10 per call
  matrix       pages of reports / guides / requirements that look like test tables (scored from their text):
               read from the image + text; Claude returns rows only if the page lists individual tests
BASS-II is not re-extracted: its hand-verified table (data/extract/bass2) is converted into the same schema.

Output (one schema for all investigations):
  data/extract/tests/<ACC>_<acronym>.jsonl / .csv    per investigation
  data/extract/all_tests.jsonl / all_tests.csv       everything, with provenance and confidence
Automatic rows are marked verified=false; only BASS-II is hand-verified.
"""
import argparse
import base64
import csv
import hashlib
import json
import re
import sys
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import anthropic
import pymupdf

from . import config

MODEL = "claude-sonnet-5-5"
PRICE = (2.0, 10.0)  # $ per MTok in / out for MODEL
OUT = config.DATA / "extract" / "tests"
CALLS = config.DATA / "extract" / "calls"
DPI = 140
IMAGES_PER_CALL, TEXTS_PER_CALL, MATRIX_PAGES_PER_INV = 4, 10, 14
SKIP_INV = {"PSI-25"}  # BASS-II: hand-verified gold set is used instead

FIELDS = ["test_id", "date", "status", "fuel", "fuel_phase", "sample", "o2_pct", "diluent", "pressure_kpa", "pressure_text",
          "flow_cm_s", "flow_direction", "fuel_flow", "droplet_d0_mm", "gravity", "ignited", "outcome", "measurements",
          "notes", "confidence"]
NUM = {"type": ["number", "null"]}
STR = {"type": ["string", "null"]}
ROW = {
    "type": "object", "additionalProperties": False, "required": FIELDS + ["page"],
    "properties": {
        "test_id": {"type": "string", "description": "Test / run / point identifier exactly as printed (e.g. 21088A1, FLEX-035, Sample 3)"},
        "date": STR,
        "status": {"type": "string", "enum": ["completed", "aborted", "planned", "unknown"]},
        "fuel": {"type": "string", "description": "Fuel or sample material as printed, e.g. 'n-heptane', 'C2H4 50% in N2', 'SIBAL fabric'"},
        "fuel_phase": {"type": "string", "enum": ["solid", "liquid", "gas", "unknown"]},
        "sample": {**STR, "description": "Geometry / size: burner diameter, droplet, sheet thickness x width, etc."},
        "o2_pct": {**NUM, "description": "Oxidizer O2 mole/volume percent (convert mole fraction 0.21 -> 21). Prefer the measured/calculated value if both are given"},
        "diluent": {**STR, "description": "Inert in the oxidizer, e.g. N2, He, CO2, Xe"},
        "pressure_kpa": {**NUM, "description": "Ambient / chamber pressure converted to kPa (1 atm=101.325, 1 psia=6.895, 1 mmHg=0.1333)"},
        "pressure_text": {**STR, "description": "Pressure exactly as printed with unit"},
        "flow_cm_s": {**NUM, "description": "Imposed oxidizer flow / air speed in cm/s if stated"},
        "flow_direction": {"type": "string", "enum": ["opposed", "concurrent", "stagnation", "coflow", "quiescent", "other", "unknown"]},
        "fuel_flow": {**STR, "description": "Fuel flow rate with unit, e.g. '0.175 slpm'"},
        "droplet_d0_mm": {**NUM, "description": "Initial droplet diameter, mm (droplet tests only)"},
        "gravity": {"type": "string", "enum": ["microgravity_orbit", "microgravity_drop_or_aircraft", "partial_gravity", "normal_gravity", "unknown"]},
        "ignited": {"type": "string", "enum": ["yes", "no", "brief", "unknown"]},
        "outcome": {**STR, "description": "Short: how the test ended, e.g. 'extinguished (radiative)', 'burned out', 'blowoff', 'aborted', 'cool flame'"},
        "measurements": {"type": "array", "description": "Key measured results printed for this test",
                         "items": {"type": "object", "additionalProperties": False, "required": ["name", "value", "unit"],
                                   "properties": {"name": {"type": "string"}, "value": NUM, "unit": STR}}},
        "notes": {**STR, "description": "Operator / crew comments, max 200 characters"},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"], "description": "low if handwriting/scan is hard to read or values are inferred"},
        "page": {"type": "integer", "description": "Which input page (1-based position in this request) the row came from"},
    },
}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["rows"],
          "properties": {"rows": {"type": "array", "items": ROW}}}

SYSTEM = """You extract per-test records from NASA microgravity combustion experiment documents (NASA PSI repository) into a database for fire-safety researchers. Accuracy matters more than completeness: a wrong number is worse than null.

Rules:
- One row per individual test / run / test point that the page documents. Do not invent rows for tests that are only mentioned in passing.
- If a page is a narrative page, a drawing, a plot without a test table, or a plan with no per-test conditions, return no rows for it.
- Copy identifiers exactly. Read handwriting carefully; if a handwritten value is ambiguous, give your best reading and set confidence to low.
- Checkboxes: a ticked / crossed / filled box is selected.
- Convert units as instructed in the field descriptions; keep the printed pressure in pressure_text.
- Use null for anything not stated. Do not fill conditions from general knowledge of the experiment, except gravity: ISS / orbit tests are microgravity_orbit, drop tower or parabolic flights are microgravity_drop_or_aircraft, ground tests in a lab are normal_gravity.
- status: planned only for test matrices of tests that had not been run; aborted if the record says so."""

_lock = threading.Lock()
SPENT = {"in": 0, "out": 0, "calls": 0, "cached": 0}


# ---------------------------------------------------------------- sources
def manifest():
    rows = [json.loads(l) for l in open(config.MANIFEST)]
    invs = {i["Accession"]: i for i in json.load(open(config.INVESTIGATIONS))}
    return rows, invs


def chunk_pages():
    """(path, page) -> text, plus doc metadata, from the RAG chunks (already cleaned)."""
    pages, meta = defaultdict(list), {}
    for line in open(config.CHUNKS):
        c = json.loads(line)
        m = c["meta"]
        if m["doc_type"] == "profile":
            continue
        pages[(m["path"], m["page"])].append(c["text"].partition("\n")[2])
        meta[m["path"]] = m
    return pages, meta


MATRIX_WORDS = re.compile(r"\b(test|run|point|sample|matrix|o2|oxygen|pressure|psia|kpa|atm|flow|cm/s|mm/s|velocity|"
                          r"ignit\w*|extinct\w*|burn\w*|fuel|diameter|slpm|%)\b", re.I)


def matrix_score(text: str) -> float:
    lines = [l for l in text.split("\n") if l.strip()]
    if len(lines) < 8:
        return 0.0
    numeric = sum(1 for l in lines if re.fullmatch(r"[\s\d.,%±+\-–/()<>=~]+[a-zA-Z%/]{0,6}", l.strip()))
    words = len(MATRIX_WORDS.findall(text))
    table_hint = 3.0 if re.search(r"\b(table|test matrix|test points?|run log|test log|test summary)\b", text, re.I) else 0.0
    return numeric / len(lines) * 10 + min(words, 40) / 8 + table_hint


def plan(only=None):
    rows, invs = manifest()
    pages, meta = chunk_pages()
    by_inv = defaultdict(lambda: {"sheet_image": [], "sheet_text": [], "matrix": []})
    seen_paths = set()
    for e in rows:
        acc, path = e["accession"], e["path"]
        if acc in SKIP_INV or (only and acc not in only) or path in seen_paths or not Path(path).exists():
            continue
        seen_paths.add(path)
        name = Path(path).name.lower()
        if re.search(r"_tests?_sheets\.pdf$", name):           # ACME scanned per-test forms
            n = pymupdf.open(path).page_count
            by_inv[acc]["sheet_image"] += [(path, p) for p in range(1, n + 1)]
        elif re.search(r"(flex|cfi)?[-_ ]?\d+_summary\.pdf$", name) and "prelim" not in name:  # FLEX / CFI one-page sheets
            if (path, 1) in pages:
                by_inv[acc]["sheet_text"].append((path, 1))
    # report pages that look like test tables
    cand = defaultdict(list)
    for (path, page), texts in pages.items():
        m = meta[path]
        if m["doc_type"] in ("test_sheet", "drawing", "presentation"):
            continue
        accs = [a for a in m["accessions"] if a not in SKIP_INV and (not only or a in only)]
        if not accs:
            continue
        s = matrix_score("\n".join(texts))
        if s >= 3.0:
            cand[accs[0]].append((s, path, page))
    for acc, lst in cand.items():
        if by_inv[acc]["sheet_image"] or by_inv[acc]["sheet_text"]:
            continue   # per-test sheets exist; report tables only repeat per-day totals
        k = MATRIX_PAGES_PER_INV
        lst.sort(reverse=True)
        strong = [x for x in lst if x[0] >= 6.5]
        pick = strong[:k] if strong else lst[:6]   # no table-like page: still look at the 6 most likely ones
        by_inv[acc]["matrix"] = [(p, pg) for _, p, pg in pick]
    return dict(by_inv), invs


def batches(by_inv):
    out = []
    for acc, kinds in by_inv.items():
        for kind, items in kinds.items():
            size = TEXTS_PER_CALL if kind == "sheet_text" else IMAGES_PER_CALL if kind == "sheet_image" else 1
            if kind == "sheet_image":   # keep each call within one file
                byfile = defaultdict(list)
                for it in items:
                    byfile[it[0]].append(it)
                groups = [g[i:i + size] for g in byfile.values() for i in range(0, len(g), size)]
            else:
                groups = [items[i:i + size] for i in range(0, len(items), size)]
            out += [(acc, kind, g) for g in groups]
    return out


# ---------------------------------------------------------------- API
def page_png(path, page):
    with pymupdf.open(path) as d:
        return d[page - 1].get_pixmap(dpi=DPI).tobytes("png")


def page_text(path, page):
    with pymupdf.open(path) as d:
        return " ".join(d[page - 1].get_text("text").split(" "))[:6000]


def call(client, acc, kind, items, inv_name):
    key = hashlib.sha256(json.dumps([MODEL, kind, items, SYSTEM, SCHEMA]).encode()).hexdigest()[:20]
    f = CALLS / f"{key}.json"
    if f.exists():
        with _lock:
            SPENT["cached"] += 1
        return json.loads(f.read_text())
    content = []
    for i, (path, page) in enumerate(items, 1):
        label = f"Input page {i}: {Path(path).name}, PDF page {page}"
        if kind == "sheet_text":
            content.append({"type": "text", "text": f"<page n=\"{i}\" source=\"{Path(path).name}\">\n{page_text(path, page)}\n</page>"})
        else:
            content.append({"type": "text", "text": label})
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                        "data": base64.standard_b64encode(page_png(path, page)).decode()}})
            if kind == "matrix":
                content.append({"type": "text", "text": f"Text layer of input page {i} (may scramble table order; trust the image):\n{page_text(path, page)[:3500]}"})
    hint = {"sheet_image": "Each page is one scanned per-test sheet (a form, partly handwritten): one row per page.",
            "sheet_text": "Each <page> is the text of a one-page per-test summary sheet (droplet combustion): one row per page. "
                          "Values like 'YO2 = 0.210' are mole fractions; 'P = 771.2 mmHg' is pressure.",
            "matrix": "These pages come from reports; extract rows only for tables or lists of individual tests with conditions."}[kind]
    content.append({"type": "text", "text": f"Investigation: {inv_name}. {hint} Return the rows."})
    last = None
    for attempt in range(5):
        try:
            with client.beta.messages.stream(  # streamed: large tables can need long outputs
                    model=MODEL, max_tokens=48000, system=SYSTEM, messages=[{"role": "user", "content": content}],
                    output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default") as st:
                r = st.get_final_message()
            break
        except (anthropic.RateLimitError, anthropic.APIConnectionError, anthropic.InternalServerError) as e:
            last = e; time.sleep(20 * (attempt + 1))
    else:
        raise last
    if r.stop_reason == "refusal":
        raise RuntimeError("declined")
    if r.stop_reason == "max_tokens":
        raise RuntimeError("truncated (max_tokens)")
    data = json.loads(next(b.text for b in r.content if b.type == "text"))
    rec = {"acc": acc, "kind": kind, "items": items, "rows": data["rows"],
           "usage": {"in": r.usage.input_tokens, "out": r.usage.output_tokens}}
    CALLS.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(rec))
    with _lock:
        SPENT["in"] += r.usage.input_tokens; SPENT["out"] += r.usage.output_tokens; SPENT["calls"] += 1
    return rec


def cost(tin, tout):
    return tin / 1e6 * PRICE[0] + tout / 1e6 * PRICE[1]


# ---------------------------------------------------------------- outputs
def bass2_rows():
    """The hand-verified BASS-II table, mapped to the common schema."""
    out = []
    for line in open(config.DATA / "extract/bass2/gold_tests.jsonl"):
        t = json.loads(line)
        ext = t.get("ext_cm_s")
        out.append({
            "investigation": "PSI-25", "acronym": "BASS-II", "test_id": t["test"], "date": t.get("date"), "status": "completed",
            "fuel": t.get("material_text") or t.get("material"), "fuel_phase": "solid", "sample": t.get("material_text"),
            "o2_pct": t.get("o2_initial_pct"), "diluent": "N2", "pressure_kpa": 99.3, "pressure_text": "99.2-99.5 kPa (glovebox, per report)",
            "flow_cm_s": t.get("air_speed_max_cm_s"), "flow_direction": t.get("flow_direction") or "unknown", "fuel_flow": None,
            "droplet_d0_mm": None, "gravity": "microgravity_orbit", "ignited": {"sustained": "yes", "brief": "brief", "none": "no"}.get(t.get("ignition"), "unknown"),
            "outcome": (t.get("end") or "").replace("_", " ") + (f" at {ext} cm/s" if ext is not None else ""),
            "measurements": [], "notes": (t.get("notes") or "")[:200], "confidence": t.get("label_confidence") or "high",
            "source_file": "BASS-II_Summary_Report.pdf", "source_page": t.get("pdf_page"), "source_kind": "verified_table",
            "verified": True, "model": "hand-verified"})
    return out


def write_outputs(results, invs):
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for rec in results:
        inv = invs[rec["acc"]]
        for r in rec["rows"]:
            i = max(1, min(len(rec["items"]), r.get("page") or 1)) - 1
            path, page = rec["items"][i]
            row = {"investigation": rec["acc"], "acronym": inv.get("Acronym") or rec["acc"], **{k: r.get(k) for k in FIELDS},
                   "source_file": Path(path).name, "source_page": page, "source_path": path, "source_kind": rec["kind"],
                   "verified": False, "model": MODEL}
            rows.append(row)
    # de-duplicate: the same test can appear on a sheet and in a report table -> keep the sheet row
    rank = {"sheet_image": 0, "sheet_text": 1, "matrix": 2}
    best = {}
    for r in sorted(rows, key=lambda r: rank[r["source_kind"]]):
        k = (r["investigation"], re.sub(r"\W", "", str(r["test_id"]).lower()))
        best.setdefault(k, r)
    rows = list(best.values()) + bass2_rows()
    rows.sort(key=lambda r: (r["investigation"], str(r["test_id"])))
    cols = ["investigation", "acronym"] + FIELDS + ["source_file", "source_page", "source_kind", "verified", "model"]

    def dump(path_stem, rs):
        with open(f"{path_stem}.jsonl", "w") as f:
            for r in rs:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        with open(f"{path_stem}.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for r in rs:
                w.writerow({**r, "measurements": "; ".join(f"{m['name']}={m['value']}{(' ' + m['unit']) if m.get('unit') else ''}"
                                                           for m in r.get("measurements") or [])})

    per = defaultdict(list)
    for r in rows:
        per[r["investigation"]].append(r)
    for acc, rs in per.items():
        slug = re.sub(r"[^A-Za-z0-9]+", "-", rs[0]["acronym"]).strip("-")
        dump(OUT / f"{acc}_{slug}", rs)
    dump(config.DATA / "extract" / "all_tests", rows)
    return rows, per


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("only", nargs="*")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--pilot", action="store_true")
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    by_inv, invs = plan(a.only or None)
    jobs = batches(by_inv)
    print(f"{'inv':8} {'acronym':22} {'img sheets':>10} {'text sheets':>11} {'matrix pp':>9}")
    for acc in sorted(by_inv, key=lambda x: int(x.split("-")[1])):
        k = by_inv[acc]
        print(f"{acc:8} {(invs[acc].get('Acronym') or '')[:22]:22} {len(k['sheet_image']):10} {len(k['sheet_text']):11} {len(k['matrix']):9}")
    print(f"{len(jobs)} API calls planned with {MODEL}")
    if a.plan:
        return
    if a.pilot:
        picked, seen = [], defaultdict(int)
        for j in jobs:
            if seen[j[1]] < 2:
                picked.append(j); seen[j[1]] += 1
        jobs = picked
    client = anthropic.Anthropic()
    results, failed, done = [], [], [0]

    def run(job):
        acc, kind, items = job
        try:
            rec = call(client, acc, kind, items, f"{acc} {invs[acc].get('Acronym') or ''} - {invs[acc]['Title'].strip()}")
        except Exception as e:  # noqa: BLE001
            failed.append((job, str(e))); return None
        with _lock:
            done[0] += 1
            if done[0] % 10 == 0 or a.pilot:
                print(f"  {done[0]}/{len(jobs)} calls · {SPENT['calls']} new, {SPENT['cached']} cached · "
                      f"${cost(SPENT['in'], SPENT['out']):.2f} so far", flush=True)
        return rec

    with ThreadPoolExecutor(a.workers) as ex:
        for rec in ex.map(run, jobs):
            if rec:
                results.append(rec)
    if a.pilot:
        for rec in results:
            print(f"\n== {rec['acc']} {rec['kind']} {[Path(p).name + ':' + str(g) for p, g in rec['items']]}")
            for r in rec["rows"][:6]:
                print("  ", json.dumps({k: r[k] for k in ("test_id", "fuel", "o2_pct", "pressure_kpa", "pressure_text", "flow_cm_s",
                                                          "droplet_d0_mm", "ignited", "outcome", "confidence")}, ensure_ascii=False),
                      "| meas:", [(m["name"], m["value"], m["unit"]) for m in r["measurements"]][:4])
        print(f"\npilot cost ${cost(SPENT['in'], SPENT['out']):.3f}  ({SPENT['calls']} calls)")
        for (acc, kind, items), err in failed:
            print(f"  FAILED {acc} {kind} {Path(items[0][0]).name}: {err}")
        return
    # gather every cached call for the planned jobs (also those finished in earlier runs)
    rows, per = write_outputs(results, invs)
    print(f"\n{len(rows)} test records -> data/extract/all_tests.csv  (new spend ${cost(SPENT['in'], SPENT['out']):.2f}, "
          f"{SPENT['calls']} new calls, {SPENT['cached']} cached)")
    for acc, rs in sorted(per.items(), key=lambda kv: int(kv[0].split("-")[1])):
        print(f"  {acc:8} {rs[0]['acronym'][:22]:22} {len(rs):4} tests")
    if failed:
        print(f"{len(failed)} calls failed (rerun to retry):")
        for (acc, kind, items), err in failed[:10]:
            print(f"  {acc} {kind} {Path(items[0][0]).name}: {err}")
        sys.exit(1)


if __name__ == "__main__":
    main()
