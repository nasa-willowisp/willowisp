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
        x = float(v)
    except (TypeError, ValueError):
        return None   # blanks and spreadsheet errors such as #DIV/0!
    return x if x == x and abs(x) != float("inf") else None   # a cell reading "nan" or "inf" is a blank too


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


# ---- the other investigations ------------------------------------------------------------------------------------
# One builder per file. Same rules as above: short keys, numbers as numbers, blanks dropped, real zeros kept, and
# nothing invented. `out` is the category the page colours by; where an investigation has no ignite / go-out
# outcome it is another recorded category (stated in graph/datasets.js), and a row without one gets no `out`.
def load(n):
    rows = csv.DictReader(open(ROOT / "data_preprocessed" / f"psi-{n}_preprocess.csv", encoding="utf-8-sig"))
    return [{k: (v or "").strip() for k, v in r.items()} for r in rows]


def keep(t):
    return {k: v for k, v in t.items() if not (v is None or v is False or v == [] or v == "")}


def mul(v, k, nd=4):
    v = num(v)
    return None if v is None else round(v * k, nd)


def acme_out(r):
    """ACME sensor outcome, as for CFI-G: ft burned until the flow was cut, se went out with the flow on, none no sustained flame."""
    ign, end = r["ignited_raw"], r["end_type_raw"]
    if end in ("SE", "FT") and (ign == "yes" or ign.startswith("flame")):
        return end.lower()
    return "none" if ign in ("no", "brief", "no or brief") else None


def acme_common(r):
    return {"id": r["test_id"], "date": r["date"], "ign": r["ignited_raw"] or None, "dur": num(r["flame_duration_s"]),
            "span": num(r.get("flame_span_s")), "gaps": nums(r.get("dark_gaps_s")), "flow": num(r["flow_duration_s"]),
            "outVsFlow": num(r["flame_out_minus_flow_off_s"]), "endDetail": text(r["end_detail"])}


def s_flame():
    """PSI-23 (ACME s-Flame): spherical burner, fuel diluted in the bottle and again with N2. Flow and fuel fraction are the
    Hastings-basis values (the README explains the two bases). The chamber O2 is the day's nominal value; days that used two
    atmospheres do not say which test had which, so it is left empty there."""
    FUEL = {"H2": "hydrogen", "CH4": "methane", "C2H4": "ethylene"}
    out = []
    for r in load(23):
        xf = r["X_fuel_hastings_pct"].split()
        o2 = r["ambient_O2_pct_nominal"]
        t = {**acme_common(r), "type": {"N2": "N", "He": "H"}.get(r["diluent"]), "base": FUEL.get(xf[0]) if xf else None, "fuel": r["fuel_bottle_mix"],
             "xf": num(xf[1]) if len(xf) > 1 else None, "q": num(r["Q_hastings_cc_s"]), "o2": num(o2) if ";" not in o2 else None, "o2Text": o2.replace(";", " and "),
             "pch": mul(r["chamber_p_start_psia"], 0.0689476), "hold": num(r["hold_s"]), "out": acme_out(r),
             "tPeak": num(r["burner_T_peak_C"]), "tOut": num(r["burner_T_at_flame_out_C"]), "rad": mul(r["radiometer_center_peak_W_cm2"], 1000, 3),
             "qOut": num(r["Q_at_out_hastings_cc_s"]), "trend": text(r["flow_at_out_vs_start"]), "comment": text(r["report_day_note"])}
        out.append(keep(t))
    return out


