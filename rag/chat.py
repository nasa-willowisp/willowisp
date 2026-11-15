"""Answer loop with tools: retrieved excerpts + the per-test database (rag.testdb, rag.exptables).

Claude can call (TOOLS below)
  find_relevant_experiments   which investigations tested near a described condition
  describe / query_experiment_table   one experiment's own detail table
  show_conditions_chart       tests of one experiment in 2 or 3 axes + the asked-about condition (drawn by the server)
  query_all_tests, show_conditions_map   every investigation in the shared schema
  query_tests, show_flammability_map, show_o2_limits   BASS-II's hand-verified matrix
Charts are drawn from the database; Claude never supplies plotted numbers.

stream_with_tools() yields (event, data) tuples: ("delta", text), ("chart", spec), ("tests", [...]).
"""
import json
import sys
import math
import re

import anthropic

from . import config, exptables, geometry, goal_a, testdb, tower
from .answer import HIGHLIGHT, SYSTEM as BASE_SYSTEM, format_context
from .retrieve import Hit

SYSTEM = BASE_SYSTEM + """

You also have a database of individual flight tests with their exact conditions and outcomes. It covers 14 investigations (described below). The most detailed part is BASS-II (126 tests: PMMA sheets, slabs, rods, spherical sections, SIBAL cotton/fiberglass fabric, Nomex, a wax candle), transcribed from Appendix A of the BASS-II Summary Report and checked by hand; query_tests, show_flammability_map and show_o2_limits work on BASS-II only. When a question involves BASS-II's materials or solid-fuel test conditions, oxygen concentration, air flow, flammability or extinction limits, or comparing materials, call query_tests to read the relevant records, and call show_flammability_map (or show_o2_limits) so the reader sees the data as a chart. Charts are drawn by the server straight from the database. Pick filters that match the question; for a question about one O2 level, pass highlight_o2 and an O2 window around it rather than a single value.

When you use database records, name the tests by ID (for example "BASS-II P12") so the reader can open them, and say that the records come from BASS-II's test matrices. Outcomes are short labels made from the crew notes; fan potentiometer ("pot") settings are not air speeds in cm/s, and pot 0.4 or lower corresponds to roughly 1 cm/s or less. For investigations other than BASS-II, use query_all_tests: per-test records for every PSI combustion investigation (ACME burners, FLEX / CFI droplets, Saffire, SPICE, SAME and others). Each record says where it came from:
- source_kind "psi_table": NASA's official PSI experimental table for that investigation (ACME Flame Design and CFI-G, FLEX, CFI, SPICE, BASS, Saffire, SAME, SAME-R). These are the authoritative per-test values; say they come from the PSI experimental table. Notes may add details Claude read from a scanned test sheet; those parts are labelled and unverified.
- verified BASS-II rows: hand-checked against the BASS-II Summary Report.
- anything else: extracted automatically by Claude from scanned sheets or report tables, unverified. Say so when you rely on them, mention low-confidence rows as uncertain, and prefer the excerpts when they disagree.
For ACME inverse flames (Flame Design and CFI-G), o2_pct is the oxygen in the stream flowing out of the burner, not the chamber atmosphere; never present it as a habitat or cabin atmosphere. "Tad" and "Zst" are computed values, not measurements. show_conditions_map draws those tests as O2 vs pressure, with the ISS cabin and the lunar/Mars exploration atmosphere marked.

Every experiment also has its own detail table with all of its native columns (describe_experiment_table, query_experiment_table). For ACME Flame Design (PSI-10) and CFI-G (PSI-159) these include results the team derived from the raw sensor files (flame duration, ignition, self-extinguished vs flow-terminated, burner temperature, measured flows), NASA's Chamber Calculator, and cool-flame measurements from Kim et al. 2023; say which of these a value comes from. In those two tables X_ambient is the chamber O2 for Normal flames but the chamber fuel for Inverse flames, and X_burner is fuel for Normal but O2 for Inverse: when a question is about an atmosphere's oxygen, filter flame_type = Normal and use x_ambient_before (CFI-G) or x_ambient_init (Flame Design). When the user asks about a specific condition (for example a habitat or rover atmosphere, a pressure, an O2 level or a flow) and what was tested near it, call show_conditions_chart with the condition as query_point. Choose the axes for readability: use the two quantities the question is really about for a flat 2D chart (for an atmosphere, chamber O2 and pressure); add a third axis only when the question gives a third quantity that matters (for example a leak or flow rate) or the outcome clearly depends on it, converted to the column units (psi to bar: x 0.06895; % to mole fraction: / 100). Color by outcome_raw when the table has it.

Finding the data for the reader. Readers usually do not know which experiment tested what; they describe a situation (a lunar habitat or rover atmosphere, a gas leak, a burning material, a smoke source) and expect you to find the evidence. Whenever a question describes a condition, fuel or material without naming an investigation, call find_relevant_experiments first, with everything the question fixes converted to its units (O2 as vol %, pressure in kPa: psi x 6.895, 1 atm = 101.3 kPa; fuel name; fuel phase: a gas leak is gas, fabrics and plastics are solid, droplets and liquid fuels are liquid). Pick the experiment whose tests lie closest to the condition with the same fuel or fuel phase; if several cover different parts (one has the fuel, another the pressure), use both. Then call show_conditions_chart on the best one (it needs has_detail_table_for_3d) and query_experiment_table on the others as needed. Early in the answer, in one sentence, tell the reader which experiment the evidence comes from and why, introducing it in plain words because they may never have heard of it. Quote its oxygen range from atmosphere_o2_pct_range (for ACME, the up-to-85% O2 of inverse flames is a burner stream, never an atmosphere). For example: "The closest data come from ACME CFI-G, an ISS experiment (2021) that burned propane, ethane and butane on a small spherical burner at 18-40% O2 and 0.5-3 bar." If no experiment comes close, name the one that comes closest and say how far off it is, still leading with what it shows.

How to answer a condition question. The asked-about condition is almost never tested exactly; the reader knows that, so never open with it, and never say the excerpts or the data "don't answer" the question. The purpose is to show what was tested around the condition so the reader can judge what would likely happen. Write the answer in this order:
1. Open with what the surrounding tests indicate, as a data-based expectation, for example: "The tests around this condition mostly self-extinguished within 25-45 s; at lower pressure, some burned until the flow was cut." Use the neighborhood outcome counts and name the trend across the axes (what changes as O2, pressure or flow moves toward the asked-about value).
2. Say where the condition sits on each axis using neighborhood.per_axis: between tested values (interpolation, e.g. 0.70 bar lies between tests at 0.51 and 0.94 bar) or outside them (extrapolation), since that tells the reader how much weight the expectation carries.
3. Give the nearest tests as a compact table: test, the axis values, outcome, burn time.
4. End with a single sentence (not a list) on what the expectation rests on and what would change it, for example "This rests on ethane and butane at 0.51 bar; propane at 0.70 bar was not run." No caveats section.
Keep the expectation grounded in the tests you cite; present it as what the neighbouring data suggest, not as a measured result. Write O2 and fuel mole fractions as percentages in the text and table (0.332 -> 33.2%), and pressures in bar with psi in brackets where the question used psi. If you filtered to one fuel or flame type, also check (with query_experiment_table) whether other fuels in the same experiment were tested closer to the asked-about pressure and O2, and mention them: they are often the only data near reduced-pressure, elevated-O2 conditions."""

