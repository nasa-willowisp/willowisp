"""Per-test experiment database (SQLite) for charts and for Claude's query tools.

    python -m rag.testdb              # (re)build data/tests.db from the verified gold tables

Tables
  tests         one row per flight test (currently BASS-II, from data/extract/bass2/gold_tests.jsonl)
  observations  plottable points derived from each test: (air speed, O2, state)
  extracted_*   results of automatic (Claude API) extraction runs, kept for scoring only
  all_tests     one row per test for EVERY investigation (data/extract/all_tests.jsonl, rag.extract_tests):
                BASS-II hand-verified, the rest Claude-extracted (verified=0) and shown as such

Observation rules (one test -> several points, all at the test's calibrated initial O2):
  sustained flame, each air speed it was held at        -> "burning"
  went out at a stated speed (ext_cm_s)                 -> "extinguished" at that speed
  went out at a fan-pot setting while flow was lowered  -> "quenched_below" at the lowest
        speed it survived (it burned there, then went out when flow was reduced further)
  blown out at a stated speed                           -> "blowoff" at that speed
  brief / no ignition, each speed attempted             -> "no_sustained_flame"
  ignition unknown, or no usable speed                  -> not plotted (listed as unplaced)
"""
import json
import os
import sqlite3
from pathlib import Path

from . import config

DB_PATH = config.DATA / "tests.db"
GOLD = [config.DATA / "extract/bass2/gold_tests.jsonl"]

STATES = ["burning", "extinguished", "quenched_below", "blowoff", "no_sustained_flame"]
STATE_LABEL = {
    "burning": "Flame sustained",
    "extinguished": "Went out at this flow",
    "quenched_below": "Survived to here, went out at lower flow",
    "blowoff": "Blown out at this flow",
    "no_sustained_flame": "No sustained flame",
}

TEST_COLUMNS = {
    "id": "TEXT PRIMARY KEY", "investigation": "TEXT", "acronym": "TEXT", "test": "TEXT", "pi": "TEXT",
    "sample": "TEXT", "date": "TEXT", "material": "TEXT", "material_text": "TEXT", "geometry": "TEXT",
    "thickness_mm": "REAL", "width_cm": "REAL", "rod_diameter_mm": "REAL", "rod_color": "TEXT",
    "sphere_diameter_cm": "REAL", "sides": "TEXT", "flow_direction": "TEXT", "flow_restrictors": "INTEGER",
    "air_speeds_cm_s": "TEXT", "air_speed_min_cm_s": "REAL", "air_speed_max_cm_s": "REAL",
    "o2_initial_pct": "REAL", "o2_final_pct": "REAL", "co2_initial_pct": "REAL", "co2_final_pct": "REAL",
    "co_initial_ppm": "REAL", "co_final_ppm": "REAL", "ignition": "TEXT", "end_state": "TEXT",
    "ext_cm_s": "REAL", "ext_pot": "REAL", "no_blowoff_cm_s": "REAL", "label_confidence": "TEXT",
    "label_note": "TEXT", "notes": "TEXT", "fan_display": "TEXT", "air_display": "TEXT",
    "doc_path": "TEXT", "pdf_page": "INTEGER", "report_page": "INTEGER", "flags": "TEXT",
    "verified": "INTEGER", "provenance": "TEXT",
}


def sample_label(t: dict) -> str:
    g = t["geometry"]
    if g == "rod":
        return f"{t['rod_diameter_mm']:g} mm {t.get('rod_color') or ''} PMMA rod".replace("  ", " ")
    if g in ("sheet", "slab"):
        th = f"{t['thickness_mm']:g} mm" if t.get("thickness_mm") else "?"
        return f"PMMA {g}, {th} thick"
    if g == "spherical section":
        return "PMMA spherical section"
    return t["material"]


def sample_group(t: dict) -> str:
    """Coarse class for legends/filters."""
    if t["material"] != "PMMA":
        return {"SIBAL cotton-fiberglass fabric": "Cotton/fiberglass fabric (SIBAL)",
                "Nomex III fabric": "Nomex fabric", "wax candle": "Wax candle"}[t["material"]]
    if t["geometry"] == "sheet":
        return "Thin PMMA sheet (<1 mm)"
    if t["geometry"] == "slab":
        return "Thick PMMA slab (1-5 mm)"
    if t["geometry"] == "rod":
        return "PMMA rod"
    return "PMMA spherical section"


def derive_observations(t: dict) -> list[dict]:
    o2, speeds = t["o2_initial_pct"], list(t["air_speeds_cm_s"] or [])
    if o2 is None or t["ignition"] == "unknown" or not speeds and t.get("ext_cm_s") is None:
        return []
    pts = []
    if t["ignition"] in ("brief", "none"):
        return [{"v": v, "state": "no_sustained_flame"} for v in dict.fromkeys(speeds)]
    end, ext = t["end_state"], t.get("ext_cm_s")
    burning = list(dict.fromkeys(speeds))
    if end in ("extinguished", "blowoff") and ext is not None:
        burning = [v for v in burning if v != ext]
        pts.append({"v": ext, "state": "extinguished" if end == "extinguished" else "blowoff"})
    elif end == "extinguished" and t.get("ext_pot") is not None and t["ext_pot"] <= 0.4 and burning:
        low = min(burning)
        burning = [v for v in burning if v != low]
        pts.append({"v": low, "state": "quenched_below"})
    pts = [{"v": v, "state": "burning"} for v in burning] + pts
    return pts