def bre():
    """PSI-20 (ACME BRE): a flat porous disc fed with gas at the rate a burning liquid or solid would release it."""
    out = []
    for r in load(20):
        o = acme_out(r) if r["ignited_raw"] else None
        src = "raw"
        if o is None and not r["ignited_raw"]:   # no sensor file: the operators' log, and the paper's end condition where it has one
            src = "table"
            o = "none" if r["ops_ignite"] == "No" else {"SE": "se", "FT": "ft", "FTO": "ft"}.get(r["paper_end_condition"])
        bottle = (r["fuel_bottle"] or r["Fuel Bottle"]).replace(" ", "")
        base = "methane" if "CH4" in bottle else "ethylene + N2" if "50" in bottle else "ethylene"
        t = {**acme_common(r), "type": {"25": "S", "50": "L"}.get(r["Burner Size (mm)"]), "base": base, "fuel": base, "out": o, "outFrom": src,
             "o2": mul(r["calc_X_ambient_start"], 100, 2), "p": mul(r["calc_p_start_psia"], 0.0689476), "flux": num(r["mass_flux_cmd_g_m2s"]),
             "xf": mul(r["X_fuel_cmd"], 100, 1), "dhc": num(r["dhc_mixture_kJ_g"]),
             "hf": num(r["q_gauge_mean_end_kW_m2"]), "tCu": num(r["copper_T_peak_C"]), "hgt": num(r["paper_flame_height_mm"]), "rad2": num(r["paper_flame_radius_mm"]),
             "o2After": mul(r["calc_X_ambient_final"], 100, 2), "paperEnd": text(r["paper_end_condition"]), "osc": num(r["paper_osc_onset_s"])}
        out.append(keep(t))
    return out


def cld():
    """PSI-21 (ACME CLD Flame): a fuel jet inside a co-flowing air stream; many tests diluted the fuel or changed the speeds until the flame went out."""
    out = []
    for r in load(21):
        fuel = r["fuel"] or ("CH4" if "Methane" in r["Test Type"] else "C2H4" if "Ethylene" in r["Test Type"] else "")
        t = {**acme_common(r), "type": {"CH4": "M", "C2H4": "E"}.get(fuel), "base": (r["fuel_bottle_pct"] + "% bottle") if r["fuel_bottle_pct"] else None,
             "fuel": {"CH4": "methane", "C2H4": "ethylene"}.get(fuel), "out": acme_out(r),
             "xf0": mul(r["X_fuel_initial"], 100, 1), "vf": mul(r["v_mix_ignition_m_s"], 100, 1), "vc": mul(r["v_coflow_ignition_m_s"], 100, 1),
             "xf1": mul(r["X_fuel_final"], 100, 1), "vf1": mul(r["v_mix_final_m_s"], 100, 1), "vc1": mul(r["v_coflow_final_m_s"], 100, 1),
             "xfOut": num(r["X_fuel_at_flame_out_pct"]), "vfOut": mul(r["v_mix_at_flame_out_m_s"], 100, 1), "rad": mul(r["radiometer_center_peak_W_cm2"], 1000, 3),
             "phase": text(r["extinction_phase"]), "round": num(r["round"])}
        out.append(keep(t))
    return out


def efield():
    """PSI-22 (ACME E-FIELD Flames): a small flame under a charged mesh. The field value is the largest voltage of the test's polarity."""
    out = []
    for r in load(22):
        pol = r["efield_polarity"] or r["Mesh Polarity"]
        bottle = r["fuel_bottle_header"] or r["Fuel Bottle"]
        kv = num(r["efield_max_V"] if pol == "positive" else r["efield_min_V"])
        t = {**acme_common(r), "type": "C" if r["burner"] == "coflow" else "J" if r["burner"].startswith("gas-jet") else None,
             "base": "methane" if "CH4" in bottle else "ethylene", "fuel": bottle, "out": acme_out(r), "pol": pol, "wave": text(r["efield_waveform"]),
             "xf": mul(r["fuel_conc_at_ignition"], 100, 1), "vf": mul(r["fuel_velocity_at_ignition_m_s"], 100, 1), "vc": mul(r["coflow_velocity_at_ignition_m_s"], 100, 1),
             "kv": None if kv is None else round(kv / 1000, 2), "coflowGas": text(r["coflow_gas_header"]),
             "ion": num(r["ion_I_max_uA"]), "vAtMax": mul(r["ion_V_at_max_I"], 0.001, 2), "fieldOn": num(r["efield_on_with_flame_s"]),
             "fieldAtOut": text(r["efield_on_at_flame_out"]), "tPeak": num(r["burner_T_peak_C"])}
        out.append(keep(t))
    return out


