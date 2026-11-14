"""One detail table per experiment, with that experiment's own columns (in data/tests.db).

all_tests squeezes every investigation into 29 shared columns. These tables keep everything:
  exp_psi_10, exp_psi_159   team-preprocessed files in data_preprocessed/ (NASA table + values derived from
                            raw sensor data, NASA's Chamber Calculator and the Kim et al. 2023 paper)
  exp_psi_<n>               NASA's PSI experimental table for every other investigation (data/psi_tables)
Each row has all_tests_id, the matching test_id in all_tests (NULL for per-day / summary tables).

Catalog tables: exp_tables (one row per detail table) and exp_columns (each column: original header,
SQL name, type, sentinel strings such as RAMP that were stored as NULL, and a description).

Used by rag.testdb (build), rag.chat (describe / query / 3D chart tools) and rag.server.
"""
import csv
import json
import math
import re

from . import config
from .psi_tables import TABLES, read

PRE_DIR = config.ROOT / "data_preprocessed"
PREPROCESSED = {"PSI-10": "psi-10.csv", "PSI-159": "psi-159.csv"}

# What the shared columns of the preprocessed files mean (from data_preprocessed/psi-results-README.md).
_PRE_COMMON = {
    "X_ambient before": "Chamber mole fraction before the test: O2 for Normal flames, fuel for Inverse flames",
    "X_ambient after": "Chamber mole fraction after the test: O2 for Normal flames, fuel for Inverse flames",
    "X_ambient (init)": "Chamber mole fraction at start: O2 for Normal flames, C2H4 for Inverse flames",
    "X_ambient (final)": "Chamber mole fraction at end: O2 for Normal flames, C2H4 for Inverse flames",
    "X_burner": "Mole fraction in the burner stream: fuel for Normal flames, O2 for Inverse flames (inverse O2 is NOT a chamber atmosphere)",
    "m_reactant (mg/s)": "Burner reactant mass flow: fuel for Normal flames, O2 for Inverse flames",
    "approx p (bar)": "Chamber pressure, bar",
    "Tad (K)": "Adiabatic flame temperature, computed (not measured)",
    "Zst": "Stoichiometric mixture fraction, computed",
    "mean Zst": "Stoichiometric mixture fraction, computed",
    "in_table": "yes = row is in NASA's experimental table; no = found only in raw files / Chamber Calculator",
    "ops_ignite": "Ignition call by the operations team (Chamber Calculator)",
    "ignited_raw": "Ignition from raw sensor data: yes / no sustained flame / brief or igniter only",
    "flame_duration_s": "Longest continuous flame (PMT light) duration, s, from raw data",
    "n_flame_segments": "Number of separate flame periods (re-ignitions)",
    "flame_span_s": "First ignition to last flame-out, s, when the flame re-ignited",
    "flow_duration_s": "Time the burner flow setpoint was above zero, s",
    "flame_out_minus_flow_off_s": "Last flame-out minus flow cut, s; negative = went out while flow was on",
    "end_type_raw": "SE = self-extinguished while flow was on; FT = burned until the flow was cut (raw data)",
    "end_detail": "Why the end type was assigned",
    "burner_T_peak_C": "Peak burner thermocouple temperature, °C (raw data)",
    "burner_T_at_flame_out_C": "Burner temperature at the last flame-out, °C",
    "pmt_saturated": "PMT channels saturated for most of the flame",
    "calc_X_ambient_start": "Chamber composition at start, operations-team calculation (O2 for Normal, fuel for Inverse)",
    "calc_p_start_psia": "Chamber pressure at start, psia (operations team)",
    "table_vs_raw": "Where NASA's table and the raw data disagree",
    "raw_notes": "Caveats about the raw files",
    "Cool flame?": "Cool flame observed (NASA table): yes/no with PCI code",
    "Hot ignition": "Hot-flame ignition (NASA table): Yes / No / flash",
    "burn time (sec)": "Burn time from NASA's table, s",
    "Self-ext or flow term": "SE = self-extinguished, FT = flow terminated (NASA table)",
    "paper_cool_flame_duration_s": "Cool-flame duration from Kim et al. 2023, s (';' separates repeats)",
    "paper_r_hot_flame_mm": "Hot-flame radius, mm (Kim et al. 2023)",
    "paper_r_cool_flame_mm": "Cool-flame radius, mm (Kim et al. 2023)",
    "paper_Z_cf": "Mixture fraction at the cool flame (Kim et al. 2023)",
    "m_reactant_at_out_mg_s": "Measured reactant flow just before flame-out, mg/s (fills RAMP rows)",
    "flow_profile": "constant or ramped measured flow",
    "outcome_raw": "Plain-language outcome from the raw-data columns: no sustained flame / brief flame or igniter only / "
                   "self-extinguished / burned until flow was cut. Best column to color charts by",
}