EVIDENCE_GUIDE = """

Evidence map across experiments. Questions about a condition are rarely settled by one experiment: gas flames, burning droplets and solid samples each show a different side of it. After you have read the test records you need, call show_evidence_map once. It is an extra chart: still call show_conditions_chart for the single closest experiment exactly as described above, then show_evidence_map to put the tests you rely on from EVERY investigation that bears on the question on one oxygen-pressure map, with the asked-about condition marked. Use it whenever tests from two or more investigations are relevant; gather them generously with one selector per investigation (a window of oxygen and pressure around the condition, or the specific test ids you cite), and give each selector a few words saying why those tests matter. The server looks the tests up; you never supply their numbers. In the answer, refer to the map in one sentence and say what the experiments agree and disagree on."""

PATH_GUIDE = """

Answer path. Always call show_answer_path once, as your last tool call before writing, for every answer that uses PSI material (test records or document excerpts, including answers written from the starting excerpts alone with no other tool call). The reader's first screen is built from it, so do not skip it. When no investigation tested exactly what was asked, still call it with the closest ones: mark them "supporting" or "context", and let each takeaway say how it differs from the question ("nearest tests are at 21% O2, not 34%"); the bottom line then says plainly what is and is not known. Never present a loosely related study as direct evidence. Skip the call only for a question you answer purely from general knowledge, with no excerpt cited. List each investigation you actually use (at most six), most important first, with:
- role: "direct" (tested the asked-about thing or close to it), "supporting" (a related fuel, geometry or condition that bears on it) or "context" (background that frames it);
- takeaway: at most 20 plain words saying what that investigation shows FOR THIS QUESTION, a finding with a number when you have one ("7 of 8 nearest propane flames went out within a minute"), never a description of the experiment;
- tests: the test ids you rely on from it, when you used test records; cites: the excerpt numbers you use from it.
Also give bottom_line: the answer in one sentence of at most 28 words. The reader sees a diagram above your answer: their question, the experiments it draws on, and the bottom line. Aim to draw on every investigation that genuinely bears on the question, across fuel types, not only the closest one. Then write the answer as usual; do not describe the diagram."""

PATH_TOOL = {
    "name": "show_answer_path",
    "description": "Show the reader how the answer is built: their question, the PSI investigations it draws on (each with a one-line "
                   "takeaway for this question) and the bottom line, as a left-to-right diagram on the team's map of all 24 studies. "
                   "Links between the investigations (data reuse, series, same phenomenon) are added by the server.",
    "input_schema": {"type": "object", "additionalProperties": False, "required": ["bottom_line", "studies"], "properties": {
        "bottom_line": {"type": "string", "description": "The answer in one sentence, at most 28 words"},
        "asked": {"type": "object", "additionalProperties": False, "description": "The condition asked about, in whatever the question fixes (O2 vol %, pressure in kPa); it is marked with a red X on the graph. Leave out what the question does not give: missing values default to the lunar-base atmosphere (34% O2, 70.3 kPa)",
                  "properties": {"o2_pct": {"type": ["number", "null"]}, "pressure_kpa": {"type": ["number", "null"]}, "label": {"type": "string"}}},
        "studies": {"type": "array", "minItems": 1, "maxItems": 6, "items": {"type": "object", "additionalProperties": False,
            "required": ["investigation", "role", "takeaway"], "properties": {
                "investigation": {"type": "string", "description": "Accession or acronym, e.g. 'PSI-159', 'BASS-II', 'FLEX'"},
                "role": {"type": "string", "enum": ["direct", "supporting", "context"]},
                "takeaway": {"type": "string", "description": "At most 20 words: what this investigation shows for this question"},
                "tests": {"type": "array", "items": {"type": "string"}, "description": "Test ids relied on, if any"},
                "cites": {"type": "array", "items": {"type": "integer"}, "description": "Excerpt numbers used from this investigation"}}}}}}}

EVIDENCE_TOOL = {
    "name": "show_evidence_map",
    "description": "Show the reader ONE map with tests gathered from several investigations: oxygen % against pressure, every test "
                   "coloured by a common outcome (kept burning / went out / never lit) and shaped by fuel phase, with the asked-about "
                   "condition marked. Give selectors; the server finds the matching tests in the database. Tests whose pressure was "
                   "not recorded are drawn on a separate strip. ACME inverse-flame tests are left out (their O2 is a burner stream).",
    "input_schema": {"type": "object", "additionalProperties": False, "required": ["title", "selectors"], "properties": {
        "title": {"type": "string"},
        "asked": {"type": "object", "additionalProperties": False, "properties": {
            "o2_pct": {"type": ["number", "null"]}, "pressure_kpa": {"type": ["number", "null"]}, "label": {"type": "string"}}},
        "selectors": {"type": "array", "maxItems": 10, "items": {"type": "object", "additionalProperties": False, "required": ["investigation"], "properties": {
            "investigation": {"type": "string", "description": "Acronym or accession, e.g. 'ACME CFI-G', 'BASS-II', 'FLEX', 'PSI-98'"},
            "test_ids": {"type": "array", "items": {"type": "string"}, "description": "Specific tests; omit to use the filters"},
            "fuel_contains": {"type": "string"}, "o2_min": {"type": "number"}, "o2_max": {"type": "number"},
            "pressure_min_kpa": {"type": "number"}, "pressure_max_kpa": {"type": "number"},
            "why": {"type": "string", "description": "A few words: what these tests show for the question"}}}}}}}

_BURNED = re.compile(r"shut.?off|flow terminated|until the flow was cut|flow off|time out|completion|burned out|no extinction|through test duration|sustained")
_OUT = re.compile(r"extinguish|extinction|self-ext|blew|blowoff|quench|went out")
_NONE = re.compile(r"no ignition|no flame|flash|no sustained|no apparent|abort|igniter only")


def common_outcome(r: dict) -> str:
    """One vocabulary across investigations: burned (kept burning until fuel, flow or the test ended), out (went out
    or was blown out while it could have gone on), none (never held a flame), other (lit, ending not recorded)."""
    text = (r.get("outcome") or "").lower()
    if r.get("ignited") in ("no", "brief") or _NONE.search(text):
        return "none"
    if _BURNED.search(text) and "blew" not in text:
        return "burned"
    if _OUT.search(text):
        return "out"
    return "other"


