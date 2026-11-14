"""NASA's official PSI "Experimental table" CSVs -> per-test records in the common all_tests schema.

    python -m rag.psi_tables          # print what each table contributes (no writes)

Download the tables first with scripts/download_psi_tables.py (-> data/psi_tables/<ACC>/*.csv).
rag.testdb merges these rows into all_tests:
  * a table row is official data, so it is marked verified, source_kind "psi_table"
  * where Claude also extracted the same test from a scanned sheet, the table's numbers win and the
    sheet's outcome / notes / measurements are kept, labelled as coming from the scan
  * Claude-extracted tests that the table does not list are kept as they were (unverified)
Only tables with one row per test are converted. Per-day summaries (ACME BRE, CLD Flame, E-FIELD,
s-Flame, SLICE, DAFT), FLEX-2's condition ranges and PSI-142's figure index are not tests; they are
still searchable as text (rag.extract adds every table to the search index).
BASS-II is skipped here: its hand-verified gold table (data/extract/bass2) has more detail.
"""
import csv
import io
import json
import re
from datetime import date, timedelta

from . import config

TABLES = config.DATA / "psi_tables"
ATM_KPA, MMHG_KPA, BAR_KPA, PSI_KPA = 101.325, 0.133322, 100.0, 6.894757
FIELDS = ["test_id", "date", "status", "fuel", "fuel_phase", "sample", "o2_pct", "diluent", "pressure_kpa", "pressure_text",
          "flow_cm_s", "flow_direction", "fuel_flow", "droplet_d0_mm", "gravity", "ignited", "outcome", "measurements",
          "notes", "confidence"]


# --------------------------------------------------------------------------- helpers
def read(acc: str, contains: str = "") -> list[tuple[str, list[dict]]]:
    """[(file_name, rows)] for an investigation; header names stripped, blank rows dropped."""
    out = []
    for f in sorted((TABLES / acc).glob("*.csv")):
        if contains.lower() not in f.name.lower():
            continue
        text = f.read_bytes().decode("utf-8-sig", errors="replace")
        rows = []
        for r in csv.DictReader(io.StringIO(text)):
            r = {re.sub(r"\s+", " ", (k or "").strip()): (v or "").strip() for k, v in r.items() if k}
            if any(r.values()):
                rows.append(r)
        out.append((f.name, rows))
    return out


def num(v):
    """Float from a cell, or None for blanks and sentinels like RAMP / RAMPED / LOW O2 / n/a."""
    if v is None:
        return None
    m = re.fullmatch(r"\s*[~≈]?\s*(-?\d+(?:\.\d+)?|-?\.\d+)\s*(?:[a-zA-Z/%°]+.*)?", str(v))
    return float(m.group(1)) if m else None


def col(r: dict, *names):
    """First matching column, comparing names case- and space-insensitively (headers are hand-typed)."""
    key = lambda s: re.sub(r"[\s()]", "", s.lower())  # noqa: E731
    want = [key(n) for n in names]
    for k, v in r.items():
        if key(k) in want:
            return v
    return None


def yyddd(test_id: str):
    m = re.match(r"(\d{2})(\d{3})", test_id)
    if not m:
        return None
    return (date(2000 + int(m.group(1)), 1, 1) + timedelta(days=int(m.group(2)) - 1)).isoformat()


def meas(*items):
    return [{"name": n, "value": v, "unit": u} for n, v, u in items if v is not None]


def row(acc, acronym, file_name, **kw):
    r = {k: None for k in FIELDS}
    r.update(status="completed", gravity="microgravity_orbit", flow_direction="unknown", confidence="high",
             measurements=[])
    r.update(kw)
    r.update(investigation=acc, acronym=acronym, source_file=file_name, source_page=None,
             source_path=f"data/psi_tables/{acc}/{file_name}", source_kind="psi_table", verified=True,
             model="PSI experimental table")
    return r


def pct(frac):
    return None if frac is None else round(frac * 100 if frac <= 1 else frac, 3)


SENTINEL_NOTE = "Some flow or composition cells read RAMP/RAMPED/LOW O2 in the table: flow was swept during the test."