def bass():
    """PSI-26 (BASS): the first solid-fuel series in the small flow duct: mostly acrylic spheres, plus flat samples and candles."""
    SHAPE = {"sphere": "S", "thin flat": "F", "thick flat slab": "F", "wax slab": "F", "candle in tube": "C"}
    out = []
    for r in load(26):
        if r["row_type"] != "burn attempt":
            continue
        ign, end, mat = r["ignited"], r["end_mode"], r["fuel_material"]
        o = "none" if ign in ("no", "brief") else None if ign != "yes" else "se" if end in ("self_extinguished", "low_flow", "n2") else "ft"
        base = "acrylic (PMMA)" if mat == "PMMA" else "wax" if "wax" in mat else "fabric" if "fabric" in mat else "other"
        t = {"id": r["test_id"], "date": r["date_corrected"], "type": SHAPE.get(r["sample_geometry"]), "base": base, "fuel": r["Fuel Sample Material"], "material": mat,
             "geometry": r["sample_geometry"], "air": num(r["air_speed_first_cm_s"]), "airMax": num(r["air_speed_max_cm_s"]), "airSeq": text(r["air_display_cm_s"]),
             "o2": mul(r["ambient_O2_frac"], 100, 2), "size": num(r["sample_size_cm"]), "tries": num(r["sample_prior_attempts"]), "atm": text(r["atmosphere"]),
             "dir": text(r["flame_spread_direction"]), "ignAt": text(r["ignition_location"]), "out": o, "ign": ign or None, "endMode": text(end.replace("_", " ")),
             "burnS": num(r["burn_duration_s"]), "n2": text(r["n2_result"]), "soot": text(r["soot_seen"]), "comment": text(r["asrun_observations"])}
        out.append(keep(t))
    return out


def cfi_droplets():
    """PSI-39 (Cool Flames Investigation, droplets): `out` is ft for a hot flame only, se for a hot flame followed by a reported cool flame,
    none for no hot ignition. A blank cool-flame cell does not mean there was none (the column notes say so), and the page repeats that."""
    out = []
    for r in load(39):
        hot, cool = r["hot_ignition"], r["cool_flame_reported"]
        fuel = r["fuel"]
        t = {"id": r["test_id"], "date": r["date"], "type": "F" if fuel == "farnesane" else "M" if "/" in fuel else "D", "fuel": fuel + (f" ({r['n_dodecane_mass_frac']} n-dodecane by mass)" if "/" in fuel and r["n_dodecane_mass_frac"] else ""),
             "base": {"yes": "on a fiber", "no": "free-floating"}.get(r["fiber_supported"], "not noted"),
             "p": num(r["p_nominal_atm"]), "o2": mul(r["X_O2_nominal"], 100, 1), "he": mul(r["X_He_nominal"], 100, 1), "d0": num(r["D0 ( mm )"]),
             "out": "none" if hot == "no" else None if hot != "yes" else "se" if cool == "yes" else "ft",
             "tHot": num(r["HF Burn Time"]), "kHot": num(r["khot ( mm^2/s )"]), "kCool": num(r["kcool ( mm^2/s )"]), "dExt": num(r["Dext, hot ( mm )"]),
             "dExtCool": num(r["Dext,cool ( mm )"]), "reig": num(r["Reignitions"]), "rad": num(r["Peak HF Rad"]), "comment": text(r["Comments"])}
        out.append(keep(t))
    return out