def evidence_map(con, args: dict, cap: int = 70):
    asked = args.get("asked") if isinstance(args.get("asked"), dict) else {}
    pts, groups, skipped_inverse, seen = [], [], 0, set()
    for sel in (args.get("selectors") or [])[:10]:
        if not isinstance(sel, dict):
            continue
        rows = _all_rows(con, {k: sel.get(k) for k in ("investigation", "fuel_contains", "o2_min", "o2_max", "pressure_min_kpa", "pressure_max_kpa")})
        ids = {re.sub(r"\W", "", str(i)).upper() for i in sel.get("test_ids") or []}
        if ids:
            rows = [r for r in _all_rows(con, {"investigation": sel.get("investigation")}) if re.sub(r"\W", "", str(r["test_id"])).upper() in ids]
        kept = []
        for r in rows:
            if "burner (oxidizer) stream" in (r.get("notes") or ""):
                skipped_inverse += 1; continue
            key = (r["investigation"], r["test_id"])
            if r["o2_pct"] is None or key in seen:
                continue
            seen.add(key); kept.append(r)
        kept = kept[:cap]
        for r in kept:
            pts.append({"inv": r["investigation"], "acronym": r["acronym"], "test": r["test_id"], "fuel": r["fuel"], "phase": r["fuel_phase"] or "unknown",
                        "o2": r["o2_pct"], "p": r["pressure_kpa"], "out": common_outcome(r), "outcome": r["outcome"] or "", "verified": bool(r["verified"]),
                        "path": r["source_path"], "page": r["source_page"]})
        if kept:
            tally = {}
            for r in kept:
                tally[common_outcome(r)] = tally.get(common_outcome(r), 0) + 1
            groups.append({"investigation": kept[0]["investigation"], "acronym": kept[0]["acronym"], "tests": len(kept),
                           "fuel_phases": sorted({r["fuel_phase"] for r in kept if r["fuel_phase"]}), "outcomes": tally,
                           "without_pressure": sum(1 for r in kept if not r["pressure_kpa"]), "why": str(sel.get("why") or "")[:120]})
        else:
            groups.append({"investigation": str(sel.get("investigation")), "tests": 0, "note": "no test with a recorded O2 matched this selector"})
    num = lambda v: float(v) if isinstance(v, (int, float)) else None   # noqa: E731
    spec = {"type": "evidence_map", "title": str(args.get("title") or "")[:120], "points": pts, "groups": [g for g in groups if g["tests"]],
            "asked": {"o2": num(asked.get("o2_pct")), "p": num(asked.get("pressure_kpa")), "label": str(asked.get("label") or "Your question")[:80]}}
    result = {"plotted_tests": len(pts), "investigations": groups, "inverse_flame_tests_left_out": skipped_inverse,
              "outcome_key": {"burned": "kept burning until the fuel, flow or test ended", "out": "went out or was blown out", "none": "never held a flame",
                              "other": "lit, ending not recorded"},
              "note": "The reader now sees this map beside your answer. Different fuels and geometries share the map but not the physics: compare, do not pool."}
    return result, spec


def catalog() -> str:
    """One line per investigation (from data/summaries.json, rag.summarize), so the model can choose where to search."""
    f = config.DATA / "summaries.json"
    if not f.exists():
        return ""
    lines = []
    invs = json.loads(f.read_text())["investigations"]
    for acc in sorted(invs, key=lambda a: int(a.split("-")[1])):
        v = invs[acc]
        cov = v.get("coverage") or {}
        bits = [", ".join(cov.get("fuel") or []) and "fuel: " + ", ".join(cov["fuel"]),
                v.get("o2_min_pct") not in (None, "") and f"O2 {v['o2_min_pct']}-{v['o2_max_pct']}%",
                ", ".join(cov.get("topic") or [])[:90]]
        lines.append(f"- {acc} {v.get('acronym') or ''}: {v.get('one_liner', '').strip()} ({'; '.join(b for b in bits if b)})")
    return "\n".join(lines)


GEOMETRY_GUIDE = """

Placing a fire extinguisher. When the question asks where a fire extinguisher, suppression nozzle or extinguishing-gas outlet should go in a spacecraft cabin, call read_geometry first: it returns the cabin our simulation team modelled (the Mir Kvant-1 module during the 1997 oxygen-candle fire), with every part's position in metres, the fire, and the fan. Then read the PSI documents for what decides whether a flame goes out in microgravity (search_documents when the starting excerpts are not enough): the direction of the gas relative to the flame (co-flow, counterflow, opposed, concurrent), the flow speed, the oxygen limit, the agent. Answer with 4 to 6 candidate positions in one table: a short name, x, y, z in metres in the scene's frame, the direction it blows, and the reason, cited to the excerpts. Every position must be in the free cabin air or on a face of a part, never inside equipment or outside the hull. Spread the candidates: some close to the fire and some for the whole cabin, on different surfaces and blowing in different directions. State once that these are candidates reasoned from the geometry and the papers, and that none has been simulated."""

GEOMETRY_TOOL = {
    "name": "read_geometry",
    "description": "Read the 3D scene of the spacecraft cabin (Mir Kvant-1, 1997 oxygen-candle fire): the coordinate frame, the bounding box of "
                   "every part in metres and where the fire and the cabin fan are. "
                   "Use it before proposing where to place anything in the cabin.",
    "input_schema": {"type": "object", "additionalProperties": False, "properties": {}}}

SEARCH_GUIDE = """

Searching the documents yourself. The excerpts you start with come from one automatic search across all 24 investigations, so they can miss the point or come from an experiment that only sounds similar. You can search again with search_documents: write a focused query in the documents' own vocabulary and, when you know which investigation should hold the answer, restrict it to that investigation (use the catalog below to choose). Search when the starting excerpts do not contain what the question needs, when they are from the wrong experiment, or when the question names or implies a specific investigation. One or two searches are usually enough; do not search for things the starting excerpts already answer. New excerpts continue the numbering; cite them like the others.

Catalog of the investigations (summaries written earlier from their documents; use them to decide where to look, not as a source to cite):
"""

SEARCH_TOOL = {
    "name": "search_documents",
    "description": "Search the PSI documents (papers, reports, requirements, data guides, test sheets, NASA tables) again with your "
                   "own query, optionally inside one investigation. Returns new numbered excerpts to read and cite.",
    "input_schema": {"type": "object", "additionalProperties": False, "required": ["query"], "properties": {
        "query": {"type": "string", "description": "What to look for, in the documents' vocabulary, e.g. 'radiative extinction of spherical diffusion flames'"},
        "investigation": {"type": "string", "description": "Optional accession to search within, e.g. 'PSI-159'"}}}}