_NUM = re.compile(r"\s*[~≈]?\s*[-+]?(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?\s*")


def _num(v):
    return float(v.replace("~", "").replace("≈", "")) if v is not None and _NUM.fullmatch(v) else None


def _sql_name(s: str, used: set) -> str:
    n = re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_") or "col"
    if n[0].isdigit():
        n = "c_" + n
    if n in {"all_tests_id", "row_n"}:
        n += "_src"
    base, i = n, 2
    while n in used:
        n, i = f"{base}_{i}", i + 1
    used.add(n)
    return n


def _link_ids(acc: str, rows: list[dict]) -> list:
    """The all_tests test_id each row corresponds to (mirrors rag.psi_tables), or None."""
    def g(r, k):
        return (r.get(k) or "").strip()
    out, seen, k = [], {}, {}
    for r in rows:
        tid = None
        try:
            if acc in PREPROCESSED:
                tid = g(r, "test_id") or None
            elif acc == "PSI-69" and g(r, "FLEX Test #"):
                tid = f"FLEX-{int(float(g(r, 'FLEX Test #'))):03d}"
            elif acc == "PSI-39" and g(r, "Flex Number"):
                tid = f"FLEX-{int(float(g(r, 'Flex Number')))}"
            elif acc in ("PSI-98", "PSI-99", "PSI-100"):
                sid = g(r, "Sample Number")
                tid = sid if sid and not sid.startswith("Note") and "flow visulation" not in g(r, "Material").lower() else None
            elif acc == "PSI-101" and g(r, "SAME Test #"):
                tid = f"SAME-R {g(r, 'SAME Test #')}"
            elif acc == "PSI-102" and g(r, "Sample #"):
                tid = f"SAME sample {g(r, 'Sample #')}"
            elif acc == "PSI-26" and g(r, "Test #"):
                tid = f"Test {g(r, 'Test #')} (as run {g(r, 'As Run Test #')})"
            elif acc == "PSI-25":
                tid = g(r, "Test #") or None
            elif acc == "PSI-107" and g(r, "GMT date"):
                sig = tuple(r.values())
                if sig in seen:
                    tid = seen[sig]
                else:
                    base = f"GMT{int(float(g(r, 'GMT date'))):03d}-{g(r, 'GMT ignition')}"
                    k[base] = k.get(base, 0) + 1
                    tid = seen[sig] = f"{base}#{k[base]}"
        except ValueError:
            tid = None
        out.append(tid)
    return out


def _sources():
    """[(accession, source label, [file names], rows)] for every experiment with a table."""
    out = []
    if not TABLES.exists():
        return out
    for d in sorted((p for p in TABLES.iterdir() if p.is_dir()), key=lambda p: int(p.name.split("-")[1])):
        acc = d.name
        if acc in PREPROCESSED and (PRE_DIR / PREPROCESSED[acc]).exists():
            f = PRE_DIR / PREPROCESSED[acc]
            rows = [{(k or "").strip(): (v or "").strip() for k, v in r.items() if k}
                    for r in csv.DictReader(open(f, encoding="utf-8-sig"))]
            for r in rows:  # one plain-language outcome from the raw-data columns, for coloring charts
                ig, end = r.get("ignited_raw", ""), r.get("end_type_raw", "")
                r["outcome_raw"] = ("no sustained flame" if ig == "no sustained flame" else "brief flame / igniter only"
                                    if ig.startswith("brief") else "self-extinguished" if end == "SE"
                                    else "burned until flow was cut" if end == "FT" else "flame, end not recorded"
                                    if ig == "yes" else "")
            out.append((acc, "team-preprocessed: NASA table + raw sensor data + Chamber Calculator + Kim et al. 2023",
                        [f"data_preprocessed/{f.name}"], [r for r in rows if any(r.values())]))
        else:
            parts = read(acc)
            rows = [r | ({"source_table": name} if len(parts) > 1 else {}) for name, rs in parts for r in rs]
            out.append((acc, "NASA PSI experimental table", [f"data/psi_tables/{acc}/{n}" for n, _ in parts], rows))
    return out