def flex2():
    """PSI-68 (FLEX-2): the table gives fuels only as ranges, so a test carries no fuel name. `out` is the radiometer's ignition call."""
    out = []
    for r in load(68):
        o2 = num(r["chamber_O2_pct"])
        t = {"id": r["test_id"], "date": r["date"], "type": {"N2": "N", "He": "H", "CO2": "C"}.get(r["diluent"]), "fuel": "not recorded per test",
             "base": {"yes": "on a fiber", "no": "free-floating"}.get(r["fiber_supported"], "not noted"),
             "o2": o2, "p": num(r["p_start_atm"]), "he": num(r["chamber_He_pct"]), "co2": num(r["chamber_CO2_pct"]), "n2": num(r["chamber_N2_pct"]),
             "igW": num(r["igniter_W"]), "igMs": num(r["igniter_on_ms"]),
             "out": {"yes": "ft", "unclear": "se", "no_or_weak": "none"}.get(r["ignited_rad"]),
             "rad": mul(r["rad_wide_peak"], 1000, 2), "tRad": num(r["rad_wide_last_above_half_s"]), "pRise": num(r["p_rise_psia"]),
             "cool": "yes" if r["cool_triggered"] == "yes" else None, "coolAt": num(r["cool_trigger_s"]), "mixFrom": text(r["mixture_from"])}
        out.append(keep(t))
    return out


def flex():
    """PSI-69 (FLEX): `out` is NASA's 'Test end' column: Completion -> ft, Extinction -> se, Disruption -> none."""
    out = []
    for r in load(69):
        d0 = num(r["Droplet initial diameter; mm"]) or num(r["D0_mm_sheet"]) or num(r["sm_D0_mm"])
        o2 = num(r["O initial ambient composition; mole fraction"])
        t = {"id": r["test_id"], "date": r["date"], "type": {"Methanol": "M", "Heptane": "H"}.get(r["fuel"]), "fuel": r["fuel"].lower(), "base": r["diluent"] or "not noted",
             "o2": None if o2 is None else round(o2 * 100, 1), "p": num(r["p_atm"]), "d0": d0,
             "co2": mul(r["CO initial ambient composition; mole fraction"], 100, 1), "he": mul(r["He initial ambient composition; mole fraction"], 100, 1),
             "fiber": "yes" if r["fiber_supported"] == "yes" else None,
             "out": {"Completion": "ft", "Extinction": "se", "Disruption": "none"}.get(r["Test end"]), "endMode": text(r["end_mode"]),
             "tBurn": num(r["Burn time; s"]), "k": num(r["Burning rate; mm"]), "dExt": num(r["Visible flame extinction diameter; mm"]),
             "cool": "yes" if r["comment_cool_flame"] == "yes" else None, "comment": text(r["sheet_comment"])}
        t["add"] = flex_added(t, num(r["N initial ambient composition; mole fraction"]))
        out.append(keep(t))
    return out


def flex_added(t, n2):
    """Suppressant added beyond normal air, in %: the CO2 or helium share, or for N2-only gas the nitrogen beyond
    what air at that oxygen would carry (N2 - 79/21 * O2). Same meaning as the Mir simulation's agent fraction
    (rag/sim_routes.py flex_points), so the two can be read on one axis. None for other mixtures."""
    if t["base"] == "N2+CO2":
        return t["co2"]
    if t["base"] == "N2+He":
        return t["he"]
    if t["base"] == "N2" and n2 is not None and t["o2"] is not None:
        return round(max(0.0, n2 * 100 - 79 / 21 * t["o2"]), 1)
    return None


def droplet_sim():
    """PSI-117: simulated droplets (digitised paper figures). se = the cool flame went out with fuel left (a cool-flame extinction
    diameter above zero), ft = the file gives zero (the droplet burned out), none = no extinction diameter in the file."""
    out = []
    for r in load(117):
        dh, dc = num(r["Dext_HF_mm"]), num(r["Dext_CF_mm"])
        t = {"id": r["test_id"], "type": "A", "base": r["fuel"], "fuel": r["fuel"], "group": r["case_group"],
             "d0": num(r["D0_mm"]), "p": num(r["p_atm"]), "o2": mul(r["X_O2"], 100, 1), "o3": mul(r["X_O3"], 100, 1), "he": mul(r["X_He"], 100, 1),
             "out": "none" if dc is None else "se" if dc > 0 else "ft", "dHot": dh, "dCool": dc, "kCool": num(r["k_CF_mm2_s"]), "kHot": num(r["k_HF_mm2_s"]),
             "mode": text(r["burn_mode_stated"]) or text(r["hist_burn_mode"]), "figure": text(r["paper_figure"]), "expDext": text(r["exp_Dext_CF_mm"]), "comment": text(r["exp_source"])}
        out.append(keep(t))
    return out