# --------------------------------------------------------------------------- ACME (PSI-10, PSI-159)
def flame_design():
    out = []
    for name, rows in read("PSI-10"):
        inverse = "inverse" in name.lower()
        for r in rows:
            tid = r["Test"].replace(" ", "")
            if not tid:
                continue
            p = num(r.get("pmean (atm)")) or num(r.get("pinit (atm)"))
            sentinel = any(re.fullmatch(r"RAMP(ED)?|LOW O2", v or "") for v in r.values())
            if inverse:
                kw = dict(fuel="C2H4 (chamber)", o2_pct=pct(num(r.get("XO2"))),
                          sample="Inverse spherical diffusion flame: O2/N2 flows out of the porous burner into a C2H4/N2 chamber",
                          fuel_flow=f"burner mO2 {r.get('mO2 (mg/s)')} mg/s, mN2 {r.get('mN2 (mg/s)')} mg/s",
                          measurements=meas(("chamber XC2H4 initial", num(r.get("XC2H4 initial")), "mole fraction"),
                                            ("chamber XC2H4 final", num(r.get("XC2H4 final")), "mole fraction"),
                                            ("adiabatic flame T (computed)", num(r.get("Tad (K)")), "K"),
                                            ("stoichiometric mixture fraction (computed)", num(r.get("mean Zst")), "")),
                          notes="O2 % is the burner (oxidizer) stream of an inverse flame, not the chamber atmosphere. "
                                + (SENTINEL_NOTE if sentinel else ""))
            else:
                kw = dict(fuel=f"{r.get('Fuel')} (burner, Xfuel {r.get('Xfuel')})", o2_pct=pct(num(r.get("XO2 (init)"))),
                          sample="Normal spherical diffusion flame: fuel/N2 flows out of the porous burner into an O2/N2 chamber",
                          fuel_flow=f"mfuel {r.get('mfuel (mg/s)')} mg/s, mN2 {r.get('mN2 (mg/s)')} mg/s",
                          measurements=meas(("chamber XO2 final", num(r.get("XO2 (final)")), "mole fraction"),
                                            ("adiabatic flame T (computed)", num(r.get("Tad (K)")), "K"),
                                            ("stoichiometric mixture fraction (computed)", num(r.get("mean Zst")), "")),
                          notes=SENTINEL_NOTE if sentinel else "")
            out.append(row("PSI-10", "ACME/Flame Design", name, test_id=tid, date=yyddd(tid), fuel_phase="gas",
                           diluent="N2", pressure_kpa=None if p is None else round(p * ATM_KPA, 2),
                           pressure_text=None if p is None else f"{p:.3f} atm (mean)", **kw))
    return out