FILTER_PROPS = {
    "sample_group": {"type": "string", "description": "Sample class",
                     "enum": ["Thin PMMA sheet (<1 mm)", "Thick PMMA slab (1-5 mm)", "PMMA rod", "PMMA spherical section",
                              "Cotton/fiberglass fabric (SIBAL)", "Nomex fabric", "Wax candle"]},
    "flow_direction": {"type": "string", "enum": ["opposed", "concurrent", "stagnation"],
                       "description": "Air flow relative to flame spread"},
    "o2_min": {"type": "number", "description": "Minimum calibrated initial O2, vol %"},
    "o2_max": {"type": "number", "description": "Maximum calibrated initial O2, vol %"},
    "ignition": {"type": "string", "enum": ["sustained", "brief", "none", "unknown"]},
    "end_state": {"type": "string", "enum": ["extinguished", "blowoff", "flow_off", "burned_out",
                                             "no_extinction_reported", "no_flame", "unknown"]},
}
FILTERS_SCHEMA = {"type": "object", "properties": FILTER_PROPS, "additionalProperties": False}

TOOLS = [
    {"name": "query_tests",
     "description": "Return per-test records (sample, flow direction, O2 before/after, air speeds visited, ignition, "
                    "how the flame ended and at what flow, crew notes, source page) matching the filters. "
                    "Omit a filter to include everything. At most 80 records.",
     "input_schema": {"type": "object", "properties": {"filters": FILTERS_SCHEMA}, "additionalProperties": False}},
    {"name": "query_all_tests",
     "description": "Per-test records for ANY PSI combustion investigation (not only BASS-II): test id, fuel, fuel phase, "
                    "O2 %, pressure kPa, flow, initial droplet size, ignition, outcome, key measurements, notes, confidence, "
                    "source. Official PSI experimental-table rows (source_kind 'psi_table') and hand-verified BASS-II "
                    "rows are verified; the rest are Claude-extracted from scans and unverified. At most 80 records.",
     "input_schema": {"type": "object", "additionalProperties": False, "properties": {
         "investigation": {"type": "string", "description": "Acronym or accession, e.g. 'FLEX', 'ACME CFI-G', 'PSI-98'"},
         "fuel_contains": {"type": "string", "description": "Case-insensitive substring of the fuel, e.g. 'heptane', 'PMMA'"},
         "fuel_phase": {"type": "string", "enum": ["solid", "liquid", "gas"]},
         "o2_min": {"type": "number"}, "o2_max": {"type": "number"},
         "pressure_min_kpa": {"type": "number"}, "pressure_max_kpa": {"type": "number"}}}},
    {"name": "show_conditions_map",
     "description": "Show the reader a chart of tested conditions (O2 % vs pressure, log scale) for all investigations or the "
                    "filtered set, coloured by fuel phase, with the ISS cabin and exploration atmosphere marked.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["title"], "properties": {
         "title": {"type": "string"},
         "investigation": {"type": "string"}, "fuel_contains": {"type": "string"},
         "fuel_phase": {"type": "string", "enum": ["solid", "liquid", "gas"]}}}},
    {"name": "show_flammability_map",
     "description": "Show the reader a scatter chart of O2 concentration vs air speed, one point per (test, air speed), "
                    "colored by what the flame did (sustained / went out / blown out / no sustained flame). "
                    "Data comes from the database, filtered as given.",
     "input_schema": {"type": "object", "properties": {
         "title": {"type": "string", "description": "Short chart title"},
         "filters": FILTERS_SCHEMA,
         "highlight_o2": {"type": "number", "description": "Draw a reference line at this O2 %"},
     }, "required": ["title"], "additionalProperties": False}},
    {"name": "show_o2_limits",
     "description": "Show the reader a chart comparing sample types: lowest O2 at which each sustained a flame and "
                    "highest O2 at which it failed to, from the database.",
     "input_schema": {"type": "object", "properties": {
         "title": {"type": "string"}, "filters": FILTERS_SCHEMA,
         "highlight_o2": {"type": "number"},
     }, "required": ["title"], "additionalProperties": False}},
    {"name": "find_relevant_experiments",
     "description": "Find which PSI investigations tested conditions near the one the user describes, when the user does not "
                    "name an experiment. Give whatever the question fixes: chamber/atmosphere O2 %, pressure in kPa "
                    "(psi x 6.895; 1 atm = 101.3 kPa), a fuel name fragment, fuel phase, air flow. Returns every investigation "
                    "ranked by how many of its tests lie near that condition, with its fuels, O2 and pressure ranges, the "
                    "nearest test and whether it has a detail table for a 3D chart. ACME inverse-flame rows are left out of "
                    "the O2 match because their O2 is the burner stream, not an atmosphere.",
     "input_schema": {"type": "object", "additionalProperties": False, "properties": {
         "o2_pct": {"type": "number", "description": "Atmosphere O2, vol %"},
         "pressure_kpa": {"type": "number"},
         "fuel_contains": {"type": "string", "description": "e.g. 'propane', 'PMMA', 'heptane', 'cotton'"},
         "fuel_phase": {"type": "string", "enum": ["solid", "liquid", "gas"]},
         "flow_cm_s": {"type": "number"}}}},
    {"name": "describe_experiment_table",
     "description": "List the columns of one experiment's own detail table (every column NASA's experimental table has, "
                    "and for ACME Flame Design PSI-10 / CFI-G PSI-159 also values the team derived from raw sensor data, "
                    "NASA's Chamber Calculator and the Kim et al. 2023 paper): SQL column name, original header, type, "
                    "numeric range or common values, and meaning. Call this before query_experiment_table or "
                    "show_conditions_3d to pick columns.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["investigation"], "properties": {
         "investigation": {"type": "string", "description": "Accession or acronym, e.g. 'PSI-159' or 'CFI-G'"}}}},
    {"name": "query_experiment_table",
     "description": "Read rows of one experiment's detail table: chosen columns, optional filters, ordering. "
                    "Each row carries all_tests_id, the test id used elsewhere. At most 150 rows.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["investigation", "columns"], "properties": {
         "investigation": {"type": "string"},
         "columns": {"type": "array", "items": {"type": "string"}, "description": "SQL column names from describe_experiment_table"},
         "filters": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["column", "op"], "properties": {
             "column": {"type": "string"},
             "op": {"type": "string", "enum": ["=", "!=", "<", "<=", ">", ">=", "contains", "is_null", "not_null"]},
             "value": {"type": ["string", "number"]}}}},
         "order_by": {"type": "string"}, "descending": {"type": "boolean"},
         "limit": {"type": "integer"}}}},
    {"name": "show_conditions_chart",
     "description": "Show the reader an interactive chart of what one experiment actually tested: one dot per test at its "
                    "conditions, colored by an outcome column, with a distinct marker at the condition the user is asking "
                    "about (query_point) and the surrounding tests ringed. Give x and y for a flat 2D chart; add z only when a "
                    "third quantity really matters to the question, which makes it a rotatable 3D chart (flat views of each "
                    "pair are shown with it). 2D is easier to read, so prefer it when two quantities tell the story. Axes "
                    "must be numeric columns from describe_experiment_table; give query_point in the same units as the "
                    "columns (e.g. a mole fraction 0.30, not 30 %); leave a coordinate null if the question doesn't fix "
                    "it (it is drawn as a line). Data comes from the database; you only supply the asked-about point. "
                    "The result lists the surrounding tests with all their columns.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["investigation", "title", "x", "y"], "properties": {
         "investigation": {"type": "string"},
         "title": {"type": "string"},
         "x": {"type": "string"}, "y": {"type": "string"},
         "z": {"type": ["string", "null"], "description": "Optional third axis; omit or null for a 2D chart"},
         "color_by": {"type": "string", "description": "Column whose values color the dots, e.g. an outcome column"},
         "filters": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["column", "op"], "properties": {
             "column": {"type": "string"},
             "op": {"type": "string", "enum": ["=", "!=", "<", "<=", ">", ">=", "contains", "is_null", "not_null"]},
             "value": {"type": ["string", "number"]}}}},
         "query_point": {"type": "object", "additionalProperties": False, "properties": {
             "x": {"type": ["number", "null"]}, "y": {"type": ["number", "null"]}, "z": {"type": ["number", "null"]}}},
         "query_label": {"type": "string", "description": "Short label for the asked-about point, e.g. 'Lunar rover: 30% O2, 10.2 psi'"}}}},
]