def saffire():
    """PSI-98, 99, 100 (Saffire I, II, III) on one page: 13 burns in all, too few to show apart. Oxygen is the ISS-referenced value
    for I and III and the Saffire sensor's own reading for II (which reads 0.3-0.6 points low, per the column notes)."""
    out = []
    for n, name in ((98, "Saffire-I"), (99, "Saffire-II"), (100, "Saffire-III")):
        for r in load(n):
            if not r.get("ignition_gmt"):
                continue   # flow-visualisation rows
            two = n == 99
            direction = r.get("flow_direction") or r.get("Flow Direction") or r.get("Direction")
            mat = r.get("material_class") or "SIBAL"
            end, detail = r["end_type_raw"], r["end_detail"]
            o = "none" if two and r["sustained_flame_raw"] == "no" else "ft" if end == "FT" or detail.startswith("burned out") else "se"
            a1, a2 = num(r["anemometer1_pre_cm_s"]), num(r["anemometer2_pre_cm_s"])
            t = {"id": f"{name[8:]}-{r['test_id']}", "date": r["ignition_gmt"][:10], "mission": name, "type": "A", "dir": (direction or "").lower(),
                 "base": "silicone" if mat == "silicone" else "acrylic (PMMA)" if "PMMA" in mat else "cotton-fiberglass", "fuel": r.get("material_filled") or r["Material"],
                 "air": None if a1 is None else round((a1 + a2) / 2, 1), "o2": num(r["O2_pre_pct"] if two else r["O2_ISS_basis_pre_pct"]),
                 "thick": nums(r.get("thickness_mm") or r.get("sample_thickness_mm") or "")[0] if (r.get("thickness_mm") or r.get("sample_thickness_mm")) and nums(r.get("thickness_mm") or r.get("sample_thickness_mm")) else None,
                 "width": num(r.get("sample_width_cm") or r.get("sheet_width_cm")), "length": text(r.get("sample_length_cm") or r.get("sheet_length_cm")),
                 "out": o, "endDetail": text(detail), "burn": num(r.get("burn_duration_raw_s") or r.get("flame_duration_s")),
                 "radPk": num(r.get("rad_peak_net_mW_cm2") or r.get("rad_sum_peak_mW_cm2")), "radIs": "largest single radiometer" if two else "four radiometers summed",
                 "tPk": num(r["sample_T_peak_C"]) if two else max(num(r[f"sample_TC{i}_peak_C"]) or 0 for i in range(7, 13)),
                 "spread": num(r.get("spread_rate_est_mm_s") or r.get("paper_spread_rate_mm_s")), "dCO2": num(r.get("CO2_rise_pct") or r.get("dCO2_end_pct")),
                 "comment": text(r.get("paper_note"))}
            out.append(keep(t))
    return out


MATERIAL = {"Kapton": "kapton", "Silicone": "silicone", "Lampwick": "lampwick", "Pyrell": "pyrell", "Teflon": "teflon", "DBP": "dbp"}
FLOWS = {"baseline flow": "baseline flow", "low flow": "low flow", "no flow": "no flow"}


def same_r():
    """PSI-101 (SAME-R): smoke from overheated (not burning) materials. There is no flame outcome: `out` is the material."""
    out = []
    for r in load(101):
        t = {"id": r["test_id"], "type": "P" if r["measurement"] == "primary" else "A", "out": MATERIAL.get(r["Sample Type"]), "fuel": r["material"], "base": FLOWS.get(r["flow_condition"]),
             "rt": num(r["Rt/R0"]), "v": num(r["Inlet velocity (cm/s)"]), "tS": num(r["sum_sample_T_C"]), "age": num(r["Net aging time (sec)"]),
             "dia": mul(r["sum_count_mean_diam_um"], 1000, 1), "n0": num(r["sum_M0_number_conc_cm3"]), "mass": num(r["sum_M3_mass_conc_mg_m3"]),
             "loss": num(r["report_mass_loss_mg"]), "sig": num(r["sum_sigma_g"]), "desc": text(r["Description"]), "tem": text(r["tem_particles_coded"]), "comment": text(r["tem_morphology"])}
        out.append(keep(t))
    return out