def cfi_g():
    out = []
    for name, rows in read("PSI-159"):
        inverse = "inverse" in name.lower()
        for r in rows:
            tid = (r.get("Test") or "").replace(" ", "")
            if not tid:
                continue
            p = num(col(r, "approx p (bar)"))
            hot = (col(r, "Hot ignition") or "").lower()
            end = (col(r, "Self-ext or flow term", "Self -ext or flow term") or "").upper()
            burn = num(col(r, "burn time (sec)"))
            cool = col(r, "Cool flame?") or ""
            how = {"SE": "self-extinguished", "FT": "flow terminated"}.get(end)
            outcome = ("no ignition" if hot == "no" else "flash only" if hot == "flash"
                       else f"{how or 'burned'}" + (f" after {burn:g} s" if burn else ""))
            if cool:
                outcome += f"; cool flame: {cool}"
            m = [("burn time", burn, "s"),
                 ("peak burner T", num(col(r, "Peak burner T (C)", "Peak burner Temp (C)")), "°C"),
                 ("adiabatic flame T (computed)", num(col(r, "Tad (K)")), "K"),
                 ("stoichiometric mixture fraction (computed)", num(col(r, "Zst")), "")]
            if inverse:
                kw = dict(fuel=f"{r.get('Fuel')} (chamber, Xf {col(r, 'Xf before test')})", o2_pct=pct(num(col(r, "XO2"))),
                          sample="Inverse spherical flame: O2/N2 flows out of the burner into a fuel/N2 chamber",
                          fuel_flow=f"HC burn rate {col(r, 'HC burnrate (mg/s)')} mg/s, O2 flow {col(r, 'O2 flow rate (mg/s)')} mg/s",
                          notes="O2 % is the burner (oxidizer) stream of an inverse flame, not the chamber atmosphere. "
                                + (f"Color: {col(r, 'Color')}. " if col(r, "Color") not in (None, "", "-") else "")
                                + (col(r, "Comments") or ""))
                m.append(("chamber Xf after test", num(col(r, "Xf after test")), "mole fraction"))
            else:
                kw = dict(fuel=f"{r.get('Fuel')} (burner, Xf {col(r, 'Xf')})", o2_pct=pct(num(col(r, "XO2 before test"))),
                          sample="Normal spherical flame: fuel flows out of the burner into an O2/N2 chamber",
                          fuel_flow=f"mHC {col(r, 'mHC (mg/s)')} mg/s", notes=col(r, "Comments") or "")
                m.append(("chamber XO2 after test", num(col(r, "XO2 after test")), "mole fraction"))
            out.append(row("PSI-159", "ACME CFI-G", name, test_id=tid, date=yyddd(tid), fuel_phase="gas", diluent="N2",
                           pressure_kpa=None if p is None else round(p * BAR_KPA, 2),
                           pressure_text=None if p is None else f"~{p:g} bar", measurements=meas(*m),
                           ignited={"yes": "yes", "no": "no", "flash": "brief"}.get(hot, "unknown"), outcome=outcome,
                           status="completed", **kw))
    return out


# --------------------------------------------------------------------------- droplets (FLEX, CFI)
def _diluent(parts):
    return " + ".join(f"{g} {v:g}" for g, v in parts if v) or None


def flex():
    out = []
    for name, rows in read("PSI-69"):
        for r in rows:
            n = num(r.get("FLEX Test #"))
            if n is None:
                continue
            o2 = num(col(r, "O initial ambient composition; mole fraction"))
            p = num(col(r, "Ambient pressure; mmHg"))
            out.append(row("PSI-69", "FLEX", name, test_id=f"FLEX-{int(n):03d}", date=r.get("Test Date"), fuel=r.get("Fuel"),
                           fuel_phase="liquid", sample="free-floated / tethered droplet", o2_pct=pct(o2),
                           diluent=_diluent([("N2", num(col(r, "N initial ambient composition; mole fraction"))),
                                             ("CO2", num(col(r, "CO initial ambient composition; mole fraction"))),
                                             ("He", num(col(r, "He initial ambient composition; mole fraction")))]),
                           pressure_kpa=None if p is None else round(p * MMHG_KPA, 2),
                           pressure_text=None if p is None else f"{p:g} mmHg",
                           droplet_d0_mm=num(col(r, "Droplet initial diameter; mm")), ignited="yes",
                           outcome=(r.get("Test end") or "").lower() or None,
                           measurements=meas(("visible flame extinction diameter", num(col(r, "Visible flame extinction diameter; mm")), "mm"),
                                             ("burning rate", num(col(r, "Burning rate; mm")), "as printed in the table header: 'mm' (burning-rate constants are usually mm²/s)"),
                                             ("burn time", num(col(r, "Burn time; s")), "s")),
                           notes=f"FLEX identifier {r.get('FLEX Identifier')}, GMT {r.get('Test GMT')}"))
    return out


def cfi():
    out = []
    for name, rows in read("PSI-39"):
        for r in rows:
            n = num(r.get("Flex Number"))
            if n is None:
                continue
            p_atm = num(r.get("Pressure"))
            out.append(row("PSI-39", "CFI", name, test_id=f"FLEX-{int(n)}", date=r.get("Test Date"), fuel=r.get("Fuel"),
                           fuel_phase="liquid", sample="droplet" + (" on fiber" if (r.get("Fiber") or "").lower() == "yes" else ""),
                           o2_pct=pct(num(r.get("Oxygen"))),
                           diluent=_diluent([("N2", num(r.get("Nitrogen"))), ("He", num(r.get("Helium")))]),
                           pressure_kpa=None if p_atm is None else round(p_atm * ATM_KPA, 2), pressure_text=r.get("Pressure"),
                           notes=f"CIR run {r.get('CIR')}, local time {r.get('Local Time')}"))
    return out