def _clean_filters(f) -> dict:
    if not isinstance(f, dict):
        return {}
    out = {}
    for k, v in f.items():
        spec = FILTER_PROPS.get(k)
        if spec is None or v is None:
            continue
        if spec["type"] == "number" and isinstance(v, (int, float)):
            out[k] = float(v)
        elif spec["type"] == "string" and isinstance(v, str) and v in spec.get("enum", [v]):
            out[k] = v
    return out


def _test_ref(t: dict) -> dict:
    return {"id": t["id"], "test": t["test"], "acronym": t["acronym"], "sample": t["sample_label"],
            "path": t["doc_path"], "page": t["pdf_page"], "report_page": t["report_page"]}


def find_relevant_experiments(con, args: dict) -> dict:
    """Rank investigations by how many of their tests lie near the described condition (all_tests units)."""
    o2, p, flow = (args.get(k) if isinstance(args.get(k), (int, float)) else None for k in ("o2_pct", "pressure_kpa", "flow_cm_s"))
    fuel = str(args.get("fuel_contains") or "").lower().strip()
    phase = args.get("fuel_phase") if args.get("fuel_phase") in ("solid", "liquid", "gas") else None
    detail = {r["investigation"] for r in exptables.list_tables(con)}
    groups: dict[str, list] = {}
    for r in testdb.query_all_tests(con):
        groups.setdefault(r["investigation"], []).append(r)

    def near(r):
        """Distance in rough 'tested-step' units: 5 O2 points, a factor of 1.5 in pressure, a factor of 2 in flow."""
        inverse = "burner (oxidizer) stream" in (r.get("notes") or "")
        d, used = 0.0, 0
        if o2 is not None:
            if r["o2_pct"] is None or inverse:
                return None
            d += ((r["o2_pct"] - o2) / 5) ** 2; used += 1
        if p is not None:
            if not r["pressure_kpa"]:
                return None
            d += (math.log(r["pressure_kpa"] / p) / math.log(1.5)) ** 2; used += 1
        if flow is not None:
            if not r["flow_cm_s"]:
                return None
            d += (math.log(max(r["flow_cm_s"], 0.1) / flow) / math.log(2)) ** 2; used += 1
        return math.sqrt(d) if used else None

    out = []
    for inv, all_rows in groups.items():
        # Where official / verified rows exist, ranges and distances use only those: Claude's scan readings can be
        # garbled (e.g. an inverse-flame burner O2 of 85% read as an atmosphere). Others fall back to every row.
        rows = [r for r in all_rows if r["verified"]] or all_rows
        fuels = {}
        for r in rows:
            fuels[r["fuel"] or "?"] = fuels.get(r["fuel"] or "?", 0) + 1
        fuel_hits = [r for r in rows if fuel and fuel in f"{r['fuel'] or ''} {r['sample'] or ''}".lower()]
        phase_ok = not phase or any(r["fuel_phase"] == phase for r in rows)
        scored = [(near(r), r) for r in rows]
        # nearest first; among near-equal distances prefer official / verified rows over Claude-read scans
        scored = sorted([x for x in scored if x[0] is not None], key=lambda x: (round(x[0], 1), not x[1]["verified"]))
        n_near = sum(1 for dist, _ in scored if dist <= 1.5)
        best = scored[0] if scored else None
        o2s = [r["o2_pct"] for r in rows if r["o2_pct"] is not None and "burner (oxidizer) stream" not in (r.get("notes") or "")]
        ps = [r["pressure_kpa"] for r in rows if r["pressure_kpa"]]
        out.append({
            "investigation": inv, "acronym": rows[0]["acronym"], "tests": len(all_rows),
            "ranges_from": "official/verified rows" if rows is not all_rows else "all rows (Claude-extracted)",
            "fuel_phases": sorted({r["fuel_phase"] for r in rows if r["fuel_phase"]}),
            "top_fuels": [f for f, _ in sorted(fuels.items(), key=lambda kv: -kv[1])[:6]],
            "tests_matching_fuel": len(fuel_hits) if fuel else None,
            "atmosphere_o2_pct_range": [min(o2s), max(o2s)] if o2s else None,
            "pressure_kpa_range": [min(ps), max(ps)] if ps else None,
            "tests_near_condition": n_near,
            "nearest_test": None if not best else {"test": best[1]["test_id"], "fuel": best[1]["fuel"], "o2_pct": best[1]["o2_pct"],
                                                   "pressure_kpa": best[1]["pressure_kpa"], "outcome": best[1]["outcome"],
                                                   "distance": round(best[0], 2)},
            "has_detail_table_for_3d": inv in detail,
            # same fuel phase first, then (if a fuel was named) experiments that burned it, then most tests nearby
            "_rank": (not phase_ok, bool(fuel) and not fuel_hits, -n_near, best[0] if best else 99),
        })
    out.sort(key=lambda r: r["_rank"])
    for r in out:
        del r["_rank"]
    return {"asked": {k: v for k, v in (("o2_pct", o2), ("pressure_kpa", p), ("flow_cm_s", flow), ("fuel_contains", fuel or None),
                                        ("fuel_phase", phase)) if v is not None},
            "how_ranked": "same fuel phase first, then experiments that burned the named fuel, then most tests near the condition (near = within about 7 O2 points and a factor of ~1.8 in pressure combined)",
            "experiments": out[:8]}