def build():
    rows = []
    for path in GOLD:
        rows += [json.loads(l) for l in open(path)]
    # Build into a temp file and swap it in at the end, so a running server never sees a half-built DB.
    tmp = DB_PATH.with_suffix(".db.tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.execute(f"CREATE TABLE tests ({', '.join(f'{k} {v}' for k, v in TEST_COLUMNS.items())}, "
                "sample_label TEXT, sample_group TEXT)")
    con.execute("CREATE TABLE observations (test_id TEXT REFERENCES tests(id), air_speed_cm_s REAL, "
                "o2_pct REAL, state TEXT)")
    con.execute("CREATE TABLE extraction_runs (run_id TEXT PRIMARY KEY, model TEXT, variant TEXT, "
                "started TEXT, pages TEXT, input_tokens INTEGER, output_tokens INTEGER, scores TEXT)")
    con.execute("CREATE TABLE extracted_tests (run_id TEXT, test TEXT, pdf_page INTEGER, data TEXT)")
    n_obs = 0
    for r in rows:
        t = {k: r.get(k) for k in TEST_COLUMNS}
        t["end_state"] = r["end"]
        t["air_speeds_cm_s"] = json.dumps(r["air_speeds_cm_s"])
        t["flags"] = json.dumps(r["flags"])
        t["doc_path"], t["pdf_page"], t["report_page"] = r["source"]["doc"], r["source"]["pdf_page"], r["source"]["report_page"]
        t["verified"], t["provenance"] = 1, "gold: geometry-parsed table + hand labels"
        con.execute(f"INSERT INTO tests VALUES ({', '.join('?' * (len(TEST_COLUMNS) + 2))})",
                    [t[k] for k in TEST_COLUMNS] + [sample_label(r), sample_group(r)])
        for p in derive_observations(r | {"end_state": r["end"]}):
            con.execute("INSERT INTO observations VALUES (?, ?, ?, ?)", (r["id"], p["v"], r["o2_initial_pct"], p["state"]))
            n_obs += 1
    _carry_over_runs(con)
    n_all = _load_all_tests(con)
    from . import exptables  # one detail table per experiment, with its own columns
    report = exptables.build(con)
    con.commit()
    con.close()
    os.replace(tmp, DB_PATH)
    print(f"all_tests: {n_all} rows")
    print("experiment tables:\n  " + "\n  ".join(report))
    print(f"{len(rows)} tests, {n_obs} observations -> {DB_PATH.relative_to(config.ROOT)}")


ALL_COLUMNS = ["investigation", "acronym", "test_id", "date", "status", "fuel", "fuel_phase", "sample", "o2_pct", "diluent",
               "pressure_kpa", "pressure_text", "flow_cm_s", "flow_direction", "fuel_flow", "droplet_d0_mm", "gravity",
               "ignited", "outcome", "measurements", "notes", "confidence", "source_file", "source_page", "source_path",
               "source_kind", "verified", "model"]


def _load_all_tests(con) -> int:
    con.execute(f"CREATE TABLE all_tests (rowid_ INTEGER PRIMARY KEY, {', '.join(ALL_COLUMNS)})")
    f = config.DATA / "extract/all_tests.jsonl"
    rows = [json.loads(line) for line in open(f)] if f.exists() else []
    # Official PSI experimental tables replace Claude's reading of the same tests (rag.psi_tables).
    from .psi_tables import TABLES, merge
    if TABLES.exists():
        rows = merge(rows)
    n = 0
    for r in rows:
        r["measurements"] = json.dumps(r.get("measurements") or [])
        r["verified"] = 1 if r.get("verified") else 0
        if r.get("investigation") == "PSI-25" and not r.get("source_path"):
            r["source_path"] = "data/pdfs/PSI-25_BASS-II/BASS-II_Summary_Report.pdf"
        con.execute(f"INSERT INTO all_tests ({', '.join(ALL_COLUMNS)}) VALUES ({', '.join('?' * len(ALL_COLUMNS))})",
                    [r.get(k) for k in ALL_COLUMNS])
        n += 1
    return n


def query_all_tests(con, investigation: str | None = None, limit: int = 5000) -> list[dict]:
    where, params = ("investigation = :i", {"i": investigation}) if investigation else ("1=1", {})
    rows = con.execute(f"SELECT {', '.join(ALL_COLUMNS)} FROM all_tests WHERE {where} "
                       f"ORDER BY investigation, test_id LIMIT {int(limit)}", params)
    out = []
    for r in rows:
        d = dict(r)
        d["measurements"] = json.loads(d["measurements"] or "[]")
        d["verified"] = bool(d["verified"])
        out.append(d)
    return out


def all_tests_summary(con) -> list[dict]:
    rows = con.execute(
        "SELECT investigation, acronym, COUNT(*) n, SUM(verified) n_verified, SUM(o2_pct IS NOT NULL) n_o2, "
        "SUM(pressure_kpa IS NOT NULL) n_p, SUM(confidence='low') n_low, MIN(o2_pct) o2_min, MAX(o2_pct) o2_max, "
        "MIN(pressure_kpa) p_min, MAX(pressure_kpa) p_max, GROUP_CONCAT(DISTINCT fuel_phase) phases "
        "FROM all_tests GROUP BY investigation ORDER BY n DESC")
    return [dict(r) for r in rows]


def _carry_over_runs(con):
    """Re-import saved extractor runs (data/extract/bass2/runs/*.json) so a rebuild keeps them."""
    for f in sorted((config.DATA / "extract/bass2/runs").glob("*.json")):
        run = json.loads(f.read_text())
        con.execute("INSERT OR REPLACE INTO extraction_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (run["run_id"], run["model"], run["variant"], run["started"], json.dumps(run["pages"]),
                     run["usage"]["input_tokens"], run["usage"]["output_tokens"], json.dumps(run.get("scores"))))
        for row in run["rows"]:
            con.execute("INSERT INTO extracted_tests VALUES (?, ?, ?, ?)",
                        (run["run_id"], row.get("test"), row.get("pdf_page"), json.dumps(row)))