# --------------------------------------------------------------------------- gas jets (SPICE)
def spice():
    out, seen, k = [], set(), {}
    for name, rows in read("PSI-107"):
        for r in rows:
            sig = tuple(r.values())
            if sig in seen or not r.get("GMT date"):
                continue  # the table repeats rows verbatim
            seen.add(sig)
            base = f"GMT{int(num(r['GMT date']) or 0):03d}-{r.get('GMT ignition')}"
            k[base] = k.get(base, 0) + 1
            out.append(row("PSI-107", "SPICE", name, test_id=f"{base}#{k[base]}", date=f"2009/2010 GMT day {r['GMT date']}",
                           fuel=(r.get("Fuel") or "").replace("75 % ", "75% "), fuel_phase="gas",
                           sample=f"coflow jet, nozzle {r.get('Nozzle (mm)')} mm", flow_cm_s=num(r.get("Air Rate (cm/s)")),
                           flow_direction="concurrent", fuel_flow=f"{r.get('Fuel Rate (sccm)')} sccm, {r.get('Fuel Rate (mg/s)')} mg/s",
                           notes=f"ignition {r.get('GMT ignition')}, flame off {col(r, 'GMT Flame Off')}; one row per flow condition"))
    return out


# --------------------------------------------------------------------------- solids (BASS, Saffire, SAME)
def bass():
    out = []
    for name, rows in read("PSI-26"):
        for r in rows:
            if not r.get("Test #"):
                continue
            out.append(row("PSI-26", "BASS", name, test_id=f"Test {r['Test #']} (as run {r.get('As Run Test #')})",
                           date=r.get("Date"), fuel=r.get("Fuel Sample Material"), fuel_phase="solid",
                           sample=r.get("Fuel Sample Material"), notes=f"sample #{r.get('Sample #')}, GMT day {r.get('GMT')}"))
    return out


def first_num(v):
    """First number in a cell such as '21.5 - 21.7', '22.1 to 22.0' or '~ 21.5'."""
    m = re.search(r"-?\d+(?:\.\d+)?", v or "")
    return float(m.group()) if m else None


def saffire():
    out = []
    for acc, acro in (("PSI-98", "SAFFIRE-I"), ("PSI-99", "SAFFIRE-II"), ("PSI-100", "SAFFIRE-III")):
        for name, rows in read(acc):
            # footnote rows ("Note 1", ...) and pre-test flow-visualisation rows are not burn tests
            table_notes = " ".join(f"{r['Sample Number']}: {r.get('Material')}" for r in rows
                                   if (r.get("Sample Number") or "").startswith("Note"))
            for r in rows:
                sid = r.get("Sample Number") or ""
                if not sid or sid.startswith("Note") or "flow visulation" in (r.get("Material") or "").lower():
                    continue
                dims = ", ".join(f"{k.split()[1].lower()} {v}" for k, v in r.items()
                                 if re.match(r"Sam[p]?le (Thickness|Length|Width)", k) and v)
                o2_txt = col(r, "Percent O2", "Percent O2 (Note 1)")
                notes = "; ".join(f"{k.replace('?-g', 'µg')}: {v}" for k, v in r.items()
                                  if re.search(r"g (Burn|Spread)", k) and v and v != "n/a")
                if not r.get("Material"):
                    notes = "Material cell is blank in the table. " + notes
                if table_notes:
                    notes += f" Table notes: {table_notes}"
                out.append(row(acc, acro, name, test_id=sid, fuel=r.get("Material") or None, fuel_phase="solid",
                               sample=dims or None, o2_pct=first_num(o2_txt), pressure_text=None,
                               flow_cm_s=num(col(r, "Air Flow (cm/s)", "Air Flow")),
                               flow_direction=(col(r, "Flow Direction", "Direction") or "unknown").lower(),
                               gravity="microgravity_orbit (Cygnus vehicle)",
                               measurements=meas(("ignition power", num(r.get("Ignition Power (W)")), "W"),
                                                 ("ignition time", num(r.get("Ignition Time (s)")), "s"),
                                                 ("burn time", num(r.get("Burn Time (s)")), "s")),
                               notes=(f"O2 as printed: {o2_txt}. " if o2_txt else "") + notes))
    return out