def _all_rows(con, args: dict) -> list[dict]:
    rows = testdb.query_all_tests(con)
    inv = str(args.get("investigation") or "").strip().lower()
    if inv:
        rows = [r for r in rows if inv in (r["investigation"].lower(), (r["acronym"] or "").lower())] or \
               [r for r in rows if inv in (r["acronym"] or "").lower()]
    if args.get("fuel_contains"):
        f = str(args["fuel_contains"]).lower()
        rows = [r for r in rows if f in (r["fuel"] or "").lower() or f in (r["sample"] or "").lower()]
    if args.get("fuel_phase") in ("solid", "liquid", "gas"):
        rows = [r for r in rows if r["fuel_phase"] == args["fuel_phase"]]
    for key, col, op in (("o2_min", "o2_pct", ">="), ("o2_max", "o2_pct", "<="),
                         ("pressure_min_kpa", "pressure_kpa", ">="), ("pressure_max_kpa", "pressure_kpa", "<=")):
        v = args.get(key)
        if isinstance(v, (int, float)):
            rows = [r for r in rows if r[col] is not None and (r[col] >= v if op == ">=" else r[col] <= v)]
    return rows


def _all_ref(r: dict) -> dict:
    return {"id": r["test_id"], "test": r["test_id"], "acronym": r["acronym"], "sample": r["fuel"] or "",
            "path": r["source_path"], "page": r["source_page"]}


def run_tool(con, name: str, args: dict, question: str = ""):
    """-> (tool_result_text, events) where events are (event, data) to send to the browser."""
    if name == "read_geometry":
        return json.dumps(geometry.scene()), []
    if name == "show_answer_path":
        def tally(acc, ids):
            want = {re.sub(r"\W", "", i).upper() for i in ids}
            out = {}
            for r in _all_rows(con, {"investigation": acc}):
                if re.sub(r"\W", "", str(r["test_id"])).upper() in want:
                    out[common_outcome(r)] = out.get(common_outcome(r), 0) + 1
            return out
        result, spec = tower.path_spec(args, question, tally)
        # One graph for the whole answer: every test (with a recorded O2) of every study used, on the oxygen-pressure
        # axes they share; the tests the answer relied on are flagged so the page can ring them.
        # The query is always marked on the graph. Whatever the question does not fix falls back to the lunar-base
        # atmosphere (34% O2 at 10.2 psi = 70.3 kPa), and the label says so.
        asked = dict(args.get("asked")) if isinstance(args.get("asked"), dict) else {}
        o2, pk = (asked.get(k) if isinstance(asked.get(k), (int, float)) else None for k in ("o2_pct", "pressure_kpa"))
        if o2 is None or pk is None:
            what = "Lunar base" if o2 is None and pk is None else str(asked.get("label") or "Your question")[:50] + (", lunar-base pressure" if pk is None else ", lunar-base O₂")
            asked = {"o2_pct": 34.0 if o2 is None else o2, "pressure_kpa": 70.3 if pk is None else pk, "label": what, "defaulted": True}
        _, ev = evidence_map(con, {"title": "", "asked": asked, "selectors": [{"investigation": u["id"]} for u in spec["studies"]]}, cap=400)
        used = {(u["id"], re.sub(r"\W", "", t).upper()) for u in spec["studies"] for t in u.get("test_ids") or []}
        for p in ev["points"]:
            p["used"] = (p["inv"], re.sub(r"\W", "", str(p["test"])).upper()) in used
        ev["asked"]["defaulted"] = bool(asked.get("defaulted"))
        spec["evidence"] = ev if ev["points"] else None
        result["graph_beside_it"] = (f"{len(ev['points'])} tests from {len(ev['groups'])} of these studies on one oxygen-pressure graph"
                                     if ev["points"] else "none of these studies records oxygen per test, so no shared graph")
        return json.dumps(result, ensure_ascii=False), ([("chart", spec)] if spec["studies"] else [])
    if name == "show_evidence_map":
        result, spec = evidence_map(con, args)
        return json.dumps(result, ensure_ascii=False, default=str), ([("chart", spec)] if spec["points"] else [])
    if name == "find_relevant_experiments":
        return json.dumps(find_relevant_experiments(con, args), ensure_ascii=False, default=str), []
    if name == "describe_experiment_table":
        return json.dumps(exptables.describe(con, str(args.get("investigation") or "")), ensure_ascii=False, default=str), []
    if name == "query_experiment_table":
        res = exptables.query(con, str(args.get("investigation") or ""), args.get("columns"), args.get("filters"),
                              args.get("order_by"), bool(args.get("descending")), args.get("limit") or 60)
        return json.dumps(res, ensure_ascii=False, default=str), []
    if name in ("show_conditions_chart", "show_conditions_3d"):
        spec, near, n, hood = exptables.points_3d(con, str(args.get("investigation") or ""), args.get("x"), args.get("y"),
                                            args.get("z") or None, args.get("color_by"), args.get("filters"),
                                            args.get("query_point"), str(args.get("query_label") or "")[:80])
        spec["title"] = str(args.get("title") or "")[:120]
        return json.dumps({"plotted_tests": n, "axes": spec["axes"], "query_point": spec["query"], "neighborhood": hood,
                           "neighborhood_tests": near,
                           "note": "The reader now sees this chart beside your answer, with these neighbourhood tests ringed. "
                                   "Distances are in units of each axis's tested span, so 0.1 means 10% of it."},
                          ensure_ascii=False, default=str), [("chart", spec)]
    if name == "query_all_tests":
        rows = _all_rows(con, args)
        keep = ("acronym", "test_id", "date", "status", "fuel", "fuel_phase", "sample", "o2_pct", "diluent", "pressure_kpa",
                "flow_cm_s", "droplet_d0_mm", "gravity", "ignited", "outcome", "measurements", "confidence", "verified",
                "source_file", "source_page", "source_kind", "fuel_flow")
        compact = [{k: r[k] for k in keep} | {"notes": (r["notes"] or "")[:160]} for r in rows[:80]]
        refs = [_all_ref(r) for r in rows[:80] if len(str(r["test_id"])) >= 3 and r["source_path"]]
        return (json.dumps({"count": len(rows), "returned": len(compact), "tests": compact,
                            "note": "source_kind 'psi_table' = official PSI experimental table; verified BASS-II = hand-checked; "
                                    "other rows are Claude-extracted from scans/reports (unverified), check low-confidence rows."},
                           ensure_ascii=False), [("tests", refs)] if refs else [])
    if name == "show_conditions_map":
        rows = _all_rows(con, args)
        spec = {"type": "conditions_map", "title": str(args.get("title") or "")[:120],
                "filters": {k: args[k] for k in ("investigation", "fuel_contains", "fuel_phase") if args.get(k)},
                "tests": [{k: r[k] for k in ("investigation", "acronym", "test_id", "fuel", "fuel_phase", "o2_pct",
                                             "pressure_kpa", "outcome", "verified", "source_path", "source_page")} for r in rows]}
        both = sum(1 for r in rows if r["o2_pct"] is not None and r["pressure_kpa"] is not None)
        return json.dumps({"tests": len(rows), "plotted": both, "note": "The reader now sees this chart above your answer."}), \
            [("chart", spec)]
    filters = _clean_filters(args.get("filters"))
    if name == "query_tests":
        rows = testdb.query_tests(con, filters, limit=80)
        compact = [{k: r[k] for k in ("test", "sample_label", "sample_group", "flow_direction", "o2_initial_pct",
                                      "o2_final_pct", "air_speeds_cm_s", "ignition", "end_state", "ext_cm_s", "ext_pot",
                                      "no_blowoff_cm_s", "label_confidence", "report_page")}
                   | {"notes": (r["notes"] or "")[:300], "flags": r["flags"]} for r in rows]
        return (json.dumps({"filters": filters, "count": len(rows), "source": "BASS-II Summary Report "
                            "(NASA/TM-20210011385) Appendix A test matrices", "tests": compact}, ensure_ascii=False),
                [("tests", [_test_ref(r) for r in rows])])
    if name == "show_flammability_map":
        pts = testdb.query_observations(con, filters)
        counts = {}
        for p in pts:
            counts[p["state"]] = counts.get(p["state"], 0) + 1
        spec = {"type": "flammability_map", "title": str(args.get("title") or "")[:120], "filters": filters,
                "highlight_o2": args.get("highlight_o2") if isinstance(args.get("highlight_o2"), (int, float)) else None,
                "points": pts}
        tests = {p["id"]: p for p in pts}
        summary = {"plotted_points": len(pts), "tests": len(tests), "by_state": counts,
                   "o2_range": [min((p["o2_pct"] for p in pts), default=None), max((p["o2_pct"] for p in pts), default=None)],
                   "note": "The reader now sees this chart above your answer; refer to it."}
        return json.dumps(summary), [("chart", spec), ("tests", [
            {"id": p["id"], "test": p["test"], "acronym": p["acronym"], "sample": p["sample_label"],
             "path": p["doc_path"], "page": p["pdf_page"]} for p in tests.values()])]
    if name == "show_o2_limits":
        rows = testdb.limits_by_group(con, filters)
        spec = {"type": "o2_limits", "title": str(args.get("title") or "")[:120], "filters": filters,
                "highlight_o2": args.get("highlight_o2") if isinstance(args.get("highlight_o2"), (int, float)) else None,
                "rows": rows}
        return json.dumps({"groups": rows, "note": "The reader now sees this chart above your answer."}), [("chart", spec)]
    raise ValueError(f"unknown tool {name}")