# --- queries -----------------------------------------------------------------

def connect():
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


FILTERS = {  # filter name -> SQL fragment on table t
    "investigation": "t.acronym = :investigation",
    "material": "t.material = :material",
    "sample_group": "t.sample_group = :sample_group",
    "geometry": "t.geometry = :geometry",
    "flow_direction": "t.flow_direction = :flow_direction",
    "o2_min": "t.o2_initial_pct >= :o2_min",
    "o2_max": "t.o2_initial_pct <= :o2_max",
    "ignition": "t.ignition = :ignition",
    "end_state": "t.end_state = :end_state",
}


def _where(f: dict):
    f = {k: v for k, v in (f or {}).items() if v not in (None, "", []) and k in FILTERS}
    return (" AND ".join(FILTERS[k] for k in f) or "1=1"), f


def query_tests(con, filters: dict | None = None, limit: int = 200) -> list[dict]:
    where, params = _where(filters)
    rows = con.execute(f"SELECT * FROM tests t WHERE {where} ORDER BY t.o2_initial_pct LIMIT {int(limit)}", params)
    out = []
    for r in rows:
        d = dict(r)
        d["air_speeds_cm_s"] = json.loads(d["air_speeds_cm_s"])
        d["flags"] = json.loads(d["flags"])
        out.append(d)
    return out


def query_observations(con, filters: dict | None = None) -> list[dict]:
    where, params = _where(filters)
    rows = con.execute(
        "SELECT o.air_speed_cm_s, o.o2_pct, o.state, t.id, t.test, t.acronym, t.sample_label, t.sample_group, "
        "t.flow_direction, t.end_state, t.ext_pot, t.label_confidence, t.doc_path, t.pdf_page, t.notes "
        f"FROM observations o JOIN tests t ON t.id = o.test_id WHERE {where}", params)
    return [dict(r) for r in rows]


def facets(con) -> dict:
    q = lambda col: [r[0] for r in con.execute(f"SELECT DISTINCT {col} FROM tests WHERE {col} IS NOT NULL ORDER BY 1")]  # noqa: E731
    return {"investigation": q("acronym"), "material": q("material"), "sample_group": q("sample_group"),
            "geometry": q("geometry"), "flow_direction": q("flow_direction"),
            "o2_range": list(con.execute("SELECT MIN(o2_initial_pct), MAX(o2_initial_pct) FROM tests").fetchone())}


def limits_by_group(con, filters: dict | None = None) -> list[dict]:
    """Per sample group: lowest O2 with a sustained flame, highest O2 where no flame was sustained."""
    where, params = _where(filters)
    rows = con.execute(
        "SELECT t.sample_group, "
        "MIN(CASE WHEN t.ignition='sustained' THEN t.o2_initial_pct END) AS lowest_sustained, "
        "MAX(CASE WHEN t.ignition IN ('brief','none') THEN t.o2_initial_pct END) AS highest_failed, "
        "COUNT(*) AS n, "
        "SUM(t.ignition='sustained') AS n_sustained "
        f"FROM tests t WHERE {where} GROUP BY t.sample_group ORDER BY lowest_sustained", params)
    out = []
    for r in rows:
        d = dict(r)
        for key, cond in (("lowest_sustained", "t.ignition='sustained'"), ("highest_failed", "t.ignition IN ('brief','none')")):
            if d[key] is not None:
                ids = con.execute(f"SELECT t.test FROM tests t WHERE {where} AND t.sample_group=:g AND {cond} "
                                  f"AND t.o2_initial_pct=:o", params | {"g": d["sample_group"], "o": d[key]}).fetchall()
                d[key + "_tests"] = [i[0] for i in ids]
        out.append(d)
    return out


if __name__ == "__main__":
    build()