def same():
    out = []
    for name, rows in read("PSI-101"):
        for r in rows:
            if not r.get("SAME Test #"):
                continue
            out.append(row("PSI-101", "SAME-R", name, test_id=f"SAME-R {r['SAME Test #']}", date=r.get("Date"),
                           fuel=r.get("Sample Type"), fuel_phase="solid", sample=r.get("Description"),
                           flow_cm_s=num(r.get("Inlet velocity (cm/s)")), ignited="no",
                           outcome="heated to produce smoke (no flame)",
                           measurements=meas(("Rt/R0", num(r.get("Rt/R0")), ""), ("duration", num(r.get("Duration (sec)")), "s"),
                                             ("net aging time", num(r.get("Net aging time (sec)")), "s"))))
    for name, rows in read("PSI-102"):
        for r in rows:
            if not r.get("Sample #"):
                continue
            out.append(row("PSI-102", "SAME", name, test_id=f"SAME sample {r['Sample #']}", fuel=r.get("Sample Material"),
                           fuel_phase="solid", flow_cm_s=num(r.get("Air Flow (cm/s)")), ignited="no",
                           outcome="heated to produce smoke (no flame)",
                           measurements=meas(("weight loss rate", num(r.get("Weight loss rate (mg/min)")), "mg/min"),
                                             ("aging duration", num(r.get("Aging Duration (minutes)")), "min"))))
    return out


CONVERTERS = [flame_design, cfi_g, flex, cfi, spice, bass, saffire, same]
# How an extracted (Claude) test id maps onto the table's id, per investigation.
_ID = {
    "PSI-10": lambda s: re.sub(r"\W", "", s).upper().replace("I", "1") if re.match(r"\d{5}", s) else None,
    "PSI-159": lambda s: re.sub(r"\W", "", s).upper(),
    "PSI-69": lambda s: (lambda m: f"FLEX-{int(m.group(1)):03d}" if m else None)(re.match(r"FLEX\W*0*(\d+)$", s, re.I)),
    "PSI-39": lambda s: (lambda m: f"FLEX-{int(m.group(1))}" if m else None)(re.match(r"FLEX\W*0*(\d+)$", s, re.I)),
}


def table_rows() -> list[dict]:
    rows = []
    for conv in CONVERTERS:
        rows += conv()
    return rows


# Claude-extracted rows known to be wrong and dropped: (investigation, source file, why).
DROP_EXTRACTED = [
    ("PSI-100", "SAFFIRE_45_I_Conv_of_Env_Sys_paper.pdf",
     "99 rows read from a 1-g ground-test matrix (silicone samples at 60/75/90 degree angles) in a paper filed "
     "under several Saffire records; they are not Saffire-III flight samples (Saffire-III burned 2 samples)"),
]