EVIDENCE_TOOLS = {"search_documents", "query_tests", "query_all_tests", "find_relevant_experiments", "describe_experiment_table",
                  "query_experiment_table", "show_answer_path", "show_evidence_map", "show_conditions_map", "show_flammability_map",
                  "show_o2_limits", "show_conditions_chart", "psi_evidence_goal_a"}
CITED = re.compile(r"\[\d+(?:[,\s\u2013-]+\d+)*\]|\b(?:PSI-\d+|[A-Z]\d{2}[A-Z]\d{3}|\d{3}[A-Z]\d{3})\b")
SEND_BACK = ("Your answer cites no PSI source and you called no evidence tool. Find PSI evidence first (search_documents, "
             "query_tests, psi_evidence_goal_a), then answer again with a [n] source or a test id on every claim. If PSI has "
             "nothing on this, say so in one sentence and do not fill the gap with general combustion science.")


def _short(v, n=90) -> str:
    return " ".join(str(v).split())[:n]


def trace_line(name: str, args: dict, text: str) -> dict:
    """One "how this answer was built" step for a tool call: a short label and a one-line result, from the tool's own output."""
    try:
        out = json.loads(text)
    except (TypeError, ValueError):
        out = None
    detail, ok = "", True
    if name == "search_documents":
        n = len(re.findall(r"<excerpt|\[\d+\]", text or ""))
        detail = f"'{_short(args.get('query'), 60)}'" + (f" in {args['investigation']}" if args.get("investigation") else "") + \
            (f" · {n} new excerpts" if n else " · nothing new")
    elif name == "check_nozzle_point" and isinstance(out, dict):
        if out.get("error"):
            detail, ok = out["error"], False
        else:
            xyz = ", ".join(f"{v:.2f}" for v in out.get("xyz") or out.get("asked_xyz") or [])
            fl = out.get("flame") or {}
            near = out.get("nearest_finished_run")
            detail = (f"({xyz}) {out.get('aim')} · {out.get('status')} · {fl.get('distance_m')} m from the flame, {fl.get('aim_vs_fan', '')}"
                      + (f" · finished run {near['run']} {near['distance_m']} m away" if near else " · no finished run within 0.35 m"))
            ok = not str(out.get("status", "")).startswith("not usable")
    elif name == "psi_evidence_goal_a" and isinstance(out, dict):
        lim = (out.get("flex") or {}).get("limits_by_agent_and_fuel") or []
        detail = f"FLEX (PSI-69) limits for {len(lim)} agent-fuel pairs · BASS-II quench / blowoff speeds · TGK candle O2"
    elif name == "propose_setup_runs" and isinstance(out, dict):
        cards = out.get("cards") or []
        acc = [c for c in cards if c.get("accepted")]
        ref = [c for c in cards if not c.get("accepted")]
        ex = sum(1 for c in acc if c.get("library") == "exists")
        if out.get("error"):
            return {"kind": "cards", "label": "no cards", "ok": False, "detail": _short(out["error"], 120)}
        sw = out.get("sweep")
        return {"kind": "cards", "label": f"{len(cards)} cards validated" + (f" · sweep of {sw['vary']}" if sw else ""), "ok": not ref,
                "detail": f"{len(acc)} accepted ({ex} reuse a finished run), {len(ref)} refused"
                          + (f": {_short(ref[0].get('reason'), 80)}" if ref else "")}
    elif name == "show_answer_path" and isinstance(out, dict):
        detail = f"{len(out.get('drawn') or [])} studies: " + ", ".join(d.split(" (")[0] for d in out.get("drawn") or [])
    elif isinstance(out, dict):
        rows = next((out[k] for k in ("rows", "tests", "groups", "experiments", "matches", "points") if isinstance(out.get(k), list)), None)
        detail = f"{len(rows)} rows" if rows is not None else _short(", ".join(f"{k}" for k in list(out)[:5]))
        if out.get("error"):
            detail, ok = _short(out["error"]), False
    elif isinstance(out, list):
        detail = f"{len(out)} rows"
    else:
        detail = _short(text)
    arg = ", ".join(f"{k}={_short(v, 30)}" for k, v in list(args.items())[:3]) if name not in ("check_nozzle_point", "search_documents", "propose_setup_runs", "show_answer_path", "psi_evidence_goal_a") else ""
    return {"kind": "search" if name == "search_documents" else "tool", "label": name + (f" ({arg})" if arg else ""), "detail": detail, "ok": ok}