# --------------------------------------------------------------------------- build
def build(con) -> list[str]:
    con.execute("CREATE TABLE exp_tables (investigation TEXT PRIMARY KEY, acronym TEXT, table_name TEXT, source TEXT, "
                "files TEXT, n_rows INTEGER, n_cols INTEGER, n_linked INTEGER)")
    con.execute("CREATE TABLE exp_columns (table_name TEXT, column_name TEXT, original TEXT, type TEXT, n_filled INTEGER, "
                "sentinels TEXT, description TEXT, position INTEGER)")
    acr = {i["Accession"]: i.get("Acronym") or i["Accession"] for i in json.load(open(config.INVESTIGATIONS))}
    known = {r[0] for r in con.execute("SELECT test_id FROM all_tests")}
    report = []
    for acc, source, files, rows in _sources():
        table = "exp_" + acc.lower().replace("-", "_")
        headers = list(dict.fromkeys(k for r in rows for k in r))
        used, cols = set(), []
        for pos, h in enumerate(headers):
            vals = [r.get(h, "") for r in rows if r.get(h, "")]
            nums = [v for v in vals if _num(v) is not None]
            numeric = bool(nums) and len(nums) >= 0.9 * len(vals)
            sentinels = sorted({v for v in vals if _num(v) is None})[:8] if numeric else []
            cols.append((h, _sql_name(h, used), "REAL" if numeric else "TEXT", len(vals), sentinels, pos))
        con.execute(f"CREATE TABLE {table} (row_n INTEGER PRIMARY KEY, all_tests_id TEXT, "
                    + ", ".join(f"{c[1]} {c[2]}" for c in cols) + ")")
        links = _link_ids(acc, rows)
        for i, (r, link) in enumerate(zip(rows, links), 1):
            vals = [(_num(r.get(h, "")) if t == "REAL" else (r.get(h, "") or None)) for h, _, t, *_ in cols]
            con.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * (len(cols) + 2))})",
                        [i, link if link in known else None] + vals)
        for h, n, t, filled, sent, pos in cols:
            con.execute("INSERT INTO exp_columns VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (table, n, h, "number" if t == "REAL" else "text", filled, json.dumps(sent),
                         _PRE_COMMON.get(h) if acc in PREPROCESSED else None, pos))
        n_linked = sum(1 for x in links if x in known)
        con.execute("INSERT INTO exp_tables VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (acc, acr.get(acc, acc), table, source, json.dumps(files), len(rows), len(cols), n_linked))
        report.append(f"{table:14} {len(rows):4} rows · {len(cols):3} columns · {n_linked:4} linked to all_tests · {source[:40]}")
    return report


# --------------------------------------------------------------------------- read side
def resolve(con, investigation: str):
    """exp_tables row for an accession ('PSI-159') or acronym ('CFI-G', 'ACME CFI-G'), or None."""
    q = (investigation or "").strip().lower()
    rows = [dict(r) for r in con.execute("SELECT * FROM exp_tables")]
    for r in rows:
        if q in (r["investigation"].lower(), r["acronym"].lower()):
            return r
    hits = [r for r in rows if q and q in r["acronym"].lower()]
    return hits[0] if len(hits) == 1 else None


def columns(con, table: str) -> list[dict]:
    return [dict(r) for r in con.execute("SELECT * FROM exp_columns WHERE table_name = ? ORDER BY position", (table,))]


def list_tables(con) -> list[dict]:
    return [dict(r) | {"files": json.loads(r["files"])} for r in con.execute(
        "SELECT * FROM exp_tables ORDER BY CAST(substr(investigation, 5) AS INTEGER)")]


def describe(con, investigation: str) -> dict:
    t = resolve(con, investigation)
    if not t:
        return {"error": f"no experiment table for {investigation!r}",
                "available": [f"{r['investigation']} ({r['acronym']})" for r in list_tables(con)]}
    out = []
    for c in columns(con, t["table_name"]):
        d = {"column": c["column_name"], "original": c["original"], "type": c["type"], "filled": c["n_filled"]}
        if c["description"]:
            d["meaning"] = c["description"]
        if c["type"] == "number":
            lo, hi = con.execute(f"SELECT MIN({c['column_name']}), MAX({c['column_name']}) FROM {t['table_name']}").fetchone()
            d["range"] = [lo, hi]
            if json.loads(c["sentinels"]):
                d["text_values_stored_as_null"] = json.loads(c["sentinels"])
        else:
            d["values"] = [v for (v,) in con.execute(
                f"SELECT {c['column_name']} FROM {t['table_name']} WHERE {c['column_name']} IS NOT NULL "
                f"GROUP BY 1 ORDER BY COUNT(*) DESC LIMIT 8")]
        out.append(d)
    return {"investigation": t["investigation"], "acronym": t["acronym"], "table": t["table_name"], "source": t["source"],
            "rows": t["n_rows"], "columns": out}


# Neighbourhood radius for show_conditions_3d, in units of each axis's tested span (0.3 = 30% of it).
NEAR_RADIUS = 0.3

OPS = {"=": "=", "!=": "!=", "<": "<", "<=": "<=", ">": ">", ">=": ">=", "contains": "LIKE", "is_null": "IS NULL",
       "not_null": "IS NOT NULL"}


def _where(cols: dict, filters) -> tuple[str, list]:
    parts, params = [], []
    for f in filters or []:
        c, op, v = f.get("column"), f.get("op", "="), f.get("value")
        if c not in cols or op not in OPS:
            raise ValueError(f"bad filter {f!r}: column must be one of the table's columns and op one of {list(OPS)}")
        if op in ("is_null", "not_null"):
            parts.append(f"{c} {OPS[op]}")
        elif op == "contains":
            parts.append(f"{c} LIKE ?"); params.append(f"%{v}%")
        elif cols[c] == "text" and op in ("=", "!="):
            parts.append(f"{c} {op} ? COLLATE NOCASE"); params.append(str(v))
        else:
            parts.append(f"{c} {op} ?"); params.append(v)
    return (" AND ".join(parts) or "1=1"), params


def query(con, investigation: str, cols=None, filters=None, order_by=None, descending=False, limit=60) -> dict:
    t = resolve(con, investigation)
    if not t:
        return describe(con, investigation)
    meta = {c["column_name"]: c["type"] for c in columns(con, t["table_name"])}
    cols = [c for c in (cols or []) if c in meta]
    if not cols:
        return {"error": "pass columns (see describe_experiment_table)", **describe(con, investigation)}
    where, params = _where(meta, filters)
    order = f" ORDER BY {order_by} {'DESC' if descending else 'ASC'}" if order_by in meta else ""
    limit = max(1, min(int(limit or 60), 150))
    sql = f"SELECT all_tests_id, {', '.join(cols)} FROM {t['table_name']} WHERE {where}{order}"
    n = con.execute(f"SELECT COUNT(*) FROM {t['table_name']} WHERE {where}", params).fetchone()[0]
    rows = [dict(r) for r in con.execute(sql + f" LIMIT {limit}", params)]
    return {"investigation": t["investigation"], "acronym": t["acronym"], "source": t["source"], "matched": n,
            "returned": len(rows), "rows": rows}


def axis_info(col: dict, filters=None) -> dict:
    """How to show a numeric column on a chart axis: title, unit, scale to display units, optional second unit."""
    name, orig = col["column_name"], col["original"]
    flame = next((str(f.get("value", "")).lower() for f in filters or [] if f.get("column") == "flame_type"), "")
    if name.startswith("x_ambient"):
        what = "Chamber O₂" if flame == "normal" else "Chamber fuel" if flame == "inverse" else "Chamber mole fraction"
        when = " before test" if "before" in name or "init" in name else " after test" if "after" in name or "final" in name else ""
        return {"title": what + when, "unit": "%", "scale": 100.0}
    if name in ("x_burner", "xfuel", "xo2", "xf") or name.startswith("calc_x_"):
        return {"title": {"x_burner": "Burner stream mole fraction"}.get(name, orig), "unit": "%", "scale": 100.0}
    if "bar" in name.split("_"):
        return {"title": "Pressure", "unit": "bar", "scale": 1.0, "alt": {"unit": "psi", "factor": 14.5038}}
    if "atm" in name.split("_"):
        return {"title": "Pressure", "unit": "atm", "scale": 1.0, "alt": {"unit": "psi", "factor": 14.6959}}
    if name.startswith("m_reactant"):
        what = "Fuel flow" if flame == "normal" else "Burner O₂ flow" if flame == "inverse" else "Burner reactant flow"
        return {"title": what, "unit": "mg/s", "scale": 1.0}
    m = re.search(r"\(([^)]+)\)\s*$", orig) or re.search(r";\s*(.+)$", orig)
    if m:
        unit = m.group(1).strip()
        if unit == "mole fraction":
            return {"title": orig[:m.start()].strip(), "unit": "%", "scale": 100.0}
        return {"title": orig[:m.start()].strip(), "unit": unit, "scale": 1.0}
    # derived columns are named like flame_duration_s / burner_T_peak_C / calc_p_start_psia: split off the unit suffix
    for suffix, unit in (("_mg_s", "mg/s"), ("_psia", "psia"), ("_mm", "mm"), ("_SL", "standard L"), ("_s", "s"), ("_C", "°C"), ("_K", "K")):
        if orig.endswith(suffix):
            words = orig[:-len(suffix)].replace("_", " ").replace(" T ", " temperature ").strip()
            return {"title": words[:1].upper() + words[1:], "unit": unit, "scale": 1.0}
    return {"title": orig, "unit": "", "scale": 1.0}


_SKIP_AXES = {"day", "year", "month", "date", "test_day", "burner_sn", "n_flame_segments", "calc_burn_fraction"}
_ID_LIKE = re.compile(r"^(gmt.*|.*test(_\d+)?|as_run_test|sample(_\d+)?|sample_number|flex_number|data_id|total_frames_shot)$")
_PREFER = {
    "x": ("x_ambient_before", "x_ambient_init", "o_initial", "oxygen", "percent_o2", "o2"),
    "y": ("approx_p_bar", "pmean_atm", "pressure", "pinit"),
    "z": ("m_reactant_mg_s", "m_reactant_at_out_mg_s", "droplet_initial_diameter", "air_flow", "inlet_velocity", "air_rate",
          "fuel_rate", "air_display", "velocity"),
    "color": ("outcome_raw", "test_end", "flow_direction", "fuel", "material", "sample_type", "sample_material"),
}


def chart_columns(con, investigation: str) -> dict | None:
    """Columns of an experiment table that can be chart axes (numeric) or colors / filters (few distinct values),
    with sensible defaults. chartable is False when there are fewer than 3 usable numeric columns."""
    t = resolve(con, investigation)
    if not t:
        return None
    tn, numeric, cats = t["table_name"], [], []
    for c in columns(con, tn):
        name = c["column_name"]
        distinct = con.execute(f"SELECT COUNT(DISTINCT {name}) FROM {tn}").fetchone()[0]
        if c["type"] == "number":
            if name in _SKIP_AXES or _ID_LIKE.match(name) or distinct < 3 or c["n_filled"] < max(4, 0.25 * t["n_rows"]):
                continue
            a = axis_info(c)
            numeric.append({"column": name, "label": a["title"] + (f", {a['unit']}" if a["unit"] else ""), "filled": c["n_filled"]})
        elif 2 <= distinct <= 8 and c["n_filled"] >= 0.5 * t["n_rows"]:
            values = [v for (v,) in con.execute(f"SELECT {name} FROM {tn} WHERE {name} IS NOT NULL GROUP BY 1 ORDER BY COUNT(*) DESC")]
            cats.append({"column": name, "label": {"outcome_raw": "Outcome (from raw data)"}.get(name, c["original"]), "values": values})

    def pick(kind, pool, taken=()):
        names = [c["column"] for c in pool if c["column"] not in taken]
        for want in _PREFER[kind]:
            hit = next((n for n in names if n == want or n.startswith(want)), None) or next((n for n in names if want in n), None)
            if hit:
                return hit
        return names[0] if names else None

    by_fill = sorted(numeric, key=lambda c: -c["filled"])
    x = pick("x", by_fill); y = pick("y", by_fill, (x,)); z = pick("z", by_fill, (x, y))
    defaults = {"x": x, "y": y, "z": z, "color": pick("color", cats) if cats else None}
    if any(c["column"] == "flame_type" for c in cats):  # ACME: chamber vs burner columns swap meaning between flame types
        defaults["filters"] = [{"column": "flame_type", "op": "=", "value": "Normal"}]
    return {"investigation": t["investigation"], "acronym": t["acronym"], "rows": t["n_rows"], "source": t["source"],
            "numeric": numeric, "categorical": cats, "defaults": defaults, "chartable": len(numeric) >= 3 and all((x, y, z))}


def row_detail(con, investigation: str, row_n: int) -> dict | None:
    """One detail-table row with its original column headers, for the chart's click-through dialog."""
    t = resolve(con, investigation)
    if not t:
        return None
    r = con.execute(f"SELECT * FROM {t['table_name']} WHERE row_n = ?", (int(row_n),)).fetchone()
    if not r:
        return None
    cols = columns(con, t["table_name"])
    fields = [{"name": c["original"], "value": r[c["column_name"]], "meaning": c["description"]}
              for c in cols if r[c["column_name"]] not in (None, "")]
    return {"investigation": t["investigation"], "acronym": t["acronym"], "source": t["source"],
            "files": json.loads(t["files"]), "all_tests_id": r["all_tests_id"], "fields": fields}


def points_3d(con, investigation, x, y, z=None, color_by=None, filters=None, query_point=None, query_label=""):
    """Rows with numeric x/y (and z, if given) for a chart, plus the tests around the asked-about condition.
    z=None gives a flat 2D chart. Returns (spec for the browser, neighbourhood rows for the model, n plotted, summary)."""
    t = resolve(con, investigation)
    if not t:
        raise ValueError(f"no experiment table for {investigation!r}")
    meta = {c["column_name"]: c for c in columns(con, t["table_name"])}
    dims = [(a, c) for a, c in zip("xyz", (x, y, z)) if c]   # [(axis letter, column)]
    for _, c in dims:
        if c not in meta or meta[c]["type"] != "number":
            raise ValueError(f"axis {c!r} must be a numeric column of {t['table_name']}")
    if len({c for _, c in dims}) < len(dims) or len(dims) < 2:
        raise ValueError("give two or three different numeric columns as axes")
    if color_by and color_by not in meta:
        color_by = None
    where, params = _where({k: v["type"] for k, v in meta.items()}, filters)
    extras = [c for c in ("fuel", "flame_type", "flame_duration_s", "burn_time_sec", "burn_time_s") if c in meta]
    sel = ", ".join(dict.fromkeys(["row_n", "all_tests_id"] + [c for _, c in dims] + ([color_by] if color_by else []) + extras))
    rows = [dict(r) for r in con.execute(
        f"SELECT {sel} FROM {t['table_name']} WHERE {where} AND " + " AND ".join(f"{c} IS NOT NULL" for _, c in dims), params)]
    test_col = next((c for c in ("test_id", "test", "flex_test", "sample_number", "same_test", "test_2") if c in meta), None)
    names = {r[0]: r[1] for r in con.execute(f"SELECT row_n, {test_col} FROM {t['table_name']}")} if test_col else {}
    name_of = lambda r: names.get(r["row_n"]) or r["all_tests_id"] or f"row {r['row_n']}"  # noqa: E731
    label = lambda c: meta[c]["original"]  # noqa: E731
    qp = {a: v for a, v in (query_point or {}).items() if isinstance(v, (int, float)) and any(a == d for d, _ in dims)}
    spans = {a: ((max(r[c] for r in rows) - min(r[c] for r in rows)) or 1.0) if rows else 1.0 for a, c in dims}

    nearest, neighborhood = [], {}
    if rows and qp:
        for r in rows:
            r["_dist"] = math.sqrt(sum(((r[c] - qp[a]) / spans[a]) ** 2 for a, c in dims if a in qp))
        ranked = sorted(rows, key=lambda r: r["_dist"])
        # The neighbourhood: every test within NEAR_RADIUS of the point (in units of each axis's tested span),
        # at least 6 and at most 15 tests. These are ringed on the chart and summarised for the model.
        nearest = [r for r in ranked if r["_dist"] <= NEAR_RADIUS][:15]
        if len(nearest) < 6:
            nearest = ranked[:6]
        counts = {}
        for r in nearest:
            k = str(r[color_by]) if color_by and r.get(color_by) not in (None, "") else "not recorded"
            counts[k] = counts.get(k, 0) + 1
        bracket = {}  # where the point sits on each axis it fixes: between tested values, or outside them
        for a, c in dims:
            if a not in qp:
                continue
            below = [r[c] for r in rows if r[c] <= qp[a]]
            above = [r[c] for r in rows if r[c] >= qp[a]]
            bracket[label(c)] = {"asked": qp[a], "nearest_tested_below": max(below) if below else None,
                                 "nearest_tested_above": min(above) if above else None,
                                 "position": "inside the tested range" if below and above else "outside the tested range"}
        neighborhood = {"n_tests": len(nearest), "max_distance": round(nearest[-1]["_dist"], 3),
                        "outcomes" + (f" ({label(color_by)})" if color_by else ""): counts, "per_axis": bracket}

    # Display units: mole fractions are shown as %, pressures keep their unit and get a psi conversion.
    info = {a: axis_info(meta[c], filters) for a, c in dims}
    sc = {a: info[a]["scale"] for a, _ in dims}

    def tip(r):
        dur = next((r[c] for c in ("flame_duration_s", "burn_time_sec", "burn_time_s") if r.get(c) not in (None, "")), None)
        parts = [r.get("fuel"), r.get(color_by) if color_by else None, f"{dur:g} s" if isinstance(dur, (int, float)) else None]
        return " · ".join(str(v) for v in parts if v not in (None, ""))

    pts = [{a: r[c] * sc[a] for a, c in dims} | {"c": None if not color_by else r[color_by], "id": name_of(r),
                                                 "n": r["row_n"], "tip": tip(r)} for r in rows]
    spec = {"type": "conditions_3d", "dims": len(dims), "investigation": t["investigation"], "acronym": t["acronym"],
            "source": t["source"], "axes": {a: {k: v for k, v in info[a].items() if k != "scale"} for a, _ in dims},
            "color_by": label(color_by) if color_by else None, "filters": filters or [], "points": pts,
            "columns": {a: c for a, c in dims}, "color_col": color_by,
            "query_raw": {c: qp[a] for a, c in dims if a in qp},
            "query": {a: qp[a] * sc[a] if a in qp else None for a, _ in dims} | {"label": query_label or "Your question"},
            # half-widths of the "nearby" region drawn around the asked-about point, in display units
            "near_radius": {a: NEAR_RADIUS * spans[a] * sc[a] for a, _ in dims},
            "nearest": [name_of(r) for r in nearest]}
    near_rows = []
    for i, r in enumerate(nearest):
        tag = {"test_point": name_of(r), "distance_normalised": round(r["_dist"], 3)}
        if i < 8:  # the closest ones with every column; the rest of the neighbourhood compactly
            full = dict(con.execute(f"SELECT * FROM {t['table_name']} WHERE row_n = ?", (r["row_n"],)).fetchone())
            near_rows.append({k: (v[:160] if isinstance(v, str) else v) for k, v in full.items()
                              if v not in (None, "") and k != "row_n"} | tag)
        else:
            near_rows.append(tag | {label(c): r[c] for c in dict.fromkeys([c for _, c in dims] + ([color_by] if color_by else []))})
    return spec, near_rows, len(rows), neighborhood


if __name__ == "__main__":
    import sqlite3
    from . import testdb
    con = sqlite3.connect(f"file:{testdb.DB_PATH}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    for r in list_tables(con):
        print(f"{r['table_name']:14} {r['acronym']:20} {r['n_rows']:4} rows {r['n_cols']:3} cols {r['n_linked']:4} linked")