def enrich_from_preprocessed(rows: list[dict]) -> None:
    """Fill Flame Design outcomes (NASA's table has none) from data_preprocessed/psi-10.csv, which the team
    derived from raw sensor data; flag CFI-G rows where the table and the raw data disagree."""
    pre_dir = config.ROOT / "data_preprocessed"
    pre = {}
    for acc, f in (("PSI-10", "psi-10.csv"), ("PSI-159", "psi-159.csv")):
        if (pre_dir / f).exists():
            for r in csv.DictReader(open(pre_dir / f, encoding="utf-8-sig")):
                pre[(acc, (r.get("test_id") or "").strip())] = {k.strip(): (v or "").strip() for k, v in r.items() if k}
    for o in rows:
        p = pre.get((o["investigation"], o["test_id"])) if o.get("source_kind") == "psi_table" else None
        if not p:
            continue
        if o["investigation"] == "PSI-10" and p.get("ignited_raw"):
            dur, end = num(p.get("flame_duration_s")), p.get("end_type_raw")
            how = {"SE": "self-extinguished", "FT": "burned until the flow was cut"}.get(end)
            derived = ("no sustained flame" if p["ignited_raw"] == "no sustained flame"
                       else "brief flame or igniter only" if p["ignited_raw"].startswith("brief")
                       else (how or "burned") + (f" after {dur:g} s" if dur else ""))
            if o.get("outcome") and o["outcome"] != derived:
                o["notes"] = (o.get("notes") or "") + f" Scanned sheet outcome (Claude-read): {o['outcome']}."
            o["outcome"] = derived + " (from raw sensor data)"
            o["ignited"] = {"yes": "yes", "no sustained flame": "no"}.get(p["ignited_raw"], "brief")
            o["measurements"] = (o.get("measurements") or []) + meas(
                ("flame duration (raw data)", dur, "s"), ("peak burner T (raw data)", num(p.get("burner_T_peak_C")), "°C"),
                ("reactant flow at flame-out (measured)", num(p.get("m_reactant_at_out_mg_s")), "mg/s"))
            o["notes"] = ((o.get("notes") or "") + " Outcome, flame duration and measured flows: team analysis of the raw "
                          "per-test sensor files (data_preprocessed/psi-10.csv).").strip()
        if p.get("table_vs_raw"):
            o["notes"] = ((o.get("notes") or "") + f" Table vs raw data: {p['table_vs_raw']}.").strip()


def merge(extracted: list[dict]) -> list[dict]:
    """extracted (Claude + BASS-II gold) rows + official table rows -> one list, one row per test."""
    official = table_rows()
    enrich_from_preprocessed(official)
    by_key = {(r["investigation"], re.sub(r"\W", "", r["test_id"]).upper()): r for r in official}
    drop = {(acc, f) for acc, f, _ in DROP_EXTRACTED}
    extracted = [e for e in extracted if (e["investigation"], e.get("source_file")) not in drop]
    kept = []
    for e in extracted:
        norm = _ID.get(e["investigation"])
        tid = norm(str(e["test_id"])) if norm else None
        o = by_key.get((e["investigation"], re.sub(r"\W", "", tid).upper())) if tid else None
        if o is None:
            kept.append(e)
            continue
        # same test in both: keep the table's numbers, carry the scan's outcome and notes as labelled extras
        if e.get("outcome") and not o.get("outcome"):
            o["outcome"] = e["outcome"]
        if e.get("ignited") not in (None, "unknown") and o.get("ignited") in (None, "unknown"):
            o["ignited"] = e["ignited"]
        extra = (e.get("notes") or "").strip()
        if extra:
            o["notes"] = ((o.get("notes") or "") + f" From the scanned test sheet (Claude-read, p.{e.get('source_page')}): {extra}").strip()
        o["measurements"] = (o.get("measurements") or []) + [
            {**m, "name": f"{m['name']} (scanned sheet)"} for m in (e.get("measurements") or [])
            if not str(m.get("name", "")).endswith("(scanned sheet)")]
        o.setdefault("scan_source", f"{e.get('source_file')} p.{e.get('source_page')}")
    return kept + official


if __name__ == "__main__":
    from collections import Counter
    rows = table_rows()
    for (acc, acro), n in sorted(Counter((r["investigation"], r["acronym"]) for r in rows).items(),
                                 key=lambda kv: int(kv[0][0].split("-")[1])):
        sub = [r for r in rows if r["investigation"] == acc]
        has = lambda k: sum(r[k] is not None for r in sub)  # noqa: E731
        print(f"{acc:8} {acro:18} {n:4} tests · O2 {has('o2_pct'):4} · p {has('pressure_kpa'):4} · flow {has('flow_cm_s'):4} · outcome {has('outcome'):4}")
    print(f"{len(rows)} official per-test rows")
    ext = [json.loads(l) for l in open(config.DATA / "extract/all_tests.jsonl")]
    merged = merge(ext)
    print(f"merged with {len(ext)} extracted rows -> {len(merged)} rows "
          f"({sum(1 for r in merged if r['source_kind'] == 'psi_table')} official, "
          f"{sum(1 for r in merged if r['source_kind'] != 'psi_table' and not r.get('verified'))} Claude-extracted kept)")