def same():
    """PSI-102 (SAME): the first flight of the same experiment. Only the 64 flight measurements; the 8 planned-matrix rows are not tests."""
    out = []
    for r in load(102):
        if r["row_type"] != "flight measurement":
            continue
        t = {"id": r["test_id"], "date": r["sum_date"], "type": "P" if r["measurement"] == "primary" else "A", "out": MATERIAL.get(r["sum_sample_type"]), "fuel": r["material"],
             "base": FLOWS.get(r["flow_condition"]), "rt": num(r["sum_Rt_over_R0"]), "v": num(r["sum_inlet_velocity_cm_s"]), "tS": num(r["sum_sample_T_C"]),
             "age": num(r["sum_net_aging_s"]) or num(r["sum_aging_s"]), "heat": num(r["sum_heating_s"]), "reheats": num(r["sample_prior_heatings"]),
             "dia": mul(r["sum_count_mean_diam_um"], 1000, 1) or num(r["report_t1_arith_mean_diam_nm"]), "n0": num(r["sum_M0_number_conc_cm3"]) or num(r["sum_M0_cpc600cal_cm3"]),
             "mass": num(r["sum_dtB_dil_corr_mg_m3"]) or num(r["sum_dtB_raw_mg_m3"]), "loss": num(r["sum_mass_loss_mg"]), "desc": text(r["sum_description"])}
        out.append(keep(t))
    return out


def slice_():
    """PSI-106 (SLICE): one row per flow setting of a small jet flame in co-flowing air. There is no ignite / go-out outcome per row:
    `out` says whether soot was measured there (ft above zero, se exactly zero, none not measured)."""
    out = []
    for r in load(106):
        soot = num(r["soot_fv_max_ppm"])
        co = num(r["coflow_u2_fancal_cm_s"])
        t = {"id": r["test_id"], "date": r["date"], "type": {"CH4": "M", "C2H4": "E", "C2H6": "A", "C3H8": "P"}.get(r["fuel_species"]), "fuel": r["fuel_bottle"],
             "base": r["burner_id_nominal_mm"] + " mm", "bid": num(r["burner_id_nominal_mm"]), "ff": num(r["fuel_flow_sccm_N2eq"]),
             "co": co if co is not None else num(r["coflow_u2_airprobe_cm_s"]), "coFrom": "fan calibration" if co is not None else "air probe", "xf": num(r["fuel_mole_pct"]),
             "out": "none" if soot is None else "ft" if soot > 0 else "se", "soot": soot, "rad": num(r["pic_radiometer"]) if r["pic_radiometer"] else num(r["log_radiometer"]),
             "lifted": text(r["test_lifted_noted"]), "blowoff": text(r["test_blowoff_noted"]), "comment": text(r["log_note_near"]) or text(r["log_notes_test"])}
        out.append(keep(t))
    return out