def stream_with_tools(client: anthropic.Anthropic, con, question: str, hits: list[Hit], model: str,
                      max_rounds: int = 7, search=None, goal: dict | None = None):
    """search(query, accession or None) -> [Hit]: when given, the model can search the documents again
    (search_documents). Yields ("more_sources", all hits so far) after each search that found something new.

    goal: the Mir page's Goal A context, {"ctx": rag.mir_routes.goal_a_ctx(...), "text": rag.goal_a.context_text(...)}.
    It adds propose_setup_runs and psi_evidence_goal_a (rag.goal_a) and the setup guide. con may be None then (no test
    database on this machine): the database tools are left out and the loop still runs."""
    hits = list(hits)
    user = (f"<excerpts>\n{format_context(hits)}\n</excerpts>\n\nQuestion: {question}" if hits
            else f"(No document excerpts matched.)\n\nQuestion: {question}")
    messages = [{"role": "user", "content": user}]
    cat = catalog() if search else ""
    path = tower.available() and con is not None
    geo = geometry.available()
    db = con is not None
    system = (SYSTEM + EVIDENCE_GUIDE if db else BASE_SYSTEM) + (PATH_GUIDE if path else "") + (GEOMETRY_GUIDE if geo else "") \
        + (SEARCH_GUIDE + cat if cat else "") + HIGHLIGHT
    tools = (TOOLS + [EVIDENCE_TOOL] if db else []) + ([PATH_TOOL] if path else []) + ([GEOMETRY_TOOL] if geo else []) + ([SEARCH_TOOL] if cat else [])
    goal_tools = {}
    if goal:
        system += goal_a.guide() + goal["text"]
        goal_tools = {t["name"]: t for t in goal_a.tools()}
        tools = tools + list(goal_tools.values())
    known = {i["Accession"].lower(): i["Accession"] for i in json.load(open(config.INVESTIGATIONS))} if cat else {}
    used_evidence, sent_back, answer = False, False, ""
    for _ in range(max_rounds):
        with client.beta.messages.stream(
            model=model, max_tokens=config.LLM_MAX_TOKENS, system=system, tools=tools, messages=messages,
            output_config={"effort": config.LLM_EFFORT},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        ) as stream:
            for text in stream.text_stream:
                answer += text
                yield "delta", text
            final = stream.get_final_message()
        if final.stop_reason == "refusal":
            yield "delta", "\n\n[The model declined to answer this question.]"
            return
        if final.stop_reason == "max_tokens":
            yield "delta", "\n\n[Answer truncated at max_tokens.]"
            return
        uses = [b for b in final.content if b.type == "tool_use"]
        if final.stop_reason != "tool_use" or not uses:
            if goal and not used_evidence and not CITED.search(answer):   # Goal A: every answer grounded in PSI
                if not sent_back:
                    sent_back, answer = True, ""
                    yield "trace", {"kind": "sendback", "label": "Sent back: no PSI source", "detail": "the answer cited no source and called no evidence tool", "ok": False}
                    yield "sendback", {"reason": "no PSI source cited and no evidence tool called"}
                    messages.append({"role": "assistant", "content": final.content})
                    messages.append({"role": "user", "content": SEND_BACK})
                    continue
                yield "trace", {"kind": "check", "label": "No PSI evidence", "detail": "still no source after the send-back", "ok": False}
                yield "no_psi", {"reason": "no PSI source cited and no evidence tool called, after one send-back"}
            elif goal:
                yield "trace", {"kind": "check", "label": "Grounded in PSI", "detail": ("cites sources" if CITED.search(answer) else "") +
                                (" · " if CITED.search(answer) and used_evidence else "") + ("used evidence tools" if used_evidence else ""), "ok": True}
            return
        messages.append({"role": "assistant", "content": final.content})
        results = []
        for u in uses:
            args = u.input if isinstance(u.input, dict) else {}
            try:
                if u.name == "search_documents" and search:
                    acc = known.get(str(args.get("investigation") or "").strip().lower())
                    seen = {h.id for h in hits}
                    new = [h for h in search(str(args.get("query") or question)[:300], acc) if h.id not in seen][:8]
                    if new:
                        first = len(hits) + 1
                        hits += new
                        yield "more_sources", list(hits)
                        text = f"<excerpts>\n{format_context(new, first)}\n</excerpts>"
                    else:
                        text = "No new excerpts: the best matches for that query are already among the excerpts you have."
                    if args.get("investigation") and not acc:
                        text = f"(Unknown investigation {args['investigation']!r}; searched all investigations.)\n" + text
                elif u.name == "invalid_tool_call":   # rag.cli_llm: the <tool_calls> block was not valid JSON
                    results.append({"type": "tool_result", "tool_use_id": u.id, "is_error": True,
                                    "content": f"Your <tool_calls> block was not valid JSON ({args.get('error')}, near {args.get('near')!r}). "
                                               "Send the same calls again as valid JSON (escape quotes inside strings) and write no other text."})
                    continue
                elif u.name in goal_tools:
                    print(f"goal_a tool {u.name} {json.dumps(args, ensure_ascii=False)[:200]}", file=sys.stderr, flush=True)
                    text, events = goal_a.run_tool(u.name, args, goal["ctx"])
                    for ev in events:
                        yield ev
                else:
                    text, events = run_tool(con, u.name, args, question)
                    for ev in events:
                        yield ev
                results.append({"type": "tool_result", "tool_use_id": u.id, "content": text})
                used_evidence = used_evidence or u.name in EVIDENCE_TOOLS
                yield "trace", trace_line(u.name, args, text)
            except Exception as e:  # noqa: BLE001 - report the tool failure to the model, keep going
                results.append({"type": "tool_result", "tool_use_id": u.id, "content": f"Error: {e}", "is_error": True})
                yield "trace", {"kind": "tool", "label": u.name, "detail": _short(f"failed: {e}"), "ok": False}
        messages.append({"role": "user", "content": results})
    yield "delta", "\n\n[Stopped after too many tool rounds.]"
