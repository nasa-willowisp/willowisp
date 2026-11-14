#!/usr/bin/env python3
"""FLEX (PSI-69) evidence for the extinguisher sweep: agent limits and the extinction calibration.

    python simulation/mir/experiments/2026-11-14_extinguisher_sweep/flex_limits.py

Reads data_preprocessed/psi-69_preprocess.csv (repo root). Standard library only.

1. Per fuel / diluent / O2 at 0.75 and 1 atm (table rows only): tests, median Dext/D0 (extinction
   diameter over initial diameter; near 1 = the flame died at once, i.e. at the limit), and the agent
   fraction. Raw-only rows are left out: their gas mixture comes from a different test point.
2. The FDS critical flame temperature that puts the N2-only limit where FLEX found it, and the agent
   fraction in air that the same thermal criterion then needs for CO2, N2 and He.
"""
import csv
import os
import statistics as st
from collections import defaultdict

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), *[".."] * 4))
CSV = os.path.join(ROOT, "data_preprocessed", "psi-69_preprocess.csv")
O2 = "O initial ambient composition; mole fraction"
HE = "He initial ambient composition; mole fraction"


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def flex_table():
    rows = [r for r in csv.DictReader(open(CSV, encoding="utf-8-sig")) if r["in_table"] == "yes"]
    g = defaultdict(list)
    for r in rows:
        p, x = num(r["p_atm"]), num(r[O2])
        if p is None or x is None or round(p * 4) / 4 not in (0.75, 1.0):
            continue
        d0, de = num(r["Droplet initial diameter; mm"]), num(r["Visible flame extinction diameter; mm"])
        g[(r["fuel"], round(p * 4) / 4, r["diluent"], round(x * 100))].append(
            (de / d0 if d0 and de else None, num(r["X_CO2_table"]), num(r[HE]), r["end_mode"]))
    print("fuel      p_atm diluent  O2%  n  Dext/D0  CO2     He      burn-to-completion")
    for k in sorted(g):
        v = g[k]
        ratio = [x[0] for x in v if x[0]]
        co2 = sorted({x[1] for x in v if x[1]})
        he = sorted({x[2] for x in v if x[2]})
        btc = sum(1 for x in v if x[3] == "burn to completion")
        print(f"{k[0]:9s} {k[1]:5.2f} {k[2]:8s} {k[3]:3d} {len(v):2d}  "
              f"{st.median(ratio):.2f}    " if ratio else f"{k[0]:9s} {k[1]:5.2f} {k[2]:8s} {k[3]:3d} {len(v):2d}  -       ",
              f"{','.join(f'{c:.2f}' for c in co2) or '-':7s} {','.join(f'{c:.2f}' for c in he) or '-':7s} {btc}")


# mean molar heat capacity 300-1700 K, J/mol/K; heat release per mol O2 (FDS: 13 100 kJ/kg O2)
CP = {"N2": 32.7, "O2": 34.5, "CO2": 51.0, "H2O": 41.0, "He": 20.8}
DH_O2 = 13100 * 32.0   # J/mol O2
T0 = 298.15


def t_ad(x_o2, diluents):
    """Stoichiometric ethylene (C2H4 + 3 O2 -> 2 CO2 + 2 H2O) with an oxidizer stream of x_o2 and
    diluents {species: mole fraction}; per mole of oxidizer stream."""
    n = {"CO2": 2 * x_o2 / 3, "H2O": 2 * x_o2 / 3}
    for s, x in diluents.items():
        n[s] = n.get(s, 0) + x
    return T0 + DH_O2 * x_o2 / sum(n[s] * CP[s] for s in n)


def bisect(f, lo, hi):
    for _ in range(80):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if f(m) > 0 else (lo, m)
    return (lo + hi) / 2


def calibration():
    print("\nFDS thermal extinction criterion calibrated on the FLEX N2-only limit")
    for lim, what in ((0.12, "methanol"), (0.13, "heptane")):
        tc = t_ad(lim, {"N2": 1 - lim})
        print(f"  N2 limit X_O2 = {lim} ({what}): critical flame temperature {tc - 273.15:.0f} C")
        for ag in ("CO2", "N2", "He"):
            def margin(a):
                dil = {"N2": 0.79 * (1 - a)}
                dil[ag] = dil.get(ag, 0) + a
                return t_ad(0.21 * (1 - a), dil) - tc
            a = bisect(margin, 0.0, 0.9)
            print(f"    {ag:3s}: agent fraction in air to put the flame out {a:.2f} (X_O2 {0.21 * (1 - a):.3f})")


def oxygen_budget():
    print("\nCandle O2 against the fuel's need (20 kW ethylene surrogate, 0.857 kg O2 per candle)")
    fuel = 20 / 43400 * 1000          # g/s
    need = 3.43 * fuel                # g O2 / g C2H4, stoichiometric
    for burn in (90, 300, 840):
        have = 857 / burn
        print(f"  burn {burn:3d} s: candle {have:.2f} g/s O2, fuel needs {need:.2f} g/s -> candle covers {have / need:.0%}")


if __name__ == "__main__":
    flex_table()
    calibration()
    oxygen_budget()