def spice():
    """PSI-107 (SPICE): jet flames at and around their smoke point. `out`: ft = a record at the smoke point, se = the record says the
    flame was lifted or blew out, none = any other flame record."""
    FUEL = {"Propylene": "Y", "75% Propylene": "Y", "50% Propylene": "Y", "Methane": "M", "Propane": "P", "Ethylene": "E"}
    out = []
    for r in load(107):
        sp = r["row_kind"] == "smoke_point" or r["smoke_point_record"] == "yes"
        lifted = r["flame_lifted_text"] == "yes" or r["flame_end_text"] == "blew_out"
        length = num(r["smoke_point_length_mm"]) or num(r["video_flame_length_mm"]) or num(r["nikon_flame_height_mm"])
        t = {"id": r["test_id"], "type": FUEL.get(r["fuel"]), "fuel": r["fuel"].lower(), "base": f"{float(r['nozzle_mm']):.2f} mm" if r["nozzle_mm"] else None,
             "ff": mul(r["fuel_rate_mg_s_corr"], 1, 3), "air": mul(r["air_rate_cm_s_corr"], 1, 1), "xf": mul(r["X_fuel"], 100, 0), "vj": mul(r["fuel_jet_velocity_cm_s"], 1, 1),
             "out": "ft" if sp else "se" if lifted else "none", "len": length, "lenFrom": "smoke-point sheet" if num(r["smoke_point_length_mm"]) else "video" if num(r["video_flame_length_mm"]) else "still photo" if length else None,
             "rad": num(r["radiometer_reading"]), "endText": text(r["flame_end_text"].replace("_", " ")), "record": text(r["record_type"])}
        out.append(keep(t))
    return out


def counterflow():
    """PSI-142: only the 95 condition-result points (extinction strain rate against fuel mass fraction); the other 6,600 rows are
    points along measured profiles. `out`: se = cool flame with ozone added, cf = cool flame without, ft = hot flame."""
    out = []
    for r in load(142):
        a = num(r["a_ext_s"])
        if a is None:
            continue
        lo, hi = num(r["O3_pct_low"]) or 0, num(r["O3_pct_high"]) or 0
        t = {"id": r["test_id"], "type": "A", "fuel": r["fuel_name"], "base": r["fuel_name"], "nc": num(r["fuel"].replace("nC", "")),
             "yf": mul(r["Y_fuel"], 100, 2), "o3": round((lo + hi) / 2, 2), "o3Text": f"{lo:g} to {hi:g}%" if hi > lo else f"{lo:g}%",
             "out": "ft" if r["flame_regime"] == "hot" else "se" if hi > 0 else "cf", "regime": r["flame_regime"], "aext": a, "figure": text(r["wb_figure"]), "comment": text(r["wb_publication"])}
        out.append(keep(t))
    return out


OTHERS = [   # (file name, source csv, investigation, builder, keys a row needs to be placed)
    ("psi-23", "psi-23", "PSI-23", s_flame, ("xf", "q")), ("psi-20", "psi-20", "PSI-20", bre, ("o2", "p", "flux", "xf")),
    ("psi-21", "psi-21", "PSI-21", cld, ("xf0", "vf", "vc")), ("psi-22", "psi-22", "PSI-22", efield, ("xf", "vf", "kv")),
    ("psi-26", "psi-26", "PSI-26", bass, ("air", "o2")), ("psi-39", "psi-39", "PSI-39", cfi_droplets, ("p", "o2", "he")),
    ("psi-68", "psi-68", "PSI-68", flex2, ("o2", "p")), ("psi-69", "psi-69", "PSI-69", flex, ("o2", "p", "d0")),
    ("psi-117", "psi-117", "PSI-117", droplet_sim, ("d0", "p")), ("saffire", "psi-98, psi-99, psi-100", "PSI-98/99/100", saffire, ("air", "o2")),
    ("psi-101", "psi-101", "PSI-101", same_r, ("rt", "v")), ("psi-102", "psi-102", "PSI-102", same, ("rt", "v")),
    ("psi-106", "psi-106", "PSI-106", slice_, ("ff", "co")), ("psi-107", "psi-107", "PSI-107", spice, ("ff", "air")),
    ("psi-142", "psi-142", "PSI-142", counterflow, ("yf",)),
]




if __name__ == "__main__":
    main()
    write("psi-10", "data_preprocessed/psi-10_preprocess.csv", "PSI-10", flame_design(), ("xa", "p", "xb", "m", "type"))
    write("psi-25", "data_preprocessed/psi-25_preprocess.csv", "PSI-25", bass2(), ("o2", "air", "type"))
    for name, src, inv, fn, need in OTHERS:
        tests = fn()
        write(name, f"data_preprocessed/{src}_preprocess.csv", inv, tests, need + ("type", "out"))
